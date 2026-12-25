---
path: how-to-develop/plugins
title: "Plugins and extension points"
field: how-to-develop
type: component
date: 2026-12-24
summary: "How plugins add tools, prompt sections, commands and subagents, which plugins are built in, and the other registries."
labels: ["SOPHIE"]
topics: ["plugins", "BUILTIN", "entry points", "registries"]
related: [how-it-works/notebooklm, how-it-works/option-research, how-it-works/wikis, how-to-develop/architecture, how-to-develop/research-plugins, how-to-develop/sophie-data-plugin]
---

## Overview
A plugin is `load(ctx: PluginContext) -> Plugin | None` (`extensions/plugins.py`). A `Plugin` brings tools,
`ask_before` names (approval), a prompt section, slash commands, subagents, a status segment and a banner.

## Built in (`BUILTIN`)
MCP servers, the user's wiki, SOPHIE's own wiki (`selfwiki`), the viewer, NotebookLM (when its CLI is
installed), quant, and projects (when one is open). Others come from the `sophie_code.plugins` entry point,
`--plugin` or `SOPHIE_PLUGINS`; a broken one is reported, never fatal.

## Separate packages
A large domain is its own package, usually in its own repo, found through three entry point groups:
`sophie_code.plugins` (tools, prompt, commands), `sophie_code.quant_engines` (a backtest engine) and
`sophie_code.viewer_tabs` (a viewer tab). Three research plugins use them: papers, factors and options
([[how-to-develop/research-plugins|Research plugins]]: the repos, what the core gives them, how to build one).
sophie-pipeline's data plugin runs in the pipeline's own environment
([[how-to-develop/sophie-data-plugin|the Sophie data plugin]]), and its `plugin/` package gives every window the
pipeline's jobs ([[how-to-develop/pipeline-plugin|the pipeline plugin]], the `pipeline` extra).

## Other registries
Providers (`@register`), search backends (`@search_backend`), commands (`@command`), document readers
(`@reader`), backtest engines (`quant/engines`).

## Related
- [[how-it-works/wikis|The two wikis]]
- [[how-it-works/notebooklm|NotebookLM tools]]
- [[how-it-works/paper-research|Paper research]]
- [[how-it-works/option-research|Option research]]
