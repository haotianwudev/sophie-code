"""Markdown for /project: the list of projects and one project's card. No UI imports."""

from __future__ import annotations

from pathlib import Path

from sophie_code.projects import steps
from sophie_code.projects.store import Project, ProjectStore


def thread_title(checkpointer, tid: str) -> str:
    if checkpointer is None:
        return ""
    from sophie_code.core import titles

    try:
        hit = titles.get(checkpointer, tid)
    except Exception:  # noqa: BLE001 - a title is decoration
        return ""
    return hit[0] if hit else ""


def _runs(home: Path):
    try:
        from sophie_code.quant.store import RunStore
    except ImportError:
        return None
    return RunStore.open(home)


def project_runs(home: Path, slug: str, limit: int = 500) -> list[dict]:
    """The project's quant runs, newest first; [] without the quant extra or any runs."""
    store = _runs(home)
    return store.list(project=slug, limit=limit) if store else []


def run_counts(home: Path) -> dict[str, int]:
    store = _runs(home)
    return store.counts() if store else {}


def next_steps(body: str) -> list[str]:
    """The bullet lines under **Next** in a progress entry."""
    out, inside = [], False
    for line in body.splitlines():
        if line.strip().startswith("**"):
            inside = line.strip() == "**Next**"
            continue
        if inside and line.strip().startswith("- "):
            out.append(line.strip()[2:])
    return out


def state(p: Project) -> str:
    return p.state + (f", step {p.step} of {len(steps.STEPS)}" if p.step and p.state == "active" else "")


def area(p: Project) -> str:
    return p.kind.replace("-", " ").capitalize() or "General"


def by_area(projects: list[Project]) -> list[Project]:
    """Research areas by name, ordinary projects last; inside an area the open ones first, then the newest."""
    return sorted(sorted(projects, key=lambda p: p.updated, reverse=True), key=lambda p: (not p.kind, p.kind, p.state == "closed"))


def listed(store: ProjectStore, archived: bool = False) -> tuple[list[Project], int]:
    """The projects /project lists, in its numbering order (by_area), and how many archived ones it hides."""
    everything = store.list()
    projects = everything if archived else [p for p in everything if not p.archived]
    return by_area(projects), len(everything) - len(projects)


def list_text(store: ProjectStore, active: str | None = None, archived: bool = False,
              projects: list[Project] | None = None, hidden: int | None = None) -> str:
    """The /project list: one plain line per project (ui/commands.py numbered); markdown only when empty."""
    from sophie_code.core.text import clip, numbered

    if projects is None:
        projects, hidden = listed(store, archived)
    hidden = hidden or 0
    if not projects:
        return ("No projects yet. `/project <name>` creates one in the current folder."
                + (f" ({hidden} archived: `/project list all`)" if hidden else ""))
    rows, counts = [], run_counts(store.root.parent)
    for p in projects:
        entries = store.progress(p.slug)
        mark = ("  ◀ open" if p.slug == active else "") + (" (archived)" if p.archived else "")
        latest = p.outcome or (entries[-1].summary if entries else "")
        latest = f" — {clip(latest, 60)}" if latest else ""
        rows.append(f"{area(p) + ': ' if p.kind else ''}{p.name}{mark}{' · ' + state(p) if p.kind else ''} · {p.updated[5:16].replace('T', ' ')} · {len(p.threads)} threads · "
                    f"{counts.get(p.slug, 0)} runs{latest}")
    foot = "type a number to open · /project delete <n> · /project status · /project check · /project off · /project viewer"
    if hidden:
        foot = f"{hidden} archived hidden (/project list all) · " + foot
    return numbered(rows, foot)


def card_markdown(store: ProjectStore, p: Project, checkpointer=None, created: bool = False) -> str:
    entries = store.progress(p.slug)
    head = f"**Project {p.name}** {'created' if created else 'opened'} · folder `{p.folder or '?'}`"
    lines = [head]
    if p.description:
        lines.append(p.description)
    if p.kind:
        lines.append(f"Area: {area(p)} · {state(p)}" + (f" · {p.outcome}" if p.outcome else ""))
    lines.append(f"Default skills: {', '.join(f'`{s}`' for s in p.skills) or 'none yet'}")
    if entries:
        last = entries[-1]
        lines += ["", f"**Latest progress** ({last.when}): {last.summary}"]
        steps = next_steps(last.body)
        if steps:
            lines += ["Next:"] + [f"{i}. {s}" for i, s in enumerate(steps, 1)]
    else:
        lines += ["", "No progress saved yet. SOPHIE saves it as you work (or say “save progress”, `/project save`)."]
    if p.threads:
        lines += ["", f"Conversations ({len(p.threads)}, newest first):"]
        for t in reversed(p.threads[-5:]):
            title = thread_title(checkpointer, t["id"]) or "untitled"
            lines.append(f"- {title} · `{t['id']}` · {t['last'][:16].replace('T', ' ')}")
    runs = project_runs(store.root.parent, p.slug, limit=1)
    if runs:
        lines.append(f"\nBacktest runs: {run_counts(store.root.parent).get(p.slug, 0)} (latest `{runs[0]['run_id']}` {runs[0]['spec'].get('name', '')})")
    lines.append("\nThis is a new conversation in the project; say “continue” to pick up the next step, "
                 "`/project resume` to reopen the last conversation.")
    return "\n".join(lines)


# ---- data for the viewer's Projects tab --------------------------------------------------------

def _titles(home: Path, ids: list[str]) -> dict[str, str]:
    """Conversation titles straight from threads.sqlite, read-only (the viewer has no checkpointer)."""
    db = Path(home) / "threads.sqlite"
    if not ids or not db.is_file():
        return {}
    from sophie_code.tools.sql import connect_ro

    try:
        conn = connect_ro(db)
        try:
            marks = ",".join("?" * len(ids))
            rows = conn.execute(f"SELECT thread_id, title FROM sophie_titles WHERE thread_id IN ({marks})", ids)
            return {r[0]: r[1] for r in rows}
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - no titles table yet
        return {}


def _row(p: Project, pages: list[dict], tabs) -> dict:
    """What every page of the viewer needs to know about a project."""
    tab = next((t for t in tabs if t.kind and t.kind == p.kind), None)
    return {"slug": p.slug, "name": p.name, "kind": p.kind, "area": area(p), "state": p.state, "step": p.step, "steps": len(steps.STEPS), "outcome": p.outcome,
            "description": p.description, "updated": p.updated, "monitors": p.monitors, "views": p.views, "pages": pages,
            "tab": {"name": tab.name, "path": tab.path} if tab else None}


def projects_payload(home: Path, stores: dict | None = None, tabs=(), card_ids=None) -> dict:
    """Every project that is not archived, by area, with its wiki pages, and what is not connected (projects/check.py)."""
    from sophie_code.projects.check import problems
    from sophie_code.projects.research import pages_by_project

    store, counts, pages = ProjectStore(home), run_counts(home), pages_by_project(stores or {})
    out = []
    for p in listed(store)[0]:
        entries = store.progress(p.slug)
        out.append({**_row(p, pages.get(p.slug, []), tabs), "latest": entries[-1].summary if entries else "", "entries": len(entries),
                    "threads": len(p.threads), "runs": counts.get(p.slug, 0)})
    return {"projects": out, "problems": problems(home, pages, {t.kind for t in tabs if t.kind}, card_ids,
                                                  not stores or stores.get("") is not None)}


# Sections the core adds to a project's page: (project, its wiki pages, SOPHIE_HOME) -> section, list of sections, or None.
# A plugin adds its own with ViewerTab.sections. The format is in extensions/viewer.py (sections); neither needs page code.
SECTIONS = [steps.studies_section, steps.section, steps.earlier_sections]


def project_sections(home: Path, p: Project, pages: list[dict], tab) -> list[dict]:
    out = []
    for make in SECTIONS:
        got = make(p, pages, home)
        if isinstance(got, list):
            out.extend(got)
        elif got:
            out.append(got)
    if tab is not None and tab.sections:
        try:
            out += tab.sections(home, p.slug)
        except Exception as exc:  # noqa: BLE001 - a plugin's error must not take the project's page down
            out.append({"id": "sections-error", "title": f"The {tab.name} plugin's sections", "kind": "error", "text": f"{type(exc).__name__}: {exc}"})
    return out


RUNS_SHOWN = 40  # newest runs on a project's page; the Runs tab has them all


def project_payload(home: Path, slug: str, stores: dict | None = None, tabs=()) -> dict | None:
    store = ProjectStore(home)
    p = store.get(slug)
    if p is None:
        return None
    from dataclasses import asdict

    skills_dir = store.skills_dir(slug)
    own = sorted(d.name for d in skills_dir.iterdir() if (d / "SKILL.md").is_file()) if skills_dir.is_dir() else []
    titles_by_id = _titles(home, [t["id"] for t in p.threads])
    threads = [{**t, "title": titles_by_id.get(t["id"], "")} for t in reversed(p.threads)]
    runs = []
    for r in project_runs(home, slug, limit=RUNS_SHOWN):
        m = r["metrics"]
        ts_path = Path(home) / "quant" / "runs" / r["run_id"] / "tearsheet.html"
        runs.append({"id": r["run_id"], "name": r["spec"].get("name", ""), "engine": r["engine"], "data": r["data"],
                     "created": r["created"], "start": m.get("start"), "end": m.get("end"),
                     "sharpe": m.get("sharpe"), "total_return": m.get("total_return"), "trades": m.get("trades"),
                     "oos": "out_of_sample" in m, "warnings": len(r["warnings"]),
                     "has_tearsheet": ts_path.is_file()})
    from sophie_code.projects.bundle import bundle_status

    bundle = bundle_status(home, slug)
    if bundle is not None:
        with open(bundle["path"], encoding="utf-8", errors="replace") as fh:
            bundle["preview"] = fh.read(4000)  # the preview only, not the whole file
    nlm_dir = store.notebooklm_dir(slug)
    nlm_files = [{"path": f.relative_to(nlm_dir).as_posix(), "bytes": f.stat().st_size,
                  "kind": f.parent.name, "notebook": f.parent.parent.name}
                 for f in sorted(nlm_dir.rglob("*")) if f.is_file()] if nlm_dir.is_dir() else []
    entries = [{"when": e.when, "summary": e.summary, "body": e.body} for e in reversed(store.progress(slug))]
    from sophie_code.projects.research import pages_by_project

    row = _row(p, pages_by_project(stores or {}, slug).get(slug, []), tabs)
    tab = next((t for t in tabs if t.kind and t.kind == p.kind), None)
    try:
        studies, error = tab.studies(home, slug) if tab and tab.studies else [], ""
    except Exception as exc:  # noqa: BLE001 - a plugin's error must not take the project's page down
        studies, error = [], f"{type(exc).__name__}: {exc}"
    return {**asdict(p), **row, "threads": threads, "project_skills": own, "progress": entries, "runs": runs, "bundle": bundle,
            "runs_total": run_counts(home).get(slug, 0), "studies": studies, "studies_error": error,
            "sections": project_sections(home, p, row["pages"], tab),
            "notebooklm_files": nlm_files, "has_wiki": any((stores or {}).values())}


def thread_payload(home: Path, slug: str, thread_id: str) -> dict | None:
    """One of the project's conversations as the user saw it (core/transcript.py); None when the
    conversation does not belong to the project (the viewer never reads other threads)."""
    store = ProjectStore(home)
    p = store.get(slug)
    if p is None or thread_id not in {t["id"] for t in p.threads}:
        return None
    from sophie_code.core import transcript

    title = _titles(home, [thread_id]).get(thread_id, "")
    return {"id": thread_id, "title": title, "events": transcript.read(Path(home) / "threads.sqlite", thread_id)}
