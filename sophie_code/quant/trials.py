"""The trial ledger and the program freeze: every run made inside a project counts as a trial, and a frozen project
refuses selection runs past its freeze date.

    trials.sqlite
      trials    one row per run attempt inside a project (program = the project's slug): run id, design hash
                (engine, data, params: no dates), status ok / cached / failed, the error, the kind
                (selection, diagnostic or forward), the spec, when
      programs  one row per frozen program: freeze date, when frozen, the registered designs (forward tests)

Why: the deflated Sharpe needs the number of trials behind a choice, and a sweep's count alone misses every
backtest and study variant run by hand. `count(program)` is that number: distinct designs tried (a design run
again over other dates is the same trial; a failed run counts, since it was looked at). The freeze makes the
forward period blind: after `freeze(program, date, run_ids)`, a run whose end is past the date (or open-ended) is
refused unless its design was registered at the freeze; those runs are logged as `forward`.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime

from sophie_code.quant.home import QuantHome

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS trials (
        id INTEGER PRIMARY KEY AUTOINCREMENT, program TEXT, run_id TEXT, design TEXT, status TEXT, kind TEXT,
        error TEXT, spec TEXT, created TEXT)""",
    "CREATE INDEX IF NOT EXISTS ix_trials_program ON trials (program, design)",
    """CREATE TABLE IF NOT EXISTS programs (
        program TEXT PRIMARY KEY, freeze_date TEXT, frozen_at TEXT, designs TEXT, note TEXT)""",
)
_LOCK = threading.Lock()


class FreezeError(ValueError):
    """A selection run past a frozen program's freeze date."""


class TrialLedger:
    def __init__(self, home: QuantHome):
        self.home = home

    @property
    def path(self):
        return self.home.root / "trials.sqlite"

    def _conn(self) -> sqlite3.Connection:
        self.home.root.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)  # several SOPHIE windows may log at once
        conn.row_factory = sqlite3.Row
        for stmt in SCHEMA:
            conn.execute(stmt)
        return conn

    # ---- logging ------------------------------------------------------------------------------
    def record(self, program: str, spec, run_id: str, status: str, kind: str = "selection", error: str = "") -> None:
        row = (program, run_id, spec.design_hash(), status, kind, error[:2000],
               json.dumps(spec.to_dict(), default=str), datetime.now().isoformat(timespec="seconds"))
        with _LOCK, closing(self._conn()) as conn, conn:
            conn.execute("INSERT INTO trials (program, run_id, design, status, kind, error, spec, created) "
                         "VALUES (?,?,?,?,?,?,?,?)", row)

    def count(self, program: str, kind: str = "selection") -> int:
        """Distinct designs tried in the program (failed ones included): the n_trials for the deflated Sharpe."""
        with closing(self._conn()) as conn:
            return conn.execute("SELECT COUNT(DISTINCT design) FROM trials WHERE program = ? AND kind = ?",
                                (program, kind)).fetchone()[0]

    def count_between(self, program: str, start: str, end: str) -> int:
        """Distinct designs tried from `start` up to `end` (times as in `created`)."""
        with closing(self._conn()) as conn:
            return conn.execute("SELECT COUNT(DISTINCT design) FROM trials WHERE program = ? AND kind = 'selection' AND created >= ? AND created < ?",
                                (program, start, end)).fetchone()[0]

    def relabel(self, program: str, run_ids, kind: str) -> int:
        """Set the kind of every attempt of `run_ids` in `program` (e.g. mark past twins as "diagnostic")."""
        ids = list(run_ids)
        if not ids:
            return 0
        with _LOCK, closing(self._conn()) as conn, conn:
            q = f"UPDATE trials SET kind = ? WHERE program = ? AND kind != 'forward' AND run_id IN ({','.join('?' * len(ids))})"
            return conn.execute(q, (kind, program, *ids)).rowcount

    def stats(self, program: str, kind: str = "selection", group=None) -> dict:
        """What the deflated Sharpe needs from the program's trials, from their stored daily P&L: `n` distinct designs,
        `n_eff` the effective number of independent trials (Li & Ji 2005, from the eigenvalues of the trials'
        correlation matrix: many near-copies of one design count about once), and `sr_std` the dispersion of their
        daily Sharpe ratios (Bailey & Lopez de Prado's sigma_SR). One run per design (the latest ok one); designs
        whose run is gone from the store count in `n` only.

        `group(spec) -> label` (e.g. the strategy family) measures the dispersion within groups instead: a known gap
        between families (calls losing, puts earning) is not luck and must not raise the bar. Then `sr_std` is the
        pooled within-group dispersion, floored at the no-skill sampling error 1/sqrt(T-1) of a daily Sharpe over the
        sample; `sr_std_pooled` and `sr_std_null` are reported beside it, and `groups` counts the runs per label."""
        import pandas as pd
        from sophie_code.quant.robust import effective_trials
        from sophie_code.quant.store import RunStore

        with closing(self._conn()) as conn:
            latest = {r[0]: r[1] for r in conn.execute(
                "SELECT design, run_id FROM trials WHERE program = ? AND kind = ? AND status IN ('ok', 'cached') "
                "ORDER BY id", (program, kind))}
        n = self.count(program, kind)
        store = RunStore(self.home)
        cols, labels = {}, {}
        for design, rid in latest.items():
            try:
                eq = store.equity(rid)
            except Exception:  # noqa: BLE001 - a deleted run
                eq = None
            if eq is None or len(eq) < 30:
                continue
            eq = eq.sort_index()
            eq.index = pd.to_datetime(eq.index)
            cols[design] = eq.diff()
            if group is not None:
                run = store.get(rid) or {}
                labels[design] = str(group(run.get("spec") or {}))
        if len(cols) < 2:
            return {"n": n, "n_eff": float(n), "sr_std": None, "runs": len(cols)}
        df = pd.DataFrame(cols).dropna(how="all").fillna(0.0)
        df = df.loc[:, df.std() > 0]
        sr = df.mean() / df.std()
        out = {"n": n, "n_eff": effective_trials(df), "sr_std": float(sr.std(ddof=1)), "runs": int(df.shape[1])}
        if group is None:
            return out
        lab = pd.Series({d: labels.get(d, "?") for d in sr.index})
        dev = sr - sr.groupby(lab).transform("mean")
        dof = len(sr) - lab.nunique()
        within = float((dev ** 2).sum() / dof) ** 0.5 if dof > 0 else out["sr_std"]
        null = 1.0 / max(len(df) - 1, 1) ** 0.5
        out.update(sr_std=max(within, null), sr_std_pooled=out["sr_std"], sr_std_within=within, sr_std_null=null,
                   groups={str(k): int(v) for k, v in lab.value_counts().items()})
        return out

    def rows(self, program: str, limit: int = 50) -> list[dict]:
        with closing(self._conn()) as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM trials WHERE program = ? ORDER BY id DESC LIMIT ?",
                                                  (program, int(limit)))]

    def summary(self, program: str) -> dict:
        with closing(self._conn()) as conn:
            by = {r[0]: r[1] for r in conn.execute(
                "SELECT status, COUNT(*) FROM trials WHERE program = ? GROUP BY status", (program,))}
        return {"program": program, "trials": self.count(program), "forward_runs": self.count(program, "forward"),
                "diagnostic_runs": self.count(program, "diagnostic"),
                "attempts": by, "freeze": self.frozen(program)}

    # ---- freeze -------------------------------------------------------------------------------
    def freeze(self, program: str, freeze_date: str, designs: list[str], note: str = "") -> dict:
        """Freeze a program at `freeze_date` (YYYY-MM-DD) with the designs allowed to run past it (forward tests).
        A program is frozen once: the date cannot move later (that would unblind data already guarded)."""
        old = self.frozen(program)
        if old and freeze_date > old["freeze_date"]:
            raise FreezeError(f"{program} is frozen at {old['freeze_date']}; a later freeze date would unblind it")
        keep = sorted(set(designs) | set(old["designs"] if old else []))
        with _LOCK, closing(self._conn()) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO programs VALUES (?,?,?,?,?)",
                         (program, freeze_date, datetime.now().isoformat(timespec="seconds"), json.dumps(keep), note))
        return self.frozen(program)

    def frozen(self, program: str) -> dict | None:
        with closing(self._conn()) as conn:
            r = conn.execute("SELECT * FROM programs WHERE program = ?", (program,)).fetchone()
        if not r:
            return None
        return {"freeze_date": r["freeze_date"], "frozen_at": r["frozen_at"], "designs": json.loads(r["designs"]),
                "note": r["note"] or ""}

    def check(self, program: str, spec) -> str:
        """'selection' or 'forward' for a run of `spec` in `program`; FreezeError when it would see guarded data."""
        f = self.frozen(program) if program else None
        if not f:
            return "selection"
        past = spec.end is None or spec.end > f["freeze_date"]
        if not past:
            return "selection"
        if spec.design_hash() in f["designs"]:
            return "forward"
        raise FreezeError(f"program {program} is frozen at {f['freeze_date']}: this run's end "
                          f"({spec.end or 'open, to the latest data'}) is past it and its design was not registered "
                          f"as a forward test. Set end on or before {f['freeze_date']}, or freeze again with this "
                          "design registered (only a design fixed before the freeze is a blind test).")


def format_summary(s: dict) -> str:
    lines = [f"**Trial ledger: {s['program']}** — {s['trials']} distinct designs tried (the deflated Sharpe's "
             f"n_trials), {s['forward_runs']} forward-test designs run, {s.get('diagnostic_runs', 0)} diagnostic designs (not counted)."]
    if s["attempts"]:
        lines.append("Attempts: " + ", ".join(f"{k} {v}" for k, v in sorted(s["attempts"].items())))
    f = s["freeze"]
    lines.append(f"Frozen at {f['freeze_date']} (on {f['frozen_at']}), {len(f['designs'])} designs registered for the "
                 "forward test." if f else "Not frozen: every date is open to selection runs.")
    return "\n".join(lines)
