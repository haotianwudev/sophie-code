---
path: architecture/overview
title: "SOPHIE: overview and architecture"
field: architecture
type: overview
date: 2026-12-24
summary: "What SOPHIE is, the packages it is built from, and how they fit together."
labels: ["SOPHIE"]
topics: ["architecture", "deepagents", "packages", "plugins"]
related: [architecture/turn-lifecycle, architecture/settings-and-home, extensions/plugins]
---

## Overview
SOPHIE is a light terminal coding agent (Python, about 10,000 lines) on LangChain **deepagents**, which gives the
agent loop, file tools, shell, todos, subagents, summarisation, memory and skills. SOPHIE adds a Textual UI,
providers tuned for local models, web tools, three approval modes, resumable conversations, projects, a quant
research layer, a local web viewer and plugins.

## Packages
| Package | Job |
|---|---|
| `core/` | the agent: `agent.py:build_agent` (model + tools + plugins + middleware + approvals), prompts, threads, titles, mid-turn messages, errors |
| `models/` | providers (`providers.py`), the registry and context windows (`registry.py`), the helper model (`helper.py`), the model list (`catalog.py`), local-server autostart |
| `tools/` | web search and fetch, documents, images, read-only SQL, SOPHIE's own settings (`config.py`) |
| `extensions/` | plugins (`plugins.py`), skills, MCP, the user's wiki, SOPHIE's own wiki (`selfwiki.py`), NotebookLM, the viewer |
| `projects/` | named pieces of work: store, progress, auto-save, the NotebookLM bundle, views |
| `quant/` | datasets, backtest engines, runs, sweeps, tearsheets |
| `ui/` | the terminal UI; the only package that imports Textual |

## Rules that shape the code
- `ui/` is a leaf: nothing else imports it (checked by `tests/test_structure.py`).
- Registries instead of if/else chains: providers, search backends, commands, engines, document readers.
- Plugins add tools, prompt sections, commands and subagents without editing the core.

## Related
- [[architecture/turn-lifecycle|A turn, start to finish]]
- [[architecture/settings-and-home|Settings and the home folder]]
- [[extensions/plugins|Plugins]]
- [[architecture/changing-sophie|Changing SOPHIE: the rules]]
