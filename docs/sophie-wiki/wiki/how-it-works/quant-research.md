---
path: how-it-works/quant-research
title: "Quant research: datasets, engines, runs"
field: how-it-works
type: overview
date: 2026-12-24
summary: "How SOPHIE runs backtests from specs on tested engines (optopsy, qlib), with shared metrics, red flags, sweeps and one results store."
labels: ["SOPHIE"]
topics: ["backtest", "dataset status", "datasets", "fundamentals", "holdout", "kill criteria", "membership", "optopsy", "point in time", "qlib", "red flags", "root", "spec", "spot", "study", "sweep"]
related: [how-it-works/factor-research, how-it-works/projects-and-progress, how-it-works/option-research, how-it-works/runs-and-data]
---

## Overview
The model never writes a backtest loop: it fills in a spec; tested engines run it; the runner adds the same
metrics and red flags to every result and stores it (`quant/runner.py:run_spec`).

## Parts
- **Datasets** (`quant/datasets.py`): named once, with a role (option_chain, bars, series, fundamentals,
  membership, qlib, table) and a column mapping; SQLite, Parquet (by year), CSV.
- **Option chains**: a chain's own `underlying_price` (the price its greeks used) wins; a `spot` dataset only
  fills days without one. A `root` column (option class: SPX vs SPXW) can be filtered with the `root` engine
  param; the SPX archive labels 2010-2023 `SPX_UNSPLIT` because its source cannot tell them apart. Whole quote
  dates lost to no price, no live quotes or the root filter are listed (`df.attrs["dropped_days"]`) and become
  result warnings.
- **Dataset status**: a dataset may name a status file (`ok`, `summary`, `synced_at`) written by whatever
  keeps it current; `datasets` shows it and a backtest warns when it is not ok or the data ends before `end`.
  `spx_chain` uses sophie-pipeline's spx_chain_sync status.
- **Point-in-time stock data for qlib** (`quant_setup("build_qlib_data", fundamentals=, membership=)`,
  `quant/qlib_data.py`): a `fundamentals` dataset (symbol, field, value, available) becomes daily `$<field>`
  values usable only from the date each became known, carried forward at most 378 trading days; a
  `membership` dataset (symbol, start, end, index) becomes one point-in-time market per index, members without
  prices skipped and counted (the reply says how many: a survivors-only price source lacks delisted stocks);
  a `sector` column on bars becomes `$sector`. First step of the factor long/short plan; the rest is the [[how-it-works/factor-research|factor research plugin]].
- **Engines** (`quant/engines/`): `options` (optopsy, in process; closed-trade equity) and `qlib` (its own Python
  environment, run through a worker script). Plugins add more: `options_roll` (short-put rolls, marked daily) from the
  [[how-it-works/option-research|option research plugin]], `qlib_ls` from the factor research plugin.
- **Runs** (`quant/store.py`): content-addressed run ids; `runs.sqlite` plus equity and trades Parquet; tagged
  with projects.
- **Studies** (`quant/study.py`): the research plugins' shared record of one question, in
  `<project>/strategies/<name>/`: hypothesis and kill criteria first, variants run in-sample (to the day before
  the holdout), optional walk-forward, ONE holdout scored once, then accepted or rejected by the kill criteria on
  the holdout's out-of-sample numbers. Option studies (`option_study`) and factor strategies (`factor_strategy`)
  are both Studies, told apart by `kind`.
- **Out of sample:** `oos_start` in the spec splits in-sample and out-of-sample metrics.
- **Sweeps** (`quant/sweep.py`): Optuna, scored in-sample only, Deflated Sharpe, the winner rerun with `oos_start`.
- **Red flags** travel with every result: few trades, PSR < 0.95, Sharpe > 3, near-zero IC, survivors only.

## Related
- [[how-it-works/runs-and-data|Runs and Data tabs]]
