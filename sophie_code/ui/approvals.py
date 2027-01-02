"""The approval box: a diff for edit_file, a preview for write_file, the command for execute, the
plan for exit_plan_mode, the arguments for anything else (MCP tools, plugins)."""

from __future__ import annotations

import json

from rich.console import Group
from rich.markdown import Markdown as RichMarkdown
from rich.syntax import Syntax
from rich.text import Text
from textual.widgets import Static


def copy_text(name: str, args: dict) -> str:
    """What a double-click on the box copies: the command, the plan or the new text, else the arguments."""
    for key in ("command", "plan", "new_string", "content"):
        if args.get(key):
            return str(args[key])
    return f"{name} {json.dumps(args, ensure_ascii=False)}"


def approval_widget(req: dict) -> Static:
    parts = []
    for r in req.get("action_requests", []):
        name, args = r["name"], r.get("args", {})
        if name == "edit_file":
            diff = "\n".join(
                [f"--- {args.get('file_path')}"]
                + [f"-{line}" for line in str(args.get("old_string", "")).splitlines()]
                + [f"+{line}" for line in str(args.get("new_string", "")).splitlines()]
            )
            parts.append(Syntax(diff, "diff", theme="ansi_dark", word_wrap=True))
        elif name == "write_file":
            body = str(args.get("content", ""))
            parts.append(Text(f"write {args.get('file_path')} ({len(body.splitlines())} lines)", style="bold"))
            parts.append(Syntax("\n".join(body.splitlines()[:40]), "text", theme="ansi_dark", word_wrap=True))
        elif name == "execute":
            parts.append(Text(f"$ {args.get('command')}", style="bold"))
        elif name == "open_terminal":
            parts.append(Text(f"open a terminal window: $ {args.get('command') or '(a shell)'}", style="bold"))
            parts.append(Text("a separate window you type in; SOPHIE does not see its output", style="dim"))
        elif name == "command_run":
            from sophie_code.core.command_bridge import access

            cmd = " ".join(str(args.get("command", "")).split())
            level, _ = access(*(cmd.partition(" ")[::2]))
            parts.append(Text(f"run {cmd}", style="bold"))
            if level == "after":
                parts.append(Text("runs when SOPHIE's turn ends (it switches the model, conversation or project)", style="dim"))
        elif name == "config_set":
            value = str(args.get("value", ""))
            parts.append(Text(f"set {args.get('key')} = {value}" if value else f"clear {args.get('key')}", style="bold"))
            parts.append(Text("in ~/sophie-code-cache/.env · applies after /reload", style="dim"))
        elif name in ("mcp_add_server", "mcp_remove_server"):
            verb = "add MCP server" if name == "mcp_add_server" else "remove MCP server"
            parts.append(Text(f"{verb} {args.get('name')!r} ({args.get('scope', 'personal')})", style="bold"))
            if args.get("server_config"):
                parts.append(Syntax(str(args["server_config"]), "json", theme="ansi_dark", word_wrap=True))
        elif name == "exit_plan_mode":
            parts.append(Text("Plan", style="bold cyan"))
            parts.append(RichMarkdown(str(args.get("plan", ""))))
        elif name == "handoff_to_new_session":
            heading = f"Plan → New Session: {args['title']}" if args.get("title") else "Plan → New Session"
            parts.append(Text(heading, style="bold cyan"))
            parts.append(RichMarkdown(str(args.get("plan", ""))))
        else:
            parts.append(Text(f"{name} {json.dumps(args)[:400]}"))
    w = Static(Group(*parts), classes="approval")
    w.copy_text = "\n\n".join(copy_text(r["name"], r.get("args", {})) for r in req.get("action_requests", []))
    names = {r["name"] for r in req.get("action_requests", [])}
    if "handoff_to_new_session" in names:
        w.border_title = r"Approve this plan & start a new session?  \[y] yes, ask before edits  \[a] yes, auto-approve  \[n] keep planning"
    elif "exit_plan_mode" in names:
        w.border_title = r"Approve this plan?  \[y] yes, ask before edits  \[a] yes, auto-approve  \[n] keep planning"
    else:
        w.border_title = r"Approve?  \[y] yes  \[n] no  \[a] yes + auto-approve from now on"
    return w
