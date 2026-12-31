"""LLM Wiki built-in plugin: auto-detection, search, sections, write/index/log, lint, approvals."""

import asyncio
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent
from sophie_code.extensions import wiki
from sophie_code.ui.app import SophieApp

from .conftest import scripted


def _seed_wiki(root: Path) -> Path:
    (root / "raw").mkdir(parents=True, exist_ok=True)
    (root / "raw" / "paper.pdf").write_bytes(b"%PDF-1.4")
    (root / "wiki" / "quant").mkdir(parents=True, exist_ok=True)
    (root / "wiki" / "form13f").mkdir(parents=True, exist_ok=True)
    (root / "wiki" / "form-13f").mkdir(parents=True, exist_ok=True)

    (root / "wiki" / "quant" / "kelly.md").write_text(
        """---
path: quant/kelly
title: "Kelly Criterion"
date: 2026-12-01
labels: ["Quantitative Finance"]
topics: [sizing, risk]
related: [quant/sharpe, quant/missing-ref]
---

## Overview

Fractional Kelly controls drawdown risk while compounding capital.

## Formula

$$f^* = \\frac{\\mu}{\\sigma^2}$$

See [[quant/sharpe|Sharpe Ratio]] and [Broken](/wiki/quant/nope).
""",
        encoding="utf-8",
    )
    (root / "wiki" / "quant" / "sharpe.md").write_text(
        """---
title: "Sharpe Ratio"
date: 2026-12-02
summary: "Risk-adjusted return metric scaled by sqrt(252)."
---

## Definition

Sharpe measures excess return per unit of volatility.
""",
        encoding="utf-8",
    )
    (root / "wiki" / "form13f" / "a.md").write_text("# Filing A\n\nNo frontmatter here.\n", encoding="utf-8")
    (root / "wiki" / "form-13f" / "b.md").write_text(
        "---\ntitle: \"Filing B\"\ndate: 2026-12-03\n---\n\nOrphan note.\n", encoding="utf-8"
    )
    (root / "index.md").write_text("# Wiki Index\n\n- [[quant/kelly|Kelly]]\n- [[quant/ghost|Ghost]]\n", encoding="utf-8")
    return root


def test_resolve_wiki_root_detects_or_uses_setting(tmp_path):
    empty = tmp_path / "plain"
    empty.mkdir()
    assert wiki.resolve_wiki_root(None, empty) is None

    root = _seed_wiki(tmp_path / "mywiki")
    assert wiki.resolve_wiki_root(None, root) == root.resolve()
    assert wiki.resolve_wiki_root(str(root), empty) == root.resolve()


def test_parse_frontmatter_handles_scalars_inline_and_block_lists():
    text = """---
title: "Kelly: Sizing"
labels: ["Quant", "Risk"]
topics:
  - drawdown
  - volatility
---

Body here.
"""
    meta, body = wiki.parse_frontmatter(text)
    assert meta["title"] == "Kelly: Sizing"
    assert meta["labels"] == ["Quant", "Risk"]
    assert meta["topics"] == ["drawdown", "volatility"]
    assert body.strip() == "Body here."


def test_search_sections_and_outline(tmp_path):
    store = wiki.WikiStore(_seed_wiki(tmp_path / "w"))
    hits = store.search("kelly sizing")
    assert hits and hits[0]["path"] == "quant/kelly"

    sec_hits = store.search_sections("drawdown")
    assert sec_hits and sec_hits[0]["breadcrumb"] == "quant/kelly > Overview"

    page = store.get_page("quant/kelly")
    assert page is not None
    headings = [s.heading for s in wiki.split_sections(page.body)]
    assert headings == ["Overview", "Formula"]


def test_write_page_updates_index_and_log_and_blocks_traversal(tmp_path):
    root = _seed_wiki(tmp_path / "w")
    store = wiki.WikiStore(root)

    with pytest.raises(ValueError):
        store.write_page(path="../escape", title="Bad", body="no")
    with pytest.raises(ValueError):
        store.write_page(path="/abs/escape", title="Bad", body="no")

    saved = store.write_page(
        path="quant/vrp",
        title="Variance Risk Premium",
        body="## Core Idea\n\nImplied volatility tends to exceed realized volatility.",
        summary="VRP is the spread between implied and realized vol.",
        topics=["vrp", "volatility"],
        related=["quant/kelly"],
        sources=["raw/paper.pdf"],
        log_action="ingest",
    )
    assert saved.is_file()
    assert "[[quant/vrp|Variance Risk Premium]]" in (root / "index.md").read_text(encoding="utf-8")
    log_entries = store.recent_log(5)
    assert any("ingest" in e and "quant/vrp" in e for e in log_entries)


def test_lint_reports_broken_orphans_collisions_frontmatter_and_index_drift(tmp_path):
    store = wiki.WikiStore(_seed_wiki(tmp_path / "w"))
    r = store.lint()
    assert r["pages"] == 4
    assert r["raw_files"] == 1
    assert ["form-13f", "form13f"] in r["category_collisions"]
    assert "quant/kelly -> quant/missing-ref" in r["broken_links"]
    assert "quant/kelly -> quant/nope" in r["broken_links"]
    assert "quant/sharpe" not in r["orphans"]
    assert "form13f/a" in r["orphans"]
    assert any(x.startswith("form13f/a ") for x in r["missing_frontmatter"])
    assert "quant/sharpe" in r["index_missing"]
    assert "quant/ghost" in r["index_stale"]


def test_links_and_suggestions(tmp_path):
    store = wiki.WikiStore(_seed_wiki(tmp_path / "w"))
    info = store.links_for("quant/kelly")
    assert info is not None
    assert any(o["path"] == "quant/sharpe" and o["exists"] for o in info["outbound"])
    assert any(o["path"] == "quant/missing-ref" and not o["exists"] for o in info["outbound"])

    sharpe_info = store.links_for("quant/sharpe")
    assert any(b["path"] == "quant/kelly" for b in sharpe_info["backlinks"])

    text = store.format_links("quant/kelly")
    assert "Outbound:" in text and "Backlinks (inbound):" in text


def test_plugin_gates_only_write_tools_and_slash_wiki_works(settings, tmp_path):
    root = _seed_wiki(tmp_path / "w")
    agent = build_agent(settings, cwd=root, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="ok")))
    plugins = {p.name: p for p in agent.plugins}
    assert "wiki" in plugins
    p = plugins["wiki"]
    assert set(p.ask_before) == {"wiki_write_page", "wiki_rebuild_index", "wiki_append_log"}
    assert "wiki_search" not in p.ask_before and "wiki_lint" not in p.ask_before and "wiki_links" not in p.ask_before
    assert p.status is not None and "wiki w 4p/" in p.status()
    assert "4 pages" in p.banner and "SCHEMA" in p.banner and "index" in p.banner
    assert "Search the wiki FIRST" in p.prompt and "web_search" in p.prompt

    app = SophieApp(agent, agent.graph.checkpointer)
    shown = []
    app.markdown = shown.append

    async def go():
        async with app.run_test() as pilot:
            await pilot.pause(0.1)
            status_text = str(app.query_one("#status").render())
            app.query_one("#prompt").value = "/wiki lint"
            await pilot.press("enter")
            await pilot.pause(0.1)
            return status_text

    status_text = asyncio.run(go())
    assert "wiki w 4p/" in status_text
    assert "Wiki lint" in "\n".join(shown) and "form13f" in "\n".join(shown)


def test_wiki_write_page_refuses_pages_a_plugin_runs(tmp_path, monkeypatch):
    from sophie_code.extensions import wiki

    (tmp_path / "wiki").mkdir()
    store = wiki.WikiStore(tmp_path)
    store.write_page(path="options-vol/p", title="P", body="x", extra={"paper_status": "scored"})
    monkeypatch.setitem(wiki.OWNED_PAGES, "paper_", "paper_save")
    tools, _ = wiki.make_wiki_tools(store)
    write = next(t for t in tools if t.name == "wiki_write_page")
    out = write.invoke({"path": "options-vol/p", "title": "P", "body": "overwritten"})
    assert out.startswith("Error:") and "paper_save" in out and store.get_page("options-vol/p").body.strip() == "x"
    assert write.invoke({"path": "options-vol/q", "title": "Q", "body": "new"}).startswith("saved")


def test_an_update_that_leaves_fields_out_keeps_the_pages_own(tmp_path):
    """A writer that sends only a new body must not wipe the summary, topics or links (it once did)."""
    store = wiki.WikiStore(_seed_wiki(tmp_path / "w"))
    store.write_page(path="research/trials", title="Trials", body="## Overview\nA long first line about many things.",
                     page_type="reference", summary="What was tried, dated.", topics=["data", "pipeline"],
                     related=["research/overview"], labels=["SOPHIE"])
    store.write_page(path="research/trials", title="Trials", body="## Overview\nA new first line.\n\nMore.")
    page = store.get_page("research/trials")
    assert page.raw_frontmatter["summary"] == "What was tried, dated."
    assert page.topics == ["data", "pipeline"] and page.related == ["research/overview"] and page.labels == ["SOPHIE"]
    assert "A new first line." in page.body
    store.write_page(path="research/trials", title="Trials", body="x", summary="New summary.", topics=[])
    page = store.get_page("research/trials")
    assert page.raw_frontmatter["summary"] == "New summary." and not page.topics   # given: replaced or cleared
    assert page.related == ["research/overview"]


def test_an_update_without_a_type_keeps_the_pages_type(tmp_path):
    from sophie_code.extensions.wiki import WikiStore

    (tmp_path / "wiki").mkdir()
    store = WikiStore(tmp_path)
    store.write_page(path="how/a-turn", title="A turn", body="one", page_type="workflow")
    page = store.write_page(path="how/a-turn", title="A turn", body="two")
    assert "\ntype: workflow\n" in page.read_text(encoding="utf-8")
