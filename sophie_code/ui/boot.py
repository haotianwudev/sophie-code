"""The startup splash: the agent is built behind it, step by step (see cli.builder).

A mixin of SophieApp (ui/app.py): it uses the app's state and methods directly."""

from __future__ import annotations


from rich.markup import escape
from textual import work
from textual.widgets import Static

from sophie_code.ui.prompt import PromptBox

from sophie_code.ui.guard import guarded

from sophie_code.core.errors import open_report


class BootMixin:
    def _step(self, label: str, state: str = "run") -> None:
        """From the builder thread: add a step, or update the last one with the same label."""
        def apply():
            for i, (_, lab) in enumerate(self.steps):
                if lab == label:
                    self.steps[i] = (state, label)
                    break
            else:
                self.steps.append((state, label))
        self.call_from_thread(apply)

    @work(thread=True, group="boot", exit_on_error=False)
    def _boot(self) -> None:
        try:
            agent = self.builder(self._step)
        except Exception as exc:  # noqa: BLE001 - show it on the splash; SOPHIE cannot run without an agent
            self.call_from_thread(self._boot_failed, exc)
            return
        self.call_from_thread(self._boot_done, agent)

    @guarded("ui")
    def _boot_done(self, agent) -> None:
        self.agent = agent
        prompt = self.query_one("#prompt", PromptBox)
        prompt.disabled = False
        prompt.placeholder = "Ask SOPHIE…  (/help for commands · type while I work)"
        prompt.focus()
        self._reset_log(lambda: (self._mount(Static(self._banner(), classes="banner")), self._after_ready()))

    def _boot_failed(self, exc: BaseException) -> None:
        self.steps.append(("warn", f"could not start: {type(exc).__name__}: {exc}"))
        self.steps.append(("warn", "Ctrl+D to quit; see the report in ~/sophie-code-cache/errors"))
        try:
            open_report(self._reporter().report(exc, "startup"))
        except Exception:  # noqa: BLE001 - the splash already shows the error
            pass

    def _after_ready(self) -> None:
        self.show_thinking = self.agent.settings.show_thinking  # before /resume draws the old blocks
        self._load_prompt_history()  # ↑ ↓ in the prompt recall what was sent before
        self.set_mode(self.mode)
        self._status()
        for err in self.agent.plugin_errors:
            self.info(escape(err), "error")
        if self.resume_on_start:
            self.resume(self.resume_on_start)  # its log is drawn a moment later, then _update_report
        self._remote_autostart()  # SOPHIE_REMOTE=auto in .env
        self._mail_start()  # `sophie send` from another agent reaches this window
        self._jobs_start()  # the scheduled jobs run here, unless another window has them
        self._update_start()
        if self.came_back:  # a restart on new code: everything as it was, no new browser tab
            self._update_back()
            if not self.resume_on_start:
                self._update_report()
        elif getattr(self.agent.settings, "project", None):  # sophie --project: show the project's page
            self.show_project_viewer()
        else:
            self.show_viewer()
