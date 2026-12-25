---
path: how-it-works/runs-and-data
title: "The Runs and Data tabs"
field: how-it-works
type: component
date: 2026-12-24
summary: "The viewer's Runs tab (each backtest: equity, metrics, trades, tearsheet), Data tab (every data source: schema, rows, read-only SQL, copy / CSV) and the shared button styles."
labels: ["SOPHIE"]
topics: ["runs tab", "data tab", "equity chart", "tearsheet", "viewer_sql", "copy rows", "CSV", "buttons"]
related: [how-it-works/viewer-overview, how-it-works/quant-research, how-it-works/research-panel]
---

## Runs tab
- **List:** every stored run with engine, data, period, Sharpe, return, trades, OOS and flags; a filter box;
  sweep trials hidden unless asked for. Data: `runs_payload`.
- **Run:** header with equity basis (closed-trade or daily), the equity curve drawn as SVG with the
  out-of-sample period shaded, warnings, metrics for whole / in-sample / out-of-sample, trades, and a link to the
  QuantStats tearsheet (`run_payload`, `/runs/tearsheet?id=`).

## Data tab
- **Sources:** registered datasets of any format, workspace SQLite files and Parquet folders, SOPHIE's own
  databases, each by an allowlisted id.
- **Tables and views**, a schema card, paged rows, and a read-only SQL box. SQLite through `tools/sql.py`,
  Parquet and CSV through a per-query DuckDB view limited to that source.
- **Toolbar:** Run SQL (Ctrl+Enter, shows a spinner while it runs), Prev / Next pages, and **Copy rows**
  (the rows on screen as tab-separated text, pastes into a spreadsheet) and **CSV** (downloads them). Both work on
  what is shown, at most the page or the 200-row query cap, not the whole table. Numbers are right-aligned.
- **Live pushes:** SOPHIE's `viewer_sql` tool shows a query in the open tab.

## Look and buttons
The Data, Runs and Projects tabs share one stylesheet (`_SQLITE_HTML`'s `<style>`): colour tokens for dark and
light, and one button system: `.btn` plus a variant (`primary`, `ghost`, `danger`, `danger solid`) and an
optional size (`sm`, `icon`); `.busy` shows a spinner. "Delete project…" is a red outline button and the final
"Delete for good" is solid red. Inputs use `.input`, KPI tiles `.kpi`, badges `.pill` (`warn`, `info`).

## Related
- [[how-it-works/quant-research|Quant research]]
- [[how-it-works/viewer-overview|The viewer]]
