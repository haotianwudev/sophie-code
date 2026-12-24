---
path: viewer/runs-and-data
title: "The Runs and Data tabs"
field: viewer
type: component
date: 2026-12-24
summary: "The viewer's Runs tab (each backtest: equity, metrics, trades, tearsheet) and Data tab (every data source: schema, rows, read-only SQL)."
labels: ["SOPHIE"]
topics: ["runs tab", "data tab", "equity chart", "tearsheet", "viewer_sql"]
related: [viewer/viewer-overview, quant/quant-research, viewer/research-panel]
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
- **Live pushes:** SOPHIE's `viewer_sql` tool shows a query in the open tab.

## Related
- [[quant/quant-research|Quant research]]
- [[viewer/viewer-overview|The viewer]]
