"""Questions to the user: what `ask_user` (tools/ask.py) pauses the run with, and how the reply goes back in.

    model calls ask_user ──► HITL interrupt (interrupt_on: "respond" only) ──► Pause (one per interrupt)
        questions first, one at a time ──► the UI shows each, the user answers or skips it
        then the tools that need approval, as before
    Pause.resume(...) ──► Command(resume=decisions), in the order of the model's calls ──► the run goes on

Every way in (ui/app.py, telegram.py, cli.py, evals) drives the same Pause. The run waits in the checkpointer, so a
question also outlives the window: `waiting(graph, thread)` finds it again. A skipped question takes the suggested
default, and the reply says it is an assumption; `assumptions(messages)` reads those back for the project's notes.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from langchain_core.messages import ToolMessage
from langgraph.types import Command

from sophie_code.core.messages import text_of

ASK = "ask_user"
ASSUMED = "Assumption (no answer from the user): "


def problem(args: dict) -> str:
    """What is wrong with a question, "" when it can be shown."""
    options = args.get("options")
    if not str(args.get("question") or "").strip():
        return "question is empty"
    if not str(args.get("checked") or "").strip():
        return "checked is empty: look in the files, the wiki and the data first, then say where you looked"
    if not isinstance(options, list) or not 2 <= len(options) <= 4 or not all(isinstance(o, str) and o.strip() for o in options):
        return "options must be a list of two to four short texts"
    default = args.get("default", 1)
    if isinstance(default, bool) or not isinstance(default, int) or not 1 <= default <= len(options):
        return f"default must be the number of the option you suggest, 1 to {len(options)}"
    return ""


def in_subagent(config: dict | None) -> bool:
    """A subagent's graph runs inside the main one's `task` call, so its checkpoint namespace has a parent."""
    return "|" in str(((config or {}).get("configurable") or {}).get("checkpoint_ns", ""))


def pauses(request) -> bool:
    """interrupt_on's `when`: a question the UI can show pauses the run; any other runs the tool, whose reply says what to fix."""
    return not problem(request.tool_call["args"]) and not in_subagent(request.runtime.config)


@dataclass
class Question:
    text: str
    options: list[str]
    default: int          # index of the suggested option
    checked: str = ""
    token: str = field(default_factory=lambda: uuid.uuid4().hex[:8])   # ties a phone button to this question

    @classmethod
    def of(cls, args: dict) -> "Question":
        return cls(" ".join(str(args["question"]).split()), [" ".join(o.split()) for o in args["options"]],
                   args.get("default", 1) - 1, " ".join(str(args.get("checked", "")).split()))

    @property
    def suggested(self) -> str:
        return self.options[self.default]

    def pick(self, typed: str) -> str:
        """The option meant by a typed number or its own words, else the text as typed."""
        t = typed.strip()
        if t.isdigit() and 1 <= int(t) <= len(self.options):
            return self.options[int(t) - 1]
        return next((o for o in self.options if o.lower() == t.lower()), t)

    def reply(self, answer: str | None) -> str:
        """The tool result the model reads. None: nobody answered."""
        if answer is None:
            return (f"{ASSUMED}{self.text} → {self.suggested}\nGo on with that, and list it under \"Assumptions\" in your final "
                    "answer so the user can correct it. It is not the user's approval of anything that needs one.")
        how = "chose" if answer in self.options else "answered in their own words"
        return f"Question: {self.text}\nThe user {how}: {answer}\nGo on with the work on that basis."


class Pause:
    """One interrupt: its questions, answered one at a time, and what needs approval (`gated`)."""

    def __init__(self, req: dict) -> None:
        self.actions = list(req.get("action_requests", []))
        self.questions = {i: Question.of(a["args"]) for i, a in enumerate(self.actions) if a["name"] == ASK}
        self.replies: dict[int, str] = {}

    @property
    def question(self) -> Question | None:
        """The one to show now."""
        return next((q for i, q in self.questions.items() if i not in self.replies), None)

    @property
    def gated(self) -> dict | None:
        """The rest of the interrupt, in its own shape, or None when there were only questions."""
        rest = [a for a in self.actions if a["name"] != ASK]
        return {"action_requests": rest} if rest else None

    def answer(self, typed: str | None) -> str:
        """Record the answer to the question shown (None: skipped); returns the option or text taken."""
        i = next(i for i in self.questions if i not in self.replies)
        q = self.questions[i]
        taken = None if typed is None else q.pick(typed)
        self.replies[i] = q.reply(taken)
        return q.suggested if taken is None else taken

    def resume(self, gate: Command | None = None) -> Command:
        """The decisions in the order of the model's calls. `gate`: approve(n) or reject(n) for the gated ones,
        with n exactly the number of actions in `gated`."""
        rest = iter(gate.resume["decisions"] if gate is not None else [])
        return Command(resume={"decisions": [{"type": "respond", "message": self.replies[i]} if i in self.questions else next(rest)
                                             for i in range(len(self.actions))]})


def waiting(graph, thread_id: str) -> dict | None:
    """The interrupt a conversation stopped at, if a question to the user is in it (the window was closed on it)."""
    state = graph.get_state({"configurable": {"thread_id": thread_id}})
    for i in getattr(state, "interrupts", ()) or ():
        if isinstance(i.value, dict) and any(a.get("name") == ASK for a in i.value.get("action_requests", [])):
            return i.value
    return None


def assumed(message) -> str:
    """`question → default` when this message is the reply to a skipped question, else ""."""
    if isinstance(message, ToolMessage) and message.name == ASK and (text := text_of(message)).startswith(ASSUMED):
        return text[len(ASSUMED):].splitlines()[0]
    return ""


def assumptions(messages: list) -> list[str]:
    """What was assumed since the project's progress was last saved by the model, oldest first."""
    out: list[str] = []
    for m in messages:
        if isinstance(m, ToolMessage) and m.name == "project_progress" and text_of(m).startswith("Saved"):
            out = []
        elif a := assumed(m):
            out.append(a)
    return out


def with_assumptions(notes: str, messages: list) -> str:
    """Progress notes with those assumptions listed: SOPHIE writes them, so none depends on the model remembering."""
    new = [a for a in assumptions(messages) if a not in notes]
    if not new:
        return notes
    return (notes.rstrip() + "\n\n" if notes.strip() else "") + "Assumptions (the user did not answer):\n" + "\n".join(f"- {a}" for a in new)
