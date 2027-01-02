"""Offline tests for the local LLM Wiki web viewer (`sophie_code/extensions/wiki_viewer.py`)."""

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from sophie_code.extensions import wiki, wiki_viewer


def _seed(root: Path) -> wiki.WikiStore:
    (root / "raw" / "books").mkdir(parents=True, exist_ok=True)
    (root / "raw" / "books" / "kelly.pdf").write_bytes(b"%PDF-1.4")
    (root / "wiki" / "core").mkdir(parents=True, exist_ok=True)
    (root / "catalogs").mkdir(parents=True, exist_ok=True)

    (root / "CATALOG.md").write_text("# Raw Library Catalog\n\n- [Books](catalogs/books.md)\n", encoding="utf-8")
    (root / "catalogs" / "books.md").write_text("# Books Catalog\n\n| File |\n|---|\n| kelly.pdf |\n", encoding="utf-8")
    (root / "secret.txt").write_text("do not expose", encoding="utf-8")

    (root / "wiki" / "core" / "kelly.md").write_text(
        """---
path: core/kelly
title: "Kelly Criterion"
field: core
type: method
date: 2026-12-23
summary: "Optimal fraction sizing under uncertainty."
topics: [sizing, risk]
related: [core/sharpe]
---

## Overview

Fractional Kelly balances growth and drawdown.

## Formula

$$f^* = \\frac{\\mu}{\\sigma^2}$$

See [[core/sharpe|Sharpe Ratio]].
""",
        encoding="utf-8",
    )
    (root / "wiki" / "core" / "sharpe.md").write_text(
        """---
path: core/sharpe
title: "Sharpe Ratio"
field: core
type: concept
date: 2026-12-23
summary: "Excess return per unit volatility."
topics: [risk]
---

## Definition

Sharpe measures risk-adjusted performance.
""",
        encoding="utf-8",
    )
    store = wiki.WikiStore(root)
    store.write_index()
    store.append_log("init", "seeded test wiki")
    return store


def _get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def test_viewer_endpoints_and_path_safety(tmp_path):
    store = _seed(tmp_path / "w")
    server = wiki_viewer.WikiViewerServer(store, port=0).start()
    try:
        code, html = _get(f"{server.url}/")
        assert code == 200 and "SOPHIE Wiki Viewer" in html

        code, raw = _get(f"{server.url}/api/meta")
        meta = json.loads(raw)
        assert code == 200
        assert meta["total_pages"] == 2
        assert meta["raw_count"] == 1
        assert "CATALOG.md" in meta["docs"]
        assert "catalogs/books.md" in meta["docs"]

        code, raw = _get(f"{server.url}/api/pages?q=kelly")
        pages = json.loads(raw)
        assert code == 200 and pages[0]["path"] == "core/kelly"

        code, raw = _get(f"{server.url}/api/page?path=core/kelly")
        page = json.loads(raw)
        assert code == 200
        assert page["title"] == "Kelly Criterion"
        assert [s["heading"] for s in page["outline"]] == ["Overview", "Formula"]
        assert any(x["path"] == "core/sharpe" for x in page["links"]["outbound"])

        code, raw = _get(f"{server.url}/api/page?path=core/sharpe")
        sharpe = json.loads(raw)
        assert code == 200
        assert any(x["path"] == "core/kelly" for x in sharpe["links"]["backlinks"])

        code, _ = _get(f"{server.url}/api/page?path=../secret")
        assert code == 404

        code, raw = _get(f"{server.url}/api/doc?name=catalogs/books.md")
        assert code == 200 and "kelly.pdf" in json.loads(raw)["content"]

        # Disallow traversal and non-allowlisted root files
        assert _get(f"{server.url}/api/doc?name=secret.txt")[0] == 404
        assert _get(f"{server.url}/api/doc?name=../secret.txt")[0] == 404

        code, raw = _get(f"{server.url}/api/raw?q=kelly")
        raw_data = json.loads(raw)
        assert code == 200 and raw_data["shown"] == 1

        code, raw = _get(f"{server.url}/api/lint")
        lint_data = json.loads(raw)
        assert code == 200 and lint_data["broken_links"] == []

        code, raw = _get(f"{server.url}/api/log")
        assert code == 200 and "seeded test wiki" in json.loads(raw)["entries"][-1]
    finally:
        server.stop()


def test_start_reuse_and_stop_viewer(tmp_path, monkeypatch):
    monkeypatch.setattr(wiki_viewer.webbrowser, "open", lambda url: True)
    store = _seed(tmp_path / "w")
    s1, reused1 = wiki_viewer.start_viewer(store, port=0, open_browser=True)
    try:
        assert not reused1
        s2, reused2 = wiki_viewer.start_viewer(store, port=0, open_browser=False)
        assert reused2 and s2.url == s1.url
    finally:
        assert wiki_viewer.stop_viewer(store) is True
        assert wiki_viewer.stop_viewer(store) is False


def test_wiki_viewer_slash_command_points_to_unified_viewer(tmp_path):
    store = _seed(tmp_path / "w")
    cmd = wiki._command(store)

    class FakeApp:
        def __init__(self):
            self.msgs = []

        def markdown(self, text):
            self.msgs.append(("md", text))

        def info(self, text):
            self.msgs.append(("info", text))

    app = FakeApp()
    cmd.run(app, "viewer")
    assert app.msgs and "/viewer" in app.msgs[-1][1]


def test_dns_rebinding_hosts_are_refused_and_page_is_local_first(tmp_path):
    import http.client

    server = wiki_viewer.WikiViewerServer(_seed(tmp_path / "w")).start()
    try:
        def get(host):
            conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
            conn.request("GET", "/api/meta", headers={"Host": host})
            status = conn.getresponse().status
            conn.close()
            return status

        assert get("evil.example.com") == 403
        assert get(f"evil.example.com:{server.port}") == 403
        assert get(f"127.0.0.1:{server.port}") == 200 and get(f"localhost:{server.port}") == 200
    finally:
        server.stop()
    html = wiki_viewer._HTML
    assert "fonts.googleapis.com" not in html
    assert html.count('integrity="sha384-') == 2
    assert "(https?:|mailto:)" in html  # only web and mail links become clickable


def test_sophies_own_wiki_is_found_in_its_own_folder(settings, workspace, tmp_path, monkeypatch):
    from sophie_code.extensions import selfwiki
    from sophie_code.extensions.plugins import PluginContext

    own = tmp_path / "my-sophie-wiki"
    (own / "wiki" / "how-it-works").mkdir(parents=True)
    (own / "wiki" / "how-it-works" / "overview.md").write_text("---\ntitle: Overview\n---\n## Overview\nhi\n", encoding="utf-8")
    assert selfwiki.find_root(str(own)) == own.resolve()                      # the setting wins
    assert selfwiki.find_root(str(tmp_path / "missing")) is None               # a wrong setting finds nothing
    monkeypatch.setenv("SOPHIE_SELF_WIKI_DIR", str(own))
    assert selfwiki.find_root() == own.resolve()                               # read from the environment too
    assert selfwiki.DEFAULT_DIR == selfwiki.REPO.parent / "sophie-wiki"        # unset = beside the repo, like quant-wiki
    assert selfwiki.DOCS == selfwiki.REPO / "docs"                             # DESIGN/MANUAL stay in the code repo
    assert selfwiki.load(PluginContext(settings.with_(self_wiki_dir=str(own)), None, workspace, None)).name == "selfwiki"
    assert selfwiki.load(PluginContext(settings.with_(self_wiki_dir=str(tmp_path / "missing")), None, workspace, None)) is None


def test_sophies_own_wiki_is_separate_read_only_and_answers_design_questions(settings, workspace):
    from sophie_code.extensions import selfwiki
    from sophie_code.extensions.plugins import PluginContext

    root = selfwiki.find_root()
    if root is None:
        pytest.skip("SOPHIE's own wiki (its own repo) is not on this machine")
    plugin = selfwiki.load(PluginContext(settings, None, workspace, None))
    assert plugin is not None and plugin.name == "selfwiki" and plugin.ask_before == []
    names = {t.name for t in plugin.tools}
    assert {"sophie_wiki_search", "sophie_wiki_search_sections", "sophie_wiki_read", "sophie_wiki_outline"} <= names
    assert not any("write" in n or "rebuild" in n or "append" in n for n in names)        # read-only
    assert not any(n.startswith("wiki_") for n in names)                                    # never the user's tools
    assert all(t.description.startswith("SOPHIE's own wiki") for t in plugin.tools)
    assert "sophie_wiki_search_sections" in plugin.prompt and "DESIGN.md" in plugin.prompt
    tools = {t.name: t for t in plugin.tools}
    hits = tools["sophie_wiki_search_sections"].invoke({"query": "viewer Projects tab conversations delete project"})
    assert "how-it-works/viewer" in hits
    page = tools["sophie_wiki_read"].invoke({"path": "how-it-works/notebooklm", "heading": "What happens next"})
    assert "nlm_add_source" in page and "nlm_ask" in page
    # SOPHIE's wiki stays consistent: no broken links, orphans or index drift
    from sophie_code.extensions.wiki import WikiStore

    lint = WikiStore(root).lint()
    assert lint["broken_links"] == [] and lint["orphans"] == [] and lint["index_stale"] == [] and lint["pages"] >= 30
    parts = {p.split("/", 1)[0] for p in WikiStore(root).load_pages()}
    assert parts == {"how-it-works", "how-to-develop", "research"}  # the three parts, nothing else
    from sophie_code.projects.plugin import RULES_PAGE
    assert RULES_PAGE in WikiStore(root).load_pages()        # the page every new project is sent to


def test_the_users_wiki_tools_keep_their_names():
    from sophie_code.extensions.wiki import make_wiki_tools

    tools, ask = make_wiki_tools(type("S", (), {})())
    assert "wiki_search" in {t.name for t in tools} and ask == ["wiki_write_page", "wiki_rebuild_index", "wiki_append_log"]


def test_wiki_pages_default_sort_is_mtime_and_other_sorts_work(tmp_path):
    import os

    store = _seed(tmp_path / "w")
    (tmp_path / "w" / "wiki" / "alpha").mkdir(parents=True)
    alpha = tmp_path / "w" / "wiki" / "alpha" / "zeta.md"
    alpha.write_text(
        "---\npath: alpha/zeta\ntitle: \"Zeta Note\"\nfield: alpha\ntype: concept\ndate: 2026-12-20\n---\n"
        + ("word " * 80) + "\n",
        encoding="utf-8",
    )
    kelly = tmp_path / "w" / "wiki" / "core" / "kelly.md"
    sharpe = tmp_path / "w" / "wiki" / "core" / "sharpe.md"
    # Set deterministic file mtimes: sharpe (newest) > alpha/zeta (middle) > kelly (oldest)
    os.utime(kelly, (1_700_000_000, 1_700_000_000))
    os.utime(alpha, (1_700_000_100, 1_700_000_100))
    os.utime(sharpe, (1_700_000_200, 1_700_000_200))

    server = wiki_viewer.WikiViewerServer(store, port=0).start()
    try:
        # Default sort (omitted or unknown) is file change time, newest first
        code, raw = _get(f"{server.url}/api/pages")
        pages = json.loads(raw)
        assert code == 200
        assert [p["path"] for p in pages] == ["core/sharpe", "alpha/zeta", "core/kelly"]
        assert all(isinstance(p["mtime"], (int, float)) and p["mtime"] > 0 for p in pages)

        pages_bogus = json.loads(_get(f"{server.url}/api/pages?sort=nope")[1])
        assert [p["path"] for p in pages_bogus] == ["core/sharpe", "alpha/zeta", "core/kelly"]

        # Oldest first
        pages_asc = json.loads(_get(f"{server.url}/api/pages?sort=mtime_asc")[1])
        assert [p["path"] for p in pages_asc] == ["core/kelly", "alpha/zeta", "core/sharpe"]

        # Title A-Z
        pages_title = json.loads(_get(f"{server.url}/api/pages?sort=title")[1])
        assert [p["path"] for p in pages_title] == ["core/kelly", "core/sharpe", "alpha/zeta"]

        # Category then title
        pages_cat = json.loads(_get(f"{server.url}/api/pages?sort=category")[1])
        assert [p["path"] for p in pages_cat] == ["alpha/zeta", "core/kelly", "core/sharpe"]

        # Word count descending
        pages_words = json.loads(_get(f"{server.url}/api/pages?sort=words")[1])
        assert pages_words[0]["path"] == "alpha/zeta"

        # Search keeps relevance by default, and accepts explicit sort
        q_default = json.loads(_get(f"{server.url}/api/pages?q=risk")[1])
        assert {p["path"] for p in q_default} == {"core/kelly", "core/sharpe"}
        q_asc = json.loads(_get(f"{server.url}/api/pages?q=risk&sort=mtime_asc")[1])
        assert [p["path"] for p in q_asc] == ["core/kelly", "core/sharpe"]
        q_desc = json.loads(_get(f"{server.url}/api/pages?q=risk&sort=mtime")[1])
        assert [p["path"] for p in q_desc] == ["core/sharpe", "core/kelly"]

        # HTML carries the sort control
        _, html = _get(f"{server.url}/")
        assert 'id="pageSort"' in html and "Changed (newest)" in html
    finally:
        server.stop()
