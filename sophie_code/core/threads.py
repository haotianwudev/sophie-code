"""Conversation threads: a sqlite checkpointer under SOPHIE_HOME, plus listing for /threads."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime
from pathlib import Path


def checkpointer_for(db: Path):
    from langgraph.checkpoint.sqlite import SqliteSaver

    db.parent.mkdir(parents=True, exist_ok=True)
    # The graph runs in a worker thread while the UI reads threads, hence check_same_thread=False.
    # timeout: other SOPHIE windows write checkpoints to the same file (WAL, set by setup()); wait, never fail
    saver = SqliteSaver(sqlite3.connect(str(db), check_same_thread=False, timeout=30))
    saver.setup()
    return saver


def new_thread_id() -> str:
    return f"sophie-{datetime.now():%Y%m%d-%H%M}-{uuid.uuid4().hex[:4]}"


def recent_threads(checkpointer, limit: int = 15) -> list[str]:
    """Newest first. Under the checkpointer's lock: a worker may be writing checkpoints on the same
    connection (check_same_thread=False) at the same moment."""
    if not hasattr(checkpointer, "conn"):
        return []
    with checkpointer.lock:
        rows = checkpointer.conn.execute(
            "SELECT thread_id, MAX(checkpoint_id) c FROM checkpoints WHERE checkpoint_ns='' "
            "GROUP BY thread_id ORDER BY c DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [r[0] for r in rows]
