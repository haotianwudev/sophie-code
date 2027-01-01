"""Errors never end SOPHIE. Each one is written to a debug report, the report is opened for the user,
and the model is asked to find another way to continue.

    Reporter.report(exc, phase, **context) -> Path   SOPHIE_HOME/errors/<time>-<Type>.txt
    open_report(path)                                open it in the default editor (rate-limited)
    fault_tolerance(reporter)                        retry + tool-error middleware (LangChain's own)
    recovery_prompt(exc, path)                       the message that asks the model to continue

Where errors are caught, innermost first:
    tool calls        ToolRetryMiddleware, then ToolErrorMiddleware -> error result, turn goes on
    model calls       ModelRetryMiddleware (transient only), then raises to the turn
    a turn            ui/app.py _worker / cli.run_once -> report, server restart if down, recovery turn
                      (at most MAX_RECOVERY in a row)
    UI and commands   @guarded entry points in ui/ (ui/guard.py) -> report, app carries on
    startup           cli.main -> report and exit code 1
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
import time
import traceback
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any


PACKAGES = ("sophie-code", "deepagents", "langchain", "langchain-core", "langchain-openai", "langgraph", "textual")
OPEN_EVERY = 30.0  # seconds between opened reports, so an error storm does not open a window each
MAX_RECOVERY = 2   # recovery turns in a row before SOPHIE stops and waits for the user
_last_open = 0.0


def _versions() -> str:
    out = []
    for p in PACKAGES:
        try:
            out.append(f"{p}=={version(p)}")
        except PackageNotFoundError:
            pass
    return ", ".join(out)


# The model server may be down or hung: worth checking it and (re)starting it before a recovery turn.
CONNECTION = {"APIConnectionError", "APITimeoutError", "ConnectError", "ConnectTimeout", "ConnectionError",
              "ConnectionRefusedError", "ConnectionResetError", "ConnectionAbortedError", "RemoteProtocolError"}


def is_connection_error(exc: BaseException) -> bool:
    names = {type(e).__name__ for e in _chain(exc)}
    return bool(names & CONNECTION)


def _chain(exc: BaseException):
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


class Reporter:
    """Writes debug reports with enough metadata to reproduce the failure."""

    def __init__(self, settings, cwd: Path) -> None:
        self.settings = settings
        self.cwd = cwd

    @property
    def folder(self) -> Path:
        return self.settings.home / "errors"

    def _server(self) -> str:
        from sophie_code.models import LLAMACPP_URL, resolve

        p = resolve(self.settings.provider)
        if p is None or p.name != "llamacpp":
            return "n/a (hosted provider)"
        base = (self.settings.base_url or LLAMACPP_URL).rstrip("/")
        try:
            import httpx

            r = httpx.get(f"{base}/models", timeout=2)
            return f"{base}: HTTP {r.status_code}"
        except Exception as exc:  # noqa: BLE001
            return f"{base}: unreachable ({type(exc).__name__})"

    def report(self, exc: BaseException, phase: str, **context: Any) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]  # milliseconds
        path = self.folder / f"{stamp}-{type(exc).__name__}.txt"
        n = 1
        while True:  # two of the same error in one millisecond (in one window or two) still get two reports
            try:
                path.open("x").close()  # claim the name atomically
                break
            except FileExistsError:
                path = self.folder / f"{stamp}-{type(exc).__name__}-{n}.txt"
                n += 1
        from sophie_code.models.providers import thinking_label

        s = self.settings
        lines = [
            f"SOPHIE error report — {datetime.now().isoformat(timespec='seconds')}",
            "",
            f"error:     {type(exc).__name__}: {exc}",
            f"phase:     {phase}",
            f"cwd:       {self.cwd}",
            f"model:     {s.provider}/{s.model}  (thinking {thinking_label(s)}, num_ctx {s.num_ctx})",
            f"server:    {self._server()}",
            f"home:      {s.home}",
            f"python:    {sys.version.split()[0]} on {platform.platform()}",
            f"packages:  {_versions()}",
        ]
        for key, value in context.items():
            text = str(value)
            lines.append(f"{key + ':':<10} {text}" if "\n" not in text else f"\n{key}:\n{text}")
        lines += ["", "traceback:", "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))]
        path.write_text("\n".join(lines), encoding="utf-8")
        return path


def open_report(path: Path) -> bool:
    """Open the report in the default editor; at most once per OPEN_EVERY seconds. Never raises."""
    global _last_open
    if os.environ.get("SOPHIE_OPEN_ERRORS", "1") == "0" or time.time() - _last_open < OPEN_EVERY:
        return False
    _last_open = time.time()
    try:
        if os.name == "nt":
            os.startfile(str(path))  # noqa: S606 - a local text file the user asked to see
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:  # noqa: BLE001
        return False


def recovery_prompt(exc: BaseException, path: Path) -> str:
    return (
        f"<system-reminder>The previous step failed with {type(exc).__name__}: {str(exc)[:500]}\n"
        f"A debug report was saved to {path}. Find a way to continue the user's task: retry "
        "differently, use another tool or approach, or skip the failing part. If it cannot be done, "
        "explain briefly what failed and what the user can do.</system-reminder>"
    )


TRANSIENT = {"APIConnectionError", "APITimeoutError", "ConnectError", "ConnectTimeout", "ReadTimeout",
             "WriteTimeout", "PoolTimeout", "ReadError", "ConnectionError", "ConnectionRefusedError",
             "ConnectionResetError", "ConnectionAbortedError", "RemoteProtocolError", "TimeoutError",
             "RateLimitError", "InternalServerError", "ServiceUnavailableError", "TransientHTTPError"}


# Errors only the user can fix: the provider refuses this key or this account (a used-up free tier,
# no credit, an expired key). Retrying or a recovery turn would hit the same wall on the same model.
USER_FIXABLE = {
    "model": ("usage limit", "free usage", "quota", "insufficient balance", "insufficient_quota",
              "credit balance", "payment required", "billing", "subscribe", "vercel token pass"),
    "key": ("api_key_expired", "invalid api key", "invalid_api_key", "incorrect api key", "api key has expired",
            "authentication_error", "unauthorized"),
}


def needs_user(exc: BaseException) -> str | None:
    """What the user must do when the provider refuses for a reason retries cannot fix, else None."""
    for e in _chain(exc):
        text = str(e).lower()
        status = getattr(e, "status_code", None)
        if status == 402 or any(w in text for w in USER_FIXABLE["model"]):
            return ("the provider refused this model: " + _first_line(e)
                    + "\n  pick another with /model (a paid one, or the local one), then ask again")
        if status == 401 or any(w in text for w in USER_FIXABLE["key"]):
            return ("the provider rejected the API key: " + _first_line(e)
                    + "\n  give SOPHIE a new key (paste it and say which service), /reload, then ask again")
    return None


def _first_line(e: BaseException) -> str:
    import re

    text = str(e)
    hit = re.search(r"'message':\s*'([^']+)'|\"message\":\s*\"([^\"]+)\"", text)
    msg = (hit.group(1) or hit.group(2)) if hit else text
    return msg.split("\n")[0][:200]


def transient(exc: BaseException) -> bool:
    """Worth retrying as is: network blips, timeouts, rate limits, 5xx. Bad requests are not, and
    neither is a refusal only the user can fix (needs_user), even when it comes as a 429."""
    return needs_user(exc) is None and any(type(e).__name__ in TRANSIENT for e in _chain(exc))


def fault_tolerance(reporter: Reporter) -> list:
    """LangChain's own fault-tolerance middleware, as the deepagents docs recommend, wired to reports:

    ModelRetryMiddleware   a failed model call is retried twice with backoff if transient; then it
                           raises (on_failure="error") so the turn-level recovery takes over: report,
                           restart the server if it is down, and a recovery turn for the model.
    ToolErrorMiddleware    any tool exception becomes an error ToolMessage the model can act on, with
                           a debug report written and opened; the turn goes on.
    ToolRetryMiddleware    web_search / web_fetch retried on transient network errors first. It sits
                           inside ToolErrorMiddleware with on_failure="error", as the docs prescribe.
    """
    from langchain.agents.middleware import ModelRetryMiddleware, ToolErrorMiddleware, ToolRetryMiddleware

    def on_tool_error(exc: Exception, request) -> str:
        call = request.tool_call
        path = reporter.report(exc, f"tool {call.get('name')}", tool_args=call.get("args"))
        open_report(path)
        return (f"Tool {call.get('name')} failed with {type(exc).__name__}: {str(exc)[:500]}\n"
                f"(debug report: {path}). Try another way to continue.")

    return [
        ModelRetryMiddleware(max_retries=2, retry_on=transient, on_failure="error", initial_delay=1.0),
        ToolErrorMiddleware(on_tool_error),
        ToolRetryMiddleware(max_retries=2, tools=["web_search", "web_fetch"], retry_on=transient,
                            on_failure="error", initial_delay=1.0),
    ]
