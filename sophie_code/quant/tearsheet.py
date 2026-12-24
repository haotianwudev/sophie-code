"""Tearsheets: QuantStats' extra risk metrics and its HTML report for a stored run's daily equity.

Only what the run record does not already hold (Sortino, Calmar, Omega, tail ratio, skew,
kurtosis, best and worst month, share of up and flat days): Sharpe and drawdown stay the run's own,
so a second implementation can never contradict them.

The run's `equity_basis` is checked first. Closed-trade equity (the options engine) is flat on
most days, so every return-distribution statistic here is distorted; the summary says so on top
and the HTML title carries it. QuantStats' own "win days" excludes flat days, which on such a
curve quietly becomes the trade win rate; `up_days` and `flat_days` here count every day.

Heavy imports (quantstats, matplotlib) stay inside functions. matplotlib is forced to its headless
Agg backend (TkAgg crashes in worker threads) and the HTML report is serialised behind a lock.
"""

from __future__ import annotations

import math
import threading
import warnings
from pathlib import Path

from sophie_code.quant.home import QuantHome
from sophie_code.quant.store import RunStore

# QuantStats and seaborn warn about pandas / matplotlib deprecations on every report; the warnings
# would print over the TUI. Process-wide, because tools run in threads (catch_warnings is not safe).
warnings.filterwarnings("ignore", module=r"(quantstats|seaborn|matplotlib)(\..*)?")

_PLOT_LOCK = threading.Lock()
CLOSED_TRADES_WARNING = ("equity moves only when trades close ({flat:.0%} of days are flat): Sortino, Calmar, "
                         "Omega, skew, kurtosis and the monthly figures describe trade closings, not daily risk")


def _use_agg() -> None:
    import matplotlib

    matplotlib.use("Agg", force=True)


def _load(home: QuantHome, run_id: str):
    store = RunStore(home)
    run = store.get(run_id)
    if not run:
        raise ValueError(f"no single run matches {run_id!r}")
    eq = store.equity(run["run_id"])
    if eq is None or len(eq) < 2:
        raise ValueError(f"run {run['run_id']} has no daily equity curve")
    eq = eq.sort_index()
    rets = eq.pct_change().dropna()
    if getattr(rets.index, "tz", None):
        rets.index = rets.index.tz_localize(None)
    return store, run, rets


def equity_basis(run: dict) -> str:
    """The run's recorded basis; runs saved before it was recorded (v0.13.0) take their engine's."""
    basis = run.get("metrics", {}).get("equity_basis")
    if basis:
        return basis
    from sophie_code.quant import engines

    cls = engines.engine_classes().get(run.get("engine", ""))
    return cls.equity_basis if cls else "daily"


def summary(home: QuantHome, run_id: str) -> dict:
    _use_agg()
    import quantstats as qs

    _, run, rets = _load(home, run_id)

    def val(fn, *a, **k):
        try:
            v = float(fn(rets, *a, **k))
        except Exception:  # noqa: BLE001 - a statistic QuantStats cannot compute is just absent
            return None
        return v if math.isfinite(v) else None

    flat = float((rets == 0).mean())
    basis = equity_basis(run)
    return {
        "run_id": run["run_id"],
        "equity_basis": basis,
        "warning": CLOSED_TRADES_WARNING.format(flat=flat) if basis == "closed_trades" else None,
        "sortino": val(qs.stats.sortino),
        "calmar": val(qs.stats.calmar),
        "omega": val(qs.stats.omega),
        "tail_ratio": val(qs.stats.tail_ratio),
        "skew": val(qs.stats.skew),
        "kurtosis": val(qs.stats.kurtosis),
        "best_month": val(qs.stats.best, aggregate="ME"),
        "worst_month": val(qs.stats.worst, aggregate="ME"),
        "up_days": float((rets > 0).mean()),
        "flat_days": flat,
    }


def html_report(home: QuantHome, run_id: str, out: Path | None = None, title: str | None = None) -> Path:
    """A self-contained HTML tearsheet (runs/<id>/tearsheet.html by default)."""
    _use_agg()
    import matplotlib.pyplot as plt
    import quantstats as qs

    store, run, rets = _load(home, run_id)
    dest = out or (store.folder(run["run_id"]) / "tearsheet.html")
    dest.parent.mkdir(parents=True, exist_ok=True)
    label = title or f"{run['spec'].get('name') or run['run_id']} ({run['engine']} / {run['data']})"
    if equity_basis(run) == "closed_trades":
        label += " — closed-trade equity: daily statistics are distorted"
    with _PLOT_LOCK:
        try:
            qs.reports.html(rets, output=str(dest), title=label)
        finally:
            plt.close("all")
    return dest


def format_summary(m: dict) -> str:
    pct = {"best_month", "worst_month", "up_days", "flat_days"}
    lines = [f"**Tearsheet risk summary — `{m['run_id']}`** ({m['equity_basis']} equity)"]
    if m.get("warning"):
        lines += ["", f"**Warning:** {m['warning']}"]
    lines += ["", "| metric | value |", "|---|---|"]
    for k, v in m.items():
        if k in ("run_id", "equity_basis", "warning"):
            continue
        txt = "-" if v is None else (f"{v:.1%}" if k in pct else f"{v:.3f}")
        lines.append(f"| {k} | {txt} |")
    lines.append("\nSharpe, drawdown and trade statistics: see the run itself (`runs show`).")
    return "\n".join(lines)
