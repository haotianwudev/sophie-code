"""A project's research summaries live in the user's wiki, one copy each: the project folder holds none.

A summary (a study's findings, NotebookLM's explanation of the research bundle, a write-up of what was learned)
is a `synthesis` page `synthesis/<project>-<topic>` with `project: <slug>` in its frontmatter. The project's
prompt lists those pages, the Projects tab shows them as the wiki has them (the Wiki tab opens the same file),
and the NotebookLM bundle reads them from there. Paper summaries already work this way: each paper is its own
wiki page (sophie-paper-research), which the Papers tab renders.

    research_pages(store, slug)    the project's pages, newest first
    save_research(store, slug, …)  write one (the project_research_save tool)
    migrate_files(store, slug, …)  move summary files out of a project folder into pages (one-off)
"""

from __future__ import annotations

import re
from pathlib import Path

FIELD = "synthesis"
LABEL = "Project Research"
TOPIC = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def page_path(slug: str, topic: str) -> str:
    return f"{FIELD}/{slug}-{topic}"


def research_pages(store, slug: str) -> list:
    """Wiki pages that belong to project `slug` (frontmatter `project:`), newest first."""
    if store is None:
        return []
    pages = [p for p in store.load_pages().values() if str(p.raw_frontmatter.get("project") or "") == slug]
    return sorted(pages, key=lambda p: (str(p.raw_frontmatter.get("date") or ""), p.path), reverse=True)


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
