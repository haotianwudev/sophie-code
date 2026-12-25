---
path: how-it-works/settings-and-home
title: "Settings and the home folder"
field: how-it-works
type: reference
date: 2026-12-24
summary: "Where SOPHIE keeps settings and data (~/sophie-code-cache), and how SOPHIE changes her own settings."
labels: ["SOPHIE"]
topics: ["settings", ".env", "config_set", "home"]
related: [how-it-works/providers-and-windows, how-to-develop/architecture]
---

## Overview
Everything the user owns lives in `~/sophie-code-cache/` (`SOPHIE_HOME`).

## The home folder
| File or folder | What |
|---|---|
| `.env` | settings and API keys (precedence: CLI flag > environment > `.env` > default) |
| `threads.sqlite` | conversations (checkpoints) and their titles |
| `projects/<slug>/` | each project: `project.json`, `PROGRESS.md`, `skills/`, `bundle.md` |
| `quant/` | datasets registry, runs store, the qlib environment |
| `viewer.json` | viewer settings (theme) |
| `errors/`, `plans/`, `skills/`, `AGENTS.md`, `mcp.json` | reports, approved plans, personal skills, memory, MCP servers |

## SOPHIE changes her own settings
`config_get` lists every setting with its source and, with no key, recipes for what goes together (a provider
needs its key, `SOPHIE_PROVIDER` and `SOPHIE_MODEL`). `config_set` edits `.env` in place, atomically; a pasted
key is saved and never repeated back. Changes apply after `/reload` (`tools/config.py`).

## Related
- [[how-it-works/providers-and-windows|Providers and context windows]]
