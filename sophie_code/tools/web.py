"""Web tools: web_search (a backend registry) and web_fetch.

web_search backends, first one configured wins (SOPHIE_SEARCH forces one by name):
    tavily      TAVILY_API_KEY      search API built for agents
    brave       BRAVE_API_KEY       Brave Search API
    duckduckgo  (no key)            DuckDuckGo's HTML endpoint; the default
Add a backend with @search_backend("name", env="KEY_VAR").
"""

from __future__ import annotations

import os
import re
import ssl
from contextlib import contextmanager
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


class TransientHTTPError(RuntimeError):
    """A 429 or 5xx answer: worth retrying (core.errors.transient knows this name)."""


MAX_FETCH_BYTES = 5_000_000


def _raise_transient(exc: httpx.HTTPStatusError) -> None:
    code = exc.response.status_code
    if code == 429 or code >= 500:
        raise TransientHTTPError(f"HTTP {code} from {exc.request.url}") from exc


class CertificateError(RuntimeError):
    """A site whose certificate cannot be verified: the same on every try, so it is not retried."""


def _verify():
    """How a page's certificate is checked: by the operating system, as a browser does (truststore). On Windows and
    macOS that also fetches an intermediate certificate the site forgot to send, and knows certificates installed on
    this machine; httpx's own list does neither. SSL_CERT_FILE / SSL_CERT_DIR still win: httpx reads them itself."""
    if os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return True
    import truststore

    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


@contextmanager
def _get(url: str, timeout: float):
    """A streamed GET for any site on the web, its certificate always checked."""
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=timeout, headers=_UA, verify=_verify()) as r:
            yield r
    except httpx.ConnectError as exc:
        if "CERTIFICATE_VERIFY_FAILED" not in str(exc):
            raise
        raise CertificateError(f"the certificate of {urlparse(url).hostname} (or of a site it redirects to) could "
                               f"not be verified, so nothing was read: {exc}") from exc


@tool
def web_search(query: str, max_results: int = 8) -> str:
    """Search the internet. Returns titles, URLs and snippets; read a promising result with
    web_fetch. Use for recent facts, library docs, error messages, or anything not in the repo."""
    # Network errors, timeouts, 429 and 5xx raise: ToolRetryMiddleware retries them, then
    # ToolErrorMiddleware turns what is left into an error result (core/errors.py). Permanent
    # problems (a bad key, a 4xx) come back as text the model can act on.
    try:
        name, fn, key = _pick_backend()
        results = fn(query, max(1, min(max_results, 20)), key)
    except httpx.HTTPStatusError as exc:
        _raise_transient(exc)
        return f"error: search failed: HTTP {exc.response.status_code}"
    except RuntimeError as exc:  # an unknown SOPHIE_SEARCH backend
        if isinstance(exc, TransientHTTPError):
            raise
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
    # Streamed: the type and size are checked before the body is read, and at most MAX_FETCH_BYTES
    # are read, so a large binary is never downloaded. Transient failures raise (see web_search).
    try:
        return _fetch_text(url, max_chars)
    except CertificateError as exc:
        return f"error: {exc}. Retrying will not help: look for another source."


def _fetch_text(url: str, max_chars: int) -> str:
    with _get(url, timeout=20) as r:
        try:
            r.raise_for_status()
        except httpx.HTTPStatusError as exc:
            _raise_transient(exc)
            return f"HTTP {r.status_code} {r.url}: {r.reason_phrase}"
        kind = r.headers.get("content-type", "").lower()  # header values are case-sensitive; types are not
        if not ("html" in kind or kind.startswith("text/") or "json" in kind or "xml" in kind):
            size = r.headers.get("content-length", "unknown")
            return f"HTTP {r.status_code}: {kind or 'unknown'} content ({size} bytes) is not text"
        raw, truncated = bytearray(), False
        for chunk in r.iter_bytes():
            raw += chunk
            if len(raw) >= MAX_FETCH_BYTES:
                truncated = True
                break
        text = raw.decode(r.encoding or "utf-8", errors="replace")
    body = html_to_text(text) if "html" in kind else text
    cut = f"\n\n[cut at {max_chars} of {len(body)} chars]" if len(body) > max_chars else ""
    more = f"\n[stopped reading at {MAX_FETCH_BYTES:,} bytes]" if truncated else ""
    return f"HTTP {r.status_code} {r.url}\n\n{body[:max_chars]}{cut}{more}"


class DownloadError(ValueError):
    """A download that was refused: wrong content, too big, or the target already exists."""


def download(url: str, dest, magic: bytes | None = b"%PDF", max_bytes: int = 60_000_000,
             overwrite: bool = False) -> dict:
    """Save an http(s) URL to `dest` (a file path), streamed, at most `max_bytes`. `magic` = the bytes the
    file must start with (a PDF by default), checked before anything is written; written to a temporary
    file and renamed, so a failed download leaves nothing behind. Transient failures raise
    TransientHTTPError like web_fetch; refusals raise DownloadError. Returns {path, bytes, url}."""
    from pathlib import Path

    dest = Path(dest)
    if not url.startswith(("http://", "https://")):
        raise DownloadError("only http(s) URLs can be downloaded")
    if dest.exists() and not overwrite:
        raise DownloadError(f"{dest.name} already exists")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    try:
        with _get(url, timeout=60) as r:
            try:
                r.raise_for_status()
            except httpx.HTTPStatusError as exc:
                _raise_transient(exc)
                raise DownloadError(f"HTTP {r.status_code} {r.url}: {r.reason_phrase}") from exc
            size, head = 0, b""
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes():
                    if magic and len(head) < len(magic):
                        head += chunk[: len(magic) - len(head)]
                        if len(head) >= len(magic) and not head.startswith(magic):
                            kind = r.headers.get("content-type", "unknown")
                            raise DownloadError(f"not the expected file ({kind}, starts {head[:12]!r}); "
                                                "the link may be a landing page, not the file")
                    size += len(chunk)
                    if size > max_bytes:
                        raise DownloadError(f"larger than {max_bytes:,} bytes")
                    f.write(chunk)
            if magic and not head.startswith(magic):
                raise DownloadError("empty or not the expected file")
            final = str(r.url)
        tmp.replace(dest)
        return {"path": dest, "bytes": size, "url": final}
    except CertificateError as exc:
        raise DownloadError(f"{exc}. Retrying will not help: look for another copy, or ask the user to download "
                            "it in a browser and give the file's path") from exc
    finally:
        tmp.unlink(missing_ok=True)
