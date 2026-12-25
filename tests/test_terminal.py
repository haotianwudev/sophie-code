"""open_terminal, /terminal and /nlm login: windows for interactive commands. Offline: no real window."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from sophie_code.tools import terminal


def test_open_window_launches_a_console_that_stays_open(monkeypatch, tmp_path):
    calls = []

    class FakePopen:
        def __init__(self, args, **kw):
            calls.append((args, kw))

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    import importlib

    mod = importlib.reload(terminal)        # the real open_window (the autouse fixture replaced it)
    # on Linux it looks for a terminal emulator; a CI runner has none, so pretend xterm is installed (rule 14)
    monkeypatch.setattr(mod.shutil, "which", lambda exe: "/usr/bin/xterm" if exe == "xterm" else None)
    where = mod.open_window("notebooklm login", tmp_path)
    args, kw = calls[-1]
    if sys.platform == "win32":
        assert args == ["cmd.exe", "/k", "notebooklm login"] and kw["creationflags"] == subprocess.CREATE_NEW_CONSOLE
        assert where == "a new console window"
    elif sys.platform.startswith("linux"):
        assert args[0] == "xterm" and "notebooklm login" in " ".join(args)
    assert Path(kw.get("cwd", tmp_path)) == tmp_path and kw["env"]["PYTHONUTF8"] == "1"


def test_tool_says_it_is_interactive_and_what_next(no_terminal_windows, tmp_path):
    [tool] = terminal.make_terminal_tools(tmp_path)
    assert tool.name == "open_terminal" and "sign-in" in tool.description.lower()
    out = tool.invoke({"command": "notebooklm login"})
    assert no_terminal_windows == [("notebooklm login", str(tmp_path))]
    assert "interactive" in out and "say when they are done" in out


def test_open_terminal_asks_first(settings, workspace):
    from sophie_code.core.agent import APPROVAL_TOOLS, PLAN_BLOCKED

    assert "open_terminal" in APPROVAL_TOOLS and "open_terminal" not in PLAN_BLOCKED  # asks, like execute


def test_terminal_command_and_nlm_login_leave_notes(no_terminal_windows, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from sophie_code.extensions import notebooklm
    from sophie_code.ui.commands import COMMANDS

    notes, msgs = [], []
    app = SimpleNamespace(agent=SimpleNamespace(cwd=tmp_path), info=lambda t, *a: msgs.append(t),
                          tell_model=notes.append)
    COMMANDS["/terminal"].run(app, "gh auth login")
    assert no_terminal_windows[-1] == ("gh auth login", str(tmp_path)) and "gh auth login" in msgs[-1]
    assert "interactive" in notes[-1]
    monkeypatch.setattr(notebooklm, "_cli_path", lambda: "notebooklm")
    plugin = notebooklm.load(SimpleNamespace(cwd=tmp_path, settings=None))
    [nlm] = plugin.commands
    nlm.run(app, "login")
    assert no_terminal_windows[-1][0] == "notebooklm login" and "nlm_status" in notes[-1]
    assert "open_terminal" in plugin.prompt


def test_auth_failures_point_to_open_terminal(monkeypatch):
    from sophie_code.extensions import notebooklm

    class R:
        returncode, stdout, stderr = 1, "", "Error: not authenticated, storage_state missing"

    monkeypatch.setattr(notebooklm, "_cli_path", lambda: "notebooklm")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: R())
    ok, msg = notebooklm._run_cli(["list"])
    assert not ok and 'open_terminal(command="notebooklm login")' in msg
