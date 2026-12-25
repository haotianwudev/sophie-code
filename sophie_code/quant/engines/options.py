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
EXTRA_KEYS = {"strategy", "entry_weekdays", "entry_filter", "features", "root"}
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
- `root`: trade only these option classes (exact names from the chain's `root` column), e.g. "SPXW"
  (PM-settled, every weekday) or "SPX" (AM-settled monthlies). The two trade side by side with the same
  strikes and dates but settle differently, so a chain holding both should name one. A source that cannot
  tell them apart may use its own label (the SPX archive's 2010-2023 rows are "SPX_UNSPLIT"): name it too,
  e.g. ["SPXW", "SPX_UNSPLIT"], to keep those years.
- `entry_filter` + `features`: enter only on dates where a pandas expression over a `series`
  dataset holds, e.g. `"features": "spx_features", "entry_filter": "vix_rank > 0.5 and rsi14 < 40"`.
  Feature values on a date must be known at that date's close (no look-ahead in the series).
  `features` alone is allowed and unused (a study's base can set it once for every variant, its
  unfiltered `{{}}` variant included); it must still name a series dataset.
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


def roots_of(params: dict) -> tuple[str, ...] | None:
    root = params.get("root")
    if not root:
        return None
    return tuple(str(r).strip() for r in ([root] if isinstance(root, str) else root))


def datasets_columns(ds) -> set:
    """Standard names this dataset can supply (its mapping applied)."""
    from sophie_code.quant import datasets

    available = set(datasets.source_columns(ds))
    inverse = {v: k for k, v in ds.columns.items()}
    return {inverse.get(c, c) for c in available}


DROP_REASONS = {
    "no_spot": "had no underlying price (neither in the chain nor in its spot dataset)",
    "no_quotes": "had no live quotes (every bid and ask 0: captured after the close, or a dead feed)",
    "root": "had no contracts of the chosen root",
}


def dropped_warnings(dropped: dict, start, end) -> list[str]:
    """One warning per reason whole quote dates were lost inside the entry window [start, end]."""
    out = []
    for reason, days in dropped.items():
        days = [d for d in days if (not start or d >= str(start)[:10]) and (not end or d <= str(end)[:10])]
        if days:
            shown = ", ".join(days[:5]) + (f" and {len(days) - 5} more" if len(days) > 5 else "")
            out.append(f"{len(days)} quote date(s) left out: {DROP_REASONS.get(reason, reason)}: {shown}")
    return out


def freshness_warnings(ds, chain, end) -> list[str]:
    """The dataset's own status when it is not ok, and a chain that stops before `end`."""
    import pandas as pd

    from sophie_code.quant import datasets

    out = []
    st = datasets.read_status(ds)
    if st and not st["ok"]:
        out.append(f"{ds.name} status ({st.get('as_of') or 'no time'}) is not ok: {st['summary'] or 'see its status file'}")
    if end and not chain.empty:
        last = pd.Timestamp(chain["quote_date"].max())
        if last < pd.Timestamp(end) - pd.Timedelta(days=4):  # a long weekend is not a gap
            out.append(f"{ds.name} ends {last:%Y-%m-%d}, before end {str(end)[:10]}: no entries or exits after "
                       "that, and trades still open there end with the data")
    return out


def filter_dates(home, features: str, expr: str, start=None, end=None) -> set:
    """Dates where `expr` (a pandas query) holds on the `series` dataset `features`, in [start, end]. Shared by every
    option engine that takes `entry_filter` + `features` (this one and plugin engines such as options_roll)."""
    from sophie_code.quant import datasets

    if home is None:
        raise ValueError("needs SOPHIE's quant home")
    src = datasets.get(home, str(features).lower())
    if src.role != "series":
        raise ValueError(f"features must be a series dataset; {src.name} is {src.role}")
    frame = datasets.load(src, start=start, end=end, home=home)
    hit = frame.query(str(expr), local_dict={}, global_dict={})
    if hit.empty:
        raise ValueError(f"matched no dates in {src.name} for {start} .. {end}")
    return set(hit["date"])


def check_filter(home, params: dict, start=None, end=None) -> list[str]:
    """Spec errors for `entry_filter` + `features`: an entry_filter needs features (a series dataset), and the
    expression must run and match some date. `features` alone is allowed and unused (a study sets it once in its base
    spec, so its unfiltered variants carry it too), but it must still name a series dataset, so a typo is caught.
    An engine's check() adds these to its own."""
    flt, feats = params.get("entry_filter"), params.get("features")
    if flt and not feats:
        return ["entry_filter needs features: the series dataset the expression reads (e.g. \"features\": \"spx_features\")"]
    if feats and not flt:
        from sophie_code.quant import datasets

        try:
            ds = datasets.get(home, str(feats))
        except Exception as exc:  # noqa: BLE001 - shown to the model as a spec problem
            return [f"features: {exc}"]
        return [] if ds.role == "series" else [f"features names a series dataset; {ds.name} is {ds.role}"]
    if not flt:
        return []
    try:
        filter_dates(home, feats, flt, start, end)
    except Exception as exc:  # noqa: BLE001 - shown to the model as a spec problem
        return [f"entry_filter: {exc}"]
    return []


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

        # /4: root filter; the chain's own underlying_price wins over the joined spot; no-spot rows dropped
        return f"optopsy-{version('optopsy')}/4"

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
        p.pop("root", None)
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
        root = spec.params.get("root")
        if root is not None:
            names = [root] if isinstance(root, str) else root
            if not isinstance(names, list) or not names or not all(isinstance(r, str) and r.strip() for r in names):
                errors.append('root is an option class or a non-empty list of them, like "SPXW" or ["SPXW", "SPX_UNSPLIT"]')
            elif "root" not in {k for k in datasets_columns(ds)}:
                errors.append(f"root given, but {ds.name} has no root column")
        days = spec.params.get("entry_weekdays")
        if days is not None and (not isinstance(days, list) or not days
                                 or any(str(d).lower()[:3] not in WEEKDAYS[:5] for d in days)):
            errors.append('entry_weekdays is a non-empty list of trading days, like ["mon", "wed"]')
        errors += check_filter(self.home, spec.params, spec.start, spec.end)
        return errors, warns

    def _filter_dates(self, spec):
        """Dates (normalised) where entry_filter holds on the features series in [start, end]."""
        return filter_dates(self.home, spec.params["features"], spec.params["entry_filter"], spec.start, spec.end)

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
                              option_types=option_types_for(strategy), home=self.home, roots=roots_of(spec.params))
        lost = dropped_warnings(chain.attrs.get("dropped_days", {}), spec.start, spec.end)
        lost += freshness_warnings(ds, chain, spec.end)
        if chain.empty:
            return EngineResult(equity=pd.Series(dtype=float), trades=pd.DataFrame({"pnl": []}),
                                warnings=["the dataset has no quotes in this date range / DTE window", *lost])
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

        warns = list(lost)
        if roots_of(spec.params):
            notes.append(f"roots {list(roots_of(spec.params))} only")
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
