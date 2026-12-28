"""Display: math in every viewer tab (one MATH_JS), TeX repaired on write, research summaries as wiki pages
(one copy, shown by the Projects tab), the plugin grid in the banner and /plugins as a table. Offline."""

from __future__ import annotations

import json
import urllib.request

from sophie_code.core.text import columns
from sophie_code.extensions import viewer, wiki_viewer
from sophie_code.extensions.plugins import Plugin, PluginContext
from sophie_code.extensions.wiki import WikiStore, repair_tex_escapes
from sophie_code.projects import plugin as project_plugin
from sophie_code.projects import research
from sophie_code.projects.bundle import notebooklm_next
from sophie_code.projects.store import ProjectStore
from sophie_code.ui.app import SophieApp


def _wiki(root):
    (root / "wiki").mkdir(parents=True)
    (root / "SCHEMA.md").write_text("# schema\n", encoding="utf-8")
    return WikiStore(root)


def test_one_math_renderer_for_every_tab():
    # the Wiki tab and every other tab (COMMON_JS → mdRender) carry the same code, put in once
    assert "__MATH_JS__" not in wiki_viewer._HTML and "__MATH_JS__" not in viewer.COMMON_JS
    for page in (wiki_viewer._HTML, viewer.COMMON_JS):
        assert page.count("function mathSegments(") == 1 and "function splitCells(" in page
    assert "withMath(s, inlineText)" in viewer.COMMON_JS and "mathBlock(lines, i)" in viewer.COMMON_JS
    assert "withMath(text, renderInlineText)" in wiki_viewer._HTML and "splitRow = splitCells" in wiki_viewer._HTML
    # KaTeX stays pinned by SRI wherever it is loaded
    assert wiki_viewer.MATH_JS.count("sha384-") == 2 and "katex@0.16.11" in wiki_viewer.MATH_JS
    assert "renderInline(p.summary)" in wiki_viewer._HTML  # a page's summary line renders its math too


def test_tex_that_went_through_json_is_repaired_on_write(tmp_path):
    assert repair_tex_escapes("x\text{y} \x07lpha \x0crac \right] \x08eta") == r"x\text{y} \alpha \frac \right] \beta"
    assert repair_tex_escapes("\tindented\n| a |\tb |\r\n") == "\tindented\n| a |\tb |\r\n"  # layout stays
    store = _wiki(tmp_path / "w")
    store.write_page(path="core/a", title="A", body="Correlated ($\x07lpha$, \tau)")
    assert r"$\alpha$" in (tmp_path / "w/wiki/core/a.md").read_text(encoding="utf-8")


def test_research_summaries_are_wiki_pages_shown_by_the_projects_tab(settings, workspace, tmp_path):
    store = _wiki(tmp_path / "w")
    ps = ProjectStore(settings.home)
    p = ps.create("spx rules", folder=workspace)
    s = settings.with_(project=p.slug, wiki_dir=str(store.root))
    plug = project_plugin.load(PluginContext(s, llm=None, cwd=workspace))
    assert "project_research_save" in plug.prompt and "never as a file in the project folder" in plug.prompt
    tools = {t.name: t for t in plug.tools}
    out = tools["project_research_save"].invoke({"topic": "rule-studies", "title": "Rule studies",
                                                 "summary": "What the runs say.",
                                                 "body": "| rule | verdict |\n|---|---|\n| A1 | $\\$3{,}125$ rejected |\n" * 2})
    assert "Saved [[synthesis/spx-rules-rule-studies" in out
    page = store.get_page("synthesis/spx-rules-rule-studies")
    assert page.raw_frontmatter["project"] == p.slug and page.page_type == "synthesis"
    assert [r.path for r in research.research_pages(store, p.slug)] == ["synthesis/spx-rules-rule-studies"]
    assert "spx-rules-rule-studies" in project_plugin.load(PluginContext(s, llm=None, cwd=workspace)).prompt
    assert "Error" in tools["project_research_save"].invoke({"topic": "Bad Topic", "title": "x", "summary": "x", "body": "y" * 50})
    assert "project_research_save" in notebooklm_next("bundle.md")

    # a summary file in the project folder moves into the wiki and is gone from the folder
    f = ps.dir(p.slug) / "plan" / "findings.md"
    f.parent.mkdir(parents=True)
    f.write_text("# Findings\n\nThe holdout did not beat the benchmark on Sharpe.\n", encoding="utf-8")
    assert research.migrate_files(store, p.slug, {"findings": ("Findings", "Holdout.", f)}) == ["synthesis/spx-rules-findings"]
    assert not f.exists() and "# Findings" not in store.get_page("synthesis/spx-rules-findings").body

    # the Projects tab shows the wiki's pages, not a copy
    server, _, _ = viewer.start_viewer(home=settings.home, cwd=workspace, store=store, open_browser=False)
    try:
        with urllib.request.urlopen(f"{server.url}/api/project?slug={p.slug}") as r:
            data = json.loads(r.read())
        assert {x["path"] for x in data["pages"]} == {"synthesis/spx-rules-rule-studies", "synthesis/spx-rules-findings"}
        assert data["has_wiki"] is True and "holdout did not beat" not in json.dumps(data["pages"])  # a link to the page, not its text
        with urllib.request.urlopen(f"{server.url}/projects") as r:
            html = r.read().decode("utf-8")
        assert "In the wiki" in html and "pageUrl" in html
    finally:
        viewer.stop_viewer(workspace)


def test_plugins_shown_as_a_grid_not_a_line_each():
    assert columns([("a", ""), ("bb", ""), ("ccc", ""), ("d", "")], width=12) == ["a    bb", "ccc  d"]
    assert columns([], 80) == []
    plugins = [Plugin(name="wiki", badge="327 pages"), Plugin(name="quant", badge="14 datasets"),
               Plugin(name="factor"), Plugin(name="options"), Plugin(name="notebooklm", attention="not signed in: /nlm login")]

    class Fake:
        class size:
            width = 100

    lines = SophieApp._plugin_lines(Fake(), plugins)
    assert lines[0].startswith("  [b]plugins[/] ") and len(lines) == 3  # 5 plugins: 2 grid rows + 1 attention
    assert "[dim]327 pages[/]" in lines[0] and "[yellow]! notebooklm: not signed in: /nlm login[/]" == lines[-1].strip()
    assert SophieApp._plugin_lines(Fake(), []) == []
