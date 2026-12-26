"""Starting the local model server when it is down (SOPHIE_SERVER_CMD)."""

from __future__ import annotations

from sophie_code.config import Settings
from sophie_code.models.providers import LLAMACPP_URL
from sophie_code.models.registry import resolve


def ensure_server(s: Settings, wait: int = 300, say=print) -> bool:
    """For an OpenAI-compatible local server (llamacpp): True if it answers. If it does not and
    SOPHIE_SERVER_CMD is set, start that command in its own window and wait for the model to load."""
    import httpx

    provider = resolve(s.provider)
    if provider is None or provider.name != "llamacpp":
        return True
    base = (s.base_url or LLAMACPP_URL).rstrip("/")

    def up() -> bool:
        try:
            return httpx.get(f"{base}/models", timeout=2).status_code == 200
        except httpx.HTTPError:
            return False

    if up():
        return True
    from sophie_code.core.files import file_lock

    # Two SOPHIE windows opened together both find it down: the first starts it, the other waits here and then
    # finds it up instead of starting a second server on the same port.
    try:
        with file_lock(f"model-server {base}", timeout=wait + 30):
            return _start(base, up, wait, say)
    except TimeoutError:
        return up()


def _start(base: str, up, wait: int, say) -> bool:
    import os
    import subprocess
    import time

    if up():
        return True
    cmd = os.environ.get("SOPHIE_SERVER_CMD")
    if not cmd:
        say(f"No model server at {base}. Start llama-server first, or set SOPHIE_SERVER_CMD to the "
            "command that starts it (see docs/MANUAL.md).")
        return False
    say(f"Starting the model server: {cmd}")
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)  # its own window on Windows; logs stay out of the TUI
    subprocess.Popen(cmd, shell=True, creationflags=flags,
                     **({} if flags else {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "start_new_session": True}))
    deadline = time.time() + wait
    while time.time() < deadline:
        if up():
            say("Model server is up.")
            return True
        time.sleep(2)
    say(f"The model server did not come up within {wait}s.")
    return False
