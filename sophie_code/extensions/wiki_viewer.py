"""Lightweight, zero-dependency local web viewer for an LLM Wiki (`127.0.0.1`, read-only).

Launched from SOPHIE via `/wiki viewer [port|stop]` (or `/wiki view`), or standalone:

    uv run python -m sophie_code.extensions.wiki_viewer F:\\workspace\\quant-wiki

Serves a clean single-page browser with:
- Full-text search and category/type browsing across `wiki/`
- Markdown rendering with clickable `[[field/slug|Title]]` wikilinks and KaTeX math (offline fallback)
- Outline TOC, outbound links, inbound backlinks, and suggested cross-links
- Built-in views for `CATALOG.md` / `catalogs/*.md`, `SCHEMA.md`, `index.md`, `log.md`, `raw/` files, and lint
"""

from __future__ import annotations

import argparse
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

from sophie_code.extensions.wiki import (
    INDEX_FILE,
    LOG_FILE,
    RAW_DIRNAME,
    SCHEMA_FILE,
    WikiStore,
    _normalize_path,
    split_sections,
)

_ACTIVE: dict[Path, "WikiViewerServer"] = {}
_ACTIVE_LOCK = threading.Lock()
_ALLOWED_ROOT_DOCS = {"CATALOG.md", SCHEMA_FILE, "AGENTS.md", INDEX_FILE, LOG_FILE}


def _safe_doc_path(root: Path, name: str) -> Path | None:
    """Resolve an allowlisted root doc or `catalogs/*.md` path safely inside `root`."""
    clean = name.replace("\\", "/").lstrip("/")
    if not clean or ".." in clean.split("/"):
        return None
    if clean in _ALLOWED_ROOT_DOCS:
        candidate = (root / clean).resolve()
    elif clean.startswith("catalogs/") and clean.endswith(".md") and len(clean.split("/")) == 2:
        candidate = (root / clean).resolve()
    else:
        return None
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _available_docs(root: Path) -> list[str]:
    docs: list[str] = []
    for name in ("CATALOG.md", SCHEMA_FILE, "AGENTS.md", INDEX_FILE, LOG_FILE):
        if (root / name).is_file():
            docs.append(name)
    catalogs_dir = root / "catalogs"
    if catalogs_dir.is_dir():
        for p in sorted(catalogs_dir.glob("*.md")):
            docs.append(f"catalogs/{p.name}")
    return docs


def _meta_payload(store: WikiStore) -> dict:
    pages = list(store.load_pages().values())
    cats = store.categories()
    types: dict[str, int] = {}
    for p in pages:
        t = p.page_type or "untyped"
        types[t] = types.get(t, 0) + 1
    last_log = store.recent_log(1)
    raw_dir = store.root / RAW_DIRNAME
    raw_count = sum(1 for p in raw_dir.rglob("*") if p.is_file()) if raw_dir.is_dir() else 0
    return {
        "name": store.root.name,
        "root": str(store.root),
        "total_pages": len(pages),
        "categories": cats,
        "types": dict(sorted(types.items())),
        "raw_count": raw_count,
        "docs": _available_docs(store.root),
        "last_log": last_log[0] if last_log else "",
    }


def _page_mtime(page) -> float:
    try:
        return page.file.stat().st_mtime
    except OSError:
        return 0.0


# Sort orders for /api/pages (first entry is the default, also used by viewer.PREFS).
PAGE_SORTS: dict[str, tuple[str, Callable]] = {
    "mtime": ("Changed (newest)", lambda p, mt: (-mt, p.title.lower(), p.path)),
    "mtime_asc": ("Changed (oldest)", lambda p, mt: (mt, p.title.lower(), p.path)),
    "title": ("Title (A–Z)", lambda p, mt: (p.title.lower(), p.category, p.path)),
    "category": ("Field & title", lambda p, mt: (p.category, p.title.lower(), p.path)),
    "words": ("Longest", lambda p, mt: (-p.words, p.title.lower(), p.path)),
}
DEFAULT_PAGE_SORT = "mtime"


def _pages_payload(
    store: WikiStore,
    category: str = "",
    page_type: str = "",
    query: str = "",
    sort: str = "",
) -> list[dict]:
    if query.strip():
        hits = store.search(query.strip(), limit=80)
        by_path = store.load_pages()
        matched = []
        for h in hits:
            p = by_path.get(h["path"])
            if not p:
                continue
            if category and p.category != category:
                continue
            if page_type and (p.page_type or "untyped") != page_type:
                continue
            matched.append((p, _page_mtime(p), h["score"]))
        if sort in PAGE_SORTS:
            key_fn = PAGE_SORTS[sort][1]
            matched.sort(key=lambda item: key_fn(item[0], item[1]))
        return [
            {
                "path": p.path,
                "title": p.title,
                "category": p.category,
                "type": p.page_type,
                "date": p.date,
                "summary": p.summary,
                "words": p.words,
                "mtime": round(mt, 3),
                "score": score,
            }
            for p, mt, score in matched
        ]

    key_fn = PAGE_SORTS.get(sort, PAGE_SORTS[DEFAULT_PAGE_SORT])[1]
    rows = []
    for p in store.load_pages().values():
        if category and p.category != category:
            continue
        if page_type and (p.page_type or "untyped") != page_type:
            continue
        rows.append((p, _page_mtime(p)))
    rows.sort(key=lambda item: key_fn(item[0], item[1]))
    return [
        {
            "path": p.path,
            "title": p.title,
            "category": p.category,
            "type": p.page_type,
            "date": p.date,
            "summary": p.summary,
            "words": p.words,
            "mtime": round(mt, 3),
        }
        for p, mt in rows
    ]


def _page_payload(store: WikiStore, raw_path: str) -> dict | None:
    norm = _normalize_path(raw_path)
    page = store.get_page(norm)
    if page is None:
        return None
    sections = [{"heading": s.heading, "level": s.level, "words": s.words} for s in split_sections(page.body)]
    links = store.links_for(norm, suggest_limit=6) or {
        "outbound": [], "backlinks": [], "suggestions": [],
    }
    return {
        "path": page.path,
        "title": page.title,
        "category": page.category,
        "field": page.page_field or page.category,
        "type": page.page_type,
        "date": page.date,
        "summary": page.summary,
        "labels": page.labels,
        "topics": page.topics,
        "related": page.related,
        "sources": page.sources,
        "words": page.words,
        "body": page.body,
        "outline": sections,
        "links": links,
    }


def _raw_payload(store: WikiStore, query: str = "", limit: int = 400) -> dict:
    raw_dir = store.root / RAW_DIRNAME
    if not raw_dir.is_dir():
        return {"total": 0, "shown": 0, "files": []}
    q = query.strip().lower()
    matched = []
    total = 0
    for p in sorted(raw_dir.rglob("*")):
        if not p.is_file():
            continue
        total += 1
        rel = p.relative_to(raw_dir).as_posix()
        if q and q not in rel.lower():
            continue
        if len(matched) < limit:
            matched.append({
                "path": f"raw/{rel}",
                "name": p.name,
                "ext": p.suffix.lstrip(".").lower(),
                "bytes": p.stat().st_size,
            })
    return {"total": total, "shown": len(matched), "files": matched}


def _make_handler(store: WikiStore):
    class ViewerHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data) -> None:
            payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self._send(code, payload, "application/json; charset=utf-8")

        def do_GET(self) -> None:  # noqa: N802
            # DNS rebinding guard: a web page can point its own domain at 127.0.0.1 and then read
            # this server as "same origin". Only requests addressed to this server by its loopback
            # name are answered.
            port = self.server.server_address[1]
            if self.headers.get("Host", "") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                self._json(403, {"error": "forbidden host"})
                return
            parsed = urlparse(self.path)
            route = parsed.path
            qs = parse_qs(parsed.query)

            if route in ("/", "/index.html"):
                self._send(200, _HTML.encode("utf-8"), "text/html; charset=utf-8")
                return
            if route == "/api/meta":
                self._json(200, _meta_payload(store))
                return
            if route == "/api/pages":
                self._json(
                    200,
                    _pages_payload(
                        store,
                        category=qs.get("category", [""])[0],
                        page_type=qs.get("type", [""])[0],
                        query=qs.get("q", [""])[0],
                        sort=qs.get("sort", [""])[0],
                    ),
                )
                return
            if route == "/api/page":
                path = qs.get("path", [""])[0]
                data = _page_payload(store, path)
                if data is None:
                    self._json(404, {"error": f"page not found: {path}"})
                else:
                    self._json(200, data)
                return
            if route == "/api/doc":
                name = qs.get("name", [""])[0]
                doc = _safe_doc_path(store.root, name)
                if doc is None:
                    self._json(404, {"error": f"document not found: {name}"})
                else:
                    self._json(200, {"name": name, "content": doc.read_text(encoding="utf-8", errors="replace")})
                return
            if route == "/api/raw":
                self._json(200, _raw_payload(store, query=qs.get("q", [""])[0]))
                return
            if route == "/api/lint":
                self._json(200, store.lint())
                return
            if route == "/api/log":
                self._json(200, {"entries": store.recent_log(60)})
                return
            self._json(404, {"error": "not found"})

    return ViewerHandler


class WikiViewerServer:
    """Running local HTTP server for a `WikiStore`."""

    def __init__(self, store: WikiStore, port: int = 0) -> None:
        self.store = store
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(store))
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._closed = False

    def start(self) -> "WikiViewerServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        if not self._closed:
            self._closed = True
            self.httpd.shutdown()
            self.httpd.server_close()

    @property
    def alive(self) -> bool:
        return not self._closed and self._thread.is_alive()


def start_viewer(store: WikiStore, port: int = 0, open_browser: bool = True) -> tuple[WikiViewerServer, bool]:
    """Start (or reuse) a viewer for `store.root`. Returns `(server, reused)`."""
    key = store.root.resolve()
    with _ACTIVE_LOCK:
        existing = _ACTIVE.get(key)
        if existing is not None and existing.alive:
            if open_browser:
                webbrowser.open(existing.url)
            return existing, True
        server = WikiViewerServer(store, port=port).start()
        _ACTIVE[key] = server
    if open_browser:
        webbrowser.open(server.url)
    return server, False


def stop_viewer(store: WikiStore) -> bool:
    """Stop the viewer running for `store.root`, if any."""
    key = store.root.resolve()
    with _ACTIVE_LOCK:
        server = _ACTIVE.pop(key, None)
    if server is None:
        return False
    server.stop()
    return True


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Local read-only web viewer for a SOPHIE LLM Wiki.")
    parser.add_argument("wiki_dir", nargs="?", default=".", help="Path to the wiki root directory")
    parser.add_argument("--port", type=int, default=0, help="Port to bind on 127.0.0.1 (default: ephemeral)")
    parser.add_argument("--no-open", action="store_true", help="Do not open a browser window")
    args = parser.parse_args(argv)

    root = Path(args.wiki_dir).expanduser().resolve()
    if not (root / "wiki").is_dir():
        raise SystemExit(f"Not a wiki directory (missing wiki/): {root}")
    store = WikiStore(root)
    server = WikiViewerServer(store, port=args.port).start()
    print(f"SOPHIE Wiki Viewer running at {server.url} (Ctrl+C to stop)")
    if not args.no_open:
        webbrowser.open(server.url)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("\nStopping viewer...")
        server.stop()


# Math in Markdown, shared by the Wiki tab (`_HTML`) and every other viewer tab (`viewer.COMMON_JS`, `mdRender`).
# `$…$` and `\(…\)` inline, `$$…$$` and `\[…\]` display; `\$` is a dollar sign, also inside math (`$\$3{,}125$`).
# A `$` opens math only before a non-space and closes only after a non-space and not before a digit, so prices
# like "$5 and $10" stay text, and a span holding Markdown bold (`** `) or, in a table row, a ` | ` is not math. A bare $
# inside math is read as a dollar sign (`\text{+$833}`). KaTeX (pinned by SRI) loads on first use; until it arrives, or offline, the TeX
# shows as code and is upgraded in place when it does.
MATH_JS = r"""const KATEX_BASE = "https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/";
const KATEX_SRI = {css: "sha384-nB0miv6/jRmo5UMMR1wu3Gz6NLsoTkbqJghGIsx//Rlm+ZU03BU6SQNC66uf4l5+",
                   js: "sha384-7zkQWkzuo3B5mTepMUcHkMB5jZaolc2xDwL6VFqjFALcbeS9Ggm/Yr2r3Dy4lfFg"};
const mathEsc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function mathScan(s, from, close, ok) {
  for (let j = from; j < s.length; j++) {
    if (s.startsWith(close, j) && (!ok || ok(j))) return j;
    if (s[j] === "\\") j++;  // \$ \| \\ … never end math
  }
  return -1;
}
// [{text, raw}] and [{tex, display, raw}] pieces of one line or paragraph.
function mathSegments(s, table = false) {
  s = String(s ?? "");
  const out = []; let text = "", raw = "", i = 0;
  const flush = () => { if (raw) out.push({text, raw}); text = raw = ""; };
  const math = (tex, display, end) => { flush(); out.push({tex, display, raw: s.slice(i, end)}); i = end; };
  while (i < s.length) {
    const c = s[i], d = s[i + 1];
    if (c === "\\" && d === "$") { text += "$"; raw += "\\$"; i += 2; continue; }
    if (c === "\\" && (d === "(" || d === "[")) {
      const j = mathScan(s, i + 2, d === "(" ? "\\)" : "\\]");
      if (j >= 0) { math(s.slice(i + 2, j), d === "[", j + 2); continue; }
    }
    if (c === "$" && d === "$") {
      const j = mathScan(s, i + 2, "$$");
      if (j > i + 2) { math(s.slice(i + 2, j), true, j + 2); continue; }
      text += "$$"; raw += "$$"; i += 2; continue;
    }
    if (c === "$" && d && !/\s/.test(d)) {
      const j = mathScan(s, i + 1, "$", k => !/\s/.test(s[k - 1]) && !/\d/.test(s[k + 1] || ""));
      const span = j >= 0 ? s.slice(i + 1, j) : "";
      if (j >= 0 && !/\*\*(\s|$)|(^|\s)\*\*|`/.test(span) && !(table && /\s\|\s/.test(span))) { math(s.slice(i + 1, j), false, j + 1); continue; }
    }
    text += c; raw += c; i++;
  }
  flush();
  return out;
}
let katexState = "";  // "" not asked for, "loading", "ready"
function loadKatex() {
  if (window.katex || katexState) return;
  katexState = "loading";
  const css = document.createElement("link");
  Object.assign(css, {rel: "stylesheet", href: KATEX_BASE + "katex.min.css", integrity: KATEX_SRI.css, crossOrigin: "anonymous"});
  const js = document.createElement("script");
  Object.assign(js, {src: KATEX_BASE + "katex.min.js", integrity: KATEX_SRI.js, crossOrigin: "anonymous"});
  if (!document.querySelector('link[href*="katex"]')) document.head.appendChild(css);
  const tag = document.querySelector('script[src*="katex"]');  // the Wiki page loads it itself
  const target = tag || js;
  target.addEventListener("load", () => { katexState = "ready"; upgradeMath(document); });
  target.addEventListener("error", () => { katexState = "failed"; });
  if (!tag) document.head.appendChild(js);
}
function upgradeMath(root) {
  if (!window.katex) return;
  root.querySelectorAll(".math-pending").forEach(el => { el.outerHTML = renderMath(el.dataset.tex, el.dataset.display === "1"); });
}
if (!document.getElementById("math-style")) {
  document.head.insertAdjacentHTML("beforeend", `<style id="math-style">
    .katex-display { margin: .6em 0; overflow-x: auto; overflow-y: hidden; padding: 2px 0; }
    .katex { font-size: 1.08em; } .math-pending code { white-space: pre-wrap; }
  </style>`);
  // a page rendered before KaTeX arrived, and inserted after, is upgraded too
  new MutationObserver(() => { if (window.katex && document.querySelector(".math-pending")) upgradeMath(document); })
    .observe(document.documentElement, {childList: true, subtree: true});
  window.addEventListener("load", () => { if (window.katex) upgradeMath(document); });
}
function renderMath(tex, display) {
  tex = String(tex).replace(/(^|[^\\])\$/g, "$1\\$").replace(/(^|[^\\])\$/g, "$1\\$");  // a bare $ is a dollar sign
  if (window.katex) {
    try { return katex.renderToString(tex, {displayMode: display, throwOnError: false}); } catch (_) {}
  }
  loadKatex();
  const tag = display ? "div" : "span";
  return `<${tag} class="math-pending" data-display="${display ? 1 : 0}" data-tex="${mathEsc(tex)}"><code>${mathEsc(tex)}</code></${tag}>`;
}
// Format the text around the math with fmt (escape, bold, links…), then put the rendered math back.
function withMath(s, fmt) {
  const slots = [];
  const src = mathSegments(s).map(g => g.tex === undefined ? g.text
    : (slots.push(renderMath(g.tex, g.display)), `\u0000M${slots.length - 1}\u0000`)).join("");
  return fmt(src).replace(/\u0000M(\d+)\u0000/g, (_, k) => slots[Number(k)]);
}
// A Markdown table row's cells; a | inside math or written \| does not split.
function splitCells(row) {
  const cells = []; let cur = "";
  for (const g of mathSegments(String(row).trim(), true)) {
    if (g.tex !== undefined) { cur += g.raw; continue; }
    for (let i = 0; i < g.raw.length; i++) {
      const c = g.raw[i];
      if (c === "\\" && g.raw[i + 1] === "|") { cur += "|"; i++; }
      else if (c === "|") { cells.push(cur); cur = ""; }
      else cur += c;
    }
  }
  cells.push(cur);
  if (cells.length > 1 && !cells[0].trim()) cells.shift();
  if (cells.length > 1 && !cells[cells.length - 1].trim()) cells.pop();
  return cells.map(c => c.trim());
}
// A display block starts on this line: $$ or \[ (indented too, e.g. under a list item).
const mathBlockOpen = line => /^\s*(\$\$|\\\[)/.test(line);
// Lines from i that form one display block: [tex, next index] or null.
function mathBlock(lines, i) {
  const first = lines[i].trim(), close = first.startsWith("$$") ? "$$" : "\\]";
  const rest = first.slice(2);
  const end = rest.indexOf(close);
  if (end >= 0) return rest.slice(end + 2).trim() ? null : [rest.slice(0, end), i + 1];
  const buf = rest.trim() ? [rest] : [];
  for (let j = i + 1; j < lines.length; j++) {
    const k = lines[j].indexOf(close);
    if (k >= 0) { if (lines[j].slice(0, k).trim()) buf.push(lines[j].slice(0, k)); return [buf.join("\n"), j + 1]; }
    buf.push(lines[j]);
  }
  return null;
}"""


_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>SOPHIE Wiki Viewer</title>
<!-- Local-first: no web fonts (system fonts are used). KaTeX, for math, is pinned by integrity
     hash, so a changed CDN copy is refused and math falls back to plain code text. -->
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css"
      integrity="sha384-nB0miv6/jRmo5UMMR1wu3Gz6NLsoTkbqJghGIsx//Rlm+ZU03BU6SQNC66uf4l5+" crossorigin="anonymous" />
<style>
  :root {
    --bg: #0b0e14;
    --bg-elev: #111622;
    --panel: #0f131d;
    --panel-2: #171d2b;
    --panel-3: #1e2638;
    --border: #232b3d;
    --border-soft: rgba(148, 163, 184, 0.12);
    --text: #e8edf5;
    --text-soft: #c5cedf;
    --muted: #8492a9;
    --accent: #6ea8fe;
    --accent-strong: #93c5fd;
    --accent-soft: rgba(110, 168, 254, 0.13);
    --green: #34d399;
    --green-soft: rgba(52, 211, 153, 0.13);
    --amber: #fbbf24;
    --amber-soft: rgba(251, 191, 36, 0.13);
    --sky: #38bdf8;
    --sky-soft: rgba(56, 189, 248, 0.13);
    --violet: #a78bfa;
    --violet-soft: rgba(167, 139, 250, 0.14);
    --red: #fb7185;
    --red-soft: rgba(251, 113, 133, 0.13);
    --code-bg: #080a0f;
    --shadow: 0 8px 30px rgba(0, 0, 0, 0.35);
    --radius: 12px;
  }
  [data-theme="light"] {
    --bg: #f6f8fc;
    --bg-elev: #ffffff;
    --panel: #ffffff;
    --panel-2: #f1f5f9;
    --panel-3: #e8eef6;
    --border: #e2e8f0;
    --border-soft: rgba(15, 23, 42, 0.08);
    --text: #0f172a;
    --text-soft: #334155;
    --muted: #64748b;
    --accent: #2563eb;
    --accent-strong: #1d4ed8;
    --accent-soft: rgba(37, 99, 235, 0.09);
    --green: #059669;
    --green-soft: rgba(5, 150, 105, 0.10);
    --amber: #b45309;
    --amber-soft: rgba(217, 119, 6, 0.10);
    --sky: #0284c7;
    --sky-soft: rgba(2, 132, 199, 0.10);
    --violet: #7c3aed;
    --violet-soft: rgba(124, 58, 237, 0.10);
    --red: #e11d48;
    --red-soft: rgba(225, 29, 72, 0.09);
    --code-bg: #f8fafc;
    --shadow: 0 4px 20px rgba(15, 23, 42, 0.06);
  }

  * { box-sizing: border-box; }
  html, body {
    height: 100%; margin: 0;
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg); color: var(--text);
    -webkit-font-smoothing: antialiased;
  }
  body { display: flex; flex-direction: column; overflow: hidden; }

  /* Subtle scrollbars */
  ::-webkit-scrollbar { width: 8px; height: 8px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb { background: var(--border); border-radius: 999px; }
  ::-webkit-scrollbar-thumb:hover { background: var(--muted); }

  /* Top header */
  header {
    position: relative;
    height: 58px; display: flex; align-items: center; gap: 14px; padding: 0 18px;
    background: color-mix(in srgb, var(--panel) 88%, transparent);
    backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border); flex-shrink: 0; z-index: 20;
  }
  .progress-bar {
    position: absolute; left: 0; bottom: -1px; height: 2px; width: 0%;
    background: linear-gradient(90deg, var(--accent), var(--violet));
    transition: width 80ms linear;
  }
  .brand {
    display: flex; align-items: center; gap: 9px; border: none; background: transparent;
    color: var(--text); cursor: pointer; padding: 6px 8px; border-radius: 9px; white-space: nowrap;
    font-family: inherit; font-weight: 700; font-size: 14.5px; letter-spacing: -0.01em;
  }
  .brand:hover { background: var(--panel-2); }
  .brand-mark {
    width: 24px; height: 24px; border-radius: 7px; display: grid; place-items: center;
    background: linear-gradient(135deg, var(--accent), var(--violet));
    color: #fff; font-size: 12px; font-weight: 800; box-shadow: 0 2px 10px rgba(110,168,254,0.35);
  }
  .wiki-pill {
    font-size: 11.5px; font-weight: 500; color: var(--muted);
    background: var(--panel-2); border: 1px solid var(--border);
    padding: 2px 8px; border-radius: 999px;
  }

  .search-wrap { position: relative; flex: 1; max-width: 420px; }
  .search-wrap svg {
    position: absolute; left: 11px; top: 50%; transform: translateY(-50%);
    width: 15px; height: 15px; color: var(--muted); pointer-events: none;
  }
  .search-wrap input {
    width: 100%; height: 36px; padding: 0 38px 0 34px; border-radius: 10px;
    border: 1px solid var(--border); background: var(--bg); color: var(--text);
    font-family: inherit; font-size: 13px; outline: none; transition: border-color 140ms, box-shadow 140ms;
  }
  .search-wrap input:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .kbd {
    position: absolute; right: 9px; top: 50%; transform: translateY(-50%);
    font-family: "JetBrains Mono", monospace; font-size: 10.5px; color: var(--muted);
    border: 1px solid var(--border); background: var(--panel-2); border-radius: 5px;
    padding: 1px 6px; pointer-events: none;
  }

  nav.tabs { display: flex; gap: 3px; background: var(--bg); padding: 3px; border-radius: 10px; border: 1px solid var(--border); }
  nav.tabs button {
    height: 29px; padding: 0 12px; border-radius: 7px; border: none;
    background: transparent; color: var(--muted); font-family: inherit;
    font-size: 12.5px; font-weight: 500; cursor: pointer; transition: all 130ms;
  }
  nav.tabs button:hover { color: var(--text); }
  nav.tabs a {  /* the unified viewer's links to its other tabs, styled like the wiki's own */
    height: 29px; padding: 0 12px; border-radius: 7px; display: inline-flex; align-items: center;
    color: var(--muted); text-decoration: none; font-size: 12.5px; font-weight: 500;
  }
  nav.tabs a:hover { color: var(--text); }
  nav.tabs button.active {
    color: var(--text); background: var(--panel-3);
    box-shadow: 0 1px 3px rgba(0,0,0,0.2);
  }
  nav.tabs[data-level="1"] a { padding: 0 18px; font-weight: 600; letter-spacing: .01em; }
  nav.tabs[data-level="1"] a.active { color: var(--text); background: var(--panel-3); box-shadow: 0 1px 2px rgba(0,0,0,.22), inset 0 -2px 0 var(--accent); }
  nav.subtabs {
    display: flex; align-items: center; gap: 6px; padding: 0 20px; min-height: 38px;
    background: var(--panel-2); border-bottom: 1px solid var(--border); flex-shrink: 0; overflow: auto hidden;
    scrollbar-width: thin; z-index: 4;
  }
  nav.subtabs .subtabs-group { display: flex; align-items: center; gap: 4px; }
  nav.subtabs a, nav.subtabs button {
    height: 38px; padding: 0 12px; display: inline-flex; align-items: center; border: none; background: transparent;
    color: var(--muted); text-decoration: none; font-family: inherit; font-size: 12.5px; font-weight: 500;
    cursor: pointer; white-space: nowrap; border-bottom: 2px solid transparent; margin-bottom: -1px;
    transition: color 140ms, border-color 140ms, background 140ms;
  }
  nav.subtabs a:hover, nav.subtabs button:hover { color: var(--text); background: var(--accent-soft); }
  nav.subtabs a.active, nav.subtabs button.active { color: var(--text); border-bottom-color: var(--accent); font-weight: 600; background: transparent; }
  nav.subtabs .subgap { width: 1px; height: 18px; margin: 0 10px; background: var(--border); flex: none; }
  * { scrollbar-width: thin; scrollbar-color: var(--border) transparent; }
  .spacer { flex: 1; }
  .icon-btn {
    height: 34px; min-width: 34px; padding: 0 10px; border-radius: 9px;
    border: 1px solid var(--border); background: var(--panel-2); color: var(--text-soft);
    font-family: inherit; font-size: 12.5px; font-weight: 500; cursor: pointer;
    display: inline-flex; align-items: center; gap: 6px; transition: all 130ms;
  }
  .icon-btn:hover { border-color: var(--accent); color: var(--accent-strong); }

  /* 3-column shell */
  .layout { flex: 1; display: grid; grid-template-columns: 300px 1fr 252px; min-height: 0; }
  .layout.no-right { grid-template-columns: 280px 1fr; }
  aside.left, aside.right {
    background: var(--panel); border-right: 1px solid var(--border);
    overflow-y: auto; padding: 14px;
  }
  aside.right { border-right: none; border-left: 1px solid var(--border); padding: 18px 14px; }
  main { overflow-y: auto; padding: 28px 40px 80px; scroll-behavior: smooth; }
  .article { max-width: 790px; margin: 0 auto; }
  .article.wide { max-width: 1020px; }

  .section-label {
    font-size: 10.5px; text-transform: uppercase; letter-spacing: .08em;
    color: var(--muted); margin: 12px 0 7px; font-weight: 700; display: flex; align-items: center; justify-content: space-between;
  }
  .section-label:first-child { margin-top: 2px; }
  .sort-select {
    font-family: inherit; font-size: 11px; font-weight: 500; text-transform: none; letter-spacing: 0;
    color: var(--text-soft); background: var(--bg); border: 1px solid var(--border);
    border-radius: 7px; padding: 2px 6px; cursor: pointer; outline: none; max-width: 155px;
  }
  .sort-select:hover, .sort-select:focus { border-color: var(--accent); color: var(--text); }
  .pills { display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 10px; }
  .pill {
    font-family: inherit; font-size: 11px; font-weight: 500; padding: 3.5px 9px;
    border-radius: 999px; border: 1px solid var(--border);
    background: var(--bg); color: var(--muted); cursor: pointer; transition: all 120ms;
  }
  .pill:hover { color: var(--text); border-color: var(--muted); }
  .pill.active { background: var(--accent-soft); color: var(--accent-strong); border-color: var(--accent); }

  .list-item {
    display: block; width: 100%; text-align: left; border: 1px solid transparent;
    background: transparent; color: var(--text); padding: 8px 10px; border-radius: 9px;
    cursor: pointer; margin-bottom: 2px; font-family: inherit; transition: all 110ms;
  }
  .list-item:hover { background: var(--panel-2); }
  .list-item.active { background: var(--accent-soft); border-color: rgba(110,168,254,0.28); }
  .list-item .t { font-size: 13px; font-weight: 600; display: block; line-height: 1.32; color: var(--text); }
  .list-item.active .t { color: var(--accent-strong); }
  .list-item .m { font-size: 11px; color: var(--muted); display: flex; align-items: center; gap: 6px; margin-top: 3px; }
  .dot-type { width: 6px; height: 6px; border-radius: 50%; display: inline-block; flex-shrink: 0; }
  .dot-concept { background: var(--accent); }
  .dot-strategy { background: var(--green); }
  .dot-method { background: var(--amber); }
  .dot-source { background: var(--sky); }
  .dot-synthesis { background: var(--violet); }
  .dot-untyped { background: var(--muted); }

  /* Breadcrumbs & article header */
  .crumb-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    margin-bottom: 14px; font-size: 12.5px; color: var(--muted);
  }
  .crumbs { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .crumbs button {
    border: none; background: transparent; color: var(--muted); cursor: pointer;
    font-family: inherit; font-size: 12.5px; padding: 2px 5px; border-radius: 5px;
  }
  .crumbs button:hover { color: var(--accent-strong); background: var(--panel-2); }
  .crumbs code { font-family: "JetBrains Mono", monospace; font-size: 12px; color: var(--text-soft); }

  h1.page-title {
    font-size: 32px; font-weight: 800; letter-spacing: -0.025em;
    margin: 0 0 10px; line-height: 1.18; color: var(--text);
  }
  .page-summary {
    color: var(--text-soft); font-size: 15.5px; margin: 0 0 16px; line-height: 1.6;
  }
  .badges { display: flex; flex-wrap: wrap; gap: 7px; margin: 0 0 24px; padding-bottom: 18px; border-bottom: 1px solid var(--border); }
  .badge {
    font-size: 11.5px; font-weight: 500; padding: 3px 10px; border-radius: 999px;
    background: var(--panel-2); color: var(--text-soft); border: 1px solid var(--border);
  }
  .badge.field { color: var(--accent-strong); border-color: rgba(110,168,254,0.35); background: var(--accent-soft); }
  .badge.type-concept { color: var(--accent-strong); border-color: rgba(110,168,254,0.35); background: var(--accent-soft); }
  .badge.type-strategy { color: var(--green); border-color: rgba(52,211,153,0.35); background: var(--green-soft); }
  .badge.type-method { color: var(--amber); border-color: rgba(251,191,36,0.35); background: var(--amber-soft); }
  .badge.type-source { color: var(--sky); border-color: rgba(56,189,248,0.35); background: var(--sky-soft); }
  .badge.type-synthesis { color: var(--violet); border-color: rgba(167,139,250,0.35); background: var(--violet-soft); }

  /* Home dashboard */
  .hero {
    background: radial-gradient(circle at top right, var(--accent-soft), transparent 55%),
                radial-gradient(circle at bottom left, var(--violet-soft), transparent 55%),
                var(--panel);
    border: 1px solid var(--border); border-radius: 16px; padding: 28px 30px; margin-bottom: 22px;
    box-shadow: var(--shadow);
  }
  .hero h1 { font-size: 28px; font-weight: 800; letter-spacing: -0.025em; margin: 0 0 6px; }
  .hero p { color: var(--muted); font-size: 14.5px; margin: 0; line-height: 1.55; }
  .stats-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-top: 20px; }
  .stat {
    background: var(--bg); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
  }
  .stat .v { font-size: 24px; font-weight: 800; letter-spacing: -0.02em; }
  .stat .k { font-size: 11.5px; color: var(--muted); margin-top: 2px; font-weight: 500; }
  .field-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(195px, 1fr)); gap: 11px; margin-bottom: 24px; }
  .field-card {
    text-align: left; border: 1px solid var(--border); background: var(--panel); color: var(--text);
    border-radius: 12px; padding: 14px 16px; cursor: pointer; font-family: inherit; transition: all 140ms;
  }
  .field-card:hover { border-color: var(--accent); transform: translateY(-1px); box-shadow: var(--shadow); }
  .field-card .name { font-size: 14px; font-weight: 700; display: block; }
  .field-card .cnt { font-size: 12px; color: var(--muted); margin-top: 4px; display: block; }

  /* Markdown typography */
  .md { font-size: 15.2px; line-height: 1.72; color: var(--text-soft); }
  .md h1, .md h2, .md h3, .md h4 { color: var(--text); font-weight: 700; letter-spacing: -0.015em; margin: 1.65em 0 .6em; line-height: 1.3; scroll-margin-top: 18px; }
  .md h1 { font-size: 24px; }
  .md h2 { font-size: 20px; border-bottom: 1px solid var(--border); padding-bottom: 6px; }
  .md h3 { font-size: 16.5px; }
  .md p { margin: .7em 0; }
  .md strong { color: var(--text); font-weight: 600; }
  .md a { color: var(--accent); text-decoration: none; cursor: pointer; font-weight: 500; }
  .md a:hover { text-decoration: underline; }
  .md a.wikilink {
    background: var(--accent-soft); padding: 1px 6px; border-radius: 5px;
    border: 1px solid rgba(110,168,254,0.22); text-decoration: none;
  }
  .md a.wikilink:hover { border-color: var(--accent); text-decoration: none; }
  .md code {
    font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.87em; background: var(--code-bg); color: var(--text);
    padding: 2px 6px; border-radius: 5px; border: 1px solid var(--border-soft);
  }
  .md pre {
    background: var(--code-bg); border: 1px solid var(--border);
    border-radius: 11px; padding: 14px 16px; overflow-x: auto; margin: 1.1em 0;
  }
  .md pre code { background: none; border: none; padding: 0; font-size: 13px; line-height: 1.55; }
  .md blockquote {
    margin: 1.1em 0; padding: 12px 16px; border-left: 3px solid var(--accent);
    background: var(--panel-2); color: var(--text-soft); border-radius: 0 10px 10px 0;
  }
  .md blockquote.callout-tip { border-left-color: var(--green); background: var(--green-soft); }
  .md blockquote.callout-warn { border-left-color: var(--amber); background: var(--amber-soft); }
  .md blockquote.callout-danger { border-left-color: var(--red); background: var(--red-soft); }
  .md hr { border: none; border-top: 1px solid var(--border); margin: 1.8em 0; }
  .md table {
    border-collapse: separate; border-spacing: 0; width: 100%; margin: 1.2em 0;
    font-size: 13px; display: block; overflow-x: auto;
    border: 1px solid var(--border); border-radius: 10px;
  }
  .md th, .md td { padding: 8px 12px; text-align: left; border-bottom: 1px solid var(--border-soft); }
  .md th { background: var(--panel-2); color: var(--text); font-weight: 600; position: sticky; top: 0; }
  .md tr:last-child td { border-bottom: none; }
  .md tbody tr:hover td { background: var(--panel-2); }
  .md ul, .md ol { padding-left: 22px; }
  .md li { margin: 4px 0; }
  .math-block {
    margin: 1.15em 0; overflow-x: auto; overflow-y: hidden; padding: 14px 16px;
    background: var(--panel-2); border: 1px solid var(--border);
    border-radius: 10px; text-align: center;
  }

  /* Right rail */
  .rail-list a {
    display: block; font-size: 12.5px; color: var(--text-soft); text-decoration: none;
    padding: 5px 8px; border-radius: 6px; cursor: pointer; line-height: 1.35;
    border-left: 2px solid transparent; transition: all 110ms;
  }
  .rail-list a:hover { background: var(--panel-2); color: var(--text); }
  .rail-list a.active { color: var(--accent-strong); background: var(--accent-soft); border-left-color: var(--accent); font-weight: 600; }
  .rail-list a.lvl3 { padding-left: 18px; font-size: 12px; color: var(--muted); }
  .rail-list .empty { font-size: 12px; color: var(--muted); padding: 4px 8px; }

  .card {
    background: var(--panel); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 16px 18px; margin-bottom: 14px;
  }
  .card h3 { margin: 0 0 10px; font-size: 14px; font-weight: 700; display: flex; align-items: center; justify-content: space-between; }
  .chip-row { display: flex; flex-wrap: wrap; gap: 6px; }
  .source-chip {
    font-family: "JetBrains Mono", monospace; font-size: 11.5px; color: var(--sky);
    background: var(--sky-soft); border: 1px solid rgba(56,189,248,0.28);
    padding: 3px 8px; border-radius: 6px;
  }
  .ok { color: var(--green); font-weight: 600; }
  .warn { color: var(--amber); font-weight: 600; }
  .err { color: var(--red); font-weight: 600; }
  .toast {
    position: fixed; bottom: 20px; left: 50%; transform: translateX(-50%) translateY(16px);
    background: var(--panel-3); color: var(--text); border: 1px solid var(--border);
    padding: 8px 16px; border-radius: 999px; font-size: 12.5px; font-weight: 500;
    box-shadow: var(--shadow); opacity: 0; pointer-events: none; transition: all 180ms; z-index: 50;
  }
  .toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }

  @media (max-width: 1400px) { header { flex-wrap: wrap; height: auto; min-height: 58px; padding: 8px 18px; } #wikiName { display: none; } nav.tabs { flex-wrap: wrap; } }
  @media (max-width: 1100px) {
    .layout { grid-template-columns: 260px 1fr; }
    aside.right { display: none; }
    .stats-grid { grid-template-columns: repeat(2, 1fr); }
  }
  @media (max-width: 720px) {
    header { flex-wrap: wrap; height: auto; padding: 10px 12px; gap: 8px; }
    #wikiName { display: none; }
    .layout { grid-template-columns: 1fr; }
    aside.left { max-height: 230px; border-right: none; border-bottom: 1px solid var(--border); }
    main { padding: 18px 16px 60px; }
    h1.page-title { font-size: 24px; }
  }
</style>
</head>
<body>
<header>
  <button class="brand" id="homeBtn" title="Library Home (g h)">
    <span class="brand-mark">S</span>
    <span>SOPHIE Wiki</span>
  </button>
  <span class="wiki-pill" id="wikiName">loading…</span>
  <div class="search-wrap">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
    <input id="searchInput" type="search" placeholder="Search pages, formulas, books, or raw files…" />
    <span class="kbd">/</span>
  </div>
  <nav class="tabs" id="tabs">
    <button data-tab="home" class="active">Home</button>
    <button data-tab="pages">Pages</button>
    <button data-tab="catalog">Catalog</button>
    <button data-tab="raw">Raw</button>
    <button data-tab="lint">Lint</button>
    <button data-tab="log">Log</button>
  </nav>
  <div class="spacer"></div>
  <button class="icon-btn" id="themeBtn" title="Toggle light/dark theme (t)">◐ <span id="themeLabel">Light</span></button>
  <div class="progress-bar" id="progressBar"></div>
</header>

<div class="layout" id="layout">
  <aside class="left" id="sidebar"></aside>
  <main id="main"><div class="article" id="article">Loading…</div></main>
  <aside class="right" id="rightRail"></aside>
</div>

<div class="toast" id="toast"></div>

<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"
        integrity="sha384-7zkQWkzuo3B5mTepMUcHkMB5jZaolc2xDwL6VFqjFALcbeS9Ggm/Yr2r3Dy4lfFg" crossorigin="anonymous"></script>
<script>
const PAGE_SORTS = __PAGE_SORTS__;
const state = {
  tab: "home",
  meta: null,
  category: "",
  type: "",
  sort: document.documentElement.getAttribute("data-wiki-sort") || "mtime",
  searchSort: "",
  rawExt: "",
  query: "",
  activePath: null,
  activeDoc: "CATALOG.md",
};

const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmtBytes = b => b >= 1073741824 ? (b/1073741824).toFixed(2)+" GB" : b >= 1048576 ? (b/1048576).toFixed(2)+" MB" : b >= 1024 ? (b/1024).toFixed(1)+" KB" : b+" B";
const fmtMtime = ts => {
  if (!ts) return "";
  const d = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (d < 60) return "just now";
  if (d < 3600) return `${Math.floor(d / 60)}m ago`;
  if (d < 86400) return `${Math.floor(d / 3600)}h ago`;
  if (d < 86400 * 7) return `${Math.floor(d / 86400)}d ago`;
  const dt = new Date(ts * 1000);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
};
const slugId = s => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const typeDot = t => `<span class="dot-type dot-${esc(t || "untyped")}"></span>`;

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), 1800);
}

__MATH_JS__

function renderInline(text) {
  return withMath(text, renderInlineText);
}

function renderInlineText(text) {
  let s = esc(text);
  s = s.replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`);
  s = s.replace(/\[\[([^\]|#]+)(?:#([^\]|]*))?(?:\|([^\]]*))?\]\]/g, (_, target, frag, label) => {
    const lbl = label || target.split("/").pop();
    return `<a class="wikilink" data-wiki="${esc(target)}">${esc(lbl)}</a>`;
  });
  s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, label, href) => {
    if (href.startsWith("/wiki/")) {
      const target = href.slice(6).replace(/\.md$/, "");
      return `<a class="wikilink" data-wiki="${esc(target)}">${label}</a>`;
    }
    if (href.startsWith("#")) return `<a href="${esc(href)}">${label}</a>`;
    if (href.startsWith("catalogs/") || href === "../CATALOG.md" || href === "CATALOG.md") {
      return `<a class="doclink" data-doc="${esc(href.replace(/^\.\.\//, ""))}">${label}</a>`;
    }
    // Only web and mail links: a `javascript:` (or `data:`) link in a page would run script here.
    if (!/^(https?:|mailto:)/i.test(href)) return label;
    return `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${label}</a>`;
  });
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  return s;
}

function renderMarkdown(md) {
  const lines = String(md ?? "").replace(/\r\n/g, "\n").split("\n");
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*```/.test(line)) {
      const buf = []; i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) { buf.push(lines[i]); i++; }
      i++;
      out.push(`<pre><code>${esc(buf.join("\n"))}</code></pre>`);
      continue;
    }
    const block = mathBlockOpen(line) ? mathBlock(lines, i) : null;
    if (block) {
      out.push(`<div class="math-block">${renderMath(block[0].trim(), true)}</div>`);
      i = block[1]; continue;
    }
    if (/^#{1,6}\s+/.test(line)) {
      const m = line.match(/^(#{1,6})\s+(.*)$/);
      const lvl = m[1].length, txt = m[2].trim();
      out.push(`<h${lvl} id="${slugId(txt)}">${renderInline(txt)}</h${lvl}>`);
      i++; continue;
    }
    if (/^---+$/.test(line.trim())) { out.push("<hr />"); i++; continue; }
    if (line.startsWith(">")) {
      const buf = [];
      while (i < lines.length && lines[i].startsWith(">")) { buf.push(lines[i].replace(/^>\s?/, "")); i++; }
      let cls = "";
      if (buf[0] && /^\[!(TIP|NOTE)\]/i.test(buf[0])) { cls = /^\[!TIP\]/i.test(buf[0]) ? "callout-tip" : ""; buf[0] = buf[0].replace(/^\[!(TIP|NOTE)\]\s*/i, ""); }
      if (buf[0] && /^\[!(WARNING|IMPORTANT)\]/i.test(buf[0])) { cls = "callout-warn"; buf[0] = buf[0].replace(/^\[!(WARNING|IMPORTANT)\]\s*/i, ""); }
      if (buf[0] && /^\[!CAUTION\]/i.test(buf[0])) { cls = "callout-danger"; buf[0] = buf[0].replace(/^\[!CAUTION\]\s*/i, ""); }
      out.push(`<blockquote class="${cls}">${buf.filter(Boolean).map(renderInline).join("<br/>")}</blockquote>`);
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && /^\s*\|?[\s:\-|]+\|[\s:\-|]*$/.test(lines[i+1])) {
      const splitRow = splitCells;
      const headers = splitRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim() !== "") {
        rows.push(splitRow(lines[i])); i++;
      }
      out.push(`<table><thead><tr>${headers.map(h => `<th>${renderInline(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => `<td>${renderInline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
      continue;
    }
    if (/^\s*[-*]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*[-*]\s+/, "")); i++; }
      out.push(`<ul>${items.map(it => `<li>${renderInline(it)}</li>`).join("")}</ul>`);
      continue;
    }
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*\d+\.\s+/, "")); i++; }
      out.push(`<ol>${items.map(it => `<li>${renderInline(it)}</li>`).join("")}</ol>`);
      continue;
    }
    if (line.trim() === "") { i++; continue; }
    const para = [];
    while (i < lines.length && lines[i].trim() !== "" && !mathBlockOpen(lines[i]) && !/^(#{1,6}\s|```|>|\s*[-*]\s|\s*\d+\.\s)/.test(lines[i])) {
      para.push(lines[i]); i++;
    }
    out.push(`<p>${renderInline(para.join(" "))}</p>`);
  }
  return out.join("\n");
}

function wireLinks(container) {
  container.querySelectorAll("a.wikilink").forEach(a => {
    a.onclick = e => { e.preventDefault(); openPage(a.dataset.wiki); };
  });
  container.querySelectorAll("a.doclink").forEach(a => {
    a.onclick = e => { e.preventDefault(); state.tab = "catalog"; state.activeDoc = a.dataset.doc; syncTabs(); renderTab(); };
  });
}

async function api(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

function syncTabs() {
  document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === state.tab));
}

async function renderSidebarPages() {
  const sidebar = document.getElementById("sidebar");
  const searching = Boolean(state.query.trim());
  const activeSort = searching ? state.searchSort : state.sort;
  const pages = await api(`/api/pages?category=${encodeURIComponent(state.category)}&type=${encodeURIComponent(state.type)}&q=${encodeURIComponent(state.query)}&sort=${encodeURIComponent(activeSort)}`);
  const catPills = [`<button class="pill ${!state.category ? "active" : ""}" data-cat="">all</button>`]
    .concat(Object.entries(state.meta.categories).map(([c, n]) => `<button class="pill ${state.category === c ? "active" : ""}" data-cat="${esc(c)}">${esc(c)} · ${n}</button>`)).join("");
  const typePills = [`<button class="pill ${!state.type ? "active" : ""}" data-type="">all</button>`]
    .concat(Object.entries(state.meta.types || {}).map(([t, n]) => `<button class="pill ${state.type === t ? "active" : ""}" data-type="${esc(t)}">${typeDot(t)} ${esc(t)} · ${n}</button>`)).join("");
  const sortOpts = (searching ? [`<option value=""${activeSort === "" ? " selected" : ""}>Relevance</option>`] : [])
    .concat(PAGE_SORTS.map(([k, lbl]) => `<option value="${esc(k)}"${activeSort === k ? " selected" : ""}>${esc(lbl)}</option>`)).join("");
  sidebar.innerHTML = `
    <div class="section-label">Fields</div>
    <div class="pills">${catPills}</div>
    <div class="section-label">Type</div>
    <div class="pills">${typePills}</div>
    <div class="section-label">
      <span>Pages <span style="opacity:.75">${pages.length}</span></span>
      <select id="pageSort" class="sort-select" title="Sort pages">${sortOpts}</select>
    </div>
    ${pages.map(p => {
      const mt = fmtMtime(p.mtime);
      const mtTitle = p.mtime ? ` title="${esc(new Date(p.mtime * 1000).toLocaleString())}"` : "";
      return `<button class="list-item ${state.activePath === p.path ? "active" : ""}" data-path="${esc(p.path)}"><span class="t">${esc(p.title)}</span><span class="m">${typeDot(p.type)}<span>${esc(p.category)}</span>${p.type ? `<span>· ${esc(p.type)}</span>` : ""}${mt ? `<span${mtTitle}>· ${esc(mt)}</span>` : ""}</span></button>`;
    }).join("") || '<div style="font-size:12.5px;color:var(--muted);padding:6px">No matching pages</div>'}
  `;
  sidebar.querySelectorAll("[data-cat]").forEach(b => b.onclick = () => { state.category = b.dataset.cat; renderSidebarPages(); });
  sidebar.querySelectorAll("[data-type]").forEach(b => b.onclick = () => { state.type = b.dataset.type; renderSidebarPages(); });
  const sortEl = document.getElementById("pageSort");
  if (sortEl) {
    sortEl.onchange = () => {
      if (searching) {
        state.searchSort = sortEl.value;
      } else {
        state.sort = sortEl.value;
        fetch("/api/prefs", {method: "POST", headers: {"Content-Type": "application/json"},
                             body: JSON.stringify({wiki_sort: state.sort})}).catch(() => {});
      }
      renderSidebarPages();
    };
  }
  sidebar.querySelectorAll("[data-path]").forEach(b => b.onclick = () => openPage(b.dataset.path));
  return pages;
}

async function renderHomeTab() {
  document.getElementById("layout").classList.add("no-right");
  await renderSidebarPages();
  const art = document.getElementById("article");
  art.classList.add("wide");
  const m = state.meta;
  const fieldCount = Object.keys(m.categories).length;
  const lint = await api("/api/lint");
  const fieldCards = Object.entries(m.categories).map(([c, n]) => `
    <button class="field-card" data-field="${esc(c)}">
      <span class="name">${esc(c)}</span>
      <span class="cnt">${n} pages</span>
    </button>
  `).join("");
  const catLinks = (m.docs || []).filter(d => d === "CATALOG.md" || d.startsWith("catalogs/")).map(d => `
    <button class="field-card" data-doc="${esc(d)}">
      <span class="name">${esc(d.replace("catalogs/", "").replace(".md", ""))}</span>
      <span class="cnt">${esc(d)}</span>
    </button>
  `).join("");
  const logData = await api("/api/log");
  art.innerHTML = `
    <div class="hero">
      <h1>${esc(m.name)}</h1>
      <p>${esc(m.about || "Personal quantitative finance, AI/ML, engineering, and career knowledge base — browse synthesized wiki pages, searchable raw books & papers, and link health in one place.")}</p>
      <div class="stats-grid">
        <div class="stat"><div class="v">${m.total_pages}</div><div class="k">Wiki pages</div></div>
        <div class="stat"><div class="v">${m.raw_count}</div><div class="k">Raw files</div></div>
        <div class="stat"><div class="v">${fieldCount}</div><div class="k">Knowledge fields</div></div>
        <div class="stat"><div class="v ${lint.broken_links.length ? 'err' : 'ok'}">${lint.broken_links.length}</div><div class="k">Broken links</div></div>
      </div>
    </div>
    <div class="section-label">Browse by Field</div>
    <div class="field-grid">${fieldCards}</div>
    ${catLinks ? `<div class="section-label">Raw Library Catalogs</div><div class="field-grid">${catLinks}</div>` : ""}
    <div class="card">
      <h3>Recent Activity</h3>
      <ul style="margin:0;padding-left:18px;font-size:13px;color:var(--text-soft)">
        ${logData.entries.slice(-6).reverse().map(e => `<li style="margin:5px 0"><code>${esc(e)}</code></li>`).join("") || "<li>No log entries yet</li>"}
      </ul>
    </div>
  `;
  art.querySelectorAll("[data-field]").forEach(b => b.onclick = () => {
    state.category = b.dataset.field; state.tab = "pages"; state.activePath = null; syncTabs(); renderPagesTab();
  });
  art.querySelectorAll("[data-doc]").forEach(b => b.onclick = () => {
    state.activeDoc = b.dataset.doc; state.tab = "catalog"; syncTabs(); renderCatalogTab();
  });
}

async function openPage(path) {
  state.tab = "pages";
  state.activePath = path;
  syncTabs();
  const layout = document.getElementById("layout");
  layout.classList.remove("no-right");
  const art = document.getElementById("article");
  art.classList.remove("wide");
  art.innerHTML = `<p style="color:var(--muted)">Loading…</p>`;
  try {
    const p = await api("/api/page?path=" + encodeURIComponent(path));
    const typeCls = p.type ? `type-${esc(p.type)}` : "";
    const badges = [
      `<span class="badge field">${esc(p.field || p.category)}</span>`,
      p.type ? `<span class="badge ${typeCls}">${esc(p.type)}</span>` : "",
      p.date ? `<span class="badge">${esc(p.date)}</span>` : "",
      `<span class="badge">${p.words} words</span>`,
      ...(p.labels || []).map(l => `<span class="badge">${esc(l)}</span>`),
    ].filter(Boolean).join("");
    const sourcesHtml = (p.sources && p.sources.length)
      ? `<div class="card" style="margin-top:28px"><h3>Sources</h3><div class="chip-row">${p.sources.map(s => `<span class="source-chip">${esc(s)}</span>`).join("")}</div></div>` : "";
    art.innerHTML = `
      <div class="crumb-row">
        <div class="crumbs">
          <button id="crumbHome">Home</button> <span>/</span>
          <button id="crumbField">${esc(p.field || p.category)}</button> <span>/</span>
          <code>${esc(p.path.split("/").pop())}</code>
        </div>
        <button class="icon-btn" id="copyPathBtn" style="height:28px;font-size:11.5px">Copy link</button>
      </div>
      <h1 class="page-title">${esc(p.title)}</h1>
      ${p.summary ? `<p class="page-summary">${renderInline(p.summary)}</p>` : ""}
      <div class="badges">${badges}</div>
      <div class="md">${renderMarkdown(p.body)}</div>
      ${sourcesHtml}
    `;
    wireLinks(art);
    document.getElementById("crumbHome").onclick = () => { state.tab = "home"; syncTabs(); renderHomeTab(); };
    document.getElementById("crumbField").onclick = () => { state.category = p.category; renderSidebarPages(); };
    document.getElementById("copyPathBtn").onclick = () => {
      navigator.clipboard?.writeText(`[[${p.path}|${p.title}]]`);
      toast(`Copied [[${p.path}|${p.title}]]`);
    };

    const rail = document.getElementById("rightRail");
    const linkList = (arr, empty) => arr.length
      ? arr.map(x => `<a class="wikilink" data-wiki="${esc(x.path)}"${x.exists === false ? ' style="color:var(--red)"' : ""}>${esc(x.title || x.path)}</a>`).join("")
      : `<div class="empty">${empty}</div>`;
    const backlinks = p.links.backlinks || [];
    rail.innerHTML = `
      <div class="section-label">On this page</div>
      <div class="rail-list" id="tocList">${p.outline.length ? p.outline.map(s => `<a class="lvl${s.level}" data-toc="${slugId(s.heading)}" href="#${slugId(s.heading)}">${esc(s.heading)}</a>`).join("") : '<div class="empty">No sections</div>'}</div>
      <div class="section-label" style="margin-top:18px">Outbound <span>${p.links.outbound.length}</span></div>
      <div class="rail-list">${linkList(p.links.outbound, "None")}</div>
      <div class="section-label" style="margin-top:18px">Backlinks <span>${backlinks.length}</span></div>
      <div class="rail-list">${linkList(backlinks, "None")}</div>
      ${p.links.suggestions.length ? `<div class="section-label" style="margin-top:18px">Suggested</div><div class="rail-list">${linkList(p.links.suggestions, "")}</div>` : ""}
    `;
    wireLinks(rail);
    document.getElementById("main").scrollTop = 0;
    document.getElementById("progressBar").style.width = "0%";
    document.querySelectorAll("#sidebar .list-item").forEach(el => el.classList.toggle("active", el.dataset.path === p.path));
  } catch (err) {
    art.innerHTML = `<div class="card err">Could not load <code>${esc(path)}</code>: ${esc(err.message)}</div>`;
  }
}

async function renderPagesTab() {
  const pages = await renderSidebarPages();
  if (!state.activePath && pages.length) {
    await openPage(pages[0].path);
  } else if (state.activePath) {
    await openPage(state.activePath);
  }
}

async function renderCatalogTab() {
  document.getElementById("layout").classList.add("no-right");
  const sidebar = document.getElementById("sidebar");
  const docs = state.meta.docs || [];
  if (!docs.includes(state.activeDoc) && docs.length) state.activeDoc = docs[0];
  sidebar.innerHTML = `<div class="section-label">Docs &amp; Catalogs</div>` +
    docs.map(d => `<button class="list-item ${state.activeDoc === d ? "active" : ""}" data-doc="${esc(d)}"><span class="t">${esc(d.replace("catalogs/", ""))}</span><span class="m">${esc(d)}</span></button>`).join("");
  sidebar.querySelectorAll("[data-doc]").forEach(b => b.onclick = () => { state.activeDoc = b.dataset.doc; renderCatalogTab(); });
  const art = document.getElementById("article");
  art.classList.add("wide");
  const data = await api("/api/doc?name=" + encodeURIComponent(state.activeDoc));
  art.innerHTML = `<div class="md">${renderMarkdown(data.content)}</div>`;
  wireLinks(art);
  document.getElementById("main").scrollTop = 0;
}

async function renderRawTab() {
  document.getElementById("layout").classList.add("no-right");
  const q = state.rawExt && !state.query ? `.${state.rawExt}` : state.query;
  const data = await api("/api/raw?q=" + encodeURIComponent(q));
  const exts = ["", "pdf", "epub", "mobi", "md", "txt", "mp4", "xlsx", "docx"];
  document.getElementById("sidebar").innerHTML = `
    <div class="card"><h3>Raw Library</h3>
      <div style="font-size:22px;font-weight:800">${data.total}</div>
      <div style="font-size:12px;color:var(--muted)">Showing ${data.shown} matching files</div>
    </div>
    <div class="section-label">Quick Format Filter</div>
    <div class="pills">${exts.map(e => `<button class="pill ${state.rawExt === e ? "active" : ""}" data-ext="${e}">${e || "all"}</button>`).join("")}</div>
  `;
  document.querySelectorAll("[data-ext]").forEach(b => b.onclick = () => { state.rawExt = b.dataset.ext; renderRawTab(); });
  const art = document.getElementById("article");
  art.classList.add("wide");
  const rows = data.files.map(f => `<tr><td><strong>${esc(f.name)}</strong></td><td><code>${esc(f.ext || "-")}</code></td><td style="white-space:nowrap">${fmtBytes(f.bytes)}</td><td><code>${esc(f.path)}</code></td></tr>`).join("");
  art.innerHTML = `
    <h1 class="page-title">Raw Files</h1>
    <p class="page-summary">${data.shown} of ${data.total} files${q ? ` matching "${esc(q)}"` : ""}.</p>
    <div class="md"><table><thead><tr><th>File</th><th>Format</th><th>Size</th><th>Path</th></tr></thead><tbody>${rows}</tbody></table></div>
  `;
}

async function renderLintTab() {
  document.getElementById("layout").classList.add("no-right");
  const r = await api("/api/lint");
  document.getElementById("sidebar").innerHTML = `
    <div class="card"><h3>Health Summary</h3>
      <div style="display:grid;gap:6px;font-size:13px">
        <div style="display:flex;justify-content:space-between"><span>Broken links</span><span class="${r.broken_links.length ? 'err' : 'ok'}">${r.broken_links.length}</span></div>
        <div style="display:flex;justify-content:space-between"><span>Collisions</span><span class="${r.category_collisions.length ? 'err' : 'ok'}">${r.category_collisions.length}</span></div>
        <div style="display:flex;justify-content:space-between"><span>Missing frontmatter</span><span class="${r.missing_frontmatter.length ? 'warn' : 'ok'}">${r.missing_frontmatter.length}</span></div>
        <div style="display:flex;justify-content:space-between"><span>Index missing</span><span class="${(r.index_missing||[]).length ? 'warn' : 'ok'}">${(r.index_missing||[]).length}</span></div>
        <div style="display:flex;justify-content:space-between"><span>Orphans</span><span class="warn">${r.orphans.length}</span></div>
      </div>
    </div>
  `;
  const block = (title, items, fmt) => `<div class="card"><h3><span>${title}</span><span class="${items.length ? 'warn' : 'ok'}">${items.length ? items.length : 'Clean ✓'}</span></h3>${items.length ? "<ul style='margin:0;padding-left:18px;font-size:13px'>" + items.slice(0, 80).map(x => `<li style='margin:3px 0'>${fmt(x)}</li>`).join("") + "</ul>" : ""}</div>`;
  const art = document.getElementById("article");
  art.classList.add("wide");
  art.innerHTML = `
    <h1 class="page-title">Wiki Health</h1>
    <p class="page-summary">Automated link, frontmatter, category, and index checks across ${r.pages} pages.</p>
    ${block("Broken Links", r.broken_links, x => `<code>${esc(x)}</code>`)}
    ${block("Category Collisions", r.category_collisions, x => esc(Array.isArray(x) ? x.join(" vs ") : x))}
    ${block("Missing Frontmatter", r.missing_frontmatter, x => `<code>${esc(x)}</code>`)}
    ${block("Index Missing", r.index_missing || [], x => `<a class="wikilink" data-wiki="${esc(x)}"><code>${esc(x)}</code></a>`)}
    ${block("Index Stale", r.index_stale || [], x => `<code>${esc(x)}</code>`)}
    ${block("Orphan Pages", r.orphans, x => `<a class="wikilink" data-wiki="${esc(x)}"><code>${esc(x)}</code></a>`)}
  `;
  wireLinks(art);
}

async function renderLogTab() {
  document.getElementById("layout").classList.add("no-right");
  const data = await api("/api/log");
  document.getElementById("sidebar").innerHTML = `<div class="card"><h3>Audit Log</h3><div style="font-size:13px;color:var(--muted)">${data.entries.length} recent entries</div></div>`;
  const art = document.getElementById("article");
  art.classList.add("wide");
  art.innerHTML = `
    <h1 class="page-title">Wiki Log</h1>
    <div class="card"><ul style="margin:0;padding-left:18px;font-size:13px">${data.entries.slice().reverse().map(e => `<li style="margin:6px 0"><code>${esc(e)}</code></li>`).join("") || "<li>No entries</li>"}</ul></div>
  `;
}

async function renderTab() {
  if (state.tab === "home") return renderHomeTab();
  if (state.tab === "pages") return renderPagesTab();
  if (state.tab === "catalog") return renderCatalogTab();
  if (state.tab === "raw") return renderRawTab();
  if (state.tab === "lint") return renderLintTab();
  if (state.tab === "log") return renderLogTab();
}

// Reading progress + TOC scroll-spy
const mainEl = document.getElementById("main");
mainEl.addEventListener("scroll", () => {
  const max = mainEl.scrollHeight - mainEl.clientHeight;
  document.getElementById("progressBar").style.width = max > 0 ? Math.min(100, (mainEl.scrollTop / max) * 100) + "%" : "0%";
  const tocLinks = document.querySelectorAll("#tocList a");
  if (!tocLinks.length) return;
  let activeId = "";
  document.querySelectorAll("#article .md h2, #article .md h3").forEach(h => {
    if (h.getBoundingClientRect().top <= 140) activeId = h.id;
  });
  tocLinks.forEach(a => a.classList.toggle("active", a.dataset.toc === activeId));
});

// Search & shortcuts
let searchTimer = null;
document.getElementById("searchInput").addEventListener("input", e => {
  state.query = e.target.value;
  state.searchSort = "";
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    if (state.tab === "home") { state.tab = "pages"; syncTabs(); }
    if (state.tab === "pages" || state.tab === "raw") renderTab();
  }, 150);
});
document.addEventListener("keydown", e => {
  const typing = ["INPUT", "TEXTAREA"].includes(document.activeElement.tagName);
  if (e.key === "/" && !typing) { e.preventDefault(); document.getElementById("searchInput").focus(); }
  if (e.key === "Escape" && typing) { document.getElementById("searchInput").blur(); }
  if (e.key === "t" && !typing) { document.getElementById("themeBtn").click(); }
});
document.getElementById("homeBtn").onclick = () => { state.tab = "home"; syncTabs(); renderHomeTab(); };
document.querySelectorAll("#tabs button").forEach(b => b.onclick = () => { state.tab = b.dataset.tab; syncTabs(); renderTab(); });

// The theme is saved by the server (SOPHIE_HOME/viewer.json via /api/prefs), which puts it on <html>
// as it serves the page; localStorage is per origin, and the viewer's port changes every launch.
function applyTheme(t, save) {
  document.documentElement.setAttribute("data-theme", t);
  document.getElementById("themeLabel").textContent = t === "light" ? "Dark" : "Light";
  if (save) fetch("/api/prefs", {method: "POST", headers: {"Content-Type": "application/json"},
                                 body: JSON.stringify({theme: t})}).catch(() => {});
}
document.getElementById("themeBtn").onclick = () => {
  applyTheme(document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light", true);
};
applyTheme(document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark", false);
if (document.documentElement.getAttribute("data-prefs") === "new") {  // adopt an older viewer's choice once
  const old = localStorage.getItem("sophie-wiki-theme");
  if (old === "light" || old === "dark") applyTheme(old, true);
}

(async () => {
  state.meta = await api("/api/meta");
  document.getElementById("wikiName").textContent = `${state.meta.name} · ${state.meta.total_pages}p · ${state.meta.raw_count} raw`;
  const want = new URLSearchParams(location.search).get("page");  // a link from another tab: /?page=field/slug
  if (want) await openPage(want); else await renderHomeTab();
})();
</script>
</body>
</html>
"""
_HTML = _HTML.replace("__MATH_JS__", MATH_JS).replace(
    "__PAGE_SORTS__",
    json.dumps([[k, label] for k, (label, _) in PAGE_SORTS.items()], ensure_ascii=False),
)

if __name__ == "__main__":
    main()
