"""sophie-paper-research: the library model, import of the hand-made library, the tools, search, the viewer tab."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from sophie_code.extensions.wiki import WikiStore, parse_frontmatter
from sophie_paper_research import score as scoring
from sophie_paper_research.library import Library, later
from sophie_paper_research.migrate import migrate, parse_candidates
from sophie_paper_research.tools import make_tools

OLD_PAGE = """---
path: options-vol/bates-2008-market-for-crash-risk
title: "The Market for Crash Risk"
field: options-vol
type: source
date: 2026-12-24
summary: "Crash-averse investors pay put writers."
labels: ["Research Paper", "Relevance: High"]
topics: ["tail-risk"]
sources: ["raw/papers/option-writing/bates-2008-market-for-crash-risk.pdf"]
related: [options-vol/tail-risk-skew]
---

- **Authors:** David S. Bates
- **Year:** 2008 (Journal of Economic Dynamics and Control)
- **Link:** [https://www.nber.org/papers/w8557](https://www.nber.org/papers/w8557)

## Testable Hypothesis

Put writers earn a premium for insuring crash-averse investors.

## Relevance to Personal Trading

High: the core of SPX put writing.

## Notable Citations to Follow Up

- Bakshi and Kapadia (2001)
"""

REVIEW = """---
path: synthesis/option-writing-paper-review
title: "Option-Writing Papers: Relevance & Citation Review"
type: synthesis
date: 2026-12-24
---

| Paper | Relevance | Summary Rationale | Citations Surfaced |
|---|---|---|---|
| [[options-vol/bates-2008-market-for-crash-risk|The Market for Crash Risk]] | High | Why put writers earn high Sharpe ratios. | 3 |
"""

CANDIDATES = """# Candidates

| Title (best guess) | Authors / Year | Why it looks worth getting | Tags | Surfaced by | Doc ID Source | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Delta-Hedged Gains and the Negative Market Volatility Risk Premium | Bakshi, Gurdip, and Nikunj Kapadia (2001) | Directly measures the VRP | vrp | [bates-2008] | | |
| Puts | Calls: a tale | Someone (2010) | has a bar in its title | | | | |
"""


@pytest.fixture
def wiki(tmp_path):
    root = tmp_path / "wiki-root"
    (root / "wiki" / "options-vol").mkdir(parents=True)
    (root / "wiki" / "synthesis").mkdir(parents=True)
    (root / "wiki" / "options-vol" / "tail-risk-skew.md").write_text(
        "---\ntitle: \"Tail Risk\"\ndate: 2026-01-01\n---\n\n## Overview\nSkew.\n", encoding="utf-8")
    (root / "wiki" / "options-vol" / "bates-2008-market-for-crash-risk.md").write_text(OLD_PAGE, encoding="utf-8")
    (root / "wiki" / "synthesis" / "option-writing-paper-review.md").write_text(REVIEW, encoding="utf-8")
    pdfs = root / "raw" / "papers" / "option-writing"
    pdfs.mkdir(parents=True)
    (pdfs / "bates-2008-market-for-crash-risk.pdf").write_bytes(b"%PDF-1.4 fake")
    (root / "raw" / "papers" / "A Five-Factor Model - Fama, French (2014).pdf").write_bytes(b"%PDF-1.4 fake")
    home = tmp_path / "home"
    cands = home / "projects" / "paper-library" / "candidates"
    cands.mkdir(parents=True)
    (cands / "vrp-option-writing.md").write_text(CANDIDATES, encoding="utf-8")
    return root, home


def tools_for(lib, home, **settings):
    s = SimpleNamespace(home=home, project=None, quant_data_dir=None, qlib_python=None, **settings)
    return {t.name: t for t in make_tools(lib, s)}


def test_wiki_keeps_fields_it_does_not_manage(tmp_path):
    store = WikiStore(tmp_path)
    (tmp_path / "wiki").mkdir()
    store.write_page(path="a/b", title="B", body="## Overview\nx", extra={"paper_status": "scored", "paper_runs": ["r1", "r2"]})
    store.write_page(path="a/b", title="B2", body="## Overview\ny")              # a plain update keeps them
    meta, body = parse_frontmatter((tmp_path / "wiki" / "a" / "b.md").read_text(encoding="utf-8"))
    assert meta["paper_status"] == "scored" and meta["paper_runs"] == ["r1", "r2"] and meta["title"] == "B2"
    store.set_fields("a/b", {"paper_status": "tested", "paper_runs": None})       # None removes a key
    meta, body2 = parse_frontmatter((tmp_path / "wiki" / "a" / "b.md").read_text(encoding="utf-8"))
    assert meta["paper_status"] == "tested" and "paper_runs" not in meta and body2.strip() == body.strip()


def test_score_total_and_rubric():
    assert scoring.total({k: 5 for k in scoring.KEYS}) == 100 and scoring.total({k: 1 for k in scoring.KEYS}) == 0
    assert sum(w for _, w, *_ in scoring.RUBRIC) == 100
    assert scoring.check({"relevance": 6}) and scoring.check({k: 3 for k in scoring.KEYS}) is None
    assert later("tested", "summarized") == "tested" and later("fetched", "summarized") == "summarized"


def test_candidate_rows_with_a_bar_in_the_title():
    rows = parse_candidates(CANDIDATES)
    assert rows[0]["authors"].startswith("Bakshi") and rows[0]["year"] == "2001"
    assert rows[1]["title"] == "Puts | Calls: a tale" and rows[1]["year"] == "2010"


def test_import_then_score_save_and_test(wiki, monkeypatch):
    root, home = wiki
    lib = Library(WikiStore(root), home)
    papers = {p.slug: p for p in lib.papers()}
    assert papers["bates-2008-market-for-crash-risk"].relevance == "High"
    assert papers["a-five-factor-model-fama-french-2014"].status == "fetched"          # a PDF with no page yet
    assert migrate(lib, home / "projects" / "paper-library" / "candidates", dry_run=True)["fields_set"] > 0
    rep = migrate(lib, home / "projects" / "paper-library" / "candidates")
    assert rep["candidates_added"] == 2 and Path(rep["backup"]).is_file()
    page = (root / "wiki" / "options-vol" / "bates-2008-market-for-crash-risk.md").read_text(encoding="utf-8")
    meta, body = parse_frontmatter(page)
    assert meta["paper_status"] == "summarized" and meta["paper_authors"] == "David S. Bates" and meta["paper_year"] == "2008"
    assert meta["paper_note"].startswith("Why put writers") and "## Testable Hypothesis" in body   # body untouched
    review = (root / "wiki" / "synthesis" / "option-writing-paper-review.md").read_text(encoding="utf-8")
    assert "[[options-vol/bates-2008-market-for-crash-risk|The Market for Crash Risk]]" in review
    assert migrate(lib, home / "projects" / "paper-library" / "candidates")["fields_set"] == 0     # runs once

    t = tools_for(lib, home)
    assert "Error" in t["paper_score"].invoke({"slug": "bates-2008-market-for-crash-risk", "relevance": 9, "evidence": 4,
                                               "replicable": 4, "risk": 4, "novelty": 3, "why": {}})
    out = t["paper_score"].invoke({"slug": "bates-2008-market-for-crash-risk", "relevance": 5, "evidence": 4,
                                   "replicable": 4, "risk": 4, "novelty": 3, "why": {"relevance": "SPX puts"}})
    assert out.startswith("bates-2008-market-for-crash-risk: 80/100 (High)")
    meta, body = parse_frontmatter((root / "wiki" / "options-vol" / "bates-2008-market-for-crash-risk.md").read_text(encoding="utf-8"))
    assert meta["paper_score"] == "80" and "relevance 5" in meta["paper_scores"] and meta["labels"] == ["Research Paper", "Relevance: High"]
    assert "## Score\n**80/100**" in body and body.index("## Score") < body.index("## Notable Citations")

    saved = t["paper_save"].invoke({
        "slug": "bates-2008-market-for-crash-risk", "area": "options-vol", "title": "The Market for Crash Risk",
        "summary": "Why index puts are expensive.", "overview": "Crash-averse investors buy puts.",
        "claim": "Selling OTM SPX puts earns a premium.", "method": "Equilibrium model, 1988-1993.",
        "results": "Puts overpriced by x.", "trading": "Test on spx_chain.",
        "citations": [{"title": "Expected Option Returns", "authors": "Coval, Shumway", "year": 2001, "why": "straddles"}],
        "related": ["options-vol/tail-risk-skew", "options-vol/nope"]})
    assert "1 citations added" in saved and "options-vol/nope" in saved
    meta, body = parse_frontmatter((root / "wiki" / "options-vol" / "bates-2008-market-for-crash-risk.md").read_text(encoding="utf-8"))
    assert meta["paper_score"] == "80" and meta["paper_status"] == "scored"               # a re-save keeps the stage
    assert "## Testable Claim\nSelling OTM SPX puts" in body and "- [[options-vol/tail-risk-skew|Tail Risk]]" in body and "| relevance | 30% | 5/5 | SPX puts |" in body
    assert list((home / "papers" / "history").rglob("*.md"))                                 # the old page was backed up
    assert lib.index.candidates(query="expected option returns")

    from sophie_code.quant import runner

    monkeypatch.setattr(runner, "run_spec", lambda home_, spec, project=None: {"run_id": "abc123", "spec": spec,
                                                                                "engine": "options", "data": "spx", "metrics": {}})
    monkeypatch.setattr(runner, "format_run", lambda run, home_=None: f"run {run['run_id']}")
    out = t["paper_test"].invoke({"slug": "bates-2008-market-for-crash-risk", "spec": {"name": "puts"}, "claim": "premium"})
    assert "linked to options-vol/bates-2008-market-for-crash-risk" in out
    t["paper_verdict"].invoke({"slug": "bates-2008-market-for-crash-risk", "verdict": "holds before 2018 (run abc123)", "holds": "partly"})
    p = lib.get("bates-2008-market-for-crash-risk")
    assert p.runs == ["abc123"] and p.status == "verdict" and p.holds == "partly"
    assert [e["kind"] for e in lib.index.events("bates-2008-market-for-crash-risk")][:3] == ["verdict", "tested", "summarized"]
    status = t["papers_status"].invoke({})
    assert "verdict 1" in status and "fetched 1" in status and "backlog" in status
    assert "bates-2008" in t["paper_list"].invoke({"min_score": 50})


def test_download_refuses_pages_and_never_overwrites(tmp_path):
    from sophie_code.tools.web import DownloadError, download

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"%PDF-1.7 real enough" if self.path == "/p.pdf" else b"<html>landing page</html>"
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf" if self.path == "/p.pdf" else "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        got = download(base + "/p.pdf", tmp_path / "a" / "p.pdf")
        assert got["bytes"] == 20 and (tmp_path / "a" / "p.pdf").read_bytes().startswith(b"%PDF")
        with pytest.raises(DownloadError, match="already exists"):
            download(base + "/p.pdf", tmp_path / "a" / "p.pdf")
        with pytest.raises(DownloadError, match="landing page"):
            download(base + "/x", tmp_path / "a" / "x.pdf")
        assert not (tmp_path / "a" / "x.pdf").exists() and not list((tmp_path / "a").glob("*.part"))
    finally:
        srv.shutdown()


def test_online_search_reports_a_source_that_is_down(monkeypatch):
    import httpx

    from sophie_paper_research import search

    def fake_get(url, **kw):
        if "semanticscholar" in url:
            raise httpx.ConnectError("down")
        feed = ("<feed xmlns='http://www.w3.org/2005/Atom'><entry><id>http://arxiv.org/abs/1</id><title>Deep Hedging</title>"
                "<published>2018-02-08</published><author><name>H. Buehler</name></author><summary>s</summary>"
                "<link title='pdf' href='http://arxiv.org/pdf/1'/></entry></feed>")
        return httpx.Response(200, text=feed, request=httpx.Request("GET", url))

    monkeypatch.setattr(search.httpx, "get", fake_get)
    found, problems = search.online("deep hedging")
    assert found[0]["title"] == "Deep Hedging" and found[0]["pdf_url"] == "http://arxiv.org/pdf/1"
    assert problems and problems[0].startswith("Semantic Scholar")


def test_plugin_loads_with_a_wiki_and_the_viewer_tab(wiki):
    from sophie_code.extensions.viewer import nav_with_tabs
    from sophie_paper_research import plugin, viewer

    root, home = wiki
    ctx = SimpleNamespace(settings=SimpleNamespace(home=home, wiki_dir=str(root), project=None), cwd=root, llm=None)
    p = plugin.load(ctx)
    assert p.name == "papers" and {"paper_fetch", "paper_save", "papers_import"} == set(p.ask_before)
    assert p.commands[0].name == "/papers" and "relevance" in p.prompt and "30%" in p.prompt
    assert plugin.load(SimpleNamespace(settings=SimpleNamespace(home=home, wiki_dir=str(root / "nope")), cwd=home)) is None

    store = WikiStore(root)
    code, data = viewer.api("/api/papers", {}, home, store)
    assert code == 200 and {x["slug"] for x in data["papers"]} >= {"bates-2008-market-for-crash-risk"}
    code, one = viewer.api("/api/papers/one", {"slug": ["bates-2008-market-for-crash-risk"]}, home, store)
    assert code == 200 and "Testable Hypothesis" in one["body"]
    assert viewer.api("/api/papers/one", {"slug": ["nope"]}, home, store)[0] == 404
    assert viewer.api("/api/papers", {}, home, None)[0] == 404
    tab = viewer.tab()
    html = nav_with_tabs('<nav class="tabs"><a href="/">Wiki</a></nav>', [tab])
    assert '<a href="/papers">Papers</a></nav>' in html and nav_with_tabs(html, [tab]) == html


def test_papers_command_numbered(wiki):
    from sophie_paper_research import plugin

    root, home = wiki
    ctx = SimpleNamespace(settings=SimpleNamespace(home=home, wiki_dir=str(root), project=None), cwd=root, llm=None)
    cmd = plugin.load(ctx).commands[0]
    out = []
    app = SimpleNamespace(info=lambda t, *a: out.append(t), markdown=out.append, submit=lambda *a, **k: out.append("submitted"))
    cmd.run(app, "")
    assert out[-1].startswith(" 1  ") and app.pick_command == "/papers" and len(app.papers_listing) == 2
    cmd.run(app, "1")
    assert "stage" in out[-1]
    cmd.run(app, "next")
    assert out[-1].startswith("**Papers: 2**")
    json.dumps(app.papers_listing)
