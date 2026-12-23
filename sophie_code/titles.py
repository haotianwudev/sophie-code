"""Conversation titles, as Claude Code keeps them: a short summary written after the first turn and
refreshed as the conversation moves on, shown by /resume and in the status bar.

Titles live in a `sophie_titles` table inside threads.sqlite, next to the checkpoints, and are
written under the checkpointer's lock (the graph writes from a worker thread). A title set with
/rename is marked manual and never overwritten.

When: after a turn, if the conversation has `FIRST` or more user turns and none titled yet, or
`EVERY` more user turns since the last title.
"""

from __future__ import annotations

import re
import time

from langchain_core.messages import AIMessage, HumanMessage

from .messages import text_of

FIRST = 1
EVERY = 4
MAX_CHARS = 6000  # of conversation text sent to the title model

PROMPT = """Write a title for this coding-assistant conversation: 3 to 8 words, specific (name the files, feature or bug), no quotes, no trailing punctuation. If the topic changed, describe the latest topic. Reply with the title only.

Conversation:
{conversation}"""


def _stored(cp) -> bool:
    """Titles need the sqlite checkpointer; an in-memory one (tests, embedding) just has none."""
    return hasattr(cp, "conn") and hasattr(cp, "lock")


def _ensure(cp) -> None:
    with cp.lock:
        cp.conn.execute(
            "CREATE TABLE IF NOT EXISTS sophie_titles (thread_id TEXT PRIMARY KEY, title TEXT, "
            "turns INTEGER, manual INTEGER DEFAULT 0, updated REAL)"
        )
        cp.conn.commit()


def get(cp, thread_id: str) -> tuple[str, int, bool] | None:
    """(title, user turns when written, manual) or None."""
    if not _stored(cp):
        return None
    _ensure(cp)
    with cp.lock:
        row = cp.conn.execute(
            "SELECT title, turns, manual FROM sophie_titles WHERE thread_id = ?", (thread_id,)
        ).fetchone()
    return (row[0], row[1], bool(row[2])) if row else None


def set_title(cp, thread_id: str, title: str, turns: int, manual: bool = False) -> None:
    if not _stored(cp):
        return
    _ensure(cp)
    with cp.lock:
        cp.conn.execute(
            "INSERT INTO sophie_titles (thread_id, title, turns, manual, updated) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(thread_id) DO UPDATE SET title = excluded.title, turns = excluded.turns, "
            "manual = excluded.manual, updated = excluded.updated",
            (thread_id, title, turns, int(manual), time.time()),
        )
        cp.conn.commit()


def user_turns(messages: list) -> int:
    return sum(isinstance(m, HumanMessage) for m in messages)


def due(cp, thread_id: str, messages: list) -> bool:
    turns = user_turns(messages)
    current = get(cp, thread_id)
    if current is None:
        return turns >= FIRST
    _, at, manual = current
    return not manual and turns - at >= EVERY


def _conversation(messages: list) -> str:
    """User turns and the assistant's prose, newest kept when cut; tool traffic left out."""
    lines = []
    for m in messages:
        text = text_of(m).strip()
        if isinstance(m, HumanMessage) and text:
            lines.append(f"User: {text.split('<system-reminder>')[0].strip()[:800]}")
        elif isinstance(m, AIMessage) and text:
            lines.append(f"Assistant: {text[:400]}")
    out = "\n".join(lines)
    return out[-MAX_CHARS:]


def clean(raw: str) -> str:
    line = next((ln for ln in raw.strip().splitlines() if ln.strip()), "")
    line = re.sub(r"^(title\s*:\s*)", "", line.strip(), flags=re.I)
    line = line.strip().strip("\"'`*#").strip().rstrip(".")
    return line[:80]


def summarize(llm, messages: list) -> str:
    reply = llm.invoke([HumanMessage(content=PROMPT.format(conversation=_conversation(messages)))])
    return clean(text_of(reply))


def update(cp, llm, thread_id: str, messages: list, force: bool = False) -> str | None:
    """Write a fresh title if one is due (or force); returns it, or None if nothing changed."""
    if not _stored(cp) or not messages or not (force or due(cp, thread_id, messages)):
        return None
    current = get(cp, thread_id)
    if current and current[2] and not force:
        return None
    title = summarize(llm, messages)
    if not title:
        return None
    set_title(cp, thread_id, title, user_turns(messages))
    return title
