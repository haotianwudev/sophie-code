"""command_view / command_run: SOPHIE runs the user's slash commands (core/command_bridge.py has the rules)."""

from __future__ import annotations

from langchain_core.tools import tool

from sophie_code.core import command_bridge as bridge


def _parse(command: str) -> tuple[str, str, str]:
    line = " ".join(command.strip().split())
    if not line.startswith("/"):
        line = "/" + line
    name, _, arg = line.partition(" ")
    return line, name.lower(), arg


def _host_and_check(name: str):
    host = bridge.HOST
    if host is None:
        return None, "slash commands need the SOPHIE window (not available in `sophie -n` or Telegram)"
    if host.commands.get(name) is None:
        return None, f"no command {name}: command_view('/help') lists them"
    return host, None


@tool
def command_view(command: str) -> str:
    """Run a read-only slash command and get what it shows, as the user would see it: /help, /model
    (the numbered model list), /resume (recent conversations), /skills, /project or /project status,
    /papers, /wiki, /quant, /mcp, /plugins, /agents, /tokens, /remote status, /nlm status. No approval needed. Anything
    that changes something goes through command_run instead."""
    line, name, arg = _parse(command)
    host, err = _host_and_check(name)
    if err:
        return err
    level, why = bridge.access(name, arg)
    if level != "read":
        return (f"{line} is not read-only ({why or 'it changes something'}): use command_run"
                if level != "never" else f"{line} is not yours to run: {why}")
    return host.command_from_model(line) or "(no output)"


@tool
def command_run(command: str) -> str:
    """Run a slash command that changes something, after the user approves: e.g. /viewer, /project bundle,
    /terminal <cmd>, /remote on (Telegram on the user's phone joins this session; off ends it), /rename <title>, /model <n>, /think off, /project <name>, /resume <n>, /clear, /reload, /upgrade [branch] (newest SOPHIE code from main or that branch, then restart into this conversation), /restart.
    Commands that switch the model, conversation or project run when this turn ends (say so in your
    answer and stop there); the rest run now and return their output. Never: /quit, /mode, /plan,
    /project delete."""
    line, name, arg = _parse(command)
    host, err = _host_and_check(name)
    if err:
        return err
    level, why = bridge.access(name, arg)
    if level == "never":
        return f"{line} is not yours to run: {why}"
    if level == "after":
        host.run_after_turn(line)
        return (f"{line} will run when this turn ends ({why}). Finish your answer now; the result is noted "
                "for you with the next message.")
    return host.command_from_model(line) or "(no output)"


def make_command_tools() -> list:
    return [command_view, command_run]
