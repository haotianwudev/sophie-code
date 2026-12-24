"""Deleting a project and everything SOPHIE keeps about it: what `/project delete` and the viewer's
Projects page do.

    plan(home, slug)                    what would go, for the confirmation (nothing is changed)
    purge(home, slug, notebooklm=...)   delete it, and say what was deleted

Deleted for good: the project folder (project.json, PROGRESS.md, skills, bundle.md, the NotebookLM files
copied into notebooklm/), copies of it in projects/.trash/, its conversations (checkpoints, writes and
titles in threads.sqlite), and the backtest runs only this project used (their folders: equity, trades,
tearsheets). Runs other projects also use only lose this project's tag. The NotebookLM notebooks linked to
the project live in the user's Google account: they are deleted only when `notebooklm=True` (the user ticked
it), and otherwise named in the result so SOPHIE can ask about them.
"""

from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from sophie_code.projects.store import ProjectError, ProjectStore

THREAD_TABLES = ("checkpoints", "writes", "sophie_titles", "sophie_commands")


def _quant(home: Path):
    if not (Path(home) / "quant" / "runs.sqlite").is_file():
        return None
    try:
        from sophie_code.quant.home import QuantHome
        from sophie_code.quant.store import RunStore
    except ImportError:
        return None
    return RunStore(QuantHome(root=Path(home) / "quant", data_dir=Path(home), qlib_python=Path(home)))


def _folder_size(folder: Path) -> tuple[int, int]:
    files = [f for f in folder.rglob("*") if f.is_file()] if folder.is_dir() else []
    return len(files), sum(f.stat().st_size for f in files)


def plan(home: Path, slug: str) -> dict:
    """What deleting `slug` would remove; raises ProjectError for an unknown project."""
    store = ProjectStore(home)
    p = store.get(slug)
    if p is None:
        raise ProjectError(f"no project {slug!r}")
    files, size = _folder_size(store.dir(slug))
    trash = sorted(d for d in (store.root / ".trash").glob(f"{slug}-*") if d.is_dir()) if (store.root / ".trash").is_dir() else []
    owned, shared = [], []
    rs = _quant(home)
    if rs is not None:
        for r in rs.list(project=slug, limit=100000):
            (shared if [t for t in rs.projects_of(r["run_id"]) if t != slug] else owned).append(r["run_id"])
    downloads = [f.relative_to(store.notebooklm_dir(slug)).as_posix() for f in store.notebooklm_dir(slug).rglob("*")
                 if f.is_file()] if store.notebooklm_dir(slug).is_dir() else []
    return {"slug": slug, "name": p.name, "folder": str(store.dir(slug)), "files": files, "bytes": size,
            "trash_copies": [str(d) for d in trash], "threads": [t["id"] for t in p.threads],
            "runs_deleted": owned, "runs_untagged": shared,
            "notebooks": [{"id": n.get("id"), "title": n.get("title", "")} for n in p.notebooks],
            "notebooklm_files": downloads}


def _delete_threads(db: Path, ids: list[str]) -> int:
    if not ids or not db.is_file():
        return 0
    marks = ",".join("?" * len(ids))
    with closing(sqlite3.connect(db, timeout=10)) as conn, conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in THREAD_TABLES:
            if t in tables:
                conn.execute(f"DELETE FROM {t} WHERE thread_id IN ({marks})", ids)  # noqa: S608 - fixed names
    return len(ids)


def purge(home: Path, slug: str, notebooklm: bool = False, delete_notebook=None) -> dict:
    """Delete the project and what SOPHIE keeps about it (see the module docstring). `delete_notebook(id)
    -> (ok, message)` deletes a NotebookLM notebook (extensions/notebooklm.py:delete_notebook by default);
    used only when `notebooklm`. Returns the plan plus what happened."""
    home = Path(home)
    report = plan(home, slug)
    store = ProjectStore(home)
    report["notebooks_deleted"], report["notebooks_kept"], report["errors"] = [], [], []
    for nb in report["notebooks"]:
        if not notebooklm:
            report["notebooks_kept"].append(nb)
            continue
        if delete_notebook is None:
            from sophie_code.extensions.notebooklm import delete_notebook
        ok, msg = delete_notebook(nb["id"])
        (report["notebooks_deleted"] if ok else report["notebooks_kept"]).append(nb)
        if not ok:
            report["errors"].append(f"NotebookLM notebook {nb['title'] or nb['id']}: {msg}")
    rs = _quant(home)
    if rs is not None:
        for rid in report["runs_deleted"]:
            rs.delete(rid)
        for rid in report["runs_untagged"]:
            with closing(rs._conn()) as conn, conn:
                conn.execute("DELETE FROM run_projects WHERE run_id = ? AND project = ?", (rid, slug))
    report["threads_deleted"] = _delete_threads(home / "threads.sqlite", report["threads"])
    for d in report["trash_copies"]:
        shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(store.dir(slug), ignore_errors=False)
    return report


def summary(report: dict) -> str:
    """One paragraph for the user (and the model's note)."""
    parts = [f"{report['files']} files ({report['bytes']:,} bytes)"]
    if report["runs_deleted"]:
        parts.append(f"{len(report['runs_deleted'])} backtest runs")
    if report.get("threads_deleted"):
        parts.append(f"{report['threads_deleted']} conversations")
    if report["notebooklm_files"]:
        parts.append(f"{len(report['notebooklm_files'])} NotebookLM files")
    if report.get("notebooks_deleted"):
        parts.append(f"{len(report['notebooks_deleted'])} NotebookLM notebooks")
    text = f"deleted project {report['name']}: " + ", ".join(parts)
    if report["runs_untagged"]:
        text += f"; {len(report['runs_untagged'])} runs other projects use were kept (untagged)"
    if report.get("notebooks_kept"):
        text += "; NotebookLM notebooks kept: " + ", ".join(f"{n['title'] or '?'} ({n['id']})" for n in report["notebooks_kept"])
    return text
