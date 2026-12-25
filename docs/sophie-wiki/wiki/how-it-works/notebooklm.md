---
path: how-it-works/notebooklm
title: "NotebookLM tools"
field: how-it-works
type: component
date: 2026-12-24
summary: "The built-in NotebookLM plugin: list, use and create notebooks, add sources, ask grounded questions, generate artifacts."
labels: ["SOPHIE"]
topics: ["NotebookLM", "nlm_list", "nlm_add_source", "nlm_ask", "nlm_generate", "/nlm"]
related: [how-it-works/research-bundle-notebooklm, how-to-develop/plugins]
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

## Linked to projects, files copied to the cache
With a project open, every notebook SOPHIE uses, creates, asks or adds a source to is linked to it
(`project.json` notebooks: id, title, sources added). `nlm_artifacts` copies finished generated files (audio,
reports, quizzes, slide decks ...) into `projects/<slug>/notebooklm/<notebook>/<kind>/` (`notebooklm download
<kind> --all`); `nlm_download` copies more. Outside a project they go to `SOPHIE_HOME/notebooklm/`.
`nlm_delete` deletes a notebook for good (asks first) and unlinks it.

## Signing in
Sign-in is interactive (a browser opens for the user), so it never runs in SOPHIE's shell. When NotebookLM is not
signed in, the prompt and every auth error (`notebooklm.py:LOGIN_HINT`) tell SOPHIE to call
`open_terminal(command="notebooklm login")`: a window opens, the user signs in with Google, says they are done, and
SOPHIE checks with `nlm_status`. The user can do the same with `/nlm login`. The banner says
"not signed in: /nlm login" until `~/.notebooklm/storage_state.json` exists.

## Related
- [[how-it-works/research-bundle-notebooklm|The research bundle and NotebookLM]]
