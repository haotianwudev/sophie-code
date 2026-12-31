"""Messages from other agents in the window: `sophie send` (core/mailbox.py keeps the mailbox).

A mixin of SophieApp (ui/app.py): it uses the app's state and methods directly."""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage

from sophie_code.core.mailbox import Mail, Mailbox, open_mailbox
from sophie_code.core.messages import text_of
from sophie_code.core.prompts import PLAN_REMINDER, command_notes
from sophie_code.ui.guard import guarded
from sophie_code.ui.widgets import user_row

MAIL_EVERY = 0.5  # seconds between looks at the mailbox


class MailMixin:
    def _mail_init(self) -> None:
        self.mailbox: Mailbox | None = None

    def _mail_start(self) -> None:
        if self.mailbox is None:
            self.mailbox = open_mailbox(self.agent.settings.home)
            if self.mailbox is None:
                self.info("messages from other agents are off: the SOPHIE folder cannot be written")
                return
            self._mail_check()
            self.set_interval(MAIL_EVERY, self._mail_check)

    def _mail_stop(self) -> None:
        if self.mailbox is not None:
            self.mailbox.close()
            self.mailbox = None

    @guarded("ui")
    def _mail_check(self) -> None:
        """Say what she is doing, and take what arrived. While the user has something to decide, or an error is being
        recovered from, messages wait in the folder: they must not start a turn beside the paused one."""
        if self.mailbox is None or self.agent is None or not self.query("#log"):
            return
        try:
            self.mailbox.describe(cwd=str(self.agent.cwd), project=getattr(self.agent.settings, "project", None),
                                  title=self.conv_title, now=self._remote_progress())
            if self.pending is not None or self.question is not None:
                return
            if any(w.group == "recover" and w.is_running for w in self.workers):
                return
            mails = self.mailbox.take()
        except OSError:  # the folder is busy or gone for a moment: look again next time
            return
        for m in mails:
            self._mail_receive(m)

    def _mail_receive(self, m: Mail) -> None:
        shown = f"[{m.sender}] {m.text}"
        plan = PLAN_REMINDER if self.mode == "plan" else ""
        if self.running:
            self._enqueue(shown, m.for_model(plan), m)
            return
        self._mount(user_row(shown))
        self.recover_tries = 0
        notes, self.model_notes = self.model_notes, []
        self.mailbox.read([m])
        self._run({"messages": [HumanMessage(content=command_notes(notes) + m.for_model(plan))]})

    def _mail_read(self, mails: list[Mail | None]) -> None:
        if self.mailbox is not None and (mails := [m for m in mails if m is not None]):
            self.mailbox.read(mails)

    def _mail_said(self, text: str) -> None:
        if self.mailbox is not None:
            self.mailbox.said(text)

    def _mail_end(self, state: str) -> None:
        """The turn is over: its last answer goes to the agents whose messages it read."""
        if self.mailbox is None or not self.mailbox.open:
            return
        last = next((m for m in reversed(self.history(self.thread_id)) if isinstance(m, AIMessage)), None)
        self.mailbox.end(state, text_of(last).strip() if last is not None and state == "done" else "")
