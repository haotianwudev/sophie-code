"""Bring the library made by hand (before this plugin) under it, once: read-then-write, backup first.

- every paper page gets its paper_* fields from what the page already says (authors, year, link, PDF,
  the old Relevance label, the review table's rationale); the body is not touched;
- the old backlog (Markdown tables, ~1,200 rows) goes into the candidates table;
- each field's review page is rewritten from the index.
Running it again changes nothing that is already set (it never overwrites a paper_* field).
"""

from __future__ import annotations

import re
import tarfile
from datetime import datetime
from pathlib import Path

from sophie_paper_research import pages as tpl
from sophie_paper_research.library import Library, is_paper_page, from_page, review_page

_LINK = re.compile(r"\[\[([^|\]]+)\|?[^\]]*\]\]")


def old_rationale(store) -> dict[str, str]:
    """{page path: rationale} from the hand-made review tables (column 3 of each row)."""
    out = {}
    for page in store.load_pages().values():
        if not page.path.startswith("synthesis/") or "paper-review" not in page.path:
            continue
        for line in page.body.splitlines():
            m = _LINK.search(line)
            if not (line.startswith("|") and m):
                continue
            cells = [c.strip() for c in _LINK.sub("LINK", line).strip().strip("|").split("|")]
            if len(cells) >= 3 and cells[2] and not cells[2].startswith("—"):
                out[m.group(1).strip()] = cells[2]
    return out


def parse_candidates(text: str) -> list[dict]:
    """Rows of the old backlog tables: Title | Authors / Year | Why | Tags | Surfaced by | Doc ID | Status.
    Titles may hold `|`: the extra cells are joined back into the title."""
    rows = []
    for line in text.splitlines():
        if not line.startswith("|") or set(line) <= set("|-: ") or line.lower().startswith("| title"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) > 7:
            cells = [" | ".join(cells[: len(cells) - 6])] + cells[len(cells) - 6:]
        cells += [""] * (7 - len(cells))
        title, who, why, tags, by, _doc, status = cells[:7]
        year = re.search(r"\b(19|20)\d{2}\b", who)
        rows.append({"title": title.strip("* "), "authors": re.sub(r"\(?\b(19|20)\d{2}\b\)?", "", who).strip(" ,"),
                     "year": year.group(0) if year else "", "why": why, "tags": tags, "surfaced_by": by,
                     "status": "open" if not status or status.lower() in ("open", "todo", "to fetch", "") else status.lower()})
    return [r for r in rows if r["title"]]


def backup_wiki(lib: Library) -> Path:
    dest = lib.home / "papers" / "history" / f"wiki-before-migrate-{datetime.now():%Y%m%d-%H%M%S}.tgz"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(dest, "w:gz") as tar:
        tar.add(lib.store.wiki_dir, arcname="wiki")
    return dest


def migrate(lib: Library, candidates_dir: Path | None = None, dry_run: bool = False) -> dict:
    store = lib.store
    report = {"pages": 0, "fields_set": 0, "candidates_added": 0, "candidates_seen": 0, "reviews": [], "backup": ""}
    rationale = old_rationale(store)
    todo = []
    for page in store.load_pages().values():
        if not is_paper_page(page):
            continue
        p, have = from_page(page, lib.root), page.raw_frontmatter
        want = {"paper_status": p.status, "paper_authors": p.authors, "paper_year": p.year, "paper_link": p.link,
                "paper_pdf": p.pdf, "paper_relevance": p.relevance, "paper_note": rationale.get(page.path, "")}
        new = {k: v for k, v in want.items() if v and not have.get(k)}
        report["pages"] += 1
        if new:
            todo.append((page.path, new))
            report["fields_set"] += len(new)
    if dry_run:
        return report
    if todo:
        report["backup"] = str(backup_wiki(lib))
    for path, new in todo:
        store.set_fields(path, new, batch=True)
    folder = candidates_dir if candidates_dir and candidates_dir.is_dir() else None
    for f in sorted(folder.glob("*.md")) if folder else []:
        for row in parse_candidates(f.read_text(encoding="utf-8", errors="replace")):
            report["candidates_seen"] += 1
            report["candidates_added"] += lib.index.add_candidate(topic=f.stem, **row)
    papers = lib.sync()
    for area in sorted({p.area for p in papers if p.path}):
        report["reviews"].append(write_review(lib, area, papers, batch=True))
    store.write_index()
    store.append_log("update", f"paper research plugin: {report['pages']} paper pages took paper_* fields "
                               f"({report['fields_set']} set), review pages rewritten from the index")
    return report


def write_review(lib: Library, area: str, papers=None, batch: bool = False) -> str:
    papers = [p for p in (papers or lib.papers()) if p.area == area and p.path]
    path = review_page(area)
    existing = lib.store.get_page(path)
    title = existing.title if existing else f"{area} papers: ranked"
    lib.backup(path)
    lib.store.write_page(path=path, title=title, body=tpl.review_body(area, papers), page_type="synthesis",
                         summary=f"Every {area} paper in the library, ranked by score, with its stage.",
                         labels=["Research Paper"], topics=["paper review", area],
                         related=[p.path for p in papers][:60], log_action="update",
                         log_note=f"Rewrote {path} from the paper index", batch=batch)
    return path
