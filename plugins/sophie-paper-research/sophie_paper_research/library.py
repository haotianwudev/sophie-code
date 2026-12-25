"""The paper library: each paper is a `source` page in the wiki, its state kept in flat `paper_*` frontmatter
keys (the page is the truth), mirrored into a SQLite index with history (`SOPHIE_HOME/papers/papers.sqlite`).

    page   wiki/<field>/<slug>.md      paper_status, paper_score, paper_scores, paper_runs, ...
    pdf    raw/papers/<folder>/<slug>.pdf   (raw/ is append-only: added, never changed)
    index  papers        one row per paper, rebuilt from the pages by sync() (plus PDFs with no page yet)
           events        every status change, score and test: the progress trail
           scores        score history
           tests         backtest runs that test a paper's claim
           candidates    papers worth getting (the backlog), with their own status
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# The stages a paper goes through, in order. A paper never moves back by itself (a re-save keeps "tested").
STAGES = ("candidate", "fetched", "read", "summarized", "scored", "tested", "verdict")
# Where a field's PDFs go under raw/papers/ (the option-writing set predates the per-field layout).
PDF_FOLDERS = {"options-vol": "option-writing", "factor-investing": "portfolio-optimization"}
# The ranking page for a field (one table, written by code from the index).
REVIEW_PAGES = {"options-vol": "synthesis/option-writing-paper-review"}
PAPER_LABEL = "Research Paper"

_LOCK = threading.Lock()


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def slugify(text: str, limit: int = 80) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:limit].rstrip("-")


def stage_index(status: str) -> int:
    return STAGES.index(status) if status in STAGES else 0


def later(a: str, b: str) -> str:
    """The further of two stages: saving a summary again must not move a tested paper back."""
    return a if stage_index(a) >= stage_index(b) else b


def pdf_folder(area: str) -> str:
    return PDF_FOLDERS.get(area, area)


def review_page(area: str) -> str:
    return REVIEW_PAGES.get(area, f"synthesis/{area}-paper-review")


@dataclass
class Paper:
    slug: str
    path: str | None              # wiki path "<field>/<slug>", None while there is no page yet
    title: str
    area: str
    status: str = "candidate"
    authors: str = ""
    year: str = ""
    venue: str = ""
    link: str = ""
    doi: str = ""
    pdf: str = ""                 # wiki-relative "raw/papers/..." when the file exists
    score: int | None = None
    scores: dict = field(default_factory=dict)
    relevance: str = ""           # High / Medium / Low (from the score or the old label)
    claim: str = ""
    note: str = ""
    runs: list = field(default_factory=list)
    verdict: str = ""
    holds: str = ""               # yes / partly / no
    summary: str = ""
    updated: str = ""

    def row(self) -> dict:
        return {k: getattr(self, k) for k in ("slug", "path", "title", "area", "status", "authors", "year", "venue",
                                             "link", "doi", "pdf", "score", "relevance", "claim", "note", "verdict",
                                             "holds", "summary", "updated")} | {
            "scores": self.scores, "runs": self.runs}


def _int(v) -> int | None:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _scores(v) -> dict:
    """paper_scores is a flat list like ["relevance 5", "evidence 4"] (the wiki's frontmatter has no maps)."""
    out = {}
    for item in v if isinstance(v, list) else []:
        name, _, num = str(item).rpartition(" ")
        if name and num.isdigit():
            out[name] = int(num)
    return out


def _header(body: str, name: str) -> str:
    m = re.search(rf"^\s*[-*]\s*\*\*{name}:\*\*\s*(.+?)\s*$", body, re.M | re.I)
    return m.group(1).strip() if m else ""


def is_paper_page(page) -> bool:
    meta = page.raw_frontmatter
    return bool(meta.get("paper_status")) or (
        page.page_type == "source" and (PAPER_LABEL in page.labels or any("raw/papers/" in s for s in page.sources)))


def from_page(page, root: Path) -> Paper:
    """A Paper from its wiki page: paper_* keys first, else what the old hand-written pages carry."""
    m, body = page.raw_frontmatter, page.body
    slug = page.path.rsplit("/", 1)[-1]
    pdf = str(m.get("paper_pdf") or next((s for s in page.sources if s.startswith("raw/papers/")), ""))
    if pdf and not (root / pdf).is_file():
        pdf = ""
    relevance = str(m.get("paper_relevance") or next(
        (lbl.split(":", 1)[1].strip() for lbl in page.labels if lbl.lower().startswith("relevance:")), ""))
    year_text = str(m.get("paper_year") or _header(body, "Year"))
    year = re.search(r"\b(19|20)\d{2}\b", year_text)
    return Paper(
        slug=slug, path=page.path, title=page.title, area=page.category,
        status=str(m.get("paper_status") or "summarized"),
        authors=str(m.get("paper_authors") or _header(body, "Authors")),
        year=year.group(0) if year else "",
        venue=str(m.get("paper_venue") or ""),
        link=str(m.get("paper_link") or re.sub(r"^\[.*?\]\((.+?)\)$", r"\1", _header(body, "Link"))),
        doi=str(m.get("paper_doi") or ""),
        pdf=pdf, score=_int(m.get("paper_score")), scores=_scores(m.get("paper_scores")),
        relevance=relevance, claim=str(m.get("paper_claim") or ""), note=str(m.get("paper_note") or ""),
        runs=[str(r) for r in (m.get("paper_runs") or []) if str(r).strip()] if isinstance(m.get("paper_runs"), list) else [],
        verdict=str(m.get("paper_verdict") or ""), holds=str(m.get("paper_holds") or ""),
        summary=page.summary, updated=str(m.get("date") or ""))


class PaperIndex:
    """The SQLite side: an index of the pages (rebuilt by sync), plus history and the candidates backlog."""

    def __init__(self, home: Path):
        self.dir = Path(home) / "papers"
        self.db = self.dir / "papers.sqlite"
        self.dir.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as conn, conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS papers (slug TEXT PRIMARY KEY, path TEXT, area TEXT, status TEXT,
                score INTEGER, year TEXT, title TEXT, data TEXT, synced TEXT);
            CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, slug TEXT, ts TEXT, kind TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS scores (slug TEXT, ts TEXT, total INTEGER, criteria TEXT, why TEXT);
            CREATE TABLE IF NOT EXISTS tests (slug TEXT, run_id TEXT, name TEXT, claim TEXT, ts TEXT,
                PRIMARY KEY (slug, run_id));
            CREATE TABLE IF NOT EXISTS candidates (id INTEGER PRIMARY KEY, key TEXT UNIQUE, title TEXT, authors TEXT,
                year TEXT, why TEXT, tags TEXT, topic TEXT, surfaced_by TEXT, status TEXT DEFAULT 'open',
                slug TEXT, added TEXT);
            CREATE INDEX IF NOT EXISTS events_slug ON events(slug);
            CREATE INDEX IF NOT EXISTS cand_topic ON candidates(topic, status);
            """)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    # ---- the index
    def replace_all(self, papers: list[Paper]) -> None:
        with _LOCK, closing(self._conn()) as conn, conn:
            conn.execute("DELETE FROM papers")
            conn.executemany("INSERT INTO papers VALUES (?,?,?,?,?,?,?,?,?)", [
                (p.slug, p.path, p.area, p.status, p.score, p.year, p.title, json.dumps(p.row()), now())
                for p in papers])

    def all(self) -> list[dict]:
        with closing(self._conn()) as conn:
            return [json.loads(r["data"]) for r in conn.execute("SELECT data FROM papers ORDER BY area, title")]

    # ---- history
    def event(self, slug: str, kind: str, detail: str = "") -> None:
        with _LOCK, closing(self._conn()) as conn, conn:
            conn.execute("INSERT INTO events (slug, ts, kind, detail) VALUES (?,?,?,?)", (slug, now(), kind, detail))

    def events(self, slug: str | None = None, limit: int = 30) -> list[dict]:
        q, args = "SELECT slug, ts, kind, detail FROM events", []
        if slug:
            q, args = q + " WHERE slug = ?", [slug]
        with closing(self._conn()) as conn:
            return [dict(r) for r in conn.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit))]

    def add_score(self, slug: str, total: int, criteria: dict, why: dict) -> None:
        with _LOCK, closing(self._conn()) as conn, conn:
            conn.execute("INSERT INTO scores VALUES (?,?,?,?,?)", (slug, now(), total, json.dumps(criteria), json.dumps(why)))

    def score_history(self, slug: str) -> list[dict]:
        with closing(self._conn()) as conn:
            return [dict(r) | {"criteria": json.loads(r["criteria"]), "why": json.loads(r["why"])}
                    for r in conn.execute("SELECT * FROM scores WHERE slug = ? ORDER BY ts", (slug,))]

    def add_test(self, slug: str, run_id: str, name: str, claim: str) -> None:
        with _LOCK, closing(self._conn()) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO tests VALUES (?,?,?,?,?)", (slug, run_id, name, claim, now()))

    def tests(self, slug: str) -> list[dict]:
        with closing(self._conn()) as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM tests WHERE slug = ? ORDER BY ts", (slug,))]

    # ---- the backlog
    @staticmethod
    def key(title: str) -> str:
        return slugify(title, 120)

    def add_candidate(self, title: str, authors: str = "", year: str = "", why: str = "", tags: str = "",
                      topic: str = "", surfaced_by: str = "", status: str = "open") -> bool:
        """False when a candidate with the same title is already there."""
        key = self.key(title)
        if not key:
            return False
        with _LOCK, closing(self._conn()) as conn, conn:
            cur = conn.execute("INSERT OR IGNORE INTO candidates (key, title, authors, year, why, tags, topic, surfaced_by,"
                               " status, added) VALUES (?,?,?,?,?,?,?,?,?,?)",
                               (key, title.strip(), authors, year, why, tags, topic, surfaced_by, status, now()))
            return cur.rowcount == 1

    def candidates(self, query: str = "", topic: str = "", status: str = "open", limit: int = 20) -> list[dict]:
        q, args = "SELECT * FROM candidates WHERE 1=1", []
        if status:
            q += " AND status = ?"; args.append(status)
        if topic:
            q += " AND topic = ?"; args.append(topic)
        for term in query.lower().split():
            q += " AND (lower(title) LIKE ? OR lower(authors) LIKE ? OR lower(why) LIKE ? OR lower(tags) LIKE ?)"
            args += [f"%{term}%"] * 4
        with closing(self._conn()) as conn:
            return [dict(r) for r in conn.execute(q + " ORDER BY id LIMIT ?", (*args, limit))]

    def candidate_topics(self) -> dict[str, int]:
        with closing(self._conn()) as conn:
            return {r[0] or "other": r[1] for r in conn.execute(
                "SELECT topic, count(*) FROM candidates WHERE status = 'open' GROUP BY topic ORDER BY 2 DESC")}

    def set_candidate(self, cid: int, status: str, slug: str = "") -> bool:
        with _LOCK, closing(self._conn()) as conn, conn:
            return conn.execute("UPDATE candidates SET status = ?, slug = COALESCE(NULLIF(?, ''), slug) WHERE id = ?",
                                (status, slug, cid)).rowcount == 1

    def close_candidate_by_title(self, title: str, slug: str) -> None:
        with _LOCK, closing(self._conn()) as conn, conn:
            conn.execute("UPDATE candidates SET status = 'got', slug = ? WHERE key = ?", (slug, self.key(title)))


class Library:
    """Papers = the wiki's paper pages + the PDFs in raw/papers/ that have no page yet."""

    def __init__(self, store, home: Path):
        self.store = store          # sophie_code.extensions.wiki.WikiStore
        self.root = Path(store.root)
        self.index = PaperIndex(home)
        self.home = Path(home)

    def papers(self) -> list[Paper]:
        pages = self.store.load_pages()
        found = [from_page(p, self.root) for p in pages.values() if is_paper_page(p)]
        have = {p.pdf for p in found if p.pdf} | {p.slug for p in found}
        raw = self.root / "raw" / "papers"
        for pdf in sorted(raw.rglob("*.pdf")) if raw.is_dir() else []:
            rel = pdf.relative_to(self.root).as_posix()
            if rel in have or slugify(pdf.stem) in have:
                continue
            folder = pdf.parent.relative_to(raw).as_posix()
            area = next((a for a, f in PDF_FOLDERS.items() if f == folder), folder if folder != "." else "")
            found.append(Paper(slug=slugify(pdf.stem), path=None, title=pdf.stem, area=area or "unsorted",
                               status="fetched", pdf=rel))
        return found

    def sync(self) -> list[Paper]:
        papers = self.papers()
        self.index.replace_all(papers)
        return papers

    def get(self, slug_or_path: str) -> Paper | None:
        want = slug_or_path.strip().removesuffix(".md").rsplit("/", 1)[-1]
        return next((p for p in self.papers() if p.slug == want), None)

    def page_path(self, area: str, slug: str) -> str:
        return f"{area}/{slug}"

    def pdf_target(self, area: str, slug: str) -> Path:
        return self.root / "raw" / "papers" / pdf_folder(area) / f"{slug}.pdf"

    def backup(self, path: str) -> Path | None:
        """A copy of a page before SOPHIE rewrites it (the wiki has no version control of its own)."""
        src = self.store.wiki_dir / f"{path}.md"
        if not src.is_file():
            return None
        dest = self.home / "papers" / "history" / path.replace("/", "__") / f"{datetime.now():%Y%m%d-%H%M%S}.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(src.read_bytes())
        return dest
