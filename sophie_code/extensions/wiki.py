"""LLM Wiki toolkit, as a built-in plugin (following Karpathy's LLM Wiki pattern).

A wiki workspace has this layout:

    <root>/
      AGENTS.md    schema & conventions (auto-loaded by SOPHIE as memory)
      raw/         immutable sources (papers, PDFs, transcripts); read-only
      wiki/        interlinked Markdown pages owned by the agent
      index.md     content-oriented catalog of every page, grouped by category
      log.md       append-only chronological trail: `## [YYYY-MM-DD] action | description`

Activation:
    - explicit: `SOPHIE_WIKI_DIR` in `.env` or environment
    - auto-detect: `<cwd>/wiki/` exists alongside `index.md`, `raw/`, or `log.md`

Read tools need no approval; write tools (`wiki_write_page`, `wiki_rebuild_index`,
`wiki_append_log`) are listed in `Plugin.ask_before` so ask/plan modes confirm them.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from langchain_core.tools import tool

from sophie_code.core.text import clip
from sophie_code.extensions.plugins import Plugin, PluginContext, SlashCommand

WIKI_DIRNAME = "wiki"
RAW_DIRNAME = "raw"
INDEX_FILE = "index.md"
LOG_FILE = "log.md"
SCHEMA_FILE = "SCHEMA.md"
VALID_LOG_ACTIONS = ("init", "ingest", "query", "update", "lint")

_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
_MDLINK_RE = re.compile(r"\[[^\]]*\]\(([^)#\s]+)(?:#[^)]*)?\)")
_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_WORD_RE = re.compile(r"[a-z0-9]+")
_FRONTMATTER_SEP = "---"


@dataclass
class Section:
    heading: str
    level: int
    content: str
    words: int


@dataclass
class Page:
    path: str                  # posix path under wiki/, without .md (e.g. "quant/the-black-swan")
    file: Path
    category: str              # first folder segment, or "general" at wiki root
    title: str
    summary: str
    date: str = ""
    labels: list[str] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    page_field: str = ""
    page_type: str = ""
    body: str = ""
    words: int = 0
    raw_frontmatter: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------- root & parsing

def resolve_wiki_root(wiki_dir: str | Path | None, cwd: Path) -> Path | None:
    """Return the wiki root if configured via SOPHIE_WIKI_DIR or auto-detected in cwd."""
    if wiki_dir:
        p = Path(wiki_dir).expanduser().resolve()
        if p.is_dir():
            return p
        return None
    if (cwd / WIKI_DIRNAME).is_dir() and any(
        (cwd / name).exists() for name in (SCHEMA_FILE, INDEX_FILE, RAW_DIRNAME, LOG_FILE)
    ):
        return cwd.resolve()
    return None


def _parse_scalar(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        return val[1:-1].strip()
    return val


def _parse_inline_list(val: str) -> list[str]:
    inner = val.strip()[1:-1].strip()
    if not inner:
        return []
    out: list[str] = []
    cur: list[str] = []
    quote: str | None = None
    for ch in inner:
        if quote:
            if ch == quote:
                quote = None
            else:
                cur.append(ch)
        elif ch in ('"', "'"):
            quote = ch
        elif ch == ",":
            item = "".join(cur).strip()
            if item:
                out.append(item)
            cur = []
        else:
            cur.append(ch)
    item = "".join(cur).strip()
    if item:
        out.append(item)
    return out


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Minimal YAML frontmatter parser (scalars, inline `[a, b]`, block `- item` lists)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != _FRONTMATTER_SEP:
        return {}, text
    end = -1
    for i in range(1, len(lines)):
        if lines[i].strip() == _FRONTMATTER_SEP:
            end = i
            break
    if end == -1:
        return {}, text

    meta: dict = {}
    current_key: str | None = None
    for line in lines[1:end]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- ") and current_key is not None:
            if not isinstance(meta.get(current_key), list):
                meta[current_key] = []
            meta[current_key].append(_parse_scalar(stripped[2:]))
            continue
        if ":" in line and not line.startswith((" ", "\t")):
            key, _, rest = line.partition(":")
            key = key.strip()
            rest = rest.strip()
            current_key = key
            if rest.startswith("[") and rest.endswith("]"):
                meta[key] = _parse_inline_list(rest)
            elif rest == "":
                meta[key] = []
            else:
                meta[key] = _parse_scalar(rest)
    body = "\n".join(lines[end + 1:]).lstrip("\n")
    return meta, body


def _as_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [v.strip() for v in value.split(",") if v.strip()]
    return []


# TeX passed through JSON unescaped turns into control characters: "\text" -> TAB + "ext", "\alpha" -> BEL,
# "\right" -> CR, "\frac" -> FF, "\beta" -> BS, "\vec" -> VT. None belongs in a page, so write_page puts the
# backslash back (a tab only between a non-space and a lowercase letter: indentation and tables stay).
_CTRL_TEX = {"\a": "\\a", "\b": "\\b", "\f": "\\f", "\v": "\\v"}


def repair_tex_escapes(text: str) -> str:
    text = re.sub(r"[\a\b\f\v]", lambda m: _CTRL_TEX[m.group(0)], text)
    text = re.sub(r"\r(?!\n)", r"\\r", text)
    return re.sub(r"(?<=[^\s|])\t(?=[a-z])", r"\\t", text)


def _first_summary(body: str, limit: int = 180) -> str:
    """First prose paragraph as a fallback one-line summary."""
    in_fence = False
    para: list[str] = []
    for line in body.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        s = line.strip()
        if not s:
            if para:
                break
            continue
        if s.startswith(("#", "|", "```", "$$", ">", "---")):
            if para:
                break
            continue
        para.append(s)
    text = re.sub(r"\s+", " ", " ".join(para)).strip()
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.replace("**", "").replace("*", "").replace("`", "")
    return clip(text, limit, squash=False)


def _humanize(stem: str) -> str:
    return stem.replace("-", " ").replace("_", " ").strip().title()


def split_sections(body: str) -> list[Section]:
    """Split a page into `##`/`###` sections, ignoring headings inside fenced code blocks."""
    sections: list[Section] = []
    cur_heading: str | None = None
    cur_level = 2
    cur_lines: list[str] = []
    in_fence = False

    def flush():
        if cur_heading is None:
            return
        content = "\n".join(cur_lines).strip()
        sections.append(Section(cur_heading, cur_level, content, len(content.split())))

    for line in body.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            if cur_heading is not None:
                cur_lines.append(line)
            continue
        if not in_fence:
            m = _HEADING_RE.match(line)
            if m and len(m.group(1)) in (2, 3):
                flush()
                cur_heading = m.group(2).strip()
                cur_level = len(m.group(1))
                cur_lines = []
                continue
        if cur_heading is not None:
            cur_lines.append(line)
    flush()
    return sections


def _normalize_path(path: str) -> str:
    p = path.strip().replace("\\", "/").lstrip("/")
    if p.startswith("wiki/"):
        p = p[5:]
    if p.endswith(".md"):
        p = p[:-3]
    return p.strip("/")


def _extract_links(page: Page) -> list[str]:
    """Normalized target wiki paths referenced from this page's body and `related` field."""
    targets: list[str] = []
    for rel in page.related:
        t = _normalize_path(rel)
        if t:
            targets.append(t)

    # Strip fenced code blocks before scanning prose links
    lines: list[str] = []
    in_fence = False
    for line in page.body.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append(line)
    prose = "\n".join(lines)

    for m in _WIKILINK_RE.finditer(prose):
        t = _normalize_path(m.group(1))
        if t:
            targets.append(t)

    for m in _MDLINK_RE.finditer(prose):
        href = m.group(1).strip()
        if href.startswith(("http://", "https://", "mailto:", "file://", "#")):
            continue
        if href.startswith("/wiki/"):
            t = _normalize_path(href)
            if t:
                targets.append(t)
        elif href.startswith("/"):
            # Site-internal non-wiki links (e.g. /articles/...) are ignored by wiki lint
            continue
        elif href.endswith(".md") or "/" in href:
            # Resolve relative to the current page's directory
            base = Path(page.path).parent
            resolved = (base / href).as_posix()
            # Collapse simple .. segments without touching the filesystem
            parts: list[str] = []
            for part in resolved.split("/"):
                if part in ("", "."):
                    continue
                if part == "..":
                    if parts:
                        parts.pop()
                else:
                    parts.append(part)
            t = _normalize_path("/".join(parts))
            if t:
                targets.append(t)
    return targets


def _yaml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").strip()
    return f'"{escaped}"'


def _format_frontmatter(
    *,
    path: str,
    title: str,
    page_date: str,
    page_field: str = "",
    page_type: str = "",
    summary: str = "",
    labels: list[str] | None = None,
    topics: list[str] | None = None,
    related: list[str] | None = None,
    sources: list[str] | None = None,
    extra: dict | None = None,
) -> str:
    lines = [
        "---",
        f"path: {path}",
        f"title: {_yaml_quote(title)}",
    ]
    if page_field:
        lines.append(f"field: {page_field}")
    if page_type:
        lines.append(f"type: {page_type}")
    lines.append(f"date: {page_date}")
    if summary:
        lines.append(f"summary: {_yaml_quote(summary)}")
    if labels:
        lines.append("labels: [" + ", ".join(_yaml_quote(x) for x in labels) + "]")
    if topics:
        lines.append("topics: [" + ", ".join(_yaml_quote(x) for x in topics) + "]")
    if related:
        lines.append("related: [" + ", ".join(_normalize_path(x) for x in related) + "]")
    if sources:
        lines.append("sources: [" + ", ".join(_yaml_quote(x) for x in sources) + "]")
    for key, value in (extra or {}).items():
        if key in MANAGED_FIELDS or value is None or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", str(key)):
            continue
        lines.append(f"{key}: {_yaml_value(value)}")
    lines.append("---")
    return "\n".join(lines)


# Frontmatter keys write_page sets itself; any other key on a page (e.g. a plugin's `paper_status`) is kept.
MANAGED_FIELDS = ("path", "title", "field", "type", "date", "summary", "labels", "topics", "related", "sources")
# Pages a plugin runs: frontmatter prefix -> what to use instead. wiki_write_page refuses a page that
# carries such keys, so the model cannot bypass the plugin's template and bookkeeping (it once did).
# A plugin registers its prefix when it loads, e.g. OWNED_PAGES["paper_"] = "paper_save".
OWNED_PAGES: dict[str, str] = {}


def owner_of(meta: dict) -> str | None:
    """What runs a page with this frontmatter (OWNED_PAGES), or None for an ordinary page."""
    return next((use for prefix, use in OWNED_PAGES.items() if any(str(k).startswith(prefix) for k in meta)), None)


def _yaml_value(value) -> str:
    """A scalar or a flat list, in the forms parse_frontmatter reads back (no nested maps)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_yaml_quote(str(x)) for x in value) + "]"
    return _yaml_quote(str(value))


# ---------------------------------------------------------------------------- WikiStore

class WikiStore:
    """Indexes, searches, updates, and lints an LLM Wiki directory on disk."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.wiki_dir = self.root / WIKI_DIRNAME
        self.raw_dir = self.root / RAW_DIRNAME
        self.index_path = self.root / INDEX_FILE
        self.log_path = self.root / LOG_FILE
        self._status_cache: tuple[float, str] = (0.0, "")

    def invalidate_status(self) -> None:
        self._status_cache = (0.0, "")

    def status_label(self, ttl: float = 10.0) -> str:
        """Compact live status for the UI status bar (cached so 1 Hz timer stays cheap)."""
        now = time.monotonic()
        ts, label = self._status_cache
        if label and (now - ts) < ttl:
            return label
        cats = self.categories()
        total = sum(cats.values())
        raw = len(self.raw_files())
        flags = []
        if not (self.root / SCHEMA_FILE).is_file():
            flags.append("no SCHEMA")
        if not self.index_path.is_file():
            flags.append("no index")
        extra = f" · {', '.join(flags)}" if flags else ""
        label = f"wiki {self.root.name} {total}p/{len(cats)}f/{raw}r{extra}"
        self._status_cache = (now, label)
        return label

    def banner_line(self) -> str:
        cats = self.categories()
        total = sum(cats.values())
        raw = len(self.raw_files())
        schema = "SCHEMA ✓" if (self.root / SCHEMA_FILE).is_file() else "SCHEMA ✗"
        idx = "index ✓" if self.index_path.is_file() else "index ✗"
        return f"wiki  {self.root} · {total} pages · {len(cats)} fields · {raw} raw · {schema} · {idx}"

    def load_pages(self) -> dict[str, Page]:
        if not self.wiki_dir.is_dir():
            return {}
        pages: dict[str, Page] = {}
        for md in sorted(self.wiki_dir.rglob("*.md")):
            rel = md.relative_to(self.wiki_dir).as_posix()[:-3]
            text = md.read_text(encoding="utf-8", errors="replace")
            meta, body = parse_frontmatter(text)
            parts = rel.split("/")
            category = parts[0] if len(parts) > 1 else "general"
            title = str(meta.get("title") or "").strip()
            if not title:
                h1 = re.search(r"^#\s+(.+?)\s*$", body, re.M)
                title = h1.group(1).strip() if h1 else _humanize(md.stem)
            summary = str(meta.get("summary") or meta.get("description") or "").strip() or _first_summary(body)
            pages[rel] = Page(
                path=rel,
                file=md,
                category=category,
                title=title,
                summary=summary,
                date=str(meta.get("date") or "").strip(),
                labels=_as_list(meta.get("labels")),
                topics=_as_list(meta.get("topics")),
                related=_as_list(meta.get("related")),
                sources=_as_list(meta.get("sources")),
                page_field=str(meta.get("field") or "").strip(),
                page_type=str(meta.get("type") or "").strip(),
                body=body,
                words=len(body.split()),
                raw_frontmatter=meta,
            )
        return pages

    def raw_files(self) -> list[Path]:
        if not self.raw_dir.is_dir():
            return []
        return sorted(p for p in self.raw_dir.rglob("*") if p.is_file())

    def categories(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for p in self.load_pages().values():
            counts[p.category] = counts.get(p.category, 0) + 1
        return dict(sorted(counts.items()))

    def get_page(self, path: str) -> Page | None:
        return self.load_pages().get(_normalize_path(path))

    def links_for(self, path: str, *, suggest_limit: int = 6) -> dict | None:
        """Outbound links, inbound backlinks, and topic-based link suggestions for a page."""
        pages = self.load_pages()
        norm = _normalize_path(path)
        page = pages.get(norm)
        if page is None:
            return None

        outbound_raw: list[str] = []
        seen_out: set[str] = set()
        for t in _extract_links(page):
            if t != norm and t not in seen_out:
                seen_out.add(t)
                outbound_raw.append(t)
        outbound = [
            {"path": t, "title": pages[t].title if t in pages else None, "exists": t in pages}
            for t in outbound_raw
        ]

        backlinks: list[dict] = []
        for other in pages.values():
            if other.path == norm:
                continue
            if norm in _extract_links(other):
                backlinks.append({"path": other.path, "title": other.title})
        backlinks.sort(key=lambda x: x["path"])

        already = seen_out | {norm}
        suggestions = self.suggest_links(page, pages, exclude=already, limit=suggest_limit)
        return {
            "path": norm,
            "title": page.title,
            "outbound": outbound,
            "backlinks": backlinks,
            "suggestions": suggestions,
        }

    def suggest_links(
        self, page: Page, pages: dict[str, Page] | None = None, *, exclude: set[str] | None = None, limit: int = 6
    ) -> list[dict]:
        """Rank other wiki pages by shared topics/labels, title words, and summary overlap."""
        pages = pages if pages is not None else self.load_pages()
        skip = set(exclude or ()) | {page.path}
        my_tags = {t.lower() for t in (*page.topics, *page.labels)}
        stop = {"the", "and", "for", "with", "from", "into", "that", "this", "what", "how", "using", "via"}
        my_words = {w for w in _WORD_RE.findall(f"{page.title} {page.summary}".lower()) if len(w) > 2 and w not in stop}
        scored: list[dict] = []
        for other in pages.values():
            if other.path in skip:
                continue
            other_tags = {t.lower() for t in (*other.topics, *other.labels)}
            other_words = {w for w in _WORD_RE.findall(f"{other.title} {other.summary}".lower()) if len(w) > 2 and w not in stop}
            shared_tags = my_tags & other_tags
            shared_words = my_words & other_words
            score = len(shared_tags) * 5 + min(len(shared_words), 8) * 2
            if other.category == page.category:
                score += 1
            if score >= 5:
                scored.append({
                    "path": other.path,
                    "title": other.title,
                    "score": score,
                    "shared": sorted(shared_tags)[:4] or sorted(shared_words)[:4],
                })
        scored.sort(key=lambda x: (-x["score"], x["path"]))
        return scored[: max(1, min(limit, 20))]

    def format_links(self, path: str, *, suggest_limit: int = 6) -> str:
        info = self.links_for(path, suggest_limit=suggest_limit)
        if info is None:
            return f"No wiki page at '{path}'."
        lines = [f"**Links for `{info['path']}`** ({info['title']})", ""]
        if info["outbound"]:
            lines.append("Outbound:")
            for item in info["outbound"]:
                mark = "✓" if item["exists"] else "✗ broken"
                label = f" — {item['title']}" if item["title"] else ""
                lines.append(f"- `[[{item['path']}]]`{label} ({mark})")
        else:
            lines.append("Outbound: _(none)_")
        lines.append("")
        if info["backlinks"]:
            lines.append("Backlinks (inbound):")
            for item in info["backlinks"]:
                lines.append(f"- `[[{item['path']}|{item['title']}]]`")
        else:
            lines.append("Backlinks (inbound): _(none — orphan page)_")
        lines.append("")
        if info["suggestions"]:
            lines.append("Suggested pages to link:")
            for item in info["suggestions"]:
                why = f" · shared: {', '.join(item['shared'])}" if item["shared"] else ""
                lines.append(f"- `[[{item['path']}|{item['title']}]]` (score={item['score']}{why})")
        else:
            lines.append("Suggested pages to link: _(none)_")
        return "\n".join(lines)

    def _safe_target(self, path: str) -> Path:
        raw = path.strip().replace("\\", "/")
        if raw.startswith("/") and not raw.startswith("/wiki/"):
            raise ValueError(f"invalid wiki path {path!r}: use a relative slug like 'quant/my-note'")
        if re.match(r"^[A-Za-z]:", raw):
            raise ValueError(f"invalid wiki path {path!r}: absolute paths are not allowed")
        norm = _normalize_path(raw)
        if not norm or ".." in Path(norm).parts or Path(norm).is_absolute():
            raise ValueError(f"invalid wiki path {path!r}: use a relative slug like 'quant/my-note'")
        target = (self.wiki_dir / f"{norm}.md").resolve()
        wiki_resolved = self.wiki_dir.resolve()
        if not target.is_relative_to(wiki_resolved):
            raise ValueError(f"path escapes wiki/: {path!r}")
        return target

    # ------------------------------------------------------------------ search

    def search(
        self, query: str, *, category: str | None = None, topic: str | None = None, limit: int = 8
    ) -> list[dict]:
        terms = set(_WORD_RE.findall(query.lower()))
        if not terms:
            return []
        q_low = query.lower().strip()
        hits: list[dict] = []
        for p in self.load_pages().values():
            if category and p.category.lower() != category.lower():
                continue
            if topic and not any(topic.lower() in t.lower() for t in (*p.topics, *p.labels)):
                continue
            score = self._score_text(terms, q_low, p.title, 8)
            score += self._score_text(terms, q_low, p.path.replace("/", " ").replace("-", " "), 6)
            score += self._score_text(terms, q_low, " ".join((*p.topics, *p.labels)), 5)
            score += self._score_text(terms, q_low, p.summary, 4)
            headings = " ".join(s.heading for s in split_sections(p.body))
            score += self._score_text(terms, q_low, headings, 3)
            score += min(self._score_text(terms, q_low, p.body, 1), 15)
            if score > 0:
                hits.append({
                    "path": p.path,
                    "title": p.title,
                    "category": p.category,
                    "score": score,
                    "summary": p.summary,
                    "words": p.words,
                })
        hits.sort(key=lambda h: (-h["score"], h["path"]))
        return hits[: max(1, min(limit, 50))]

    def search_sections(
        self, query: str, *, category: str | None = None, topic: str | None = None, limit: int = 8
    ) -> list[dict]:
        terms = set(_WORD_RE.findall(query.lower()))
        if not terms:
            return []
        q_low = query.lower().strip()
        hits: list[dict] = []
        for p in self.load_pages().values():
            if category and p.category.lower() != category.lower():
                continue
            if topic and not any(topic.lower() in t.lower() for t in (*p.topics, *p.labels)):
                continue
            for s in split_sections(p.body):
                score = self._score_text(terms, q_low, s.heading, 8)
                score += min(self._score_text(terms, q_low, s.content, 1), 12)
                if score > 0:
                    snippet = re.sub(r"\s+", " ", s.content)[:220]
                    hits.append({
                        "path": p.path,
                        "heading": s.heading,
                        "breadcrumb": f"{p.path} > {s.heading}",
                        "score": score,
                        "words": s.words,
                        "snippet": snippet,
                    })
        hits.sort(key=lambda h: (-h["score"], h["breadcrumb"]))
        return hits[: max(1, min(limit, 50))]

    @staticmethod
    def _score_text(terms: set[str], phrase: str, text: str, weight: int) -> int:
        if not text:
            return 0
        low = text.lower()
        score = sum(weight for t in terms if t in low)
        if phrase and len(terms) > 1 and phrase in low:
            score += weight * 2
        return score

    # ------------------------------------------------------------------ index & log

    def build_index(self) -> str:
        pages = list(self.load_pages().values())
        by_cat: dict[str, list[Page]] = {}
        for p in pages:
            by_cat.setdefault(p.category, []).append(p)
        lines = [
            "# Wiki Index",
            "",
            f"_{len(pages)} pages across {len(by_cat)} categories · updated {date.today().isoformat()}_",
            "",
        ]
        for cat in sorted(by_cat):
            items = sorted(by_cat[cat], key=lambda p: p.title.lower())
            lines.append(f"## {cat} ({len(items)})")
            lines.append("")
            for p in items:
                summary = f" — {p.summary}" if p.summary else ""
                lines.append(f"- [[{p.path}|{p.title}]]{summary}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def write_index(self) -> tuple[Path, int]:
        from sophie_code.core.files import atomic_write, file_lock

        with file_lock(self.root):  # another SOPHIE window may be writing a page
            pages = self.load_pages()
            atomic_write(self.index_path, self.build_index())
        self.invalidate_status()
        return self.index_path, len(pages)

    def read_index(self) -> str:
        if not self.index_path.is_file():
            return "No index.md found yet. Call `wiki_rebuild_index` to generate it."
        return self.index_path.read_text(encoding="utf-8", errors="replace")

    def append_log(self, action: str, summary: str) -> str:
        act = action.strip().lower()
        if act not in VALID_LOG_ACTIONS:
            act = "update"
        entry = f"## [{date.today().isoformat()}] {act} | {' '.join(summary.splitlines()).strip()}"
        from sophie_code.core.files import atomic_write, file_lock

        with file_lock(self.root):  # two windows logging at once both keep their line
            if not self.log_path.is_file():
                atomic_write(self.log_path, "# Wiki Log\n\n" + entry + "\n")
            else:
                existing = self.log_path.read_text(encoding="utf-8", errors="replace").rstrip("\n")
                atomic_write(self.log_path, existing + "\n" + entry + "\n")
        self.invalidate_status()
        return entry

    def recent_log(self, limit: int = 20) -> list[str]:
        if not self.log_path.is_file():
            return []
        entries = [ln.strip() for ln in self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                   if ln.strip().startswith("## [")]
        return entries[-max(1, min(limit, 200)):]

    # ------------------------------------------------------------------ write

    def write_page(
        self,
        *,
        path: str,
        title: str,
        body: str,
        page_type: str = "",
        summary: str = "",
        labels: list[str] | None = None,
        topics: list[str] | None = None,
        related: list[str] | None = None,
        sources: list[str] | None = None,
        log_action: str = "update",
        log_note: str = "",
        extra: dict | None = None,
        batch: bool = False,
    ) -> Path:
        """Write a page (batch=True: leave index.md and log.md to the caller, for many pages at once). Frontmatter keys this method does not manage (MANAGED_FIELDS) are kept from the
        page on disk; `extra` adds or changes such keys (None as a value removes one). Updating a page, a type, summary,
        labels, topics, related or sources left out (empty summary, None list) keep the page's own; [] clears a list."""
        from sophie_code.core.files import file_lock

        with file_lock(self.root):  # the page, index.md and log.md as one step against other SOPHIE windows
            return self._write_page_locked(path, title, body, page_type, summary, labels, topics, related, sources,
                                           log_action, log_note, extra, batch)

    def _write_page_locked(self, path, title, body, page_type, summary, labels, topics, related, sources,
                           log_action, log_note, extra, batch) -> Path:
        from sophie_code.core.files import atomic_write

        norm = _normalize_path(path)
        target = self._safe_target(path)
        existed = target.exists()
        old = parse_frontmatter(target.read_text(encoding="utf-8", errors="replace"))[0] if existed else {}
        kept = {k: v for k, v in old.items() if k not in MANAGED_FIELDS}
        # An update that leaves a field out keeps it: a page once lost its summary, topics and links to a writer that
        # sent only the body. An empty list still clears a list on purpose; a summary is replaced only by a new one.
        if existed:
            summary = summary or str(old.get("summary") or "")
            page_type = page_type or str(old.get("type") or "")
            labels, topics, related, sources = (
                v if v is not None else (old.get(k) or None)
                for k, v in (("labels", labels), ("topics", topics), ("related", related), ("sources", sources)))
        kept.update(extra or {})
        target.parent.mkdir(parents=True, exist_ok=True)
        fm = _format_frontmatter(
            path=norm,
            title=title,
            page_date=date.today().isoformat(),
            page_field=norm.split("/", 1)[0] if "/" in norm else "general",
            page_type=page_type,
            summary=summary or _first_summary(body),
            labels=labels,
            topics=topics,
            related=related,
            sources=sources,
            extra=kept,
        )
        atomic_write(target, f"{fm}\n\n{repair_tex_escapes(body).strip()}\n")
        if batch:
            return target
        self.write_index()
        note = log_note or (f"Updated {norm} ({title})" if existed else f"Created {norm} ({title})")
        self.append_log(log_action, note)
        return target

    def set_fields(self, path: str, fields: dict, body: str | None = None, log_action: str = "update",
                   log_note: str = "", batch: bool = False) -> Path:
        """Change some frontmatter keys of an existing page (and optionally its body) without restating
        the rest: title, summary, labels and the other managed keys stay as they are."""
        page = self.get_page(_normalize_path(path))
        if page is None:
            raise FileNotFoundError(f"no wiki page {path}")
        meta = page.raw_frontmatter
        return self.write_page(
            path=page.path, title=page.title, body=page.body if body is None else body,
            page_type=page.page_type, summary=str(meta.get("summary") or ""), labels=page.labels or None,
            topics=page.topics or None, related=page.related or None, sources=page.sources or None,
            log_action=log_action, log_note=log_note or f"Updated {page.path} fields: {', '.join(fields)}",
            extra=fields, batch=batch)

    # ------------------------------------------------------------------ lint

    def lint(self) -> dict:
        pages = self.load_pages()
        inbound: dict[str, int] = {k: 0 for k in pages}
        broken: list[str] = []
        missing_meta: list[str] = []

        for p in pages.values():
            if not p.raw_frontmatter.get("title") or not p.raw_frontmatter.get("date"):
                missing = [k for k in ("title", "date") if not p.raw_frontmatter.get(k)]
                missing_meta.append(f"{p.path} (missing: {', '.join(missing)})")
            seen_targets: set[str] = set()
            for target in _extract_links(p):
                if target in seen_targets:
                    continue
                seen_targets.add(target)
                if target in pages:
                    if target != p.path:
                        inbound[target] += 1
                else:
                    broken.append(f"{p.path} -> {target}")

        orphans = sorted(k for k, count in inbound.items() if count == 0)

        # Duplicate / near-duplicate category names (e.g. form13f vs form-13f)
        norm_cats: dict[str, list[str]] = {}
        for cat in sorted({p.category for p in pages.values()}):
            key = re.sub(r"[-_ ]+", "", cat.lower())
            norm_cats.setdefault(key, []).append(cat)
        cat_collisions = [v for v in norm_cats.values() if len(v) > 1]

        # Check index.md drift
        index_missing: list[str] = []
        index_stale: list[str] = []
        if self.index_path.is_file():
            idx_text = self.index_path.read_text(encoding="utf-8", errors="replace")
            indexed = {_normalize_path(m.group(1)) for m in _WIKILINK_RE.finditer(idx_text)}
            index_missing = sorted(set(pages) - indexed)
            index_stale = sorted(indexed - set(pages))
        else:
            index_missing = sorted(pages)

        return {
            "pages": len(pages),
            "words": sum(p.words for p in pages.values()),
            "categories": self.categories(),
            "raw_files": len(self.raw_files()),
            "broken_links": broken,
            "orphans": orphans,
            "category_collisions": cat_collisions,
            "missing_frontmatter": missing_meta,
            "index_missing": index_missing,
            "index_stale": index_stale,
            "index_exists": self.index_path.is_file(),
        }

    def format_lint(self, max_items: int = 25) -> str:
        r = self.lint()
        lines = [
            f"**Wiki lint** — {r['pages']} pages, {r['words']:,} words, {len(r['categories'])} categories, {r['raw_files']} raw files",
            "",
        ]

        def section(title: str, items: list[str]):
            if not items:
                lines.append(f"- **OK** {title}: 0")
                return
            lines.append(f"- **{title}:** {len(items)}")
            for item in items[:max_items]:
                lines.append(f"  - `{item}`")
            if len(items) > max_items:
                lines.append(f"  - _…and {len(items) - max_items} more_")

        if r["category_collisions"]:
            section("Category collisions", [" vs ".join(c) for c in r["category_collisions"]])
        else:
            section("Category collisions", [])
        section("Broken links", r["broken_links"])
        section("Orphan pages (no inbound links)", r["orphans"])
        section("Missing frontmatter (title/date)", r["missing_frontmatter"])
        if not r["index_exists"]:
            lines.append("- **index.md:** missing — run `wiki_rebuild_index`")
        else:
            section("Missing from index.md", r["index_missing"])
            section("Stale in index.md", r["index_stale"])
        return "\n".join(lines)


# ---------------------------------------------------------------------------- tools & plugin

def make_wiki_tools(store: WikiStore, prefix: str = "wiki", about: str = "",
                    read_only: bool = False) -> tuple[list, list[str]]:
    """Return (tools, ask_before_names). `prefix` renames the tools (`wiki_search` -> `<prefix>_search`)
    and `about` heads each description, so a second wiki (selfwiki.py: SOPHIE's own) gets its own,
    distinguishable tools; `read_only` leaves the write tools out."""

    @tool
    def wiki_index() -> str:
        """Read the wiki's `index.md` catalog (all pages grouped by category with one-line
        summaries). Read this first when exploring or answering a question about the wiki."""
        text = store.read_index()
        return text if len(text) <= 30000 else text[:30000] + "\n\n[cut at 30,000 chars; use wiki_search]"

    @tool
    def wiki_search(query: str, category: str | None = None, topic: str | None = None, limit: int = 8) -> str:
        """Search wiki pages by keyword across title, path, topics, labels, summary, headings and body."""
        hits = store.search(query, category=category, topic=topic, limit=limit)
        if not hits:
            return "No wiki pages matched that query."
        lines = [
            f"- `{h['path']}` — **{h['title']}** (score={h['score']}, {h['words']}w)\n  {h['summary']}"
            for h in hits
        ]
        return "\n".join(lines)

    @tool
    def wiki_search_sections(query: str, category: str | None = None, topic: str | None = None, limit: int = 8) -> str:
        """Search at section level (`##`/`###`), returning matching breadcrumbs and snippets.
        Prefer this over wiki_search for narrow questions so you spend less context."""
        hits = store.search_sections(query, category=category, topic=topic, limit=limit)
        if not hits:
            return "No wiki sections matched that query."
        return "\n".join(
            f"- `{h['breadcrumb']}` (score={h['score']}, {h['words']}w)\n  {h['snippet']}"
            for h in hits
        )

    @tool
    def wiki_outline(path: str) -> str:
        """List a wiki page's `##`/`###` headings and word counts without fetching the full body."""
        page = store.get_page(path)
        if page is None:
            return f"No wiki page at '{path}'."
        sections = split_sections(page.body)
        if not sections:
            return f"`{page.path}` ({page.words}w) has no section headings."
        lines = [f"# {page.title} (`{page.path}`, {page.words}w)"]
        for s in sections:
            indent = "  " if s.level == 3 else ""
            lines.append(f"{indent}- {s.heading} ({s.words}w)")
        return "\n".join(lines)

    @tool
    def wiki_read(path: str, heading: str | None = None) -> str:
        """Read a wiki page by path (e.g. `quant/the-black-swan`), or only the section whose
        heading matches `heading`. Preserves LaTeX math (`$$...$$`)."""
        page = store.get_page(path)
        if page is None:
            return f"No wiki page at '{path}'. Use wiki_search to find the right path."
        if heading:
            q = heading.lower().strip()
            for s in split_sections(page.body):
                if q in s.heading.lower():
                    return f"# {page.title} > {s.heading}\n\n{s.content}"
            return f"No heading matching '{heading}' in `{page.path}`. Use wiki_outline first."
        header = f"# {page.title}\n_path: {page.path} · date: {page.date or 'unknown'}_\n\n"
        text = header + page.body
        if len(text) > 30000:
            return text[:30000] + "\n\n[cut at 30,000 chars; use wiki_outline + heading=]"
        links = store.links_for(page.path, suggest_limit=4)
        if links:
            footer = ["", "---", "_Wiki graph:_"]
            if links["backlinks"]:
                footer.append("Backlinks: " + ", ".join(f"[[{b['path']}]]" for b in links["backlinks"][:8]))
            if links["suggestions"]:
                footer.append("Possible links: " + ", ".join(f"[[{s['path']}|{s['title']}]]" for s in links["suggestions"]))
            if len(footer) > 3:
                text += "\n" + "\n".join(footer)
        return text

    @tool
    def wiki_links(path: str, limit: int = 6) -> str:
        """Inspect a page's link graph: outbound links (checking for broken targets), inbound
        backlinks, and suggested related pages to cross-link using `[[category/slug|Title]]`."""
        return store.format_links(path, suggest_limit=limit)

    @tool
    def wiki_log(limit: int = 20) -> str:
        """Read the most recent entries from `log.md`."""
        entries = store.recent_log(limit)
        return "\n".join(entries) if entries else "No log entries yet."

    @tool
    def wiki_lint() -> str:
        """Run a health check on the wiki: broken links, orphan pages, category collisions,
        missing frontmatter, and index.md drift."""
        return store.format_lint()

    @tool
    def wiki_write_page(
        path: str,
        title: str,
        body: str,
        page_type: str = "",
        summary: str = "",
        topics: list[str] | None = None,
        labels: list[str] | None = None,
        related: list[str] | None = None,
        sources: list[str] | None = None,
        log_action: str = "update",
        log_note: str = "",
    ) -> str:
        """Create or update a wiki page under `wiki/<path>.md` with YAML frontmatter (read
        `SCHEMA.md` first for allowed fields/types), rebuild `index.md`, and append an entry to
        `log.md`. Never touches `raw/`. Pages run by a plugin (e.g. research papers) are refused: use the
        plugin's tool, which the refusal names."""
        existing = store.get_page(_normalize_path(path))
        use = owner_of(existing.raw_frontmatter) if existing else None
        if use:
            return (f"Error: {existing.path} is run by a plugin; write it with {use} instead (it keeps the page's "
                    "template, score, tests and history). wiki_write_page does not change such pages.")
        target = store.write_page(
            path=path,
            title=title,
            body=body,
            page_type=page_type,
            summary=summary,
            labels=labels,
            topics=topics,
            related=related,
            sources=sources,
            log_action=log_action,
            log_note=log_note,
        )
        rel_path = target.relative_to(store.root).as_posix()
        links = store.links_for(path, suggest_limit=5)
        extra = ""
        if links and links["suggestions"]:
            picks = ", ".join(f"[[{s['path']}|{s['title']}]]" for s in links["suggestions"])
            extra = f"\nSuggested cross-links: {picks}"
        return f"saved {rel_path} (index.md updated, log.md appended){extra}"

    @tool
    def wiki_rebuild_index() -> str:
        """Regenerate `index.md` from all pages under `wiki/`, grouped by category."""
        _, count = store.write_index()
        return f"rebuilt index.md ({count} pages)"

    @tool
    def wiki_append_log(action: str, summary: str) -> str:
        """Append a dated entry (`init|ingest|query|update|lint`) to `log.md`."""
        return store.append_log(action, summary)

    read_tools = [wiki_index, wiki_search, wiki_search_sections, wiki_outline, wiki_read, wiki_links, wiki_log, wiki_lint]
    write_tools = [] if read_only else [wiki_write_page, wiki_rebuild_index, wiki_append_log]
    tools = [*read_tools, *write_tools]
    if prefix != "wiki" or about:
        for t in tools:
            t.name = prefix + t.name.removeprefix("wiki")
            t.description = (about + " " if about else "") + t.description
    return tools, [t.name for t in write_tools]


def _command(store: WikiStore) -> SlashCommand:
    def run(app, arg: str):
        sub, _, rest = arg.partition(" ")
        sub = sub.lower().strip()
        if sub == "lint":
            app.markdown(store.format_lint())
        elif sub == "index":
            _, count = store.write_index()
            app.info(f"rebuilt index.md ({count} pages)")
        elif sub == "log":
            entries = store.recent_log(20)
            app.markdown("\n".join(entries) if entries else "_no log entries yet_")
        elif sub == "links" and rest.strip():
            app.markdown(store.format_links(rest.strip()))
        elif sub == "search" and rest.strip():
            hits = store.search(rest.strip(), limit=10)
            if not hits:
                app.info("no wiki pages matched")
                return
            app.markdown("\n".join(f"- `{h['path']}` — **{h['title']}** ({h['score']})\n  {h['summary']}" for h in hits))
        elif sub in ("viewer", "view"):
            app.info("`/wiki viewer` has been replaced by `/viewer` (Wiki + SQLite in one viewer)")
        else:
            cats = store.categories()
            total = sum(cats.values())
            last = store.recent_log(1)
            lines = [
                f"**LLM Wiki** — `{store.root}`",
                f"- {total} pages across {len(cats)} categories · {len(store.raw_files())} raw files",
                f"- index.md: {'present' if store.index_path.is_file() else 'missing (`/wiki index`)'}",
                f"- last log: {last[0] if last else '_(none)_'}",
                "",
                "Categories: " + ", ".join(f"`{k}` ({v})" for k, v in cats.items()),
                "",
                "`/viewer` · `/wiki lint` · `/wiki index` · `/wiki log` · `/wiki search <query>` · `/wiki links <path>`",
            ]
            app.markdown("\n".join(lines))

    return SlashCommand("/wiki", "[lint|index|log|search <q>|links <path>]", "LLM Wiki status, lint, index, search and links (browse with `/viewer`)", run, group="Project & knowledge")


def load(ctx: PluginContext) -> Plugin | None:
    """The built-in LLM Wiki plugin (see plugins.BUILTIN)."""
    root = resolve_wiki_root(getattr(ctx.settings, "wiki_dir", None), ctx.cwd)
    if root is None:
        return None
    store = WikiStore(root)
    tools, ask_before = make_wiki_tools(store)
    schema_hint = (
        f"Before **adding, modifying, or restructuring** any page, read `/{SCHEMA_FILE}` (or `AGENTS.md`) "
        "for the wiki's canonical taxonomy, `type:` values, frontmatter format, and workflows.\n"
        if (root / SCHEMA_FILE).is_file()
        else ""
    )
    prompt = (
        f"## LLM Wiki ({root})\n"
        "This workspace follows the **LLM Wiki** format (`raw/` immutable sources, `wiki/` agent-owned pages, "
        "`index.md` catalog, `log.md` append-only audit trail).\n\n"
        + schema_hint
        + "\n### Where to look first\n"
        "- Start with `wiki_index` (catalog of all pages), then `wiki_search` or `wiki_search_sections`.\n"
        "- For long pages, use `wiki_outline(path)` then `wiki_read(path, heading=...)` to save context.\n"
        "- Use `wiki_links(path)` to see outbound links, inbound backlinks, and suggested cross-links.\n\n"
        "### Wiki vs. web search (decide natively)\n"
        "- **Search the wiki FIRST** for domain concepts, strategies, formulas, methodologies, books, papers, "
        "and prior research — never jump straight to `web_search` if the wiki may already cover it.\n"
        "- **Use `web_search` / `web_fetch` only when:**\n"
        "  1. The wiki has no relevant page or lacks the needed detail (say so briefly).\n"
        "  2. The question needs recent/live facts, current prices, news, releases, or external API/library docs.\n"
        "  3. The user explicitly asks to search the web or verify against external sources.\n"
        "- When web research fills a real gap, offer to file it back into `wiki/` with `wiki_write_page`.\n\n"
        "### Writing & linking format\n"
        "- **Never modify files in `raw/`.**\n"
        "- Always write/update pages through `wiki_write_page` (it writes valid YAML frontmatter: "
        "`path`, `title`, `date`, `summary`, `labels`, `topics`, `related`, `sources`; rebuilds `index.md`; "
        "and appends `## [YYYY-MM-DD] action | description` to `log.md`).\n"
        "- Use lowercase kebab-case paths: `<category>/<slug>` (check existing categories first to avoid "
        "collisions like `form13f` vs `form-13f`).\n"
        "- Link related wiki pages inline with `[[category/slug|Title]]` **and** list them in `related:`. "
        "When adding a new page, also check the suggested cross-links returned by `wiki_write_page`.\n"
        "- Structure pages with clear `##` sections (`## Overview`, key concepts/formulas preserving `$$...$$`, "
        "`## Related Reading`).\n\n"
        "### Maintenance\n"
        "- Run `wiki_lint` after ingests or batch edits to catch broken links, orphan pages, missing "
        "frontmatter, category collisions, and `index.md` drift."
    )
    return Plugin(
        name="wiki",
        tools=tools,
        ask_before=ask_before,
        prompt=prompt,
        commands=[_command(store)],
        status=store.status_label,
        banner=store.banner_line(),
        badge=f"{sum(store.categories().values())} pages",
    )
