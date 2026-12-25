---
path: extensions/factor-research
title: "Factor research (sophie-factor-research)"
field: extensions
type: component
date: 2026-12-24
summary: "The factor long/short research plugin, a standalone repo: the point-in-time S&P 500 equity panel, its tools, datasets and limits, and the layers still to build."
labels: ["SOPHIE"]
topics: ["factor research", "long short", "equity panel", "equity_panel_sync", "sp500_bars", "sp500_qlib", "EDGAR", "survivorship", "plugin repo"]
related: [extensions/plugins, quant/quant-research, extensions/paper-research]
---

## Overview
A **standalone repo and package**, `sophie-factor-research` (github.com/haotianwudev/sophie-factor-research,
F:\workspace\sophie-factor-research), for factor long/short stock research end to end: point-in-time data,
factors and models, filters, portfolio construction, qlib backtests, paper trading. It is not part of
sophie-code: it is installed into SOPHIE's environment (`uv pip install -e <repo> --python <sophie-code>/.venv`)
and found through the `sophie_code.plugins` entry point as the plugin `factor-research`; it is off when the
quant extra is missing. Its plan is the repo's `docs/PLAN.md`, where work stopped its `docs/PROGRESS.md`.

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

## Layers still to build
Factors and models, filters, optimizer and backtest (the `qlib_ls` engine), the strategy record
(`STRATEGY.md` per strategy), the viewer's Strategy page, paper trading on Alpaca's paper account.
