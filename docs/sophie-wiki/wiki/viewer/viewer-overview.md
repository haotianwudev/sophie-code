---
path: viewer/viewer-overview
title: "The viewer: tabs, settings and safety"
field: viewer
type: overview
date: 2026-12-24
summary: "SOPHIE's local read-only web viewer: its tabs, how its settings (light mode) are saved, and what keeps it safe."
labels: ["SOPHIE"]
topics: ["/viewer", "tabs", "theme", "light mode", "security"]
related: [viewer/research-panel, viewer/runs-and-data, extensions/wikis]
---

## Overview
`/viewer` opens one loopback web app per workspace (`extensions/viewer.py:UnifiedViewerServer`).

## Tabs
| Tab | Route | Shows |
|---|---|---|
| Wiki | `/` | the user's wiki: home, pages, catalog, raw, lint, log (`wiki_viewer.py`) |
| Data | `/sqlite` | datasets, SQLite and Parquet sources: schema, rows, read-only SQL |
| Runs | `/runs` | backtest runs: equity, metrics, trades, tearsheets |
| Projects | `/projects` | the research panel for each project |

## Settings
Light/dark theme on every tab (button or `t`). Saved in `~/sophie-code-cache/viewer.json` through `/api/prefs`
and applied as each page is served, because the viewer gets a new port every launch and browser storage is per
port (`PREFS`, `load_prefs`, `save_prefs`, `with_prefs`).

## Safety
Loopback only; the Host header is checked; POSTs need JSON and a same-origin Origin; databases by allowlisted id;
SQL read-only with a statement check, row caps and a timeout; Parquet/CSV queries in a locked-down DuckDB.

## Related
- [[viewer/research-panel|The research panel]]
- [[viewer/runs-and-data|Runs and Data tabs]]
