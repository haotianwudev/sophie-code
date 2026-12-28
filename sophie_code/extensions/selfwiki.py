"""SOPHIE's own wiki, as a built-in plugin: what SOPHIE is, how each part works and how it is built,
as an LLM Wiki in its own local folder and git repo (like the user's quant wiki): SOPHIE_SELF_WIKI_DIR, or
`sophie-wiki/` next to this repo. It is separate from the user's own wiki. It has three parts:
`how-it-works/` (what each part does and how to use it), `how-to-develop/` (how each part is built) and `research/`
(the rules, plans and logs of research).

Questions about SOPHIE herself (a command, a setting, the viewer and its panels, projects and the
NotebookLM bundle, models and the helper, the quant layer, how a feature is built) are answered from
these pages through read-only `sophie_wiki_*` tools, so they never mix with the user's wiki
(`wiki_*`, SOPHIE_WIKI_DIR). The pages are written by developers with the code; DESIGN.md is the entry
point and high-level design, MANUAL.md every command and setting.
"""

from __future__ import annotations

import os
from pathlib import Path

from sophie_code.extensions.plugins import Plugin, PluginContext

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs"  # DESIGN.md and MANUAL.md stay in the code repo
DEFAULT_DIR = REPO.parent / "sophie-wiki"  # e.g. F:\workspace\sophie-wiki beside F:\workspace\sophie-code


def find_root(configured: str | None = None) -> Path | None:
    """The wiki's root folder (with wiki/ inside), or None when this machine doesn't have it.
    `configured` (Settings.self_wiki_dir) or SOPHIE_SELF_WIKI_DIR wins; empty = `sophie-wiki/` next to the repo."""
    raw = (configured if configured is not None else os.environ.get("SOPHIE_SELF_WIKI_DIR", "")) or ""
    root = Path(raw.strip()).expanduser() if raw.strip() else DEFAULT_DIR
    return root.resolve() if (root / "wiki").is_dir() else None


def load(ctx: PluginContext) -> Plugin | None:
    from sophie_code.extensions.wiki import WikiStore, make_wiki_tools

    root = find_root(ctx.settings.self_wiki_dir)
    if root is None:  # no copy of SOPHIE's wiki on this machine
        return None
    store = WikiStore(root)
    tools, _ = make_wiki_tools(store, prefix="sophie_wiki", read_only=True,
                               about="SOPHIE's own wiki (about SOPHIE herself, not the user's wiki):")
    prompt = (
        "## About yourself: SOPHIE's own wiki\n"
        "Questions about SOPHIE herself (a command or key, a setting, models and the helper, projects and "
        "auto-save, the NotebookLM research bundle, the viewer and each of its tabs and panels, the quant "
        "layer, plugins, how a feature works or is built) are answered from your own wiki, not from memory. "
        "It has three parts: `how-it-works/` (what each part does, how to use it), `how-to-develop/` (how it is "
        "built, for changing SOPHIE) and `research/` (rules, plans and logs of research; read `research/rules` before "
        "starting or continuing any research, `research/overview` for what was tried):\n"
        "- `sophie_wiki_search_sections` for a narrow question, `sophie_wiki_search` or `sophie_wiki_index` to "
        "browse; then `sophie_wiki_read(path, heading=...)`. Cite the page paths you used.\n"
        f"- For more detail than a page gives: `{DOCS / 'MANUAL.md'}` (how to use) and `{DOCS / 'DESIGN.md'}` "
        "(the rules and the high-level design), read with `read_document`.\n"
        "- These pages describe SOPHIE; the user's own wiki (`wiki_*` tools) is for their subject matter."
    )
    return Plugin(name="selfwiki", tools=tools, prompt=prompt)
