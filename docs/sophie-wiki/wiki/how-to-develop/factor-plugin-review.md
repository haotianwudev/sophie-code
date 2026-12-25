---
path: how-to-develop/factor-plugin-review
title: "Factor plugin review (2026-12-25)"
field: how-to-develop
type: reference
date: 2026-12-25
summary: "A read-only review of sophie-factor-research on 2026-12-25: data and its survivorship limit, the 13 factors and portfolio, the in-house risk model and cvxpy optimizer, price-ml, free and paid alternatives, and what is saved after a backtest. Unchecked items are marked unverified."
labels: ["SOPHIE"]
topics: ["factor research", "review", "equity panel", "survivorship", "DuckDB", "qlib", "factors", "rank", "sector neutral", "risk model", "optimizer", "cvxpy", "CLARABEL", "price-ml", "LightGBM", "Ken French", "AQR", "JKP", "NotebookLM", "STRATEGY.md"]
related: [how-it-works/factor-research, how-to-develop/research-plugins, how-it-works/research-bundle-notebooklm]
---

## Overview
A read-only review of the factor plugin (sophie-factor-research 0.7.0) on 2026-12-25: where its data comes from, how factors and portfolios are built, what risk model it has, and what happens after a backtest. Items not checked on that day are marked **unverified**. How the plugin is used: [[how-it-works/factor-research|Factor research]].

## Data
- The panel is Parquet on D: (`D:\sophie-data\equity_panel\`: `bars/year=YYYY/`, `fundamentals/`, `membership/`), written with pandas `to_parquet` (`panel/sync.py:_publish`). SOPHIE reads it with DuckDB (`sophie_code/quant/datasets.py:load`).
- A qlib copy (`D:\sophie-data\qlib\sp500_qlib`, `quant/setup.py:build_qlib_data`) is what the backtests read.
- Sources (`panel/sources.py`): yfinance prices, which have **no delisted stocks** (408 of 1,043 past members have no prices: survivorship bias); SEC EDGAR company facts, usable from the day after filing (`panel/edgar.py`); the fja05680/sp500 membership list; Wikipedia sectors (today's members only, 132 symbols have none).

## Factors and portfolio
- 13 factors as qlib expressions (`ls/worker/factors.py:FACTORS`): momentum 12-1, 1-month reversal, 60-day volatility, max daily gain, Amihud illiquidity, dollar volume, book-to-market, earnings yield, ROE, gross profit to assets, asset growth, accruals, size (log of raw price x EDGAR shares).
- Each is winsorized at 1%/99% and **ranked** per date, not z-scored (`lsmath.clip_rank`); optionally demeaned within sector (`lsmath.sector_demean`); combined by equal weight, IC weight or LightGBM (`main.signals`).
- The book is the top and bottom 20%, equal weight (`lsmath.quantile_weights`), or the optimizer.

## Risk model and optimizer
- None ready-made: everything is built in-house. Beta is each stock's 252-day beta to SPY; risk is the sample covariance shrunk halfway to its diagonal; exposures are rank spreads on six of the plugin's own factors (`lsmath.exposures`).
- The optimizer is cvxpy with the CLARABEL solver (`ls/worker/optimizer.py:optimize`): maximize z-scored alpha minus 200 x variance minus 0.2 x turnover.
- Limits: dollar-neutral, gross 2.0, at most 2% per stock, |beta| at most 0.05, each sector's net at most 5%. Run once per rebalance (monthly).
- If a solve fails, that month falls back to the 20% book and the run warns (`main.run_backtest`).

## price-ml
- LightGBM with fixed settings and one seed (`ls/worker/models.py:PARAMS`), retrained yearly on 5 years; inputs are the six price factors' ranks, the target is next month's return rank.
- Rejected: in-sample it did no better than the equal-weight blend (Sharpe -0.33 vs -0.10); the holdout (blend) had Sharpe -0.48.
- Idea, not run: repeat it over several seeds and on a second universe.

## Alternatives
- Paid risk models: Barra, Axioma, FactSet (**unverified**: cost and terms not checked).
- Free factor returns, downloaded to `D:\sophie-data\external_factors\` and **not wired in**: Ken French FF5 + momentum (to 2026-10-30), AQR QMJ, BAB and Value and Momentum Everywhere (to Sep/Oct 2026), JKP's 153 US factors (to 2025-12-31, CC BY-NC). All 13 plugin factors have a JKP match with the same sign.
- Open source: toraniko (factor model), skfolio (portfolio optimization) (**unverified**: not tried).
- Takeaway: a good factor model would beat the in-house rank exposures and sample covariance.

## Data limits
- US prices come only from Yahoo.
- qlib's official data download is disabled and was Yahoo-based too (**unverified**).
- A China A-share route was discussed, not checked (**unverified**).
- The bigger fix is price data with delisted names, such as Sharadar or Norgate (**unverified**: coverage and cost not checked).

## After a backtest
- Runs go to SOPHIE's run store (`runs.sqlite` + `runs/<id>/`, `quant/store.py:RunStore`); the study record to `<project>/strategies/<name>/strategy.json`; `STRATEGY.md` is rebuilt after every stage (`strategy.py:write_record`); progress to the project's `PROGRESS.md`.
- NotebookLM explain layer: `factor_strategy(action="explain")` writes `EXPLAIN.md`; SOPHIE asks NotebookLM for a briefing, a critique and audio and saves them with `save_explanation` (`explain.py`). Only ep-books has them so far.
- No wiki page and no website publish step (the options plugin has `option_publish`).

## Related
- [[how-it-works/factor-research|Factor research (sophie-factor-research)]]
- [[how-to-develop/research-plugins|Research plugins]]
- [[how-it-works/research-bundle-notebooklm|The NotebookLM research bundle]]
