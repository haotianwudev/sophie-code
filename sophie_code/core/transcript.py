"""A conversation as the user saw it: messages and the slash commands typed in it, for the viewer.

Messages come from the checkpointer: the `messages` channel is stored as deltas in the `writes` table, so
the conversation is rebuilt from those (top-level namespace, in order, each message once by id). That
works for every conversation SOPHIE ever had, read-only, without building the agent.

Commands never enter the graph, so they are kept in a `sophie_commands` table next to the checkpoints:
the command line, what it printed, and `pos`, the number of messages the conversation had when it ran,
which places it between messages. `record_command` writes under the checkpointer's lock (like titles).
"""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from pathlib import Path

from sophie_code.core.messages import REMINDER, reasoning_of, text_of

TABLE = "sophie_commands"
MAX_OUTPUT = 6000      # characters of a command's output kept
MAX_TOOL_RESULT = 1500  # characters of a tool result shown


def _stored(cp) -> bool:
    return hasattr(cp, "conn") and hasattr(cp, "lock")


def _ensure(conn) -> None:
    conn.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (thread_id TEXT, pos INTEGER, ts REAL, command TEXT, "
                 "output TEXT)")


def record_command(cp, thread_id: str, pos: int, command: str, output: str = "") -> int | None:
    """Store a command typed in this conversation; returns its row id (for output that comes later)."""
    if not _stored(cp) or not thread_id:
        return None
    with cp.lock:
        _ensure(cp.conn)
        cur = cp.conn.execute(f"INSERT INTO {TABLE} VALUES (?,?,?,?,?)",
                              (thread_id, pos, time.time(), command, output[:MAX_OUTPUT]))
        cp.conn.commit()
        return cur.lastrowid


def add_output(cp, row: int | None, output: str) -> None:
    """Append output that a command printed later (it ran part of its work in the background)."""
    if not _stored(cp) or row is None or not output:
        return
    with cp.lock:
        _ensure(cp.conn)
        cp.conn.execute(f"UPDATE {TABLE} SET output = substr(coalesce(output, '') || char(10) || ?, 1, ?) "
                        "WHERE rowid = ?", (output, MAX_OUTPUT, row))
        cp.conn.commit()


def _messages(conn, thread_id: str) -> list:
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    serde = JsonPlusSerializer()
    seen, out = set(), []
    rows = conn.execute("SELECT type, value FROM writes WHERE thread_id = ? AND checkpoint_ns = '' AND "
                        "channel = 'messages' ORDER BY rowid", (thread_id,)).fetchall()
    for typ, value in rows:
        try:
            v = serde.loads_typed((typ, value))
        except Exception:  # noqa: BLE001 - one unreadable write never hides the rest
            continue
        for m in v if isinstance(v, list) else [v]:
            mid = getattr(m, "id", None)
            if mid is not None and mid in seen:
                continue
            seen.add(mid)
            out.append(m)
    return out


def _event(m) -> dict | None:
    kind = getattr(m, "type", "")
    if kind == "human":
        text = REMINDER.sub("", text_of(m)).strip()  # SOPHIE's notes and reminders are not what the user typed
        return {"kind": "user", "text": text} if text else None
    if kind == "ai":
        calls = [{"name": c.get("name", ""), "args": str(c.get("args", ""))[:400]} for c in (m.tool_calls or [])]
        text, thinking = text_of(m).strip(), reasoning_of(m).strip()
        if not text and not calls and not thinking:
            return None
        return {"kind": "assistant", "text": text, "thinking": thinking[:4000], "tools": calls}
    if kind == "tool":
        return {"kind": "tool", "name": getattr(m, "name", "") or "", "text": text_of(m)[:MAX_TOOL_RESULT]}
    return None


def read(db: Path, thread_id: str) -> list[dict]:
    """The conversation, oldest first: user / assistant / tool events and the commands typed, in order.
    Opens the database read-only; [] when it does not exist."""
    db = Path(db)
    if not db.is_file():
        return []
    with closing(sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        msgs = _messages(conn, thread_id) if "writes" in tables else []
        cmds = conn.execute(f"SELECT pos, ts, command, output FROM {TABLE} WHERE thread_id = ? ORDER BY pos, ts",
                            (thread_id,)).fetchall() if TABLE in tables else []
    events, ci = [], 0
    for i, m in enumerate(msgs):
        while ci < len(cmds) and cmds[ci][0] <= i:
            pos, ts, command, output = cmds[ci]
            events.append({"kind": "command", "text": command, "output": output or "", "ts": ts})
            ci += 1
        e = _event(m)
        if e:
            events.append(e)
    for pos, ts, command, output in cmds[ci:]:
        events.append({"kind": "command", "text": command, "output": output or "", "ts": ts})
    return events
