"""Markdown for /project: the list of projects and one project's card. No UI imports."""

from __future__ import annotations

from pathlib import Path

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


def project_runs(home: Path, slug: str, limit: int = 500) -> list[dict]:
    """The project's quant runs, newest first; [] without the quant extra or any runs."""
    if not (Path(home) / "quant" / "runs.sqlite").is_file():
        return []
    try:
        from sophie_code.quant.home import QuantHome
        from sophie_code.quant.store import RunStore

        qh = QuantHome(root=Path(home) / "quant", data_dir=Path(home), qlib_python=Path(home))
        return RunStore(qh).list(project=slug, limit=limit)
    except ImportError:
        return []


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


def listed(store: ProjectStore, archived: bool = False) -> tuple[list[Project], int]:
    """The projects /project lists, in its numbering order (newest update first), and how many
    archived ones it hides."""
    everything = store.list()
    projects = everything if archived else [p for p in everything if not p.archived]
    return projects, len(everything) - len(projects)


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
    rows = []
    for p in projects:
        entries = store.progress(p.slug)
        mark = ("  ◀ open" if p.slug == active else "") + (" (archived)" if p.archived else "")
        latest = f" — {clip(entries[-1].summary, 60)}" if entries else ""
        rows.append(f"{p.name}{mark} · {p.updated[5:16].replace('T', ' ')} · {len(p.threads)} threads · "
                    f"{len(project_runs(store.root.parent, p.slug))} runs{latest}")
    foot = "type a number to open · /project delete <n> · /project status · /project off · /project viewer"
    if hidden:
        foot = f"{hidden} archived hidden (/project list all) · " + foot
    return numbered(rows, foot)


def card_markdown(store: ProjectStore, p: Project, checkpointer=None, created: bool = False) -> str:
    entries = store.progress(p.slug)
    head = f"**Project {p.name}** {'created' if created else 'opened'} · folder `{p.folder or '?'}`"
    lines = [head]
    if p.description:
        lines.append(p.description)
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
    runs = project_runs(store.root.parent, p.slug)
    if runs:
        lines.append(f"\nBacktest runs: {len(runs)} (latest `{runs[0]['run_id']}` {runs[0]['spec'].get('name', '')})")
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


def projects_payload(home: Path) -> dict:
    store = ProjectStore(home)
    out = []
    for p in store.list():
        if p.archived:
            continue
        entries = store.progress(p.slug)
        out.append({"slug": p.slug, "name": p.name, "updated": p.updated, "description": p.description,
                    "latest": entries[-1].summary if entries else "", "entries": len(entries),
                    "threads": len(p.threads), "runs": len(project_runs(home, p.slug))})
    return {"projects": out}


def project_payload(home: Path, slug: str, wiki=None) -> dict | None:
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
    for r in project_runs(home, slug):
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
    from sophie_code.projects.research import research_pages

    research = [{"path": r.path, "title": r.title, "summary": r.summary, "date": str(r.raw_frontmatter.get("date") or ""),
                 "body": r.body} for r in research_pages(wiki, slug)]
    return {**asdict(p), "threads": threads, "project_skills": own, "progress": entries, "runs": runs, "bundle": bundle,
            "notebooklm_files": nlm_files, "research": research, "has_wiki": wiki is not None}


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
