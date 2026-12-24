"""The same metrics and red flags for every engine, computed from a daily equity curve (+ trades).

Sharpe is annualised from daily returns (rf = 0). PSR is the probabilistic Sharpe ratio (Bailey &
Lopez de Prado): the probability that the true Sharpe is above 0 given the sample's length, skew and
kurtosis. Below 0.95 the edge is not established, whatever the point estimate says.
"""

from __future__ import annotations

import math

TRADING_DAYS = 252


def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def psr(returns, sr_benchmark: float = 0.0) -> float | None:
    """Probabilistic Sharpe ratio of per-period returns against a per-period benchmark Sharpe."""
    r = returns.dropna()
    n = len(r)
    sd = r.std(ddof=1)
    if n < 10 or not sd or not math.isfinite(sd):
        return None
    sr = r.mean() / sd
    skew = float(r.skew())
    kurt = float(r.kurt()) + 3.0  # pandas gives excess kurtosis
    denom = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr
    if denom <= 0 or not math.isfinite(denom):
        return None
    return _ncdf((sr - sr_benchmark) * math.sqrt(n - 1) / math.sqrt(denom))


def _norm_ppf(p: float) -> float:
    """Acklam's rational approximation to the inverse standard normal CDF (no scipy needed)."""
    a = (-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00)
    b = (-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00)
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    if p > phigh:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
        ((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0
    )


def dsr(returns, n_trials: int = 1, sr_std: float | None = None) -> float | None:
    """Deflated Sharpe ratio (Bailey & Lopez de Prado): the PSR of the chosen strategy against the
    Sharpe the best of `n_trials` would reach by luck alone,
        SR* = sigma_SR * ((1 - g) * Z^-1(1 - 1/N) + g * Z^-1(1 - 1/(N e))),  g = Euler's constant.
    sigma_SR is the dispersion of the trials' per-period Sharpe ratios (`sr_std`); without it, the
    standard error of a Sharpe estimate under the null, 1/sqrt(n - 1), stands in for it."""
    r = returns.dropna()
    n = len(r)
    if n < 10 or n_trials < 1:
        return None
    if n_trials == 1:
        return psr(r, 0.0)
    euler = 0.5772156649015329
    z_max = (1.0 - euler) * _norm_ppf(1.0 - 1.0 / n_trials) + euler * _norm_ppf(1.0 - 1.0 / (n_trials * math.e))
    sigma = sr_std if sr_std and math.isfinite(sr_std) else 1.0 / math.sqrt(n - 1)
    return psr(r, sigma * z_max)


def standard(equity, trades=None) -> dict:
    """equity: pandas Series of account value indexed by date. trades: DataFrame with a `pnl` column."""
    out: dict = {}
    eq = equity.dropna().sort_index()
    eq = eq[~eq.index.duplicated(keep="last")]
    if len(eq) >= 2 and eq.iloc[0] > 0:
        rets = eq.pct_change().dropna()
        years = max((eq.index[-1] - eq.index[0]).days / 365.25, 1 / 365.25)
        total = eq.iloc[-1] / eq.iloc[0] - 1.0
        vol = rets.std(ddof=1) * math.sqrt(TRADING_DAYS) if len(rets) > 1 else float("nan")
        dd = (eq / eq.cummax() - 1.0).min()
        out.update(
            start=str(eq.index[0])[:10], end=str(eq.index[-1])[:10], days=int(len(eq)),
            total_return=float(total),
            cagr=float((1.0 + total) ** (1.0 / years) - 1.0) if total > -1 else -1.0,
            ann_vol=float(vol),
            sharpe=float(rets.mean() / rets.std(ddof=1) * math.sqrt(TRADING_DAYS)) if rets.std(ddof=1) else 0.0,
            max_drawdown=float(dd),
            psr=psr(rets),
        )
    if trades is not None and "pnl" in getattr(trades, "columns", ()):
        pnl = trades["pnl"].dropna()
        wins, losses = pnl[pnl > 0], pnl[pnl < 0]
        out.update(
            trades=int(len(pnl)),
            win_rate=float(len(wins) / len(pnl)) if len(pnl) else None,
            avg_win=float(wins.mean()) if len(wins) else None,
            avg_loss=float(losses.mean()) if len(losses) else None,
            worst_trade=float(pnl.min()) if len(pnl) else None,
            profit_factor=float(wins.sum() / -losses.sum()) if len(losses) and losses.sum() else None,
        )
    return out


def flags(m: dict) -> list[str]:
    """Red flags a reader must see next to the numbers."""
    out = []
    n = m.get("trades")
    if n == 0:
        out.append("ZERO TRADES: nothing matched the entry rules; widen the filters, nothing below means anything")
    elif n is not None and n < 30:
        out.append(f"only {n} trades: too few to trust win rate or Sharpe")
    p = m.get("psr")
    if p is not None and p < 0.95:
        out.append(f"PSR {p:.2f} < 0.95: a positive Sharpe is not statistically established")
    if m.get("days", 999) < 120:
        out.append(f"only {m.get('days')} days of equity: a short sample")
    if (m.get("sharpe") or 0) > 3:
        out.append("Sharpe above 3: suspect look-ahead, unrealistic fills, or closed-trade-only equity")
    return out


def fmt(value, key: str = "") -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        if key in ("cagr", "ann_vol", "win_rate") or "return" in key or "drawdown" in key:
            return f"{value:.1%}"
        if not math.isfinite(value):
            return "-"
        return f"{value:,.2f}" if abs(value) >= 100 else f"{value:.3f}"
    return str(value)
