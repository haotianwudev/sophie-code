"""open_terminal: a new terminal window for commands the user must take part in.

SOPHIE's own shell (`execute`) captures output and has no keyboard, so an interactive command (a
sign-in such as `notebooklm login`, `gh auth login`, `gcloud auth login`, a REPL, anything that asks
questions) cannot run there. `open_terminal` opens a separate window in the working folder, running
the command and staying open, so the user completes it there. `/terminal [command]` does the same
from the prompt. Opening a window that runs a command asks for approval, like `execute`.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from langchain_core.tools import tool


def open_window(command: str, cwd: Path) -> str:
    """Open a terminal window in `cwd` running `command` (or a plain shell), left open afterwards.
    Returns what was opened; raises OSError when no terminal can be started."""
    cwd = Path(cwd)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if sys.platform == "win32":
        # A new console window: Windows 11 shows it in the default terminal app (Windows Terminal or
        # conhost). `cmd /k` keeps it open after the command, so its output and prompts stay readable.
        args = ["cmd.exe", "/k", command] if command else ["cmd.exe"]
        subprocess.Popen(args, cwd=cwd, env=env, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        return "a new console window"
    if sys.platform == "darwin":
        script = f"cd {shlex.quote(str(cwd))}" + (f"; {command}" if command else "")
        subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script {_applescript(script)}',
                          "-e", 'tell application "Terminal" to activate'], env=env)
        return "a new Terminal window"
    inner = f"{command}; exec $SHELL" if command else "exec $SHELL"
    for exe, flag in (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"), ("xterm", "-e")):
        if shutil.which(exe):
            subprocess.Popen([exe, flag, "sh", "-c", inner], cwd=cwd, env=env, start_new_session=True)
            return f"a new {exe} window"
    raise OSError("no terminal emulator found (x-terminal-emulator, gnome-terminal, konsole or xterm)")


def _applescript(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def make_terminal_tools(cwd: Path) -> list:
    @tool
    def open_terminal(command: str = "") -> str:
        """Open a new terminal window for the user, in the working folder, running `command` (or just
        a shell). Use it for commands the user must take part in, which your own shell cannot run:
        sign-ins (`notebooklm login`, `gh auth login`), anything that asks questions or opens a browser
        for the user. The user completes it in that window; ask them to say when they are done, then
        check the result (e.g. nlm_status after `notebooklm login`)."""
        try:
            where = open_window(command.strip(), cwd)
        except OSError as exc:
            return f"Error: could not open a terminal ({exc}). Ask the user to run it themselves: {command}"
        what = f"running `{command.strip()}`" if command.strip() else "with a shell"
        return (f"Opened {where} in {cwd} {what}. It is interactive: the user completes it there. Tell them "
                "what to do in that window, ask them to say when they are done, then check the result.")

    return [open_terminal]
