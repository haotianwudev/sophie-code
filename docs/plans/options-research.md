# Plan: options research to industry standard

Status: proposed 2026-12-24, not started. Owner repos: sophie-code (generic quant core), sophie-pipeline
(data), sophie-option-research (SPX-specific studies, to become a plugin). Read DESIGN.md §0 first.

## Why

The options engine (optopsy) books P&L only when a trade closes. For short premium that hides most of the
risk: volatility, drawdown and Sharpe all look better than they are, and nothing says whether a result is
volatility premium or a disguised long-SPX bet. Fills default to half the spread with no stress on the days
stops fire. The data side is now in place (v0.26.0: per-day `underlying_price`, `root`, IV and greeks, a
current archive), which is what the steps below need.

## Steps, in order

Each step ships on its own: offline tests on a synthetic chain, a real-data check on `spx_chain`, DESIGN /
MANUAL / PROGRESS / SOPHIE's wiki, version bump.

1. **Daily mark-to-market** (core). After optopsy picks entries and exits, value every open leg at each
   quote date's mid from the chain (fall back to the last mark when a contract has no quote that day, and
   count those days). Daily equity becomes `equity_basis = "daily"`, so drawdown, volatility, PSR and the
   tearsheet are real. Keep closed-trade P&L identical (test: the mark on the exit day equals the realised
   P&L). Engine version bump; `runs compare` already refuses to mix bases.
2. **P&L by Greek** (core). Each day per open position: delta x dS, 0.5 gamma x dS^2, vega x dIV, theta x dt,
   and the residual, from the chain's own greeks at the prior close. Stored per run (`attribution.parquet`)
   and summarised in the result ("68% theta, -41% delta, ..."). The question it answers: is the edge the
   volatility premium or market direction?
3. **Fills and costs** (core). A spread-fraction fill that depends on DTE and moneyness, a fee per contract
   (SPX index options carry exchange fees on top of commission), and a stress fill for stop-loss exits
   (the next day's ask). Every result at two cost levels; a red flag when the edge does not survive the
   higher one.
4. **Stress and tail** (plugin: SPX-specific). Replay of real stress windows on the chain (2018-02, 2020-03,
   2022, 2024-08) and shocked scenarios (spot -5/-10/-20% with IV +10..30 points) on the open book; CVaR,
   worst 1-day / 5-day loss, return per unit of stress loss.
5. **Benchmarks and hedged test** (plugin). CBOE PUT (`cboe_put`) as the default null; a delta-hedged
   version of the same trades (daily hedge at the close) to separate volatility edge from direction.
6. **Holdout and forward test** (both). 2024-2026 locked as a final holdout, scored once per hypothesis (a
   study record: hypothesis, kill criteria, holdout, status); then paper trading on the live capture (the
   daily sync keeps `spx_chain` current), with live-vs-backtest drift tracked.

## Where things go

- Core (generic, any option chain): marking, attribution, cost models, the study record.
- Plugin (`sophie-option-research` as a SOPHIE plugin through `sophie_code.quant_engines` /
  `sophie_code.plugins`): SPX settlement rules, stress windows, margin, the hedged and rolled engines, its
  feature store as a `series` dataset.
- sophie-pipeline: data only (archive, sync, repairs).

## Open decisions

- Mark at mid, or at the side a close would trade (bid for a long, ask for a short)? Leaning mid for
  equity, the trading side for stress fills.
- Whether to keep optopsy for entries/exits once marking exists, or move to an own event loop for rolls
  (sophie-option-research's `rolling.py` already marks daily).
