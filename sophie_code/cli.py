"""`sophie` command line.

    sophie                                   interactive TUI; the current directory is the workspace
    sophie -n "fix the failing test" --auto-approve     one task, no UI, answer on stdout
    echo "summarise README.md" | sophie -q   piped stdin works like -n
    sophie -c                                continue the most recent conversation
    sophie --check                           one tool-call round trip against the model, then exit
    sophie --model claude-sonnet-5 --provider anthropic
    sophie --plugin my_pkg.sophie_plugin:load
    sophie research status <project>         the research steps from a shell or another agent (sophie research -h)
    sophie send --from antigravity "..."     a message to a running SOPHIE from another agent (sophie send -h)
    sophie jobs                              scheduled jobs: the board, a job's log, run, hold (sophie jobs -h)

Settings, conversations, plans and memory live in ~/sophie-code-cache (SOPHIE_HOME); edit its .env.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage

from sophie_code import __version__, launch
from sophie_code.core.agent import Agent, approve, build_agent, reject
from sophie_code.core.ask import Pause
from sophie_code.core.mailbox import Mailbox, open_mailbox
from sophie_code.core.progress import tick_lines
from sophie_code.config import Settings, init_home, resolve_home
from sophie_code.core.messages import text_of
from sophie_code.models import build_model, check_model, ensure_server, resolve
from sophie_code.models.catalog import credits_line
from sophie_code.core import titles
from sophie_code.core.errors import MAX_RECOVERY, Reporter, is_connection_error, needs_user, open_report, recovery_prompt
from sophie_code.core.threads import checkpointer_for, new_thread_id, recent_threads


def run_once(agent: Agent, task: str, auto_approve: bool, quiet: bool, checkpointer=None) -> int:
    """Run one task on a fresh thread and print the final answer. Gated tools (edits, shell) are
    rejected unless auto_approve. Other agents can send it messages while it runs (core/mailbox.py)."""
    box = open_mailbox(agent.settings.home, "one-shot")
    try:
        if box is not None:
            box.describe(cwd=str(agent.cwd), project=getattr(agent.settings, "project", None), now=f"SOPHIE is working on: {task[:200]}")
            agent.inbox.source = lambda: _agent_mail(box)
        return _run_task(agent, task, auto_approve, quiet, checkpointer, box)
    finally:
        if box is not None:
            agent.inbox.source = None
            box.close()


def _agent_mail(box: Mailbox) -> list[str]:
    """What other agents sent since the last model step, for the model."""
    try:
        mails = box.take()
    except OSError:  # the folder is busy: the next step looks again
        return []
    box.read(mails)
    return [m.for_model() for m in mails]


def _run_task(agent: Agent, task: str, auto_approve: bool, quiet: bool, checkpointer, box: Mailbox | None) -> int:
    cfg = {"configurable": {"thread_id": new_thread_id()}, "recursion_limit": 300}
    if getattr(agent.settings, "project", None):  # a one-shot task in a project is one of its conversations
        from sophie_code.projects.store import ProjectStore

        ProjectStore(agent.settings.home).touch_thread(agent.settings.project, cfg["configurable"]["thread_id"])
    payload = {"messages": [HumanMessage(content=task)]}
    log = (lambda *a: None) if quiet else (lambda s: print(s, file=sys.stderr, flush=True))
    tries = 0
    seen: set[str] = set()  # resuming after an approval replays the paused message; print it once
    while True:
        interrupt = None
        try:
            interrupt = _stream_once(agent, payload, cfg, log, seen, box)
        except Exception as exc:  # noqa: BLE001 - report, then let the model find a way on
            path = agent.reporter.report(exc, "one-shot run", task=task[:1500])
            log(f"error: {type(exc).__name__}: {exc}\n  report → {path}")
            if (hint := needs_user(exc)) is not None:  # a recovery turn would hit the same refusal
                log(hint)
                _ended(box, "failed")
                return 1
            open_report(path)
            if tries >= MAX_RECOVERY or (is_connection_error(exc) and not ensure_server(agent.settings, say=log)):
                _ended(box, "failed")
                return 1
            tries += 1
            log(f"↻ asking the model to find a way to continue ({tries}/{MAX_RECOVERY})")
            payload = {"messages": [HumanMessage(content=recovery_prompt(exc, path))]}
            continue
        if not interrupt:
            break
        pause = Pause(interrupt)
        while (q := pause.question) is not None:  # nobody to ask: her suggestion, kept as an assumption
            log(f"? {q.text} → assumed: {pause.answer(None)}")
        n = len(pause.gated["action_requests"]) if pause.gated else 0
        payload = pause.resume(approve(n) if auto_approve else reject(n, "Non-interactive run: edits and shell are not approved."))
    _ended(box, "done", _last_words(agent, cfg))
    return _final(agent, cfg, checkpointer)


def _ended(box: Mailbox | None, state: str, answer: str = "") -> None:
    if box is not None:
        box.end(state, answer)


def _last_words(agent: Agent, cfg) -> str:
    msgs = agent.graph.get_state(cfg).values.get("messages", [])
    return next((text_of(m) for m in reversed(msgs) if isinstance(m, AIMessage) and text_of(m).strip()), "")


def _stream_once(agent: Agent, payload, cfg, log, seen: set[str], box: Mailbox | None = None):
    interrupt = None
    todos = agent.graph.get_state(cfg).values.get("todos") or []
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
                    if box is not None and isinstance(m, AIMessage) and m.tool_calls and text_of(m).strip():
                        box.said(text_of(m))
                    for tc in getattr(m, "tool_calls", None) or []:
                        if tc.get("id") not in seen:
                            seen.add(tc.get("id"))
                            log(f"● {tc['name']}")
                if "todos" in upd:
                    for line in tick_lines(todos, upd["todos"] or []):
                        log(f"✔ {line}")
                    todos = upd["todos"] or []
    return interrupt


def _final(agent: Agent, cfg, checkpointer) -> int:
    msgs = agent.graph.get_state(cfg).values.get("messages", [])
    if checkpointer is not None:
        try:
            titles.update(checkpointer, agent.title_llm, cfg["configurable"]["thread_id"], msgs)
        except Exception:  # noqa: BLE001 - a title is never worth failing a run
            pass
    if getattr(agent.settings, "project", None) and getattr(agent.settings, "project_autosave", True):
        from sophie_code.projects import autosave
        from sophie_code.projects.store import ProjectStore

        try:
            autosave.autosave(ProjectStore(agent.settings.home), agent.settings.project, agent.title_llm, msgs,
                              cfg["configurable"]["thread_id"], max_chars=agent.helper_chars(autosave.MAX_CHARS))
        except Exception as exc:  # noqa: BLE001 - a missed save never fails a run
            print(f"could not auto-save project progress: {exc}", file=sys.stderr)
    final = _last_words(agent, cfg)
    print(final)
    return 0 if final else 1


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="sophie", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-n", "--non-interactive", metavar="TASK", help="run one task without the UI")
    p.add_argument("-q", "--quiet", action="store_true", help="with -n or piped input: print only the answer")
    p.add_argument("--cwd", default=None, help="workspace root (default: current directory)")
    p.add_argument("--model", default=None, help="model name (default: $SOPHIE_MODEL or deepseek-v4.1-flash)")
    p.add_argument("--provider", default=None, help="vercel (default), opencode, llamacpp, ollama, anthropic, openai, deepseek, ...")
    p.add_argument("--base-url", default=None, help="endpoint for OpenAI-compatible providers")
    p.add_argument("--think", choices=("on", "off", "low", "high", "max"), default=None,
                   help="model thinking (default on, DeepSeek at high); low, high, max: how hard DeepSeek thinks")
    p.add_argument("--as-of", default=None, help="YYYY-MM-DD point-in-time mode for data plugins (shell off)")
    p.add_argument("--auto-approve", action="store_true", help="approve edits and shell without asking")
    p.add_argument("--plugin", action="append", default=[], metavar="MODULE:ATTR", help="load a plugin (repeatable)")
    p.add_argument("--no-plugins", action="store_true", help="skip entry-point plugins")
    p.add_argument("-c", "--continue", dest="continue_", action="store_true", help="resume the most recent conversation")
    p.add_argument("--resume", metavar="ID", default=None, help="resume a conversation by id (see /resume)")
    p.add_argument("--project", default=None, metavar="NAME", help="open a project (see /project)")
    p.add_argument("--check", action="store_true", help="check the model endpoint does tool calling, then exit")
    p.add_argument("--version", action="version", version=f"sophie-code {__version__}")
    return p.parse_args(argv)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["send"]:  # a message to a running SOPHIE from another agent (core/mailbox.py)
        from sophie_code import cli_send

        return cli_send.main(argv[1:])
    if argv[:1] == ["research"]:  # the research steps for other agents: no model, no UI (projects/research_cli.py)
        from sophie_code.projects import research_cli

        return research_cli.main(argv[1:])
    if argv[:1] == ["jobs"]:  # the scheduled jobs from a shell, and the desk without a window (jobs/cli.py)
        from sophie_code.jobs import cli as jobs_cli

        return jobs_cli.main(argv[1:])
    args = parse_args(argv)
    try:
        return _main(args)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001 - even startup failures get a report, not a bare traceback
        try:
            path = Reporter(Settings(), Path(args.cwd or Path.cwd())).report(exc, "startup", argv=" ".join(sys.argv[1:]))
            print(f"SOPHIE could not start: {type(exc).__name__}: {exc}\n  report → {path}", file=sys.stderr)
            open_report(path)
        except Exception:  # noqa: BLE001 - not even a report could be written: show the traceback
            import traceback

            traceback.print_exc()
        return 1


def _main(args) -> int:
    if args.as_of:
        date.fromisoformat(args.as_of)  # fail early on a bad date
    back = launch.came_back()  # after /upgrade or /restart: the window that was open
    if back:
        args.project, args.cwd, args.resume, args.continue_ = back.get("project"), back.get("cwd"), back.get("thread"), False
        args.auto_approve = back.get("mode") == "auto"
    init_home(resolve_home())  # before Settings(): its defaults read the .env just loaded
    settings = Settings().with_(
        model=args.model,
        provider=args.provider,
        base_url=args.base_url,
        think=None if args.think is None else args.think != "off",
        effort=args.think if args.think in ("low", "high", "max") else None,
        entry_point_plugins=False if args.no_plugins else None,
    ).with_(**back.get("settings", {}))
    project_folder = None
    if args.project:
        from sophie_code.projects.store import ProjectStore

        proj = ProjectStore(settings.home).find(args.project)
        if proj is None:
            print(f"no project {args.project!r}; create it inside SOPHIE with /project {args.project}", file=sys.stderr)
            return 2
        settings = settings.with_(project=proj.slug)
        project_folder = Path(proj.folder) if proj.folder and Path(proj.folder).is_dir() else None
    say = lambda m: print(m, file=sys.stderr, flush=True)  # noqa: E731
    one_shot = bool(args.non_interactive) or not sys.stdin.isatty()
    cwd = Path(args.cwd) if args.cwd else (project_folder or Path.cwd())
    checkpointer = checkpointer_for(settings.threads_db)

    def build(step=None) -> Agent:
        agent = build_agent(settings, cwd=cwd, as_of=args.as_of, checkpointer=checkpointer,
                            plugin_specs=tuple(args.plugin))
        for err in agent.plugin_errors:
            (step(err, "warn") if step else say(f"warning: {err}"))
        return agent

    if args.check or one_shot:
        if not ensure_server(settings, say=say):
            return 2
        if args.check:
            llm = build_model(settings)
            ok, msg = check_model(llm)
            print(f"{settings.provider}/{settings.model}: {msg}")
            if resolve(settings.provider) is resolve("vercel") and (left := credits_line(settings)):
                print(left)
            from sophie_code.models.helper import resolve_helper, window_of

            try:
                h = resolve_helper(settings, llm)
                print(f"helper: {h.label} · window {window_of(h.chat_model) or 'unknown'}")
            except Exception as exc:  # noqa: BLE001 - the main check decides the exit code
                print(f"helper: could not build ({exc})")
            return 0 if ok else 1
        task = args.non_interactive or sys.stdin.read()
        return run_once(build(), task, args.auto_approve, args.quiet, checkpointer)

    def builder(step) -> Agent:
        """Startup behind the TUI's splash: each step shows as it happens."""
        model = f"model {settings.provider}/{settings.model}"
        step(model)
        if ensure_server(settings, say=lambda m: step(f"{model}: {m.rstrip('.')}")):
            step(model, "ok")
        else:  # the UI still opens: /model can switch to a model that is up
            step(f"{model}: not reachable — /model switches to another", "warn")
        step("tools, skills, plugins, MCP servers")
        agent = build(step)
        step("tools, skills, plugins, MCP servers", "ok")
        return agent

    from sophie_code.ui.app import run_tui

    resume = args.resume
    if args.continue_ and not resume:
        resume = next(iter(recent_threads(checkpointer, 1)), None)
    run_tui(None, checkpointer, auto_approve=args.auto_approve, resume=resume, builder=builder, cwd=cwd, back=back)
    return 0


if __name__ == "__main__":
    sys.exit(main())
