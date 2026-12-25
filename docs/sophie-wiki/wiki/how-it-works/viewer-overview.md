---
path: how-it-works/viewer-overview
title: "The viewer: tabs, settings and safety"
field: how-it-works
type: overview
date: 2026-12-25
summary: "SOPHIE's local read-only web viewer: its tabs, how its settings (light mode) are saved, and what keeps it safe."
labels: ["SOPHIE"]
topics: ["/viewer", "tabs", "theme", "light mode", "security"]
related: [how-it-works/research-panel, how-it-works/runs-and-data, how-it-works/wikis]
---

## Overview
`/viewer` opens one loopback web app per workspace (`extensions/viewer.py:UnifiedViewerServer`). `/viewer <tab>` opens a plugin's tab directly by its name or path (`/viewer factors`, `/viewer options`; anything after the name goes on as its query, e.g. `/viewer factors id=<project>/<name>`); the usage message lists the installed plugin tabs.

## Tabs
| Tab | Route | Shows |
|---|---|---|
| Wiki | `/` | the user's wiki, or SOPHIE's own with the switch beside its name (`/?wiki=sophie`): home, pages, catalog, raw, lint, log (`wiki_viewer.py`) |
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
- [[how-it-works/research-panel|The research panel]]
- [[how-it-works/runs-and-data|Runs and Data tabs]]
