---
path: how-to-develop/quant-internals
title: "Quant internals: datasets, engines, runner, sweeps, viewer"
field: how-to-develop
type: component
date: 2026-12-24
summary: "How the quant layer is built: the run pipeline, storage, datasets and pushdown, oos_start, option roots, data status, equity basis, the engine registry, isolated engines, sweeps, tearsheets, the viewer, optopsy and qlib."
topics: ["quant", "run_spec", "datasets", "engines", "IsolatedEngine", "sweep", "tearsheet", "optopsy", "qlib", "viewer"]
related: [how-to-develop/architecture, how-to-develop/research-plugins, how-it-works/quant-research]
---

## Overview
The code side of [[how-it-works/quant-research|quant research]].

## Quant research
(`sophie_code/quant/`, the built-in `quant` plugin).

The model never writes a backtest loop: a small local model gets those subtly wrong (look-ahead,
fills, sign errors) and the numbers look fine. It fills in a spec; tested engines run it; the runner
adds the same metrics and red flags to every result and stores it.

```
backtest(spec) ─► runner.run_spec ─► Spec.parse ─► engines.get(engine, home)
                                    ├─ datasets.get(data)          role must match the engine's
                                    ├─ engine.check(spec, ds)      errors stop, warnings travel
                                    ├─ run id = hash(engine version, data fingerprint, dates, oos_start, params)
                                    │    └─ in the store already? return it (force=True reruns)
                                    ├─ engine.run(spec, ds, runs/<id>/) -> EngineResult
                                    ├─ metrics.standard + metrics.flags + equity_basis
                                    ├─ oos_start? split_metrics -> in_sample / out_of_sample (+ OOS flags)
                                    │    (native_split engines: the engine's test period is the OOS)
                                    └─ RunStore.save               runs.sqlite + runs/<id>/*.parquet
```

- **Storage convention:** SQLite for SOPHIE's own state (threads, runs, sweeps: small, transactional,
  written row by row); ZSTD Parquet partitioned by year, read through DuckDB, for market data (big,
  append-by-day, read by column and date). `to_parquet` moves a dataset from the first to the second
  without touching the source; a year of SPX chains goes from 391 MB to 40 MB and loads 5x faster.
- **Datasets are named once** (`dataset_add`, or `python -m sophie_code.quant add`). A role fixes the
  standard column names an engine can rely on; a mapping covers sources that name them differently.
  SQLite is read through the stdlib so its date index is used; Parquet and CSV through DuckDB.
  Option chains get the DTE window and option type pushed into the query (DTE only falls, so a
  contract outside the window never re-enters it): a year of SPX puts loads in about 9 s instead of 18.
  Broken quotes (negative, or bid above a real ask) are dropped. Loads are cached (2 slices) and
  handed out as shallow copies, so with pandas' copy-on-write a caller that changes a column never
  changes the cache. A qlib folder's fingerprint reads only its calendar, instrument lists and build
  record (every rebuild rewrites them), not 40k feature files.
- **Out-of-sample is a spec field, not an engine param.** `oos_start` = the first date the params
  were not tuned on; the runner reports in-sample and out-of-sample metrics side by side (trades by
  entry date) and flags the out-of-sample column on its own. qlib (`native_split`) takes it as its
  test start; its whole result is out-of-sample. Without `oos_start`, the result says "in-sample only".
- **A chain's own spot wins, and lost days are said out loud.** An option chain that stores the price its
  greeks were computed with keeps it; a `spot` dataset only fills gaps. Whole quote dates the loader drops
  (no price, every bid and ask 0, no contracts of the chosen `root`) are listed and become result warnings:
  on 2026-12-24 a stale feature file made the newest day vanish from backtests without a word.
- **Option classes are a param, not a guess.** `root` is an exact list of the chain's `root` values. SPX
  (AM-settled monthlies) and SPXW (PM-settled) share strikes and dates on third Fridays; a source that cannot
  tell them apart uses its own label (`SPX_UNSPLIT`), which a spec names explicitly to keep those years. Over
  2024-2026 a 30-delta short put differed by one trade in 118 between SPXW-only and mixed.
- **Datasets can say how current they are.** `Dataset.status` names a JSON file (`ok`, `summary`, a time)
  written by whatever keeps the data current (sophie-pipeline's spx_chain_sync for `spx_chain`). The core
  only reads the convention; keeping data current stays outside SOPHIE.
- **Equity basis is explicit.** `Engine.equity_basis` is `daily` or `closed_trades` and is stored
  with every run; `runs compare` refuses to present closed-trade and daily-marked curves as like for
  like.
- **Engines are a registry** (`@register`), like providers and readers: built-ins in
  `engines.BUILTIN`, other packages through the `sophie_code.quant_engines` entry point group; a
  broken one lands in `LOAD_ERRORS` (shown by `quant_setup status`) instead of stopping the rest.
- **Isolated engines share one protocol** (`engines/isolated.py`), so the next heavy library
  (vectorbt, backtrader, a torch model) is a worker script plus a small `IsolatedEngine` subclass.
- **Sweeps tune; they do not judge.** `sweep(spec, grid, oos_start)` runs each trial through
  `run_spec` with `end` = the day before `oos_start`, and scores it only on equity before the cut
  and trades that closed before it (a trade still open at the cut has an outcome nobody could
  know). The study name carries a hash of everything that defines the experiment, so rerunning
  resumes it and changing the grid starts a new one: trials of different experiments never mix,
  and N in the Deflated Sharpe counts distinct parameter sets of this experiment only. Lists are
  swept exhaustively (GridSampler); ranges by seeded TPE. The winner then runs once over the whole
  period with `oos_start`, so its record holds the honest out-of-sample column. Engines with
  `native_split` (qlib) are refused: their test period lives in their params.
- **Tearsheets add, never repeat.** QuantStats supplies Sortino, Calmar, Omega, tail ratio,
  moments and monthly extremes; Sharpe and drawdown stay the run's. On closed-trade equity the
  summary leads with a warning and the HTML title says so (QuantStats' "win days" drops flat days
  and becomes the trade win rate; `up_days` / `flat_days` count every day).
- **The viewer is the visual side** (`extensions/viewer.py`, `/viewer`): Wiki, SQLite and Runs tabs
  in one loopback app. The Runs tab draws each run's equity (SVG, no libraries) with the
  out-of-sample period shaded, the whole / in-sample / out-of-sample metrics, warnings, trades and a
  link to its tearsheet; sweep trials (`<study>#<n>`) are hidden unless asked for.
- **One stylesheet for Data, Runs and Projects** (`_SQLITE_HTML`'s `<style>`, reused by `_RUNS_HTML` and
  `_PROJECTS_HTML`): colour tokens per theme and one button system, `.btn` + a variant (`primary`, `ghost`,
  `danger`, `danger solid`) + a size (`sm`, `icon`), `.busy` for a spinner; `.input`, `.check`, `.kpi`,
  `.bubble`, `.pill.warn|info`, `.card.danger`, `.head` / `.end` for a card's title row. New markup uses these
  classes, not inline colours. The Wiki tab keeps its own stylesheet (`wiki_viewer._HTML`).
- **options engine = optopsy 2.4.2**, pinned exactly. Equity is closed-trade only (optopsy marks
  nothing daily), which is stated in every result and is why a Sharpe above 3 is flagged.
- **qlib engine runs out of process.** pyqlib brings mlflow, redis, pymongo, gym, cvxpy and jupyter,
  has wheels only up to Python 3.12 and pins libraries differently. It lives in
  `SOPHIE_HOME/quant/envs/qlib` (or `SOPHIE_QLIB_PYTHON`); SOPHIE writes `job.json`, runs
  `workers/qlib_worker.py` with that Python (`-I`, `PYTHONPATH` removed), and reads `report.csv`,
  `ic.csv`, `result.json`. A qlib crash is a failed tool call with the log's last lines.
  LightGBM's defaults depend on the universe: qlib's CSI300 settings (L1 206, L2 581, 210 leaves)
  from 200 instruments, a lightly regularised set below, where those penalties stop trees splitting.
  Days with constant scores have no IC; they are counted (`flat_score_days`) and warned about.
- **qlib data without qlib**: `qlib_data.build` writes qlib's binary layout from any bars dataset
  (calendar = union of dates, per-symbol float32 arrays starting at their calendar index, Windows
  device names prefixed like `qlib.utils.code_to_fname`). Big output goes to `SOPHIE_QUANT_DATA`
  (D: here). `markets` adds instrument lists, either symbols or [symbol, start, end] membership
  periods (point-in-time index membership, the cure for survivorship); `benchmark` merges another
  bars dataset (e.g. SPY) into the folder.
- **Red flags travel with the numbers**: zero or few trades, PSR < 0.95, short samples, Sharpe > 3;
  for qlib also rank IC near zero, negative excess return after costs, and a survivors-only universe.
- **Verified against sophie-option-research** on the 2021 SQLite chain (`D:\sophie-data`): with
  `slippage: mid` and no early exits, SOPHIE (optopsy 2.4.2) and the research repo (optopsy 2.3.0)
  give identical trades (33, $52,941). They differ, rightly, in two places: 2.4.2's default fill is
  `spread` (half the spread), and 2.3.0 lets trades with take_profit / stop_loss run past `exit_dte`
  hunting for the profit target (17 of 30 trades in the test), which flatters its results.

## Related
- [[how-to-develop/architecture|Architecture]]
- [[how-to-develop/research-plugins|Research plugins]]
- [[how-it-works/quant-research|Quant research (how it works)]]
