---
path: how-to-develop/safety
title: "Safety controls"
field: how-to-develop
type: reference
date: 2026-12-24
summary: "Each risk (edits, commands, slash commands, secrets, quant data, the viewer, qlib, misleading results) and the control that handles it."
topics: ["safety", "approvals", "viewer security", "secrets"]
related: [how-to-develop/architecture, how-it-works/viewer-overview]
---

## Overview
What keeps SOPHIE from doing damage or misleading the user.

## Controls
| Risk | Control |
|---|---|
| Agent edits files | approval in ask mode; file tools are virtual-rooted at the workspace (`..`, `~` and absolute paths are blocked) |
| Agent runs a harmful command | approval in ask and plan modes; **not sandboxed**; auto mode is an explicit choice. `open_terminal` asks the same way: the window runs the command with the user at the keyboard |
| SOPHIE runs a slash command | `command_view` only for read-level commands; `command_run` asks first (ask mode) and is blocked in plan mode; switching commands wait for the turn to end; `/quit`, `/mode`, `/plan`, `/remote`, `/project delete` are refused (`command_bridge.NEVER`) |
| Non-interactive runs | `-n` rejects gated calls unless `--auto-approve` |
| Point-in-time research | `--as-of` or a plugin's `disable_shell` swaps the shell for a plain filesystem backend |
| Web content as instructions | search and fetch results come back as tool output, never as system prompt |
| Secrets | API keys live only in `SOPHIE_HOME/.env` (outside the repo); never commit them |
| Quant data | datasets are read-only (SQLite opened `mode=ro`; DuckDB only SELECTs); `dataset_add` and `quant_setup` (installs packages, writes big folders) ask first; `backtest` writes only under `SOPHIE_HOME/quant/runs/` |
| Viewer SQL on Parquet/CSV | each query gets a fresh DuckDB with one view over the source, then `enable_external_access=false` with only that folder/file allowed and the configuration locked: `read_text('.env')`, `COPY`, `ATTACH` all fail; plus the read-only statement check, row caps and timeout |
| Viewer project delete | the only destructive route: `POST /api/project/delete` needs JSON, a same-origin Origin and `confirm` equal to the slug; the plan is shown first; NotebookLM notebooks only when ticked. File and conversation routes take a slug and only serve that project's NotebookLM files / conversations |
| Local viewer | loopback only; `Host` must be 127.0.0.1/localhost:<port> (DNS rebinding); the only POST needs JSON and a same-origin `Origin` (no cross-site requests); databases by allowlisted id, never a path from the browser; SQLite read-only with the SQL guard and watchdog; tearsheet route takes a 12-char run id only |
| qlib code | runs in a separate interpreter with `-I` and `PYTHONPATH` removed, with a timeout; a crash or hang there is a tool error, never a SOPHIE crash |
| Misleading results | every result carries red flags (few trades, PSR, Sharpe > 3, survivors, near-zero IC, negative excess after cost); the prompt tells the model to report them and never compute its own numbers |

## Related
- [[how-to-develop/architecture|Architecture]]
- [[how-it-works/viewer-overview|The viewer]]
