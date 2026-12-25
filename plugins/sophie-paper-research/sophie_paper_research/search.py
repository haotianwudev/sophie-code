"""Finding papers online: arXiv and Semantic Scholar (both free, no key). `web_search` stays the fallback
for SSRN and journals, which have no open search API."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import httpx

UA = {"User-Agent": "sophie-paper-research (local research assistant)"}
ARXIV = "https://export.arxiv.org/api/query"
S2 = "https://api.semanticscholar.org/graph/v1/paper/search"
_ATOM = {"a": "http://www.w3.org/2005/Atom"}


def _clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def arxiv(query: str, limit: int = 5, timeout: float = 15) -> list[dict]:
    r = httpx.get(ARXIV, params={"search_query": f"all:{query}", "start": 0, "max_results": limit},
                  headers=UA, timeout=timeout, follow_redirects=True)
    r.raise_for_status()
    out = []
    for e in ET.fromstring(r.text).findall("a:entry", _ATOM):
        link = _clean(e.findtext("a:id", "", _ATOM))
        pdf = next((x.get("href") for x in e.findall("a:link", _ATOM) if x.get("title") == "pdf"), "")
        out.append({"source": "arXiv", "title": _clean(e.findtext("a:title", "", _ATOM)),
                    "authors": ", ".join(_clean(a.findtext("a:name", "", _ATOM)) for a in e.findall("a:author", _ATOM)),
                    "year": _clean(e.findtext("a:published", "", _ATOM))[:4], "venue": "arXiv", "doi": "",
                    "url": link, "pdf_url": pdf, "abstract": _clean(e.findtext("a:summary", "", _ATOM))[:600],
                    "citations": None})
    return out


def semantic_scholar(query: str, limit: int = 5, timeout: float = 15) -> list[dict]:
    r = httpx.get(S2, params={"query": query, "limit": limit,
                              "fields": "title,authors,year,venue,externalIds,url,openAccessPdf,abstract,citationCount"},
                  headers=UA, timeout=timeout)
    r.raise_for_status()
    out = []
    for p in r.json().get("data") or []:
        ids = p.get("externalIds") or {}
        out.append({"source": "Semantic Scholar", "title": _clean(p.get("title")),
                    "authors": ", ".join(a.get("name", "") for a in (p.get("authors") or [])[:6]),
                    "year": str(p.get("year") or ""), "venue": _clean(p.get("venue")), "doi": ids.get("DOI", ""),
                    "url": p.get("url", ""), "pdf_url": (p.get("openAccessPdf") or {}).get("url", ""),
                    "abstract": _clean(p.get("abstract"))[:600], "citations": p.get("citationCount")})
    return out


def online(query: str, limit: int = 5) -> tuple[list[dict], list[str]]:
    """Both sources; (results, problems). A source that is down or rate-limited is reported, not raised."""
    results, problems = [], []
    for name, fn in (("Semantic Scholar", semantic_scholar), ("arXiv", arxiv)):
        try:
            results += fn(query, limit)
        except (httpx.HTTPError, ET.ParseError, ValueError) as exc:
            problems.append(f"{name}: {type(exc).__name__} {str(exc)[:120]}")
    return results, problems


def fmt(r: dict) -> str:
    cites = f" · cited {r['citations']}" if r.get("citations") is not None else ""
    pdf = f"\n  pdf: {r['pdf_url']}" if r.get("pdf_url") else "\n  pdf: none open (try the DOI page, SSRN, or ask the user)"
    return (f"- {r['title']} — {r['authors'] or '?'} ({r['year'] or '?'}{', ' + r['venue'] if r.get('venue') else ''})"
            f" [{r['source']}{cites}]\n  {r['url'] or ''}{' · doi ' + r['doi'] if r.get('doi') else ''}{pdf}"
            + (f"\n  {r['abstract'][:300]}" if r.get("abstract") else ""))
