"""The job desk in the window (jobs/desk.py): one open window runs it, the others wait to take over.

A mixin of SophieApp (ui/app.py): it uses the app's state and methods directly."""

from __future__ import annotations

import os
import time

from rich.markup import escape

from sophie_code.jobs import report, spec
from sophie_code.jobs.desk import Desk, phone_alert
from sophie_code.ui.guard import guarded

JOBS_EVERY = 10  # seconds between tries to take the desk
LOOK_EVERY = 3   # seconds between looks at the record for the status bar


class JobsMixin:
    def _jobs_init(self) -> None:
        self.desk: Desk | None = None
        self._jobs_watched = False
        self._jobs_seen: tuple[float, str] = (0.0, "")   # when the status bar last looked, and what it shows

    def _jobs_start(self) -> None:
        if not self._jobs_watched and os.environ.get("SOPHIE_JOBS", "1").strip() != "0":
            self._jobs_watched = True
            self._jobs_take()
            self.set_interval(JOBS_EVERY, self._jobs_take)

    def _jobs_stop(self) -> None:
        if self.desk is not None:
            self.desk.stop()
            self.desk = None

    def jobs_status(self) -> str:
        """The status bar's word on the jobs, in every window: what needs the user, else what runs; nothing when all is well."""
        if time.monotonic() - self._jobs_seen[0] > LOOK_EVERY:
            try:
                n = report.trouble(self.agent.settings.home)
            except Exception:  # noqa: BLE001 - the record is busy: show what was there, never break the status bar
                return self._jobs_seen[1]
            bad = [f"{n[k]} {k}" for k in ("failed", "late") if n[k]]
            text = f"[b red]jobs: {', '.join(bad)}[/] [dim](/jobs)[/]" if bad else f"[cyan]jobs: {n['running']} running[/]" if n["running"] else ""
            self._jobs_seen = (time.monotonic(), text)
        return self._jobs_seen[1]

    @guarded("ui")
    def _jobs_take(self) -> None:
        """Run the desk once there are jobs and no other window does."""
        if self.desk is not None or self.agent is None or not spec.path_of(self.agent.settings.home).is_file():
            return
        desk = Desk(self.agent.settings.home, notify=self._jobs_alert)
        if desk.start():
            self.desk = desk

    def _jobs_alert(self, text: str) -> None:
        """From the desk's thread: show it, tell her, and send it to the phone. Posted, never waited for: the window may be
        waiting for the desk to stop."""
        phone_alert(text)
        try:
            self.call_later(self._jobs_show, text)
        except Exception:  # noqa: BLE001 - the window is closing; the alert is in the record
            pass

    def _jobs_show(self, text: str) -> None:
        self.info(f"jobs: {escape(text)}", "error")
        self.tell_model(f"alert from the job desk: {text} (jobs_view shows the board, jobs_view(name, log_lines=60) a job's log)")
