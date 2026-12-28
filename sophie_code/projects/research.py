"""A project's research summaries live in the user's wiki, one copy each: the project folder holds none.

A summary (a study's findings, NotebookLM's explanation of the research bundle, a write-up of what was learned)
is a `synthesis` page `synthesis/<project>-<topic>` with `project: <slug>` in its frontmatter. The project's
prompt lists those pages, the Projects tab shows them as the wiki has them (the Wiki tab opens the same file),
and the NotebookLM bundle reads them from there. Paper summaries already work this way: each paper is its own
wiki page (sophie-paper-research), which the Papers tab renders.

A page's name says its role: `...-conclusions` (what we know now), `...-methods` (the technical record: METHODS_SECTIONS),
`...-program`, `...-debates`, a plan, trials. Pages in SOPHIE's own wiki can carry `project:` too (the long plans do).

    research_pages(store, slug)    the project's pages, newest first
    pages_by_project(wikis)        {project: its pages in every wiki, in reading order}, for the viewer and the check
    save_research(store, slug, …)  write one (the project_research_save tool)
    migrate_files(store, slug, …)  move summary files out of a project folder into pages (one-off)
"""

from __future__ import annotations

import re
from pathlib import Path

FIELD = "synthesis"
LABEL = "Project Research"
TOPIC = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ROLES = ("conclusions", "methods", "program", "debates", "plan", "trials")  # reading order; any other page follows
METHODS_SECTIONS = ("Data", "Cleaning", "Signals and models", "Backtest and costs", "Tests", "Code and rerun", "Known limits")


def page_path(slug: str, topic: str) -> str:
    return f"{FIELD}/{slug}-{topic}"


def research_pages(store, slug: str) -> list:
    """Wiki pages that belong to project `slug` (frontmatter `project:`), newest first."""
    if store is None:
        return []
    pages = [p for p in store.load_pages().values() if str(p.raw_frontmatter.get("project") or "") == slug]
    return sorted(pages, key=lambda p: (str(p.raw_frontmatter.get("date") or ""), p.path), reverse=True)


def role(path: str) -> str:
    """What a page is, by the last or the first word of its name: spx-methods, trials-risk-models."""
    words = path.rsplit("/", 1)[-1].split("-")
    return next((w for w in (words[-1], words[0]) if w in ROLES), "")


def label(page: dict, pages: list[dict]) -> str:
    """A page's short name in lists: its role, with the rest of its name when the project has several of that role."""
    if page["role"] and sum(x["role"] == page["role"] for x in pages) == 1:
        return page["role"]
    rest = " ".join(w for w in page["path"].rsplit("/", 1)[-1].split("-") if w != page["role"])
    return f"{page['role']}: {rest}" if page["role"] else rest


def missing_sections(body: str) -> list[str]:
    """The METHODS_SECTIONS a methods page does not have (a heading may say more: "## Data: what we used")."""
    heads = [h.strip().lower() for h in re.findall(r"^##+ +(.+)$", body, re.M)]
    return [s for s in METHODS_SECTIONS if not any(h.startswith(s.lower()) for h in heads)]


def wikis(settings, cwd) -> dict:
    """{"": the user's wiki, "sophie": SOPHIE's own}, None for one this machine does not have."""
    from sophie_code.extensions import selfwiki
    from sophie_code.extensions.wiki import WikiStore, resolve_wiki_root

    user, own = resolve_wiki_root(getattr(settings, "wiki_dir", None), cwd), selfwiki.find_root(getattr(settings, "self_wiki_dir", None))
    return {"": WikiStore(user) if user else None, "sophie": WikiStore(own) if own else None}


def pages_by_project(stores: dict) -> dict[str, list[dict]]:
    """Each project's pages in every wiki of `stores` ({key: store or None}), in reading order, without their text."""
    out: dict[str, list[dict]] = {}
    for key, store in stores.items():
        for p in store.load_pages().values() if store is not None else ():
            slug = str(p.raw_frontmatter.get("project") or "")
            if slug:
                r = role(p.path)
                out.setdefault(slug, []).append({"wiki": key, "path": p.path, "title": p.title, "summary": p.summary, "date": p.date, "role": r,
                                                 "missing": missing_sections(p.body) if r == "methods" else []})
    for pages in out.values():
        pages.sort(key=lambda x: (ROLES.index(x["role"]) if x["role"] else len(ROLES), x["wiki"], x["path"]))
        for x in pages:
            x["label"] = label(x, pages)
    return out


def save_research(store, slug: str, topic: str, title: str, summary: str, body: str,
                  sources: list[str] | None = None, related: list[str] | None = None) -> str:
    """Write (or rewrite) the project's summary page for `topic`; returns its wiki path."""
    topic = topic.strip().lower()
    if not TOPIC.match(topic):
        raise ValueError("topic: lowercase letters, digits and dashes, e.g. rule-studies or notebooklm-explanation")
    if len(body.strip()) < 40:
        raise ValueError("body: the summary itself (Markdown), not a pointer to a file")
    path = page_path(slug, topic)
    known = set(store.load_pages())
    store.write_page(path=path, title=title.strip(), body=body, page_type="synthesis", summary=summary.strip(),
                     labels=[LABEL], topics=[slug], related=[r for r in (related or []) if r in known],
                     sources=sources or None, extra={"project": slug}, log_action="query",
                     log_note=f"research summary for project {slug}: {title.strip()}")
    return path


def migrate_files(store, slug: str, files: dict[str, tuple[str, str, Path]]) -> list[str]:
    """Move summary files into wiki pages: {topic: (title, summary, file)}. Each file is deleted once its page
    is written, so one copy is left. Returns the page paths."""
    done = []
    for topic, (title, summary, f) in files.items():
        body = Path(f).read_text(encoding="utf-8")
        body = re.sub(r"\A# [^\n]*\n+", "", body)  # the page title is the heading
        done.append(save_research(store, slug, topic, title, summary, body))
        Path(f).unlink()
    return done
