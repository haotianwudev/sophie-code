"""`sophie research`: the research steps from outside SOPHIE, for Claude Code, Antigravity or a person in a shell.

The commands call the project plugin's own tools (projects/plugin.py), so another agent goes through the same gates as
SOPHIE: a step is refused until the earlier ones have left their wiki pages, the stop-or-go rule is recorded when it is
saved and cannot change once the result is in, and a study tool's `study_gate` sees the same step. No model is needed.

    sophie research status <project>              the brief SOPHIE gets: step, what it leaves, what is still missing
    sophie research step <project> <n> [--study N] move to step n (refused, exit 1, while an earlier step lacks its pages)
    sophie research save <project> <topic> --title T --summary S --body FILE|-   a research page in the user's wiki
    sophie research update <project> [--area A] [--state S] [--outcome O] [--monitor ID ...] [--study N]
    sophie research progress <project> --summary S [--done X ...] [--next X ...] [--notes N]
    sophie research check                         every research project's gaps (`/project check`)

Every reply ends with what to do next, as the tools' replies do. Exit code 1 when the reply is an error.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

USAGE_NEXT = "Next: `sophie research status <project>` says where a project is and what its step still has to leave."


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sophie research", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status", help="the project's brief: its step, what the step leaves, what is still missing")
    s.add_argument("project")
    s = sub.add_parser("step", help="move the project to step n (gated as project_update(step=n))")
    s.add_argument("project")
    s.add_argument("n", type=int)
    s.add_argument("--study", type=int, default=0, help="the study to move (studies run side by side; default: the one in focus)")
    s = sub.add_parser("save", help="save a research page in the user's wiki (as project_research_save)")
    s.add_argument("project")
    s.add_argument("topic", help="plan, simple-test, methods, step-results, conclusions, second-opinion, or a name")
    s.add_argument("--title", required=True)
    s.add_argument("--summary", required=True, help="one sentence")
    s.add_argument("--body", required=True, metavar="FILE", help="a Markdown file, or - for stdin")
    s.add_argument("--role", default="", help="only when the topic does not end in what the page is")
    s.add_argument("--source", action="append", default=[], help="run ids, files (repeatable)")
    s.add_argument("--related", action="append", default=[], help="wiki paths (repeatable)")
    s = sub.add_parser("update", help="area, state, outcome, monitors (as project_update)")
    s.add_argument("project")
    s.add_argument("--area", default="")
    s.add_argument("--state", default="")
    s.add_argument("--outcome", default="")
    s.add_argument("--monitor", action="append", default=None, help="a strategy id on the Monitor tab (repeatable; the whole list)")
    s.add_argument("--study", type=int, default=0, help="bring study n into focus: step, save and the gates act on it")
    s = sub.add_parser("progress", help="append to the project's PROGRESS.md (as project_progress)")
    s.add_argument("project")
    s.add_argument("--summary", required=True)
    s.add_argument("--done", action="append", default=[])
    s.add_argument("--next", dest="next_steps", action="append", default=[])
    s.add_argument("--notes", default="")
    sub.add_parser("check", help="what every research project still lacks (/project check)")
    return p


def run(argv, settings, cwd: Path) -> tuple[int, str]:
    """(exit code, text). `settings`: SOPHIE's Settings (or anything with home, wiki_dir, self_wiki_dir)."""
    from sophie_code.projects import check, plugin
    from sophie_code.projects.store import ProjectStore

    args = parser().parse_args(argv)
    if args.cmd == "check":
        return 0, check.text(check.check_home(settings, cwd)) + "\n" + USAGE_NEXT
    store = ProjectStore(settings.home)
    p = store.find(args.project)
    if p is None:
        return 1, (f"Error: no project {args.project!r}. Projects: {', '.join(x.slug for x in store.list() if not x.archived) or 'none'}. "
                   f"Create one inside SOPHIE with /project {args.project}, then set its area: sophie research update {args.project} --area ...")
    settings = settings.with_(project=p.slug) if hasattr(settings, "with_") else settings
    if p.folder and Path(p.folder).is_dir():
        cwd = Path(p.folder)
    if args.cmd == "status":
        return 0, header(settings, p.slug) + for_shell(plugin.build_prompt(store, p.slug, settings, cwd), p.slug)
    tools = {t.name: t for t in plugin.make_tools(store, p.slug, settings, cwd)}
    if args.cmd == "step":
        out = tools["project_update"].invoke({"step": args.n, "study": args.study})
    elif args.cmd == "update":
        out = tools["project_update"].invoke({"area": args.area, "state": args.state, "outcome": args.outcome, "monitors": args.monitor,
                                              "study": args.study})
    elif args.cmd == "progress":
        out = tools["project_progress"].invoke({"summary": args.summary, "done": args.done, "next_steps": args.next_steps, "notes": args.notes})
    else:  # save
        body = sys.stdin.read() if args.body == "-" else Path(args.body).read_text(encoding="utf-8")
        out = tools["project_research_save"].invoke({"topic": args.topic, "title": args.title, "summary": args.summary, "body": body,
                                                     "sources": args.source, "related": args.related, "role": args.role})
    return (1 if out.startswith("Error") else 0), for_shell(out, p.slug)


def for_shell(text: str, slug: str) -> str:
    """The tools' replies name SOPHIE's tools; another agent runs these commands instead."""
    text = re.sub(r"project_update\(step=(\d+)\)", rf"`sophie research step {slug} \1`", text)
    text = re.sub(r"project_update\(study=(\w+)\)", rf"`sophie research update {slug} --study \1`", text)
    text = re.sub(r"project_research_save\(topic='([\w-]+)'\)", rf"`sophie research save {slug} \1`", text)
    return re.sub(r"project_update\(state='(\w+)', outcome=\.\.\.\)", rf"`sophie research update {slug} --state \1 --outcome ...`", text)


def header(settings, slug: str) -> str:
    """Where another agent finds what SOPHIE reads through her tools."""
    from sophie_code.extensions import selfwiki
    from sophie_code.projects.plugin import RULES_PAGE

    own = selfwiki.find_root(getattr(settings, "self_wiki_dir", None))
    rules = (own / "wiki" / f"{RULES_PAGE}.md") if own else None
    return (f"# Research brief for {slug} (the same one SOPHIE gets)\n"
            f"The rules and page templates: {rules if rules and rules.is_file() else f'`{RULES_PAGE}` in SOPHIE’s own wiki (not found on this machine: set SOPHIE_SELF_WIKI_DIR)'}. "
            "Where it names a SOPHIE tool, use: project_update(step=n) → `sophie research step`, project_research_save → `sophie research save`, "
            "project_update(area/state/outcome/monitors) → `sophie research update`, project_progress → `sophie research progress`, "
            "`/project check` → `sophie research check`. Never write the research pages or project.json by hand: the step gates and the "
            "recorded stop-or-go rule only hold through these commands.\n\n")


def main(argv) -> int:
    from sophie_code.config import Settings, init_home, resolve_home

    init_home(resolve_home())
    code, out = run(argv, Settings(), Path.cwd())
    print(out)
    return code
