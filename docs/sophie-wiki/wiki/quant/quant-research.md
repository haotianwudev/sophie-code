---
path: quant/quant-research
title: "Quant research: datasets, engines, runs"
field: quant
type: overview
date: 2026-12-24
summary: "How SOPHIE runs backtests from specs on tested engines (optopsy, qlib), with shared metrics, red flags, sweeps and one results store."
labels: ["SOPHIE"]
topics: ["backtest", "spec", "optopsy", "qlib", "sweep", "datasets", "red flags"]
related: [viewer/runs-and-data, projects/projects-and-progress]
---

## Overview
The model never writes a backtest loop: it fills in a spec; tested engines run it; the runner adds the same
metrics and red flags to every result and stores it (`quant/runner.py:run_spec`).

## Parts
- **Datasets** (`quant/datasets.py`): named once, with a role (option_chain, bars, series, qlib, table) and a
  column mapping; SQLite, Parquet (by year), CSV.
- **Engines** (`quant/engines/`): `options` (optopsy, in process; closed-trade equity) and `qlib` (its own Python
  environment, run through a worker script).
- **Runs** (`quant/store.py`): content-addressed run ids; `runs.sqlite` plus equity and trades Parquet; tagged
  with projects.
- **Out of sample:** `oos_start` in the spec splits in-sample and out-of-sample metrics.
- **Sweeps** (`quant/sweep.py`): Optuna, scored in-sample only, Deflated Sharpe, the winner rerun with `oos_start`.
- **Red flags** travel with every result: few trades, PSR < 0.95, Sharpe > 3, near-zero IC, survivors only.

## Related
- [[viewer/runs-and-data|Runs and Data tabs]]
