"""`sophie` command line.

    sophie                                   interactive TUI; the current directory is the workspace
    sophie -n "fix the failing test" --auto-approve     one task, no UI, answer on stdout
    echo "summarise README.md" | sophie -q   piped stdin works like -n
    sophie -c                                continue the most recent conversation
    sophie --check                           one tool-call round trip against the model, then exit
    sophie --model claude-sonnet-5 --provider anthropic
    sophie --plugin my_pkg.sophie_plugin:load

Settings, conversations, plans and memory live in ~/sophie-code-cache (SOPHIE_HOME); edit its .env.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage

from . import __version__
from .agent import Agent, approve, build_agent, reject
from .config import Settings, init_home, resolve_home
from .messages import text_of
from .models import build_model, check_model, ensure_server
from . import titles
from .threads import checkpointer_for, new_thread_id, recent_threads


def run_once(agent: Agent, task: str, auto_approve: bool, quiet: bool, checkpointer=None) -> int:
    """Run one task on a fresh thread and print the final answer. Gated tools (edits, shell) are
    rejected unless auto_approve."""
    cfg = {"configurable": {"thread_id": new_thread_id()}, "recursion_limit": 300}
    payload = {"messages": [HumanMessage(content=task)]}
    log = (lambda *a: None) if quiet else (lambda s: print(s, file=sys.stderr, flush=True))
    while True:
        interrupt = None
        for ns, mode, data in agent.graph.stream(payload, cfg, stream_mode=["updates", "custom"], subgraphs=True):
            if mode == "custom" and isinstance(data, dict) and "tool" in data:
                log(f"  ⎿ {data.get('subagent', 'subagent')} · {data['tool']}")
            if mode != "updates":
                continue
            for node, upd in (data or {}).items():
                if node == "__interrupt__":
                    interrupt = upd[0].value
                elif not ns and isinstance(upd, dict):
                    msgs = upd.get("messages", []) or []
                    for m in getattr(msgs, "value", msgs):
                        for tc in getattr(m, "tool_calls", None) or []:
                            log(f"● {tc['name']}")
        if not interrupt:
            break
        n = len(interrupt.get("action_requests", []))
        payload = approve(n) if auto_approve else reject(n, "Non-interactive run: edits and shell are not approved.")
    msgs = agent.graph.get_state(cfg).values.get("messages", [])
    if checkpointer is not None:
        try:
            titles.update(checkpointer, agent.title_llm, cfg["configurable"]["thread_id"], msgs)
        except Exception:  # noqa: BLE001 - a title is never worth failing a run
            pass
    final = next((m for m in reversed(msgs) if isinstance(m, AIMessage) and text_of(m).strip()), None)
    print(text_of(final) if final else "")
    return 0 if final else 1


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="sophie", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-n", "--non-interactive", metavar="TASK", help="run one task without the UI")
    p.add_argument("-q", "--quiet", action="store_true", help="with -n or piped input: print only the answer")
    p.add_argument("--cwd", default=None, help="workspace root (default: current directory)")
    p.add_argument("--model", default=None, help="model name (default: $SOPHIE_MODEL or qwen4)")
    p.add_argument("--provider", default=None, help="llamacpp, ollama, anthropic, openai, deepseek, ...")
    p.add_argument("--base-url", default=None, help="endpoint for OpenAI-compatible providers")
    p.add_argument("--think", choices=("on", "off"), default=None, help="model thinking (default on)")
    p.add_argument("--as-of", default=None, help="YYYY-MM-DD point-in-time mode for data plugins (shell off)")
    p.add_argument("--auto-approve", action="store_true", help="approve edits and shell without asking")
    p.add_argument("--plugin", action="append", default=[], metavar="MODULE:ATTR", help="load a plugin (repeatable)")
    p.add_argument("--no-plugins", action="store_true", help="skip entry-point plugins")
    p.add_argument("-c", "--continue", dest="continue_", action="store_true", help="resume the most recent conversation")
    p.add_argument("--resume", metavar="ID", default=None, help="resume a conversation by id (see /resume)")
    p.add_argument("--check", action="store_true", help="check the model endpoint does tool calling, then exit")
    p.add_argument("--version", action="version", version=f"sophie-code {__version__}")
    return p.parse_args(argv)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    if args.as_of:
        date.fromisoformat(args.as_of)  # fail early on a bad date
    init_home(resolve_home())  # before Settings(): its defaults read the .env just loaded
    settings = Settings().with_(
        model=args.model,
        provider=args.provider,
        base_url=args.base_url,
        think=None if args.think is None else args.think == "on",
        entry_point_plugins=False if args.no_plugins else None,
    )
    say = lambda m: print(m, file=sys.stderr, flush=True)  # noqa: E731
    if not ensure_server(settings, say=say):
        return 2
    if args.check:
        ok, msg = check_model(build_model(settings))
        print(f"{settings.provider}/{settings.model}: {msg}")
        return 0 if ok else 1

    checkpointer = checkpointer_for(settings.threads_db)
    agent = build_agent(
        settings,
        cwd=Path(args.cwd) if args.cwd else Path.cwd(),
        as_of=args.as_of,
        checkpointer=checkpointer,
        plugin_specs=tuple(args.plugin),
    )
    for err in agent.plugin_errors:
        print(f"warning: {err}", file=sys.stderr)
    if args.non_interactive or not sys.stdin.isatty():
        task = args.non_interactive or sys.stdin.read()
        return run_once(agent, task, args.auto_approve, args.quiet, checkpointer)

    from .tui import run_tui

    resume = args.resume
    if args.continue_ and not resume:
        resume = next(iter(recent_threads(checkpointer, 1)), None)
    run_tui(agent, checkpointer, auto_approve=args.auto_approve, resume=resume)
    return 0


if __name__ == "__main__":
    sys.exit(main())
