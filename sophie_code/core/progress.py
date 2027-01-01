"""The to-do list as live progress: each finished item carries a one-line note on what it found.

deepagents' default stack has no to-do list: `TodoNotes` adds one (LangChain's `write_todos` tool and `todos` state, plus the
note). A note stays when a later update leaves it out, and a finished item without one is asked for in the tool's reply.
`ticked(old, new)` is what the UIs stream: the items an update finished.
"""

from __future__ import annotations

from typing import Literal, NotRequired

from langchain.agents.middleware import TodoListMiddleware
from langchain.agents.middleware.todo import WRITE_TODOS_TOOL_DESCRIPTION
from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.types import Command
from pydantic import BaseModel
from typing_extensions import TypedDict

from sophie_code.core.text import clip

NOTE_CHARS = 160
NOTE_RULE = """

## Notes on finished items
The user follows this list live. Update it as soon as one item is done, one item at a time, and give that item a `note`:
one line on what it found or changed (a number, a file, a decision), only what you saw. Do not write "done".
Before your last answer, tick off what is done and drop what will not be done: an open item tells the user that work is left."""


class Todo(TypedDict):
    content: str
    status: Literal["pending", "in_progress", "completed"]
    note: NotRequired[str]


class TodosInput(BaseModel):
    todos: list[Todo]


def is_done(todo: dict) -> bool:
    return todo.get("status") == "completed"


def merged(old: list[dict], new: list[dict]) -> list[dict]:
    """The new list, notes on one line, with the note an item already had when the update leaves it out."""
    had: dict[str, list[str]] = {}   # a list: two items may have the same words
    for t in old:
        had.setdefault(t.get("content", ""), []).append(t.get("note", ""))
    out = []
    for t in new:
        kept = had[t["content"]].pop(0) if had.get(t["content"]) else ""
        note = clip(" ".join(str(t.get("note") or kept).split()), NOTE_CHARS)
        out.append({"content": t["content"], "status": t["status"], **({"note": note} if note else {})})
    return out


def ticked(old: list[dict], new: list[dict]) -> list[dict]:
    """The items this update finished."""
    before = [t.get("content") for t in old if is_done(t)]
    out = []
    for t in filter(is_done, new):
        if t.get("content") in before:
            before.remove(t.get("content"))
        else:
            out.append(t)
    return out


def line(todo: dict) -> str:
    return todo.get("content", "") + (f": {todo['note']}" if todo.get("note") else "")


def tick_lines(old: list[dict], new: list[dict]) -> list[str]:
    """`2/5 Check the data: 14 days are missing`, one per item this update finished."""
    fresh = ticked(old, new)
    first = sum(map(is_done, new)) - len(fresh) + 1
    return [f"{n}/{len(new)} {line(t)}" for n, t in enumerate(fresh, first)]


def phone_lines(old: list[dict], new: list[dict]) -> str:
    """What an update says on the phone, where there is no panel: a new list whole, later only what it finished."""
    if new and not {t.get("content") for t in old} & {t.get("content") for t in new}:
        return "To do:\n" + "\n".join(f"{'✔' if is_done(t) else i}{'' if is_done(t) else '.'} {line(t)}" for i, t in enumerate(new, 1))
    return "\n".join(f"✔ {t}" for t in tick_lines(old, new))


def now_at(todos: list[dict]) -> str:
    """`2 of 5 done, now: Run the test`, "" without a list or when all of it is done."""
    if not todos or all(map(is_done, todos)):
        return ""
    current = next((t for t in todos if t.get("status") == "in_progress"), None)
    return f"{sum(map(is_done, todos))} of {len(todos)} done" + (f", now: {current['content']}" if current else "")


def _write_todos(runtime: ToolRuntime, todos: list[Todo]) -> Command:
    new = merged(runtime.state.get("todos") or [], todos)
    reply = f"Updated todo list to {new}"
    if bare := [t["content"] for t in ticked(runtime.state.get("todos") or [], new) if not t.get("note")]:
        reply += f"\nNo note on: {'; '.join(bare)}. Add one line on what it found with your next update."
    if left := [t["content"] for t in new if not is_done(t)]:
        reply += f"\nStill open: {'; '.join(left)}. Before your last answer, tick off each one that is done and drop those that will not be done."
    return Command(update={"todos": new, "messages": [ToolMessage(reply, tool_call_id=runtime.tool_call_id)]})


async def _awrite_todos(runtime: ToolRuntime, todos: list[Todo]) -> Command:
    return _write_todos(runtime, todos)


class TodoNotes(TodoListMiddleware):
    name = "TodoListMiddleware"   # if a deepagents model profile brings its own, ours takes its place

    def __init__(self) -> None:
        super().__init__()
        self.tools = [StructuredTool.from_function(name="write_todos", description=WRITE_TODOS_TOOL_DESCRIPTION + NOTE_RULE, func=_write_todos,
                                                   coroutine=_awrite_todos, args_schema=TodosInput, infer_schema=False)]
