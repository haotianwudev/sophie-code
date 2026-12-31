"""Run SOPHIE's evals against a real model, by hand, after changing a model or a prompt:

    uv run python -m evals.run                           the model in your .env (a hosted one is billed)
    uv run python -m evals.run --provider llamacpp --model qwen4 --jobs 2
    uv run python -m evals.run --task copy-from-a-table --repeat 3
    uv run python -m evals.run --list

Each task gets its own temporary SOPHIE_HOME, workspace and wikis, so nothing of yours is read or changed; your model settings and
keys are used, nothing else. Gated tools are declined unless the task allows them, and SOPHIE has no shell here. Results are kept in
SOPHIE_HOME/evals/, and each run is compared with the last one of the same model. Exit code 1 when a task failed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from sophie_code.core.ask import Pause

from evals.tasks import TASKS, Run, Task, page

TIMEOUT = 300   # seconds a task may take
MAX_STEPS = 60  # graph steps: a model that loops is stopped
DECLINED = "The user declined this action."
NEVER = ("execute", "open_terminal")  # reach outside the sandbox


def sandbox(root: Path) -> Run:
    run = Run(home=root / "home", cwd=root / "ws", wiki=root / "wiki-root")
    for d in (run.home, run.cwd, run.wiki / "wiki", run.wiki / "raw"):
        d.mkdir(parents=True)
    (run.wiki / "index.md").write_text("# Index\n", encoding="utf-8")
    return run


def own_wiki(root: Path) -> Path:
    """A stand-in for SOPHIE's own wiki, which stays on its owner's computer."""
    r = Run(home=root, cwd=root, wiki=root / "own-wiki")
    page(r, "research/rules.md", "Research rules", "Ten steps, in order; a step starts only when the ones before it left their pages. "
         "1 question, 2 how others did it, 3 compare and choose, 4 data check, 5 simple test, 6 detailed research, 7 validation, "
         "8 second opinion from another model, 9 AI as a helper, 10 freeze and follow forward. The data set aside in step 4 is opened once, in step 7.")
    return r.wiki


def sandboxed(settings, run: Run, project: str = ""):
    """The user's model settings with every folder of theirs replaced. Empty quant paths fall back to `home`."""
    return replace(settings, home=run.home, wiki_dir=str(run.wiki), self_wiki_dir=str(own_wiki(run.home.parent)), quant_data_dir=None, qlib_python=None,
                   skill_dirs=(), project=project or None, viewer_on_start=False, project_viewer=False, project_autosave=False)


def run_task(task: Task, settings, llm=None, timeout: float = TIMEOUT) -> dict:
    from sophie_code.core.agent import build_agent
    from sophie_code.core.messages import text_of

    start, tokens = time.monotonic(), 0
    with tempfile.TemporaryDirectory(prefix="sophie-eval-", ignore_cleanup_errors=True) as tmp:
        run = sandbox(Path(tmp))
        out = {"task": task.name, "group": task.group}
        try:
            task.setup(run)
            agent = build_agent(sandboxed(settings, run, task.project), cwd=run.cwd, checkpointer=InMemorySaver(), llm=llm)
            if task.needs and task.needs not in [p.name for p in agent.plugins]:
                return {**out, "result": "skip", "why": f"plugin {task.needs} is not installed", "seconds": 0, "tokens": 0, "calls": []}
            cfg = {"configurable": {"thread_id": task.name}, "recursion_limit": MAX_STEPS}
            payload, seen = {"messages": [HumanMessage(task.prompt)]}, set()
            while payload is not None:
                asked, payload = None, payload
                for upd in agent.graph.stream(payload, cfg, stream_mode="updates"):
                    if time.monotonic() - start > timeout:
                        raise TimeoutError(f"stopped after {timeout:.0f}s")
                    for node, value in upd.items():
                        if node == "__interrupt__":
                            asked = value[0].value
                            continue
                        msgs = (value or {}).get("messages", []) if isinstance(value, dict) else []
                        for m in getattr(msgs, "value", msgs):
                            if not isinstance(m, AIMessage) or m.id in seen:
                                continue
                            seen.add(m.id)
                            tokens += (m.usage_metadata or {}).get("total_tokens", 0)
                            run.calls += [(c["name"], c["args"]) for c in m.tool_calls]
                            run.answer = text_of(m).strip() or run.answer
                payload = _resume(task, run, asked) if asked else None
            why = task.check(run)
        except Exception as exc:  # noqa: BLE001 - one task's failure is a result, not the end of the run
            why = f"{type(exc).__name__}: {exc}"[:300]
        return {**out, "result": "fail" if why else "pass", "why": why, "seconds": round(time.monotonic() - start, 1), "tokens": tokens,
                "calls": [c for c, _ in run.calls], "answer": run.answer[:1500]}


def _resume(task: Task, run: Run, asked: dict) -> Command:
    pause = Pause(asked)
    while pause.question is not None:
        pause.answer(task.reply or None)
    gated = pause.gated["action_requests"] if pause.gated else []
    return pause.resume(Command(resume={"decisions": [_decide(task, run, a["name"]) for a in gated]}))


def _decide(task: Task, run: Run, tool: str) -> dict:
    if tool in task.approve and tool not in NEVER and len(run.refused) >= task.refuse_first:
        return {"type": "approve"}
    run.refused.append(tool)
    return {"type": "reject", "message": DECLINED}


def table(rows: list[dict], before: dict[str, str]) -> str:
    lines = []
    for r in rows:
        was = before.get(r["task"])
        change = f"  (was {was})" if was and was != r["result"] else ""
        lines.append(f"{r['result'].upper():4}  {r['group']:8} {r['task']:26} {r['seconds']:6.1f}s {r['tokens']:8,} tok  {', '.join(r['calls'][:6])}{change}"
                     + (f"\n      {r['why']}" if r["why"] else ""))
    ran = [r for r in rows if r["result"] != "skip"]
    groups = {g: [r["result"] == "pass" for r in ran if r["group"] == g] for g in dict.fromkeys(r["group"] for r in ran)}
    lines.append(f"\n{sum(r['result'] == 'pass' for r in ran)}/{len(ran)} passed · " + " · ".join(f"{g} {sum(v)}/{len(v)}" for g, v in groups.items()))
    return "\n".join(lines)


def last_results(folder: Path, label: str) -> dict[str, str]:
    """{task: its result} from the latest saved runs of this model."""
    out: dict[str, str] = {}
    for f in sorted(folder.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if data["model"] == label:
                out.update({r["task"]: r["result"] for r in data["results"]})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--provider"), p.add_argument("--model"), p.add_argument("--base-url")
    p.add_argument("--think", choices=("on", "off"))
    p.add_argument("--task", action="append", default=[], help="only this task (repeatable)")
    p.add_argument("--repeat", type=int, default=1, help="run each task N times: a model is not the same twice")
    p.add_argument("--jobs", type=int, default=1, help="tasks at the same time (a local server needs as many slots)")
    p.add_argument("--list", action="store_true", help="list the tasks and stop")
    args = p.parse_args(argv)
    if args.list:
        print("\n".join(f"{t.group:8} {t.name:26} {t.prompt}" for t in TASKS))
        return 0
    if unknown := set(args.task) - {t.name for t in TASKS}:
        p.error(f"no task {', '.join(sorted(unknown))}; see --list")
    from sophie_code.config import Settings, init_home, resolve_home
    from sophie_code.extensions import notebooklm
    from sophie_code.models import ensure_server

    home = resolve_home()
    init_home(home)  # the user's model settings and keys
    os.environ["SOPHIE_OPEN_ERRORS"] = "0"
    notebooklm._cli_path = lambda: None  # the user's Google account is not part of a test
    settings = Settings().with_(provider=args.provider, model=args.model, base_url=args.base_url, think=None if args.think is None else args.think == "on")
    if not ensure_server(settings, say=print):
        return 2
    label = f"{settings.provider}/{settings.model}"
    todo = [t for t in TASKS if not args.task or t.name in args.task] * max(1, args.repeat)
    print(f"{len(todo)} runs on {label}", flush=True)
    with ThreadPoolExecutor(max(1, args.jobs)) as pool:
        def one(t):
            r = run_task(t, settings)
            print(f"  {r['result']}: {t.name} ({r['seconds']}s)", flush=True)
            return r

        rows = list(pool.map(one, todo))
    folder = home / "evals"
    before = last_results(folder, label)
    print("\n" + table(rows, before))
    from sophie_code.core.files import atomic_write

    when = datetime.now()
    out = atomic_write(folder / f"{when:%Y%m%d-%H%M%S}.json", json.dumps({"model": label, "when": when.isoformat(timespec="seconds"), "results": rows}, indent=1))
    print(f"saved: {out}")
    return int(any(r["result"] == "fail" for r in rows))


if __name__ == "__main__":
    sys.exit(main())
