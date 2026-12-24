---
path: extensions/notebooklm
title: "NotebookLM tools"
field: extensions
type: component
date: 2026-12-24
summary: "The built-in NotebookLM plugin: list, use and create notebooks, add sources, ask grounded questions, generate artifacts."
labels: ["SOPHIE"]
topics: ["NotebookLM", "nlm_list", "nlm_add_source", "nlm_ask", "nlm_generate", "/nlm"]
related: [projects/research-bundle-notebooklm, extensions/plugins]
---

## Overview
`extensions/notebooklm.py` drives the `notebooklm` CLI (notebooklm-py); it loads only when the CLI is installed.

## Tools
| Tool | Does |
|---|---|
| `nlm_status`, `nlm_list` | login state; notebooks with their full ids |
| `nlm_use`, `nlm_create` | pick or create the active notebook (ask first) |
| `nlm_sources`, `nlm_add_source` | list sources; add a URL, file or text (asks first) |
| `nlm_ask` | a question answered from the notebook's sources |
| `nlm_generate`, `nlm_artifacts` | start audio, video or report generation (asks first); check progress |

Always `nlm_list` first to find the notebook and its full id. Generation is asynchronous: never wait for it.

## Related
- [[projects/research-bundle-notebooklm|The research bundle and NotebookLM]]
