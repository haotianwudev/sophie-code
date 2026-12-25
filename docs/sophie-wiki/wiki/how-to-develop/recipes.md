---
path: how-to-develop/recipes
title: "Recipes: how to add each kind of thing"
field: how-to-develop
type: reference
date: 2026-12-24
summary: "Step by step for each extension point: a provider, a tool, a file format, a command, a setting, an engine, a dataset role, a viewer setting, a wiki page."
topics: ["recipes", "how to add", "extension point"]
related: [how-to-develop/architecture, how-to-develop/plugins, how-to-develop/testing]
---

## Overview
Add to a registry; never branch existing code for one case (rule 1).

## Recipes
| To add | Do |
|---|---|
| a model provider | `@register("name", local=?)` in `models/providers.py` (or a new module imported by `models/__init__.py`) returning a `BaseChatModel`. Keep its thinking in `additional_kwargs["reasoning_content"]` or content blocks, which `core.messages.reasoning_of` reads. Add a test in `test_parts.py` and a MANUAL models row. |
| a tool | A session-independent `@tool` goes in a module under `tools/`, appended to `DEFAULT_TOOLS` in `tools/__init__.py`. One that needs the workspace or model goes in a `make_*_tools(cwd, …)` factory called from `make_workspace_tools`. If it changes the machine, add it to `APPROVAL_TOOLS` (and to `PLAN_BLOCKED` if plan mode must refuse it), and render it in `ui/approvals.py`. |
| a file format | `@reader(".ext")` in `tools/documents.py` returning text sized for a model: summarise tables, read big files in windows, cut long text with a hint. Its library goes in the `docs` extra, loaded with `_need(module, package)`. A test in `test_documents.py` builds a sample file. |
| a search backend | `@search_backend("name", env="KEY")` in `tools/web.py` returning `[(title, url, snippet)]` |
| an MCP transport | a branch in `extensions/mcp.py:connection()` mapping Claude Code's config to a langchain-mcp-adapters connection |
| a slash command | `@command("/name", "<args>", "help")` in `ui/commands.py`, using only the app's public methods: `info`, `markdown`, `code`, `submit`, `new_thread`, `resume`, `history`, `rebuild`, `rename`, `retitle`, `btw`, `set_mode`, `toggle_mode`, `report_error`. A plugin returns `SlashCommand`s instead. Add it to the help test and the MANUAL commands table. |
| spinner words or tips | `ACTIVITY_VERBS[tool]` (or a prefix ending in `__`) and `TIPS` in `ui/widgets.py` |
| a startup step | `step(label)` then `step(label, "ok"|"warn")` inside the builder in `cli.py` |
| a key | a `Binding` in `SophieApp.BINDINGS` plus an `@guarded("key")` `action_*`; list it in the help line in `ui/commands.py`, the `ui/app.py` docstring and the MANUAL keys table |
| a setting | a `Settings` field, an `ENV_TEMPLATE` entry, a CLI flag if needed, the MANUAL |
| a mode | `MODES`/`MODE_LABEL` in `ui/widgets.py`; its policy in `ui/app.py:_finish` and `action_decide` |
| a subpackage | a folder with an `__init__.py` docstring saying what it is for; absolute imports; keep `ui/` a leaf (`test_structure.py` checks all three) |
| domain agents | a plugin in the domain's own package (see the MANUAL), never in this repo |
| a backtest engine | an `Engine` subclass decorated with `@register` (`name`, `role`, `summary`, `equity_basis`, `native_split` if its params define the OOS period, `version()` ending in `/N` that you bump when results change, `guide()`, `check()`, `run()` returning daily equity and trades with `entry_date` + `pnl`). In this repo: a module in `quant/engines/` listed in `BUILTIN`; elsewhere: an entry point in `sophie_code.quant_engines`. Heavy or conflicting dependencies: subclass `IsolatedEngine` and write a worker script that imports nothing from `sophie_code` (see `qlib.py`). Test on synthetic data in `test_quant.py`. |
| a command SOPHIE should know about | call `tell(app, "<what happened>. Next: <step>")` once it succeeds (§0 rule 3); if the step is shared with a tool or the prompt, put its text in one function (like `bundle.notebooklm_next`) |
| a numbered list | store what was shown (`app.<name>_listing`) and set `app.pick_command = "/<command>"`; resolve `/<command> <n>` against the stored list, not the current order |
| a side model call | `agent.title_llm.invoke(...)` with input cut to `agent.helper_chars(cap)`; run it off the UI thread |
| a viewer setting | a key and its allowed values in `extensions/viewer.py:PREFS`; read it in the page through the `<html>` attribute or `/api/prefs` |
| a page of SOPHIE's wiki | `WikiStore(selfwiki.ROOT).write_page(path="<field>/<slug>", ...)` following `docs/sophie-wiki/SCHEMA.md`; link it from a related page; `lint()` must report no broken links, orphans or index drift (`test_wiki_viewer.py` checks) |
| a research plugin | its own repo with the skeleton in [[how-to-develop/research-plugins|Research plugins]]; `require_api`, `needs`, `list_command`, `ViewerTab(shared_header=True)`, `Study`, `walk_forward`, `atomic_write` from the kit. A piece a second plugin needs goes into the core first (bump `PLUGIN_API`) |
| a dataset role | an entry in `quant/datasets.py:ROLES` (date column, required and optional standard columns), normalisation in `load` if engines need typed columns |

## Related
- [[how-to-develop/architecture|Architecture]]
- [[how-to-develop/plugins|Plugins]]
- [[how-to-develop/testing|Testing]]
