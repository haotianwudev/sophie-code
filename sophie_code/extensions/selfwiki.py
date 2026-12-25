"""SOPHIE's own wiki, as a built-in plugin: what SOPHIE is, how each part works and how it is built,
as an LLM Wiki in the repo (docs/sophie-wiki/), separate from the user's own wiki. It has two parts:
`how-it-works/` (what each part does and how to use it) and `how-to-develop/` (how each part is built).

Questions about SOPHIE herself (a command, a setting, the viewer and its panels, projects and the
NotebookLM bundle, models and the helper, the quant layer, how a feature is built) are answered from
these pages through read-only `sophie_wiki_*` tools, so they never mix with the user's wiki
(`wiki_*`, SOPHIE_WIKI_DIR). The pages are written by developers with the code; DESIGN.md is the entry
point and high-level design, MANUAL.md every command and setting.
"""

from __future__ import annotations

from pathlib import Path

from sophie_code.extensions.plugins import Plugin, PluginContext

ROOT = Path(__file__).resolve().parents[2] / "docs" / "sophie-wiki"
DOCS = ROOT.parent


def load(ctx: PluginContext) -> Plugin | None:
    from sophie_code.extensions.wiki import WikiStore, make_wiki_tools

    if not (ROOT / "wiki").is_dir():  # an install without the repo's docs
        return None
    store = WikiStore(ROOT)
    tools, _ = make_wiki_tools(store, prefix="sophie_wiki", read_only=True,
                               about="SOPHIE's own wiki (about SOPHIE herself, not the user's wiki):")
    prompt = (
        "## About yourself: SOPHIE's own wiki\n"
        "Questions about SOPHIE herself (a command or key, a setting, models and the helper, projects and "
        "auto-save, the NotebookLM research bundle, the viewer and each of its tabs and panels, the quant "
        "layer, plugins, how a feature works or is built) are answered from your own wiki, not from memory. "
        "It has two parts: `how-it-works/` (what each part does, how to use it) and `how-to-develop/` (how it is "
        "built, for changing SOPHIE):\n"
        "- `sophie_wiki_search_sections` for a narrow question, `sophie_wiki_search` or `sophie_wiki_index` to "
        "browse; then `sophie_wiki_read(path, heading=...)`. Cite the page paths you used.\n"
        f"- For more detail than a page gives: `{DOCS / 'MANUAL.md'}` (how to use) and `{DOCS / 'DESIGN.md'}` "
        "(the rules and the high-level design), read with `read_document`.\n"
        "- These pages describe SOPHIE; the user's own wiki (`wiki_*` tools) is for their subject matter."
    )
    return Plugin(name="selfwiki", tools=tools, prompt=prompt)
