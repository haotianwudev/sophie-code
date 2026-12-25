---
path: quant/option-research
title: "Option research (sophie-option-research)"
field: quant
type: component
date: 2026-12-24
summary: "The SPX option research plugin, a standalone repo: studies (hypothesis and kill criteria first, in-sample, walk-forward, one holdout), the daily-marked roll engine, option metrics, the Options tab, first findings."
labels: ["SOPHIE"]
topics: ["option research", "options_roll", "option_study", "holdout", "kill criteria", "premium capture", "spx_features", "cboe_put", "walk-forward", "meta-labeling", "plugin repo", "STRATEGY.md"]
related: [quant/quant-research, extensions/factor-research, extensions/plugins]
---

## Overview
A **standalone repo and package**, `sophie-option-research` (github.com/haotianwudev/sophie-option-research,
F:\workspace\sophie-option-research), for SPX option strategy research. Until 2026-12-24 it was a platform of its
own (notebooks, `lab/`, a web viewer, its own results store); that code is in the repo's `legacy/`. Now it is
installed into SOPHIE's environment (`uv pip install -e <repo> --python <sophie-code>/.venv`) and found through
three entry points: the plugin `option-research` (tools, `/options`, a prompt section), the engine `options_roll`,
and the viewer's **Options** tab. It is off when the quant extra is missing. Backtests, sweeps, the run store and
the Runs tab are SOPHIE's own; the plugin adds what is specific to option research.

## How a question becomes a study
1. `option_data_status`: is `spx_chain` current (its sync status from sophie-pipeline), and are
   `spx_features`, `cboe_put` and `bxm`? `option_data_refresh` (asks first) rebuilds the last three.
2. `option_study(action="create")`: the hypothesis and kill criteria FIRST (e.g. holdout Sharpe above the PUT
   index, max drawdown better than -35%), the base spec, the variants, the holdout start, optionally a grid.
3. `in_sample`: every variant up to the day before the holdout. `walk_forward`: the grid tuned per training
   window on SOPHIE's sweeps and judged on the next year (stub test windows under 90 days are dropped).
4. `holdout`: ONE variant over the whole period with `oos_start` = holdout start, judged by the kill criteria:
   accepted or rejected. It runs once per study; a new idea is a new study.
5. The record: `<project>/strategies/<name>/strategy.json` + `STRATEGY.md` (outside a project
   `SOPHIE_HOME/options/studies/`), regenerated after each stage; caveats are derived from the runs (equity
   basis, fills, trade counts, roots, warnings). `option_publish` (asks first) puts it in the Sophie Postgres.

## Parts
- **Tools:** `option_data_status`, `option_data_refresh`*, `option_study`, `option_metrics` (premium capture,
  worst trade / average credit, return on margin, exposure, vs a benchmark, by feature quintile at entry),
  `option_sizing` (fixed / VIX-scaled / half-Kelly), `option_walk_forward`, `option_metalabel` (LightGBM, purged
  and embargoed CV, shuffled-label leakage check), `option_publish`* (* asks first).
- **Engine `options_roll`:** short-put campaigns with defensive, offensive or time rolls; every open leg marked
  at each close (`equity_basis` daily), fills at a share of the half-spread (`fill_ratio`), commission,
  expiry at the chain's spot. Read `backtest_guide("options_roll")`.
- **Data:** `spx_features` (VIX rank, RSI14, VRP and its z-score, term slope, trend, ATM IV and its rank from the
  chain's own `iv`; values known at each close), `cboe_put` / `bxm` from Cboe's history files. Caches only grow.
- **Viewer:** the Options tab lists studies across projects with their records, and the chain's coverage by
  year and root with each source's span.

## First findings (2026-12-24; in-sample unless said)
- SPXW 30-delta short puts 2024-2026, roll engine: no rolls kept 13.7% of the premium (max DD -37%), a
  defensive roll at 0.5 delta 3.9% (max DD -67%): rolling re-sold into the sell-off.
- Study `vrp-filter-short-put` (project spx-option-research): selling only when `vrp_z > 0.5` did not beat
  selling every month in-sample (2016-2024: Sharpe 0.32 vs 0.43, max DD -69% vs -51%). Its holdout is not run.
- One SPX contract is about $600k notional on $100k capital, so betas against PUT read as about 3: leverage,
  not skill. Sizing to notional is still to build.

## Related
- [[quant/quant-research|Quant research: datasets, engines, runs]]
- [[extensions/factor-research|Factor research]]
- [[extensions/plugins|Plugins]]
