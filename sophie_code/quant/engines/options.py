"""The options engine: optopsy (in process) on an option_chain dataset.

optopsy picks contracts by DTE and delta band, simulates entries/exits with capital and position
limits, and returns a trade log. This wrapper adds what optopsy does not: loading only the slice a
spec needs (DTE and option type pushed into the query), loud checks for the silent failures (a
narrow delta band gives zero trades; stop_loss has to be negative), entries limited to [start, end]
while exits may run past `end`, and a daily equity curve for the shared metrics.
"""

from __future__ import annotations

import warnings as _warnings
from pathlib import Path

from sophie_code.quant.engines import Engine, EngineResult, register

SIM_KEYS = {"capital": 100_000.0, "quantity": 1, "max_positions": 1, "multiplier": 100, "selector": "nearest"}
EXTRA_KEYS = {"strategy", "entry_weekdays", "entry_filter", "features"}
INT_KEYS = {"max_entry_dte", "exit_dte", "exit_dte_tolerance", "dte_interval", "max_hold_days", "quantity",
            "max_positions", "multiplier", "reference_volume", "front_dte_min", "front_dte_max", "back_dte_min",
            "back_dte_max"}
NOT_FROM_SPEC = {"entry_dates", "exit_dates", "raw", "drop_nan"}
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DELTA_HALF_BAND = 0.05
# optopsy's metrics (empyrical) divide by zero on short samples; the warning would print over the TUI.
# A process-wide filter, because catch_warnings is not thread-safe and tools run in worker threads.
_warnings.filterwarnings("ignore", category=RuntimeWarning, module=r"empyrical(\..*)?")

GUIDE = """## options engine (optopsy {version})

Dataset role: `option_chain`. Entries are limited to [start, end]; exits may use quotes after `end`.
Set the spec's `oos_start` to get in-sample and out-of-sample metrics side by side (trades are
assigned by entry date).

params:
- `strategy` (required): one of {strategies}
- `max_entry_dte` (default 90), `exit_dte` (0 = hold to expiry), `exit_dte_tolerance`
- `leg1_delta` … `leg4_delta`: a band `{{"min": 0.20, "target": 0.30, "max": 0.40}}` (absolute delta, puts too),
  or a number, read as target ± 0.05. Start WIDE: a narrow band silently gives zero trades.
- `take_profit`: fraction of the opening premium, positive (0.5 = take 50% of max profit)
- `stop_loss`: NEGATIVE multiple of premium (-2.0 = close when the loss is 2x the premium)
- `max_hold_days`; `min_bid_ask` (default 0.05)
- fills: `slippage` one of mid | spread | liquidity | per_leg (default spread, with `fill_ratio` 0.5);
  `commission` per contract (e.g. 0.65)
- calendars/diagonals: `front_dte_min/max`, `back_dte_min/max`
- `entry_weekdays`: e.g. ["mon"] to enter only on Mondays
- `entry_filter` + `features`: enter only on dates where a pandas expression over a `series`
  dataset holds, e.g. `"features": "spx_features", "entry_filter": "vix_rank > 0.5 and rsi14 < 40"`.
  Feature values on a date must be known at that date's close (no look-ahead in the series).
- simulation: `capital` (100000), `quantity` (1), `max_positions` (1), `multiplier` (100),
  `selector` nearest | highest_premium | lowest_premium | first

Example:
```json
{{"name": "30d short put", "engine": "options", "data": "spx_2021", "start": "2021-01-01", "end": "2021-12-31",
 "params": {{"strategy": "short_puts", "max_entry_dte": 45, "exit_dte": 21,
            "leg1_delta": {{"min": 0.2, "target": 0.3, "max": 0.4}}, "take_profit": 0.5, "stop_loss": -2.0}}}}
```
Caveat: equity moves only when a trade closes (positions are not marked daily), so volatility and
drawdown are understated and Sharpe overstated. Compare runs with each other, not with daily-marked
strategies.
"""


def _op():
    import optopsy

    return optopsy


def strategies() -> list[str]:
    import inspect

    op = _op()
    return sorted(n for n in dir(op) if inspect.isfunction(getattr(op, n))
                  and getattr(op, n).__module__.startswith("optopsy.strategies"))


def _strategy_keys() -> set[str]:
    from optopsy.types import CalendarStrategyParams, StrategyParams

    return (set(StrategyParams.model_fields) | set(CalendarStrategyParams.model_fields)) - NOT_FROM_SPEC


# Strategies whose every leg is a put / a call, listed exactly (never guessed from the name), so the
# other half of the chain is not loaded. Anything not listed loads both: a new or multi-type strategy
# can be slower, never wrong.
PUT_ONLY = frozenset({
    "long_puts", "short_puts", "long_put_spread", "short_put_spread", "put_back_spread", "put_front_spread",
    "long_put_butterfly", "short_put_butterfly", "long_put_condor", "short_put_condor",
    "long_put_calendar", "short_put_calendar", "long_put_diagonal", "short_put_diagonal",
})
CALL_ONLY = frozenset({
    "long_calls", "short_calls", "long_call_spread", "short_call_spread", "call_back_spread", "call_front_spread",
    "long_call_butterfly", "short_call_butterfly", "long_call_condor", "short_call_condor",
    "long_call_calendar", "short_call_calendar", "long_call_diagonal", "short_call_diagonal",
})


def option_types_for(strategy: str) -> tuple[str, ...] | None:
    if strategy in PUT_ONLY:
        return ("p",)
    if strategy in CALL_ONLY:
        return ("c",)
    return None


@register
class OptionsEngine(Engine):
    name = "options"
    role = "option_chain"
    equity_basis = "closed_trades"  # optopsy marks nothing daily
    summary = "option strategies on an option chain (optopsy): short puts, spreads, condors, calendars, ..."

    def available(self) -> tuple[bool, str]:
        try:
            _op()
        except ImportError:
            return False, "optopsy is not installed (needs the quant extra, Python 3.12-3.13)"
        return True, ""

    def version(self) -> str:
        from importlib.metadata import version

        return f"optopsy-{version('optopsy')}/3"

    def guide(self) -> str:
        from importlib.metadata import version

        return GUIDE.format(version=version("optopsy"), strategies=", ".join(strategies()))

    def _split(self, params: dict) -> tuple[str, dict, dict, list[str]]:
        """(strategy, strategy kwargs, sim kwargs, notes), with numbers coerced the way optopsy wants."""
        p = dict(params)
        strategy = str(p.pop("strategy", "")).strip()
        notes = []
        p.pop("entry_weekdays", None)
        p.pop("entry_filter", None)
        p.pop("features", None)
        sim = {k: p.pop(k, v) for k, v in SIM_KEYS.items()}
        for k in list(p):
            v = p[k]
            if k in INT_KEYS and isinstance(v, float) and v.is_integer():
                p[k] = int(v)
            if k.endswith("_delta") and isinstance(v, (int, float)):
                lo, hi = max(0.01, v - DELTA_HALF_BAND), min(1.0, v + DELTA_HALF_BAND)
                p[k] = {"min": round(lo, 4), "target": float(v), "max": round(hi, 4)}
                notes.append(f"{k} {v} read as the band {lo:.2f}-{hi:.2f}")
        for k in ("quantity", "max_positions", "multiplier"):
            if isinstance(sim[k], float) and sim[k].is_integer():
                sim[k] = int(sim[k])
        return strategy, p, sim, notes

    def check(self, spec, ds) -> tuple[list[str], list[str]]:
        errors, warns = [], []
        ok, why = self.available()
        if not ok:
            return [why], []
        strategy, kwargs, sim, _ = self._split(spec.params)
        if strategy not in strategies():
            errors.append(f"params.strategy must be one of: {', '.join(strategies())}")
        unknown = sorted(set(spec.params) - _strategy_keys() - set(SIM_KEYS) - EXTRA_KEYS)
        if unknown:
            errors.append(f"unknown params {unknown}; see backtest_guide('options')")
        sl, tp = kwargs.get("stop_loss"), kwargs.get("take_profit")
        if sl is not None and sl >= 0:
            errors.append(f"stop_loss must be NEGATIVE (a multiple of the premium lost, e.g. -2.0), got {sl}")
        if tp is not None and tp <= 0:
            errors.append(f"take_profit must be positive (fraction of max profit, e.g. 0.5), got {tp}")
        for k, v in kwargs.items():
            if k.endswith("_delta") and isinstance(v, dict):
                width = float(v.get("max", 0)) - float(v.get("min", 0))
                if width < 0.04:
                    warns.append(f"{k} band is only {width:.2f} wide: likely few or zero trades")
        days = spec.params.get("entry_weekdays")
        if days is not None and (not isinstance(days, list) or not days
                                 or any(str(d).lower()[:3] not in WEEKDAYS[:5] for d in days)):
            errors.append('entry_weekdays is a non-empty list of trading days, like ["mon", "wed"]')
        flt, feats = spec.params.get("entry_filter"), spec.params.get("features")
        if bool(flt) != bool(feats):
            errors.append("entry_filter and features go together: a series dataset and an expression over it")
        elif flt:
            try:
                self._filter_dates(spec)
            except Exception as exc:  # noqa: BLE001 - shown to the model as a spec problem
                errors.append(f"entry_filter: {exc}")
        return errors, warns

    def _filter_dates(self, spec):
        """Dates (normalised) where entry_filter holds on the features series in [start, end]."""
        from sophie_code.quant import datasets

        if self.home is None:
            raise ValueError("needs SOPHIE's quant home")
        src = datasets.get(self.home, str(spec.params["features"]).lower())
        if src.role != "series":
            raise ValueError(f"features must be a series dataset; {src.name} is {src.role}")
        frame = datasets.load(src, start=spec.start, end=spec.end)
        hit = frame.query(str(spec.params["entry_filter"]), local_dict={}, global_dict={})
        if hit.empty:
            raise ValueError(f"matched no dates in {src.name} for {spec.start} .. {spec.end}")
        return set(hit["date"])

    def run(self, spec, ds, workdir: Path) -> EngineResult:
        import pandas as pd

        from sophie_code.quant import datasets

        op = _op()
        strategy, kwargs, sim, notes = self._split(spec.params)
        # No trade outlives its contract, and every contract entered by `end` expires within max_dte
        # of it (max_hold_days and exit_dte_tolerance only shorten a trade), so quotes to
        # end + max_dte (+ a week for holidays) contain every exit.
        max_dte = int(kwargs.get("back_dte_max") or kwargs.get("max_entry_dte") or 90)
        load_end = None
        if spec.end:
            load_end = (pd.Timestamp(spec.end) + pd.Timedelta(days=max_dte + 7)).strftime("%Y-%m-%d")
        chain = datasets.load(ds, start=spec.start, end=load_end, max_dte=max_dte,
                              option_types=option_types_for(strategy), home=self.home)
        if chain.empty:
            return EngineResult(equity=pd.Series(dtype=float), trades=pd.DataFrame({"pnl": []}),
                                warnings=["the dataset has no quotes in this date range / DTE window"])
        entry = chain[["underlying_symbol", "quote_date"]].drop_duplicates()
        if spec.start:
            entry = entry[entry["quote_date"] >= pd.Timestamp(spec.start)]
        if spec.end:
            entry = entry[entry["quote_date"] <= pd.Timestamp(spec.end)]
        days = spec.params.get("entry_weekdays")
        if days:
            wanted = {WEEKDAYS.index(str(d).lower()[:3]) for d in days}
            entry = entry[entry["quote_date"].dt.weekday.isin(wanted)]
        if spec.params.get("entry_filter"):
            allowed = self._filter_dates(spec)
            entry = entry[entry["quote_date"].isin(allowed)]
            notes.append(f"entries limited to {len(allowed)} dates where {spec.params['entry_filter']} "
                         f"(series {spec.params['features']})")
        if spec.start or spec.end or days or spec.params.get("entry_filter"):
            kwargs["entry_dates"] = entry
        with _warnings.catch_warnings():
            _warnings.simplefilter("ignore")
            res = op.simulate(chain, getattr(op, strategy), **sim, **kwargs)

        log = res.trade_log.copy()
        trades = log.assign(pnl=log["realized_pnl"]) if len(log) else pd.DataFrame({"pnl": []})
        # Daily equity from closed trades, over every quote date from the first entry window day.
        calendar = pd.DatetimeIndex(sorted(chain["quote_date"].unique()))
        first = pd.Timestamp(spec.start) if spec.start else calendar[0]
        last = max(pd.Timestamp(log["exit_date"].max()) if len(log) else calendar[0],
                   pd.Timestamp(spec.end) if spec.end else calendar[-1])
        calendar = calendar[(calendar >= first) & (calendar <= last)]
        capital = float(sim["capital"])
        closed = log.groupby(pd.to_datetime(log["exit_date"]))["realized_pnl"].sum() if len(log) else pd.Series(dtype=float)
        equity = capital + closed.reindex(calendar.union(closed.index), fill_value=0.0).cumsum()
        equity = equity.reindex(calendar).ffill().fillna(capital)

        warns = []
        if not len(log):
            warns.append(f"zero trades: check the delta bands and max_entry_dte={kwargs.get('max_entry_dte', 90)} "
                         "against what the chain has (datasets describe), and the date range")
        extra = {}
        if len(log):
            extra["exit_types"] = log["exit_type"].value_counts().to_dict()
            extra["avg_days_held"] = float(log["days_held"].mean())
            sharpe = res.summary.get("sharpe_ratio")
            if isinstance(sharpe, (int, float)):
                extra["optopsy_sharpe"] = float(sharpe)
        notes.append("equity is closed-trade only (positions not marked to market daily)")
        return EngineResult(equity=equity, trades=trades, metrics=extra, notes=notes, warnings=warns)
