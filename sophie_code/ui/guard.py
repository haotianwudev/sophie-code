"""@guarded: errors in a UI entry point are reported and the app carries on."""

from __future__ import annotations

import functools


def guarded(phase: str):
    """Errors in a UI handler are reported (errors.py) and the app carries on. Every entry point
    SOPHIE owns is guarded: input, key actions, and the callbacks workers send to the UI thread.
    (Textual's own last-resort hook stops the failing widget's message loop, so it cannot be the
    safety net; see SophieApp._handle_exception.)"""

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(self, *args, **kwargs):
            try:
                return fn(self, *args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - report, never crash
                self.report_error(exc, phase)
                if phase == "ui" and getattr(self, "running", False) is False:
                    self._status()
        return wrapper

    return deco
