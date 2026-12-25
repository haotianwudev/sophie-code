---
path: how-it-works/factor-research
title: "Factor research (sophie-factor-research)"
field: how-it-works
type: component
date: 2026-12-25
summary: "The factor long/short research plugin, a standalone repo: the equity panel, the qlib_ls engine, factor reports, strategies with STRATEGY.md and the Factors tab, first findings and what is still to build."
labels: ["SOPHIE"]
topics: ["EDGAR", "Factors tab", "NotebookLM", "STRATEGY.md", "composite", "deflated sharpe", "earnings yield", "equity panel", "equity_panel_sync", "exposures", "factor research", "factor-ls-protocol", "factor_report", "factor_strategy", "filters", "fundamentals", "holdout", "lgbm", "long short", "optimizer", "pass gate", "plugin repo", "qlib_ls", "quintiles", "rank IC", "sector neutral", "size", "sp500_bars", "sp500_qlib", "survivorship", "value-ep", "walk-forward"]
related: [how-it-works/paper-research, how-it-works/quant-research, how-to-develop/plugins, how-to-develop/research-plugins, how-to-develop/factor-plugin-review]
---

## Overview
Factor long/short stock research, end to end: point-in-time S&P 500 data, factors and their research report, a dollar-neutral long/short backtest engine (`qlib_ls`), and later paper trading. It comes from the sophie-factor-research plugin and is off when SOPHIE's quant extra is missing. Its plan is that repo's `docs/PLAN.md`; how it is installed and built: [[how-to-develop/research-plugins|Research plugins (for developers)]].

## Layer 1: the equity panel (built)
- **What:** a point-in-time S&P 500 data set under SOPHIE_QUANT_DATA: `equity_panel/` (bars by year,
  fundamentals, membership) and `equity_panel_sync/manifest.json` (sources, counts, every cleaning check, file
  hashes; also the datasets' status file).
- **Sources (free):** membership periods from fja05680/sp500 "Ticker Intervals"; today's GICS sector from
  Wikipedia; adjusted daily prices since 2005 from yfinance (factor = adjusted / raw); SEC EDGAR company facts
  by filing date, usable from filed + 1 day (needs SEC_USER_AGENT in .env, which only the user sets).
- **Cleaning:** named checks with counts: bad prices, duplicates, OHLC repair, spike reversals, stale prices,
  factor jumps, zero volume, reused tickers (a former member whose prices start after it left), membership
  intervals, share outliers.
- **Datasets:** `sp500_bars` (bars), `sp500_fund` (fundamentals), `sp500_membership` (membership); then
  `quant_setup("build_qlib_data", dataset="sp500_bars", fundamentals="sp500_fund",
  membership="sp500_membership", name="sp500_qlib")` makes the qlib folder (market `sp500`, `$sector`,
  `$<field>`).
- **Tools:** `equity_panel_status` (read-only) and `equity_panel_sync` (asks first; `limit=N` for a trial,
  `fundamentals=False` without SEC access). CLI: `python -m sophie_factor_research.panel`.

## Limits
**Survivors only:** yfinance has no delisted stocks, so about 400 of 1,043 members since 2005 are missing
(qlib sees 255 of ~500 members in 2006, 432 in 2020, 503 today). Every result says so. Sectors only for today's
members; reused tickers dropped; annual income-statement figures only.

## Layers 2-5: the qlib_ls engine (first version, 0.2.0)
- **Engine `qlib_ls`** (entry point `sophie_code.quant_engines`, runs in qlib's environment like `qlib`): factors
  from a registry (`FACTORS`: qlib expression, sign, fields needed), clipped at 1%/99% and ranked per day; an
  equal-weight composite (no fitting, so `oos_start` splits the metrics); eligible = in the point-in-time market
  on the signal date; long the top quantile, short the bottom, equal weight, 1x each side; monthly or weekly;
  trade 1 day after the signal at the close, hold with drift; 5 bp per side, 50 bp a year borrow.
- **Its metrics:** rank IC (mean, t, hit, IR) on the trade-to-trade window, Q1..Q5 mean returns and Q5-Q1, each
  leg's annual return, beta to SPY, turnover, cost and borrow drag, each factor's own rank IC. Warnings: beta
  over 0.2, rank IC under 0.02, survivors only.
- **`factor_report(factors=[...])`:** per factor and the composite: rank IC, t, hit, IC at 1/5/21/63 days, Q5-Q1,
  rank stability, IC by year, the most correlated pairs; cached under SOPHIE_HOME/quant/factor_reports/<id>/.
  Without factors it lists the registry. Price factors: mom_12_1, rev_1m, lowvol_60, max_21, illiq_21,
  dollar_vol; fundamental ones (bm, ep, roe, gp_a, asset_growth, accruals, size) need the EDGAR fields.
- **Order of a study:** `equity_panel_status` -> `factor_report` -> `backtest_guide("qlib_ls")` -> a `factor_strategy`
  (or a quick `backtest` with an oos_start) -> read rank IC, quintiles, legs, beta, then return after costs.
- **Timing check:** a deliberate look-ahead factor (next month's return) has rank IC 0.97, so research and the
  backtest measure the window the portfolio earns.
- **Reading the legs:** `long_leg_ann` and `short_leg_ann` are each basket's own return. The book earns long minus
  short, so a rising short leg loses money; the short side "works" only when its stocks fall.
- **First finding:** on the survivors-only S&P 500, 2006-2026, every price factor's rank IC is within 0.01 of 0.
  The first end-to-end study (rev_1m + illiq_21, run 0ce615659fd3) had rank IC 0.008, CAGR 0.8% after costs,
  out-of-sample -32% from 2020: no edge from price factors; value and quality need the EDGAR fields.

## Strategies: the record and the Factors tab (0.3.0)
- **`factor_strategy`** (the only tool for a qlib_ls strategy; `option_study` refuses one): a factor strategy is
  the core study record (`quant/study.py`) with `kind: "factor"`, in the open project's `strategies/<name>/`.
  Actions: `create` (hypothesis, kill criteria compared with values, a qlib_ls base spec, variants, a holdout
  start), `in_sample` (every variant to the day before the holdout, plus a factor report on the same dates),
  `holdout` (ONE variant, once, whatever the result; the kill criteria decide accepted or rejected), `report`,
  `list`.
- **STRATEGY.md**, regenerated after every stage from strategy.json and the stored runs, every number with its
  run id: summary and verdict, hypothesis, kill criteria, data (the panel's counts and cleaning), factors
  (formulas, the in-sample single-factor table), model, filter, portfolio, costs, in-sample results per variant,
  the holdout (whole period, out of sample, each criterion), warnings, paper trading, changelog.
- **The viewer's Factors tab** (`/factors`): every project's factor strategies. One strategy is a strip of seven
  layers (Data, Factors, Model, Filter, Portfolio, Backtest, Paper), each with a status light and one number; a
  layer's panel opens with its plain-English text (`strategy.LAYERS`, the same text as the record), then its
  numbers and charts. "Record" shows STRATEGY.md; `/factors?id=<project>/<name>&layer=<layer>` links to one layer.
- **The first strategy** (`us-factor-ls/rev-lowvol`, made by SOPHIE end to end): reversal vs reversal plus low
  volatility; `rev` chosen in-sample (Sharpe 0.10; the low-vol tilt made it worse); holdout from 2020: CAGR -4.1%,
  Sharpe -0.12, max drawdown -47.4%, both kill criteria failed: rejected.

## Step 5 (0.5.0): models, filters, neutralization, the optimizer, the pass gate
- **Filters** (layer 3, `FILTERS`): raw price >= $5, 20-day dollar volume >= $20M, a year of history, a known sector;
  on by default, `params.filters` overrides a threshold or turns one off; each one's exclusions are reported
  (about 328 stocks stay eligible per month on the S&P 500 panel).
- **Neutralization:** `neutralize: "sector"` demeans each factor's ranks within its sector; `sector_neutral: true`
  takes the top and bottom quantile inside each sector.
- **Models** (`model`): `composite` (equal weights), `ic_weighted` (each factor's trailing mean rank IC of finished
  windows only), `lgbm` (LightGBM retrained each year on the `train_years` before it, overlapping labels purged; no
  score before the first training window, so every traded score is out of sample).
- **Optimizer** (`builder: "optimizer"`, cvxpy): maximize the z-scored score minus risk aversion x annual variance
  minus a turnover penalty, dollar-neutral, gross <= 2, each name <= 2%, |beta| <= 0.05, each sector's net <= 5%;
  falls back to quantile weights when a solve fails; reports how often each limit binds.
- **Pass gate** (`metrics.gate`): rank IC t > 2, out-of-sample Sharpe > 0.5 (SOPHIE's own split, the record's
  number), out-of-sample |beta| < 0.2, at least 3 years out of sample. A reading aid: the kill criteria decide.
- **`factor_strategy(action="walk_forward")`**: a `grid` set at create, tuned on `train_years`, tested on the next
  `test_years`, rolling, all before the holdout (the core's `quant/walkforward.py`).
- **Second strategy** (`us-factor-ls/price-ml`, SOPHIE end to end): composite vs IC-weighted vs LightGBM on the six
  price factors, sector-neutral; LightGBM was the worst in-sample; the walk-forward winner changed across windows;
  the composite's holdout lost (CAGR -5.7%, Sharpe -0.48): rejected. Price factors carry no edge in this panel.

## Fundamentals (0.5.1) and the first accepted strategy
- **The EDGAR pass** (SEC_USER_AGENT set by the user): 141,314 point-in-time rows for 627 companies from 2009 (when
  XBRL began): assets, equity, net income, cash flow, revenue, shares; gross profit for only 293 (many firms do not
  tag it). Checked on real filings: no period steps back, nothing is usable before its period ends, usable a median 36
  days after it. A period end later than its own filing (a cover-page typo) is capped at the filing date, and the
  extracted rows are cached per rules version (`edgar/v<N>/`), so a rules change re-extracts. `sp500_qlib` carries
  each field as `$<field>`; fundamental factors are studied from 2011.
- **Factor report 2011-2026:** earnings yield (`ep`, rank IC 0.021, t 2.26) and `size` (0.034, t 4.62) clear the bar;
  bm, roe, gp_a, asset_growth, accruals do not; momentum and low volatility stay negative.
- **value-ep** (`us-factor-ls/value-ep`, SOPHIE end to end, sector-neutral, holdout from 2021): ep alone and ep + bm
  lost in-sample; ep + size was chosen on in-sample numbers alone and **accepted** on its holdout (OOS Sharpe 0.79,
  CAGR 7.5%, max drawdown -13%, beta 0.02; all four gate checks). It is a size bet (inside it ep's rank IC 0.003,
  size 0.038), and size is what survivors-only prices flatter most: not evidence of an edge until retested on prices
  that include delisted stocks.

## Reading what a result rests on (0.6.0-0.7.0)
- **What the book bets on:** every qlib_ls backtest reports the book's exposure to six style factors (size, momentum,
  volatility, reversal, ep, bm): the long basket's mean rank minus the short basket's, -1..1 (size below 0 = smaller
  stocks), whole run and out of sample; a warning names the largest one when it is not among the strategy's factors.
  It would have flagged value-ep's size bet; ep-books (ep alone, the optimizer) shows ep +0.72, bm +0.26: no hidden bet.
- **The selection's Deflated Sharpe:** at the holdout, the chosen variant's in-sample DSR over the number of variants
  (and walk-forward settings) tried; under 0.95 the in-sample pick is within the luck of choosing the best.
- **Optimizer defaults:** risk aversion 200 (about 150 names, the beta limit binding 6% of months).
- **NotebookLM** (`factor_strategy` explain / save_explanation): EXPLAIN.md (layers, a glossary of the numbers, the
  record) as one source, three fixed questions (a PM briefing, an audio overview, a risk manager's critique), the
  answers filed with the strategy and shown behind the Factors tab's NotebookLM button.
- **The protocol skill** `factor-ls-protocol` (the plugin's `skills/`, copied into the us-factor-ls project): the
  fixed order of a study and what to report; SOPHIE follows it when the project has it.
- **Refresh:** `equity_panel_sync` (or `python -m sophie_factor_research.panel`) rebuilds the panel and then sp500_qlib.
- **Strategies so far** (us-factor-ls): rev-lowvol and price-ml rejected; value-ep accepted but a size bet
  (survivorship-suspect); ep-books accepted (OOS Sharpe 1.03, max DD -5.7%) with selection DSR 0.29 and IC t 1.81:
  a fragile pass. Open them with `/viewer factors`.

## Still to build
Paper trading on Alpaca's paper account (step 7, deferred by the user); prices with delisted stocks (a paid source,
deferred) to test size and the short leg; trailing-twelve-month fundamentals; capacity and market impact.

## Related
- [[how-to-develop/factor-plugin-review|Factor plugin review (2026-12-25)]]: data, factors, risk model, optimizer, alternatives and what is saved after a backtest
- [[how-to-develop/research-plugins|Research plugins (for developers)]]
- [[how-it-works/quant-research|Quant research]]
