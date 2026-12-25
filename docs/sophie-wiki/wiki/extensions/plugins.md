---
path: extensions/plugins
title: "Plugins and extension points"
field: extensions
type: component
date: 2026-12-24
summary: "How plugins add tools, prompt sections, commands and subagents, which plugins are built in, and the other registries."
labels: ["SOPHIE"]
topics: ["plugins", "BUILTIN", "entry points", "registries"]
related: [architecture/overview, extensions/notebooklm, extensions/wikis, quant/option-research]
---

## Overview
A plugin is `load(ctx: PluginContext) -> Plugin | None` (`extensions/plugins.py`). A `Plugin` brings tools,
`ask_before` names (approval), a prompt section, slash commands, subagents, a status segment and a banner.

## Built in (`BUILTIN`)
MCP servers, the user's wiki, SOPHIE's own wiki (`selfwiki`), the viewer, NotebookLM (when its CLI is
installed), quant, and projects (when one is open). Others come from the `sophie_code.plugins` entry point,
`--plugin` or `SOPHIE_PLUGINS`; a broken one is reported, never fatal.

## Separate packages
A large domain is its own package (in `plugins/<name>/`, or its own repo installed from GitHub), found through entry points: `sophie_code.plugins`
(tools, prompt, commands) and `sophie_code.viewer_tabs` (a viewer tab). The first is
[[extensions/paper-research|paper research]]; others are [[extensions/factor-research|factor research]] and
[[quant/option-research|option research]] (each also adds a backtest engine through `sophie_code.quant_engines`).

## Other registries
Providers (`@register`), search backends (`@search_backend`), commands (`@command`), document readers
(`@reader`), backtest engines (`quant/engines`).

## Related
- [[extensions/wikis|The two wikis]]
- [[extensions/notebooklm|NotebookLM tools]]
- [[extensions/paper-research|Paper research]]
- [[quant/option-research|Option research]]
