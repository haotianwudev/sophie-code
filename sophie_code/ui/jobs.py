"""The job desk, seen from the window (a mixin of SophieApp, ui/app.py). The desk is its own service (sophie-pipeline's jobdesk,
started at logon): the window never runs it. It shows the desk's trouble in the status bar and passes its new alerts on to her,
each once, whichever windows are open (each window tells its own conversation)."""

from __future__ import annotations

import os
import threading
import time

from rich.markup import escape

from sophie_code.jobs import client
from sophie_code.jobs.client import DeskDown, DeskRefused
from sophie_code.ui.guard import guarded

LOOK_EVERY = 5  # seconds between looks at the desk, for the status bar and its alerts


class JobsMixin:
    def _jobs_init(self) -> None:
        self._jobs_watched = False
        self._jobs_seen: tuple[float, str] = (0.0, "")   # when the status bar last looked, and what it shows
        self._jobs_last_alert: int | None = None         # the desk's newest event when this window started listening
        self._jobs_busy = False

    def _jobs_start(self) -> None:
        if not self._jobs_watched and os.environ.get("SOPHIE_JOBS", "1").strip() != "0":
            self._jobs_watched = True
            self.set_interval(LOOK_EVERY, self._jobs_look)

    def _jobs_stop(self) -> None:
        pass   # nothing runs here: the desk is a service of its own

    def jobs_status(self) -> str:
        """The status bar's word on the jobs: what needs the user, else what runs; nothing when all is well or no desk answers."""
        return self._jobs_seen[1]

    @guarded("ui")
    def _jobs_look(self) -> None:
        if self._jobs_busy:
            return
        self._jobs_busy = True
        threading.Thread(target=self._jobs_fetch, daemon=True).start()   # never wait for the desk on the window's thread

    def _jobs_fetch(self) -> None:
        try:
            n = client.get("/api/jobs/trouble", timeout=3)
            bad = [f"{n[k]} {k}" for k in ("failed", "late") if n[k]]
            text = f"[b red]jobs: {', '.join(bad)}[/] [dim](/jobs)[/]" if bad else f"[cyan]jobs: {n['running']} running[/]" if n["running"] else ""
            a = client.get("/api/jobs/alerts", timeout=3, after=self._jobs_last_alert or 0)
            new = [] if self._jobs_last_alert is None else a["alerts"]   # a new window does not repeat old alerts
            self._jobs_last_alert = a["last"]
        except (DeskDown, DeskRefused, KeyError, ValueError):
            text, new = "", []
        finally:
            self._jobs_busy = False
        self._jobs_seen = (time.monotonic(), text)
        for x in new:
            try:
                self.call_from_thread(self._jobs_show, x["text"])
            except Exception:  # noqa: BLE001 - the window is closing; the alert is in the desk's record (and on the phone)
                pass

    def _jobs_show(self, text: str) -> None:
        self.info(f"jobs: {escape(text)}", "error")
        self.tell_model(f"alert from the job desk: {text} (jobs_view shows the board, jobs_view(name, log_lines=60) a job's log)")
