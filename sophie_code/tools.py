"""Tools SOPHIE has on top of deepagents' built-ins.

deepagents already gives: ls, read_file, write_file, edit_file, glob, grep, execute (shell),
write_todos, and task (subagents). This module adds what a Claude Code-style agent also reaches for:
web_search, web_fetch, exit_plan_mode (how plan mode ends; see PLAN_REMINDER in prompts.py), and
per-session read_document (documents.py) and view_image (asks the session model about a picture).
Add a tool by appending it to DEFAULT_TOOLS; plugins add more through
Plugin.tools.

web_search backends, first one configured wins (SOPHIE_SEARCH forces one by name):
    tavily      TAVILY_API_KEY      search API built for agents
    brave       BRAVE_API_KEY       Brave Search API
    duckduckgo  (no key)            DuckDuckGo's HTML endpoint; the default
Add a backend with @search_backend("name", env="KEY_VAR").
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from html import unescape
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from langchain_core.tools import tool

_SKIP = {"script", "style", "noscript", "svg", "head"}
_BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "section", "article"}


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self.skip += 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    text = "".join(p.parts)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


_UA = {"User-Agent": "Mozilla/5.0 (compatible; sophie-code)"}
# name -> (env var holding the key or None, fn(query, n, key) -> [(title, url, snippet)])
SEARCH_BACKENDS: dict[str, tuple[str | None, Callable]] = {}


def search_backend(name: str, env: str | None = None):
    def deco(fn):
        SEARCH_BACKENDS[name] = (env, fn)
        return fn

    return deco


@search_backend("tavily", env="TAVILY_API_KEY")
def _tavily(query: str, n: int, key: str):
    r = httpx.post("https://api.tavily.com/search", json={"query": query, "max_results": n},
                   headers={"Authorization": f"Bearer {key}"}, timeout=30)
    r.raise_for_status()
    return [(x.get("title", ""), x.get("url", ""), x.get("content", "")) for x in r.json().get("results", [])]


@search_backend("brave", env="BRAVE_API_KEY")
def _brave(query: str, n: int, key: str):
    r = httpx.get("https://api.search.brave.com/res/v1/web/search", params={"q": query, "count": n},
                  headers={"X-Subscription-Token": key, "Accept": "application/json"}, timeout=30)
    r.raise_for_status()
    results = r.json().get("web", {}).get("results", [])
    return [(x.get("title", ""), x.get("url", ""), html_to_text(x.get("description", ""))) for x in results]


_DDG_RESULT = re.compile(
    r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</a>', re.S)


@search_backend("duckduckgo")
def _duckduckgo(query: str, n: int, key: str | None):
    r = httpx.post("https://html.duckduckgo.com/html/", data={"q": query}, headers=_UA,
                   timeout=30, follow_redirects=True)
    r.raise_for_status()
    out = []
    for href, title, snippet in _DDG_RESULT.findall(r.text):
        if "uddg=" in href:  # DuckDuckGo wraps result links in a redirect
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
        if "duckduckgo.com/y.js" in href:  # an ad
            continue
        out.append((unescape(re.sub("<[^>]+>", "", title)), href, unescape(re.sub("<[^>]+>", "", snippet))))
        if len(out) >= n:
            break
    return out


def _pick_backend() -> tuple[str, Callable, str | None]:
    forced = os.environ.get("SOPHIE_SEARCH")
    for name, (env, fn) in SEARCH_BACKENDS.items():
        key = os.environ.get(env) if env else None
        if forced == name or (not forced and (env is None or key)):
            return name, fn, key
    raise RuntimeError(f"unknown SOPHIE_SEARCH backend {forced!r}; known: {', '.join(SEARCH_BACKENDS)}")


@tool
def web_search(query: str, max_results: int = 8) -> str:
    """Search the internet. Returns titles, URLs and snippets; read a promising result with
    web_fetch. Use for recent facts, library docs, error messages, or anything not in the repo."""
    try:
        name, fn, key = _pick_backend()
        results = fn(query, max(1, min(max_results, 20)), key)
    except Exception as exc:  # noqa: BLE001 - the model should see why search failed
        return f"error: search failed: {exc}"
    if not results:
        return f"no results ({name})"
    lines = [f"{i}. {t}\n   {u}\n   {snip[:300]}" for i, (t, u, snip) in enumerate(results, 1)]
    return f"[{name}] {query}\n\n" + "\n".join(lines)


@tool
def web_fetch(url: str, max_chars: int = 20000) -> str:
    """Fetch an http(s) URL and return its readable text (HTML is stripped to plain text).
    Use for documentation, issues, or any page the user names. Output is cut at max_chars."""
    if not url.startswith(("http://", "https://")):
        return "error: only http(s) URLs can be fetched"
    try:
        r = httpx.get(url, follow_redirects=True, timeout=20, headers=_UA)
    except httpx.HTTPError as exc:
        return f"error: {exc}"
    kind = r.headers.get("content-type", "")
    if "html" in kind:
        body = html_to_text(r.text)
    elif kind.startswith("text/") or "json" in kind or "xml" in kind:
        body = r.text
    else:
        return f"HTTP {r.status_code}: {kind or 'unknown'} content ({len(r.content)} bytes) is not text"
    cut = f"\n\n[cut at {max_chars} of {len(body)} chars]" if len(body) > max_chars else ""
    return f"HTTP {r.status_code} {r.url}\n\n{body[:max_chars]}{cut}"


@tool
def exit_plan_mode(plan: str) -> str:
    """Present your plan to the user for approval and leave plan mode. Call this only in plan mode,
    once you have researched enough to give a concrete plan: the files to change, the changes, and
    how you will verify them, as Markdown. The user approves it or asks you to keep planning."""
    return ("The user approved the plan. Plan mode is off: carry it out now, tracking the steps "
            "with write_todos, and verify the result.")


DEFAULT_TOOLS = [web_search, web_fetch, exit_plan_mode]

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
               ".webp": "image/webp", ".bmp": "image/bmp"}
MAX_IMAGE_BYTES = 20_000_000


def resolve_path(path: str, cwd: Path) -> Path:
    """A path as the agent writes it: virtual (`/src/a.pdf` = inside the workspace), relative, or a
    real absolute path (read-only tools may read outside the workspace, e.g. ~/Downloads)."""
    inside = (cwd / path.lstrip("/\\")).resolve()
    if inside.exists():
        return inside
    real = Path(path).expanduser()
    return real if real.is_absolute() and real.exists() else inside


def make_workspace_tools(cwd: Path, llm) -> list:
    """Tools bound to this session's workspace and model. Both only read."""
    from . import documents

    @tool
    def read_document(path: str, pages: str | None = None, sheet: str | None = None,
                      rows: int = 30, offset: int = 0) -> str:
        """Read a document or data file that read_file cannot: PDF (pages="2-5"), Word .docx,
        PowerPoint .pptx, Excel .xlsx/.xls (sheet= name or index), CSV/TSV, Parquet, JSON, Jupyter
        .ipynb. Tables come back as shape, columns, types and `rows` rows from `offset`.
        `path` is a workspace path like /data/x.parquet, or an absolute path."""
        p = resolve_path(path, cwd)
        if not p.is_file():
            return f"error: no file at {path}"
        return documents.read(p, pages=pages, sheet=sheet, rows=rows, offset=offset)

    @tool
    def view_image(path: str, question: str = "Describe this image in detail, including any text in it.") -> str:
        """Look at an image (png, jpg, gif, webp, bmp): screenshots, charts, diagrams, photos.
        Ask a specific question to get a specific answer. `path` is a workspace path or absolute."""
        import base64

        from langchain_core.messages import HumanMessage

        p = resolve_path(path, cwd)
        mime = IMAGE_TYPES.get(p.suffix.lower())
        if not p.is_file():
            return f"error: no file at {path}"
        if mime is None:
            return f"error: not an image type I can view ({', '.join(IMAGE_TYPES)})"
        if p.stat().st_size > MAX_IMAGE_BYTES:
            return "error: image larger than 20 MB"
        data = base64.b64encode(p.read_bytes()).decode()
        msg = HumanMessage(content=[
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}},
        ])
        try:
            reply = llm.invoke([msg])
        except Exception as exc:  # noqa: BLE001 - e.g. a text-only model or server without --mmproj
            return (f"error: the model could not take the image ({exc}). A local llama-server needs "
                    "--mmproj for vision (see docs/MANUAL.md).")
        return getattr(reply, "text", None) or str(reply.content)

    return [read_document, view_image]
