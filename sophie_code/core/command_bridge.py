"""SOPHIE runs the user's slash commands herself (tools/commands.py), in the live window.

The TUI attaches itself here when it starts (one window per process); the tools reach the window through
it. Without a window (`sophie -n`, Telegram) there is nothing to attach and the tools say so.

Every command has an access level for the model (`access`):

    read    lists, status, help: run at once, no approval (command_view)
    run     changes something but not the running turn (open the viewer, a terminal, attach Telegram, bundle a project):
            run at once after approval (command_run)
    after   switches what the turn runs on (model, conversation, project, reload): approved, then run when
            the turn ends, so the turn in progress is never rebuilt under it
    never   the user's own controls (quit, permission modes, deleting): the model may not run them
"""

from __future__ import annotations

HOST = None   # the running SophieApp, set by attach()

NEVER = {
    "/quit": "only the user quits", "/exit": "only the user quits",
    "/mode": "permission modes are the user's choice", "/plan": "permission modes are the user's choice",
    "/init": "write AGENTS.md directly with the file tools", "/remember": "write memory directly",
    "/btw": "a side question is for the user",
    "/handoff": "use handoff_to_new_session", "/fresh": "use handoff_to_new_session",
}
READ = {"/help", "/skills", "/agents", "/plugins", "/mcp", "/tokens", "/wiki"}
AFTER = {"/clear", "/reload", "/upgrade", "/restart"}


def attach(app) -> None:
    global HOST
    HOST = app


def detach(app) -> None:
    global HOST
    if HOST is app:
        HOST = None


def access(name: str, arg: str = "") -> tuple[str, str]:
    """(level, reason) for `name arg`; level is read | run | after | never."""
    first = arg.split(" ", 1)[0].lower() if arg else ""
    if name in NEVER:
        return "never", NEVER[name]
    if name == "/mcp" and first in ("allow", "forget"):
        return "never", "which of a folder's MCP servers may start is the user's decision"
    if name in READ:
        return "read", ""
    if name in AFTER:
        return "after", "switches the conversation or rebuilds SOPHIE"
    if name in ("/model", "/resume", "/threads"):
        return ("read", "") if first in ("", "all") else ("after", "switches the model or conversation")
    if name == "/think":
        return ("read", "") if not first else ("after", "rebuilds SOPHIE")
    if name == "/papers":
        return ("never", "use papers_import (it asks first)") if first == "import" else ("read", "")
    if name in ("/pipeline", "/options"):  # lists and cards; `status` sends SOPHIE a request, so it asks
        return ("run", "") if first in ("status", "data") else ("read", "")
    if name == "/jobs":
        return ("never", "use job_action (it asks first)") if first in ("run", "stop", "hold", "release", "remove") else ("read", "")
    if name == "/remote":  # bare /remote switches it on or off
        return ("read", "") if first == "status" else ("run", "")
    if name == "/quant":  # everything it shows is stored already; `tag` files runs under a project
        return ("run", "") if first == "tag" else ("read", "")
    if name == "/nlm":
        if first == "login":
            return "run", ""
        return ("read", "") if first in ("", "status", "list", "purge", "sources", "artifacts") else ("run", "")
    if name == "/project":
        if first == "delete":
            return "never", "deleting a project is the user's to do"
        if first in ("", "list", "status", "check") or arg.strip().lower() == "tools":
            return "read", ""
        if first == "tools":
            return "after", "rebuilds SOPHIE with other tools"
        if first == "save":
            return "never", "use project_progress"
        if first in ("bundle", "archive", "viewer"):
            return "run", ""
        return "after", "opens, leaves or resumes a project (a new conversation)"
    return "run", ""   # /viewer, /terminal, /rename, and any plugin command: asks first
