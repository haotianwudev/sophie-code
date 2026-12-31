"""SOPHIE's questions in the window (core/ask.py): the box, the answer typed in the prompt, the clock on it.

A mixin of SophieApp (ui/app.py). A question is asked in every mode, auto too: auto approves actions, it does not know
the user's answer. While one waits, `pending` is set as for an approval and `question` says which it is; the prompt
keeps the focus, because the answer is typed there.
"""

from __future__ import annotations

import re

from rich.console import Group
from rich.markup import escape
from rich.text import Text
from textual.widgets import Static

from sophie_code.core.ask import Pause, Question, waiting
from sophie_code.ui.guard import guarded
from sophie_code.ui.prompt import PromptBox

ASK_PLACEHOLDER = "Type a number or your own answer…  (Esc: go on with SOPHIE's suggestion)"


def question_widget(q: Question) -> Static:
    parts = [Text(q.text, style="bold")]
    for i, option in enumerate(q.options):
        parts.append(Text.assemble((f"  {i + 1}. ", "bold cyan"), option, ("  (suggested)" if i == q.default else "", "green")))
    if q.checked:
        parts.append(Text(f"checked first: {q.checked}", style="dim"))
    w = Static(Group(*parts), classes="question")
    w.copy_text = "\n".join([q.text, *(f"{i}. {o}" for i, o in enumerate(q.options, 1))])
    w.border_title = "SOPHIE asks"
    return w


class AskMixin:
    def _ask_init(self) -> None:
        self.question: Question | None = None    # the one on screen
        self.reopened = False                    # it was found on /resume: no clock, and leaving it is allowed
        self._pause_now: Pause | None = None
        self._ask_box: Static | None = None
        self._ask_timer = None
        self._ask_placeholder = ""

    def _pause(self, interrupt: dict, reopened: bool = False) -> None:
        """The run stopped at an interrupt: its questions first, then what needs approval, then it goes on."""
        self._pause_now, self.reopened = Pause(interrupt), reopened
        self._pause_next()

    def _pause_next(self) -> None:
        p = self._pause_now
        if (q := p.question) is not None:
            self._show_question(q)
            return
        self.reopened = False
        if p.gated:
            self._gate(p.gated)
        else:
            self._go_on()

    def _go_on(self, gate=None) -> None:
        """Resume the run with every decision of the interrupt."""
        p, self._pause_now = self._pause_now, None
        self._run(p.resume(gate) if p is not None else gate)

    def _show_question(self, q: Question) -> None:
        self.question, self.pending = q, {"action_requests": []}   # pending on purpose: _busy then refuses to switch away
        self._ask_box = question_widget(q)
        self._mount(self._ask_box)
        prompt = self.query_one("#prompt", PromptBox)
        self._ask_placeholder = self._ask_placeholder or prompt.placeholder
        prompt.placeholder = ASK_PLACEHOLDER
        prompt.focus()
        self.bell()
        self._remote_notify_question(q)
        self._ask_clock()
        self._status()

    def _ask_clock(self) -> None:
        """Start the wait (again). At its end the suggestion is taken, so an unattended run never stops for good."""
        if self._ask_timer is not None:
            self._ask_timer.stop()
            self._ask_timer = None
        minutes = getattr(self.agent.settings, "ask_timeout", 10) if self.agent is not None else 0
        if self.question is not None and minutes and not self.reopened:
            token = self.question.token
            self._ask_timer = self.set_timer(minutes * 60, lambda: self._ask_expired(token))

    @guarded("ui")
    def _ask_expired(self, token: str) -> None:
        if self.question is not None and self.question.token == token:
            self.answer_question(None)

    def question_typed(self, prompt: PromptBox, text: str) -> None:
        """Enter in the prompt while a question waits. A slash command is no answer: it stays there, or runs when the
        question was reopened by /resume, so that conversation can be left again.
        An empty Enter does nothing: it may be a second Enter on the message before."""
        if not text:
            return
        if re.match(r"/\S+", text) and text.split()[0] in self.commands:
            if self.reopened:
                prompt.value = ""
                self.slash(text)
                return
            self.info("Answer the question first (Esc takes SOPHIE's suggestion)", "error")
            return
        prompt.value = ""
        self.answer_question(self._expand_mentions(text))

    @guarded("key")
    def answer_question(self, typed: str | None) -> None:
        """The answer, from the prompt or the phone; None takes the suggestion, kept as an assumption."""
        if self.question is None:
            return
        taken = self._pause_now.answer(typed)
        label = f"assumed: {taken}" if typed is None else f"answered: {taken}"
        self.question = self.pending = None
        self._ask_clock()
        prompt = self.query_one("#prompt", PromptBox)
        prompt.placeholder, self._ask_placeholder = self._ask_placeholder, ""
        self._ask_box.border_subtitle = escape(" ".join(label.split())[:90])
        self._remote_resolve_approval(label)
        if typed is None:
            self.info(f"  no answer: SOPHIE goes on with “{escape(taken)}” and notes it as an assumption")
        self._pause_next()

    def _reopen_question(self, tid: str) -> None:
        """/resume on a conversation that was closed while a question waited: ask it again."""
        if (interrupt := waiting(self.agent.graph, tid)) is not None:
            self._pause(interrupt, reopened=True)

    def _put_down(self) -> None:
        """Leave a reopened question: it stays in its conversation's checkpoint for the next /resume."""
        self.question = self.pending = self._pause_now = None
        self.reopened = False
        self.query_one("#prompt", PromptBox).placeholder, self._ask_placeholder = self._ask_placeholder, ""
        self._remote_resolve_approval("left open")
