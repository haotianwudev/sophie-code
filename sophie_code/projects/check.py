"""Is every research project connected? A research project (one with an area, `kind`) says what came out of it, has its
pages in a wiki (those its research step asks for: projects/steps.py), and names its strategies on the Monitor tab; every strategy there and every
stored run belongs to a project. Shown by `/project check` and on the viewer's Projects page. Read-only.

    problems(home, by_project, kinds, card_ids)   [{"project", "problem", "fix"}, ...], [] when all is connected
"""

from __future__ import annotations

from pathlib import Path

from sophie_code.projects import steps
from sophie_code.projects.research import METHODS_SECTIONS, PAPERS_SECTION
from sophie_code.projects.store import ProjectStore


def project_gaps(p, pages: list[dict], kinds=None, card_ids=None, has_wiki: bool = True) -> list[tuple[str, str]]:
    """What one research project still lacks: [(problem, how to fix it), ...]."""
    out, roles = [], {x["role"] for x in pages}
    if kinds is not None and p.kind not in kinds:
        out.append((f"no viewer tab shows the area {p.kind!r}", "correct its area, or install the plugin with that tab"))
    if p.state != "active" and not p.outcome:
        out.append(("it does not say what came out", "project_update(outcome=...), one line"))
    if not has_wiki:  # no page can be written: say that once, not page by page
        out.append(("there is no wiki to keep its pages in", "set SOPHIE_WIKI_DIR in SOPHIE's .env"))
    elif p.step:  # what the finished steps should have left; the current one is still being worked on, unless the project ended there
        out += steps.unmet(pages, p.step + (p.state != "active" and steps.STUDY_STEP <= p.step < len(steps.STEPS)), p.study)
        for n, rec in steps.open_studies(p).items():  # a study waiting beside the one in focus: what its finished steps left
            out += [(f"study {n}: {a}", f"{b} (project_update(study={n}) first)") for a, b in steps.unmet(pages, rec["step"], n)]
    elif p.state != "closed" and p.created[:10] >= steps.HELD_FROM:
        out.append(("its research is not held to the ten steps, so no step has to show its result", "project_update(step=1), then on to the step it is at"))
    early = not has_wiki or p.step and p.state == "active"  # the two pages come with their steps
    stopped = p.step and p.step < steps.STUDY_STEP and p.state == "closed"  # nothing was run: no technical record to ask for
    if "conclusions" not in roles and not early:
        out.append(("no conclusions page in the wiki", "project_research_save(topic='conclusions')"))
    said = [x for x in pages if x["role"] == "conclusions"]
    if p.state == "closed" and p.step and said and all(x["missing"] for x in said):  # the user's call, 2026-12-30
        out.append(("its conclusions do not say why the result differs from the papers", f"add '## {PAPERS_SECTION}' to {said[0]['path']}: "
                    "what the papers report, what we found, and why they differ (stocks, years, costs, long-short or buy-only, data)"))
    if "methods" not in roles and not early and not stopped:
        out.append(("no methods page in the wiki", "project_research_save(topic='methods') with the sections " + ", ".join(METHODS_SECTIONS)))
    for x in pages:
        if x["role"] == "methods" and x["missing"] and not early and not stopped:
            out.append((f"its methods page lacks: {', '.join(x['missing'])}", f"add the sections to {x['path']}"))
    if card_ids is not None:
        out += [(f"its strategy {m!r} is not on the Monitor tab", "correct the project's monitors") for m in p.monitors if m not in card_ids]
        if p.state == "paper" and not p.monitors:
            out.append(("it is followed forward but names no strategy on the Monitor tab", "project_update(monitors=[...])"))
    return list(dict.fromkeys(out))


def problems(home: Path, by_project: dict[str, list[dict]], kinds=None, card_ids=None, has_wiki: bool = True) -> list[dict]:
    """`by_project`: research.pages_by_project. `kinds`: the areas that have a viewer tab; `card_ids`: the Monitor tab's
    strategies (None for either: not known here, not checked)."""
    projects = ProjectStore(home).list()
    live = [p for p in projects if not p.archived]
    out = [{"project": p.slug, "problem": a, "fix": b} for p in live if p.kind for a, b in project_gaps(p, by_project.get(p.slug, []), kinds, card_ids, has_wiki)]
    claimed = {m for p in live for m in p.monitors}
    out += [{"project": "", "problem": f"the strategy {c!r} on the Monitor tab belongs to no project", "fix": "add it to its project's monitors"}
            for c in card_ids or [] if c not in claimed]
    known = {p.slug for p in projects}
    out += [{"project": "", "problem": f"{len(pages)} wiki page(s) name the project {slug!r}, which does not exist", "fix": f"correct `project:` on {pages[0]['path']}"}
            for slug, pages in by_project.items() if slug not in known]
    try:
        from sophie_code.quant.store import RunStore

        store = RunStore.open(home)
        loose = store.loose() if store else []
    except ImportError:
        loose = []
    if loose:
        some = ", ".join(loose[:5]) + (", …" if len(loose) > 5 else "")
        out.append({"project": "", "problem": f"{len(loose)} stored run(s) belong to no project: {some}",
                    "fix": "/quant tag <project> <run id> ..., and run research with its project open"})
    return out


def check_home(settings, cwd) -> list[dict]:
    """The check as SOPHIE runs it: both wikis, the installed viewer tabs and the Monitor file."""
    from sophie_code.extensions import monitor
    from sophie_code.extensions.viewer import viewer_tabs
    from sophie_code.projects.research import pages_by_project, wikis

    stores = wikis(settings, cwd)
    return problems(settings.home, pages_by_project(stores), {t.kind for t in viewer_tabs() if t.kind}, monitor.card_ids(), stores[""] is not None)


def text(found: list[dict]) -> str:
    if not found:
        return "Every research project is connected: its result, its wiki pages, its followed strategies and its runs."
    return f"{len(found)} thing(s) to connect:\n" + "\n".join(f"- {'**' + f['project'] + '**: ' if f['project'] else ''}{f['problem']} → {f['fix']}" for f in found)
