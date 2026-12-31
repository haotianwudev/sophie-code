"""Talking while SOPHIE works: the mid-turn queue and /btw (core/midturn.py does the agent side).

A mixin of SophieApp (ui/app.py): it uses the app's state and methods directly."""

from __future__ import annotations


from langchain_core.messages import HumanMessage
from rich.text import Text
from textual import work
from textual.containers import Vertical
from textual.widgets import Markdown, Static

from sophie_code.ui.prompt import PromptBox

from sophie_code.ui.guard import guarded
from sophie_code.ui.widgets import user_row

from sophie_code.core import midturn
from sophie_code.core.prompts import PLAN_REMINDER


class TalkMixin:
    def _queue(self, text: str) -> None:
        """A message typed mid-turn: it reaches the model before its next step (midturn.py)."""
        content = self._expand_mentions(text) + (PLAN_REMINDER if self.mode == "plan" else "")
        w = user_row(text, f"> {text}   ⧗ queued · reaches SOPHIE at its next step", "queued")
        self._mount(w)
        self.queued.append((text, w))
        self.agent.inbox.put(content)

    @guarded("ui")
    def _delivered(self, n: int) -> None:
        for text, w in self.queued[:n]:
            w.update(Text(f"> {text}   ✓ delivered mid-turn"))
            w.set_classes("user")
        self.queued = self.queued[n:]
        self._remote_delivered()

    def btw(self, question: str) -> None:
        """/btw: a side question answered from the conversation so far, in parallel, not saved."""
        self._mount(user_row(f"/btw {question}"))
        self._btw_worker(question, self.thread_id)

    @work(thread=True, group="btw", exit_on_error=False)
    def _btw_worker(self, question: str, tid: str) -> None:
        try:
            answer = midturn.btw(self.agent.title_llm, self.history(tid), question,
                                 max_chars=self.agent.helper_chars(24000))
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self.report_error, exc, "btw")
            return
        self.call_from_thread(self._show_btw, answer)

    @guarded("ui")
    def _show_btw(self, answer: str) -> None:
        w = Vertical(Static(Text("btw", style="bold")), Markdown(answer), classes="btw")
        w.border_subtitle = "side answer · not added to the conversation"
        self._mount(w)

    def _run_queued(self) -> None:
        items = self.agent.inbox.drain()
        for text, w in self.queued:
            w.update(Text(f"> {text}"))
            w.set_classes("user")
        self.queued = []
        self.recover_tries = 0
        self._run({"messages": [HumanMessage(content=c) for c in items]})

    def _unqueue_to_prompt(self) -> None:
        """After Esc, undelivered messages go back into the prompt to edit, not into a new turn."""
        self.agent.inbox.drain()
        if not self.queued:
            return
        prompt = self.query_one("#prompt", PromptBox)
        prompt.value = "\n".join([t for t, _ in self.queued] + ([prompt.value] if prompt.value else []))
        for _, w in self.queued:
            w.remove()
        self.queued = []
        self.info("  queued messages moved back to the prompt")
