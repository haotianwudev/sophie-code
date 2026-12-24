"""Offline tests for the local LLM Wiki web viewer (`sophie_code/extensions/wiki_viewer.py`)."""

import json
import urllib.error
import urllib.request
from pathlib import Path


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


def test_wiki_viewer_slash_command(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(wiki_viewer.webbrowser, "open", lambda url: opened.append(url) or True)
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
    try:
        cmd.run(app, "viewer")
        assert app.msgs and "http://127.0.0.1:" in app.msgs[-1][1]
        assert len(opened) == 1
        cmd.run(app, "viewer stop")
        assert app.msgs[-1] == ("info", "wiki viewer stopped")
    finally:
        wiki_viewer.stop_viewer(store)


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
