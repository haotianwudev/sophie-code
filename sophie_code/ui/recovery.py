"""Errors in the UI: reports, the recovery turn, and Textual's last-resort hook (core/errors.py has the layers).

A mixin of SophieApp (ui/app.py): it uses the app's state and methods directly."""

from __future__ import annotations

import sys

from langchain_core.messages import AIMessage, HumanMessage
from rich.markup import escape
from textual import work

from sophie_code.ui.widgets import (
    short_args,
)

from sophie_code.core.messages import text_of
from sophie_code.config import Settings
from sophie_code.core.errors import MAX_RECOVERY, Reporter, is_connection_error, needs_user, open_report, recovery_prompt
from sophie_code.models import ensure_server


class RecoveryMixin:
    def _error_context(self) -> dict:
        """Conversation metadata for an error report."""
        ctx = {"thread": self.thread_id, "title": self.conv_title or "-", "mode": self.mode}
        if self.agent is None:
            return {**ctx, "state": "starting"}
        try:
            msgs = self.history(self.thread_id)
            last_user = next((text_of(m) for m in reversed(msgs) if isinstance(m, HumanMessage)), "")
            calls = [f"{tc['name']}({short_args(tc['args'], 120)})" for m in msgs[-12:]
                     if isinstance(m, AIMessage) for tc in (m.tool_calls or [])]
            ctx["last_user"] = last_user[:1500]
            ctx["recent_tools"] = "\n".join(calls[-8:]) or "-"
        except Exception as exc:  # noqa: BLE001 - the report must not fail for want of context
            ctx["context_error"] = repr(exc)
        return ctx

    def report_error(self, exc: BaseException, phase: str, open_it: bool = True):
        """Write and open a debug report, tell the user where it is; never raises. A refusal only
        the user can fix (errors.needs_user) is saved but not opened: the message says what to do."""
        try:
            path = self._reporter().report(exc, phase, **self._error_context())
        except Exception:  # noqa: BLE001
            path = None
        try:
            self.info(f"error ({phase}): {escape(type(exc).__name__)}: {escape(str(exc)[:300])}"
                      + (f"\n  report → {escape(str(path))}" if path else ""), "error")
        except Exception:  # noqa: BLE001 - the screen itself may be what failed
            self.notify(f"error ({phase}): {exc}" + (f" — report: {path}" if path else ""), severity="error")
        if path and open_it:
            open_report(path)
        return path

    def _run_failed(self, exc: BaseException) -> None:
        self.failed = (exc, self.report_error(exc, "run", open_it=needs_user(exc) is None))

    @work(thread=True, group="recover", exclusive=True, exit_on_error=False)
    def _recover(self, exc: BaseException, path) -> None:
        if is_connection_error(exc):
            self.call_from_thread(self.info, "  the model server is unreachable — trying to (re)start it…")
            if not ensure_server(self.agent.settings, say=lambda m: self.call_from_thread(self.info, f"  {escape(m)}")):
                self.call_from_thread(self.info, "  could not reach the model; fix the server and ask again", "error")
                self.call_from_thread(self._mail_end, "failed")
                return
        self.call_from_thread(self.info, f"  ↻ asking the model to find a way to continue ({self.recover_tries}/{MAX_RECOVERY})")
        self.call_from_thread(self._run, {"messages": [HumanMessage(content=recovery_prompt(exc, path))]})

    def _reporter(self) -> Reporter:
        """The agent's reporter, or one for the startup splash before the agent exists."""
        return self.agent.reporter if self.agent is not None else Reporter(Settings(), self.boot_cwd)

    def _handle_exception(self, error: Exception) -> None:
        """Textual's last-resort hook, for an exception outside SOPHIE's guarded entry points. Textual
        has already stopped the failing widget's message loop, so carrying on would hang: write the
        report, then let Textual exit. (Everything SOPHIE owns is @guarded and never gets here.)"""
        try:
            path = self._reporter().report(error, "fatal ui", **self._error_context())
            open_report(path)
            print(f"SOPHIE stopped on an unexpected UI error; report → {path}", file=sys.stderr)
        except Exception:  # noqa: BLE001
            pass
        super()._handle_exception(error)
