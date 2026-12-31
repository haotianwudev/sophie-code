"""Auto-save: after every finished turn in a project, write its progress entry unless the model
saved one itself in that turn.

The session model (thinking off, no tools) summarises the conversation into the shape
`project_progress` takes (summary, done, next steps, notes). Each conversation keeps one auto entry
that is rewritten after every turn, so the log does not fill up with a line per turn: it holds the
model's own saves plus, for each conversation, the latest auto-saved state. No UI imports.
"""

from __future__ import annotations

import json
import re

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from sophie_code.core.ask import assumptions, with_assumptions
from sophie_code.core.messages import text_of, transcript
from sophie_code.projects.store import ProgressEntry, ProjectStore

MAX_CHARS = 24000         # of conversation text sent to the model, at most (callers fit it to the helper)
FILE_TOOLS = ("write_file", "edit_file")

PROMPT = """You keep the progress log of a software / research project. From the conversation below, write the project's progress so a later session can pick the work up. Reply with JSON only:
{{"summary": "one line: where the work stands", "done": ["what was finished"], "next_steps": ["concrete next action", "..."], "notes": "decisions, gotchas, pointers (files, run ids); empty if none"}}
Only state what the conversation shows; never invent results. Keep earlier next steps that are still open.
{previous}
Files changed in this conversation: {files}

Conversation:
{conversation}"""


def last_turn(messages: list) -> list:
    """The messages after the latest user message (the turn that just finished)."""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[i + 1:]
    return list(messages)


def due(messages: list) -> bool:
    """True when the last turn has an answer and the model did not save progress in it, or assumed something after it did."""
    turn = last_turn(messages)
    if not any(isinstance(m, AIMessage) for m in turn):
        return False
    saved = any(isinstance(m, ToolMessage) and m.name == "project_progress" for m in turn)
    return not saved or bool(assumptions(turn))


def changed_files(messages: list, limit: int = 20) -> list[str]:
    out: list[str] = []
    for m in messages:
        for tc in getattr(m, "tool_calls", None) or []:
            path = (tc.get("args") or {}).get("file_path")
            if tc.get("name") in FILE_TOOLS and path and path not in out:
                out.append(path)
    return out[-limit:]


def parse(text: str) -> dict:
    """The model's JSON, or a fallback built from its first line when it wrote prose."""
    hit = re.search(r"\{.*\}", text, re.S)
    if hit:
        try:
            data = json.loads(hit.group(0))
            if isinstance(data, dict) and str(data.get("summary", "")).strip():
                def items(v):
                    return [str(x) for x in v if str(x).strip()] if isinstance(v, list) else []
                return {"summary": str(data["summary"]), "done": items(data.get("done")),
                        "next_steps": items(data.get("next_steps")), "notes": str(data.get("notes") or "")}
        except ValueError:
            pass
    first = next((ln.strip(" #*-") for ln in text.splitlines() if ln.strip(" #*-")), "")
    return {"summary": first[:200] or "work in progress", "done": [], "next_steps": [], "notes": ""}


def autosave(store: ProjectStore, slug: str, llm, messages: list, thread_id: str,
             max_chars: int = 8000) -> ProgressEntry | None:
    """Write (or rewrite) this conversation's auto entry; None when nothing is due."""
    if not due(messages):
        return None
    entries = store.progress(slug)
    previous = next((e for e in reversed(entries) if not store.is_auto(e, thread_id)), None)
    prev_text = (f"\nThe previous progress entry ({previous.when}): {previous.summary}\n{previous.body[:2000]}\n"
                 if previous else "")
    prompt = PROMPT.format(previous=prev_text, files=", ".join(changed_files(messages)) or "none",
                           conversation=transcript(messages, min(max_chars, MAX_CHARS)))
    data = parse(text_of(llm.invoke([HumanMessage(content=prompt)])))
    return store.add_progress(slug, data["summary"], data["done"], data["next_steps"],
                              with_assumptions(data["notes"], messages),
                              thread_id=thread_id, auto=True)
