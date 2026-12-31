"""Talking to SOPHIE while it works, as in Claude Code.

Mid-turn messages: what the user sends during a turn goes into the session's `Inbox`. Before each
model call, `InboxMiddleware` moves everything waiting into the conversation as a HumanMessage that
tells the model it arrived mid-turn, so the model takes it into account at its next step. That
point is always after tool results, so a message never splits a tool call from its result.
Messages from other agents (core/mailbox.py) come through the same inbox and say who sent them.
Messages still waiting when a turn ends start the next turn (ui/talk.py, from ui/app.py _finish).

/btw: a side question answered from the conversation so far, without tools, in parallel with the
running turn, and never written into the conversation.
"""

from __future__ import annotations

import threading

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import HumanMessage, SystemMessage

from sophie_code.core.mailbox import AgentText
from sophie_code.core.messages import text_of, transcript

MIDTURN_TEMPLATE = (
    "<system-reminder>The user sent a new message while you were working. This is how mid-turn "
    "messages reach you: in the same turn, before your next step. If it asks something (how the work is "
    "going, a question), answer it first in a few plain sentences, then go on; change course if it asks "
    "you to.</system-reminder>\n\n{text}"
)

BTW_SYSTEM = (
    "Answer the user's side question briefly, from the conversation below. You cannot use tools here, "
    "and this answer does not change the main task, which carries on separately. If the conversation "
    "does not contain the answer, say so."
)


class Inbox:
    """Thread-safe queue between the UI (puts) and the graph's worker thread (drains)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[str] = []
        self.source = None  # () -> list[str]: where a run without a window looks for messages (core/mailbox.py)

    def put(self, text: str) -> int:
        with self._lock:
            self._items.append(text)
            return len(self._items)

    def drain(self) -> list[str]:
        with self._lock:
            items, self._items = self._items, []
        return items + (self.source() if self.source else [])

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)


class InboxMiddleware(AgentMiddleware):
    """Delivers queued user messages to the model at its next step, and tells the UI they arrived."""

    def __init__(self, inbox: Inbox) -> None:
        super().__init__()
        self.inbox = inbox

    def before_model(self, state, runtime):  # noqa: ARG002 - signature set by AgentMiddleware
        items = self.inbox.drain()
        if not items:
            return None
        try:
            from langgraph.config import get_stream_writer

            get_stream_writer()({"midturn_delivered": len(items)})
        except Exception:  # noqa: BLE001 - outside a streaming run there is no one to tell
            pass
        return {"messages": [HumanMessage(content=str(t) if isinstance(t, AgentText) else MIDTURN_TEMPLATE.format(text=t))
                             for t in items]}


def btw(llm, messages: list, question: str, max_chars: int = 6000) -> str:
    """Answer a side question from the conversation so far; nothing is saved."""
    reply = llm.invoke([
        SystemMessage(content=BTW_SYSTEM),
        HumanMessage(content=f"Conversation so far:\n{transcript(messages, max_chars) or '(empty)'}\n\nSide question: {question}"),
    ])
    return text_of(reply).strip() or "(no answer)"
