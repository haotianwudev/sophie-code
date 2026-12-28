"""The results store: one row per run in runs.sqlite, its frames in runs/<run_id>/.

    runs/<run_id>/equity.parquet   daily account value (column `equity`, indexed by date)
    runs/<run_id>/trades.parquet   one row per trade, when the engine has trades
    runs/<run_id>/<name>.parquet   an engine's extra frames (EngineResult.frames, e.g. marks.parquet)
    runs/<run_id>/...              whatever the engine leaves (qlib: job.json, worker.log, report.csv)
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path

from sophie_code.quant.home import QuantHome

SCHEMA = """CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, name TEXT, engine TEXT, data TEXT, created TEXT,
    spec TEXT, metrics TEXT, warnings TEXT, notes TEXT
)"""
# Runs are content-addressed, so one run can belong to several projects (sophie_code/projects).
PROJECTS_SCHEMA = """CREATE TABLE IF NOT EXISTS run_projects (
    run_id TEXT, project TEXT, added TEXT, PRIMARY KEY (run_id, project)
)"""
_LOCK = threading.Lock()


class RunStore:
    def __init__(self, home: QuantHome):
        self.home = home

    @classmethod
    def open(cls, home: Path) -> "RunStore | None":
        """The stored runs of a SOPHIE home for reading (viewer tabs, lists); None when there are none yet."""
        root = Path(home) / "quant"
        return cls(QuantHome(root=root, data_dir=root, qlib_python=root)) if (root / "runs.sqlite").is_file() else None

    def counts(self) -> dict[str, int]:
        """How many runs each project has; "" counts the runs that belong to none."""
        with closing(self._conn()) as conn:
            out = dict(conn.execute("SELECT project, COUNT(*) FROM run_projects JOIN runs USING (run_id) GROUP BY project").fetchall())
            out[""] = conn.execute("SELECT COUNT(*) FROM runs WHERE run_id NOT IN (SELECT run_id FROM run_projects)").fetchone()[0]
        return out

    def loose(self) -> list[str]:
        """The runs that belong to no project, newest first."""
        with closing(self._conn()) as conn:
            return [r[0] for r in conn.execute("SELECT run_id FROM runs WHERE run_id NOT IN (SELECT run_id FROM run_projects) ORDER BY created DESC")]

    def _conn(self) -> sqlite3.Connection:
        self.home.root.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.home.runs_db, timeout=30)  # two SOPHIE windows may save at once
        conn.row_factory = sqlite3.Row
        conn.execute(SCHEMA)
        conn.execute(PROJECTS_SCHEMA)
        return conn

    def folder(self, run_id: str) -> Path:
        return self.home.runs_dir / run_id

    def save(self, run_id: str, spec: dict, metrics: dict, warnings: list[str], notes: list[str],
             equity=None, trades=None, frames: dict | None = None) -> None:
        d = self.folder(run_id)
        d.mkdir(parents=True, exist_ok=True)
        if equity is not None:
            equity.rename("equity").to_frame().to_parquet(d / "equity.parquet")
        if trades is not None and len(trades):
            trades.to_parquet(d / "trades.parquet", index=False)
        for name, frame in (frames or {}).items():
            if name in ("equity", "trades") or not name.replace("_", "").isalnum():
                raise ValueError(f"frame name {name!r}: letters, digits and _ only, not equity / trades")
            if frame is not None and len(frame):
                frame.to_parquet(d / f"{name}.parquet", index=False)
        row = (run_id, spec.get("name") or "", spec["engine"], spec["data"], datetime.now().isoformat(timespec="seconds"),
               json.dumps(spec, default=str), json.dumps(metrics, default=str), json.dumps(warnings),
               json.dumps(notes))
        with _LOCK, closing(self._conn()) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?,?)", row)

    def get(self, run_id: str) -> dict | None:
        """By full id or a unique prefix."""
        with closing(self._conn()) as conn:
            rows = conn.execute("SELECT * FROM runs WHERE run_id LIKE ? LIMIT 2", (run_id.strip() + "%",)).fetchall()
        if len(rows) != 1:
            return None
        return _row(rows[0])

    def tag(self, run_id: str, project: str) -> None:
        with _LOCK, closing(self._conn()) as conn, conn:
            conn.execute("INSERT OR IGNORE INTO run_projects VALUES (?,?,?)",
                         (run_id, project, datetime.now().isoformat(timespec="seconds")))

    def projects_of(self, run_id: str) -> list[str]:
        with closing(self._conn()) as conn:
            return [r[0] for r in conn.execute("SELECT project FROM run_projects WHERE run_id = ? ORDER BY project",
                                               (run_id,))]

    def list(self, name: str | None = None, engine: str | None = None, data: str | None = None,
             limit: int = 20, project: str | None = None) -> list[dict]:
        where, params = [], []
        for col, val in (("name", name), ("engine", engine), ("data", data)):
            if val:
                where.append(f"{col} LIKE ?")
                params.append(f"%{val}%")
        if project:
            where.append("run_id IN (SELECT run_id FROM run_projects WHERE project = ?)")
            params.append(project)
        sql = "SELECT * FROM runs" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY created DESC LIMIT ?"
        with closing(self._conn()) as conn:
            return [_row(r) for r in conn.execute(sql, (*params, int(limit))).fetchall()]

    def delete(self, run_id: str) -> bool:
        run = self.get(run_id)
        if not run:
            return False
        with _LOCK, closing(self._conn()) as conn, conn:
            conn.execute("DELETE FROM runs WHERE run_id = ?", (run["run_id"],))
            conn.execute("DELETE FROM run_projects WHERE run_id = ?", (run["run_id"],))
        import shutil

        shutil.rmtree(self.folder(run["run_id"]), ignore_errors=True)
        return True

    def equity(self, run_id: str):
        import pandas as pd

        f = self.folder(run_id) / "equity.parquet"
        return pd.read_parquet(f)["equity"] if f.is_file() else None

    def frame(self, run_id: str, name: str):
        """An engine's extra frame (EngineResult.frames) of a stored run, or None."""
        import pandas as pd

        f = self.folder(run_id) / f"{name}.parquet"
        return pd.read_parquet(f) if f.is_file() else None

    def frame_names(self, run_id: str) -> list[str]:
        d = self.folder(run_id)
        return sorted(p.stem for p in d.glob("*.parquet") if p.stem not in ("equity", "trades")) if d.is_dir() else []

    def trades(self, run_id: str):
        import pandas as pd

        f = self.folder(run_id) / "trades.parquet"
        return pd.read_parquet(f) if f.is_file() else None


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k in ("spec", "metrics", "warnings", "notes"):
        d[k] = json.loads(d[k]) if d[k] else ({} if k in ("spec", "metrics") else [])
    return d
