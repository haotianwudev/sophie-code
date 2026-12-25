"""Rolling walk-forward on the core's sweeps, for any engine that sweeps (not `native_split` ones).

For each window the sweep tunes the grid on the training years only (trials scored before `oos_start`, see
sweep.py), then reruns the winner with `oos_start` = the test period's start, so every reported out-of-sample
number comes from data the choice never saw. The test periods stitch into one out-of-sample record: the trades
that entered in each test period (engines with trades) and the daily equity returns of each test period (every
engine, so a daily-marked engine without trades, like qlib_ls, gets a record too).

Moved here from sophie-option-research (`validate.walk_forward`) so every research plugin uses one copy; a
study's walk-forward stage (`quant/study.py:Study.run_walk_forward`) calls it.
"""

from __future__ import annotations

import json

MIN_TEST_DAYS = 90  # a shorter test period (the stub at the end of the data) says nothing: dropped


def windows(start: str, end: str, train_years: int, test_years: int) -> list[tuple[str, str, str]]:
    """(train_start, test_start, test_end) rolling by test_years, inside [start, end]; a test period shorter than
    MIN_TEST_DAYS (a stub at the end) is dropped."""
    import pandas as pd

    s, e = pd.Timestamp(start), pd.Timestamp(end)
    out, y = [], s.year
    while True:
        test_start = pd.Timestamp(year=y + train_years, month=1, day=1)
        test_end = min(pd.Timestamp(year=y + train_years + test_years - 1, month=12, day=31), e)
        if test_start > e:
            break
        train_start = max(pd.Timestamp(year=y, month=1, day=1), s)
        if (test_end - test_start).days < MIN_TEST_DAYS:
            break
        out.append((f"{train_start:%Y-%m-%d}", f"{test_start:%Y-%m-%d}", f"{test_end:%Y-%m-%d}"))
        y += test_years
    return out


def walk_forward(home, spec: dict, grid: dict, train_years: int = 4, test_years: int = 1, objective: str = "sharpe",
                 project: str | None = None, sweep=None, store=None) -> dict:
    """One core sweep per window. Returns {"windows": [...], "oos": {...}, "stable": {...}, "oos_trades": DataFrame}.
    `oos` has the stitched trades (count, P&L, win rate) and the stitched daily return (total, annual vol)."""
    import pandas as pd

    from sophie_code.quant.store import RunStore
    from sophie_code.quant.sweep import run_sweep

    sweep = sweep or run_sweep
    store = store or RunStore(home)
    if not spec.get("start") or not spec.get("end"):
        raise ValueError("walk-forward needs the spec's start and end")
    rows, oos_trades, oos_rets = [], [], []
    for train_start, test_start, test_end in windows(spec["start"], spec["end"], train_years, test_years):
        w = {**spec, "start": train_start, "end": test_end, "oos_start": test_start}
        res = sweep(home, w, grid, oos_start=test_start, objective=objective,
                    study_name=f"{spec.get('name') or 'wf'}-wf{test_start[:4]}", project=project)
        final = res.get("final_run") or {}
        m = final.get("metrics") or {}
        is_m, oos_m = m.get("in_sample") or {}, m.get("out_of_sample") or {}
        tr_end = int(test_start[:4]) - 1
        rows.append({"train": train_start[:4] + (f"-{tr_end}" if tr_end != int(train_start[:4]) else ""),
                     "test": f"{test_start[:4]}" + (f"-{test_end[:4]}" if test_end[:4] != test_start[:4] else ""),
                     "best_params": res.get("best_params"), "dsr": res.get("dsr"),
                     "is_sharpe": is_m.get("sharpe"), "oos_sharpe": oos_m.get("sharpe"),
                     "oos_return": oos_m.get("total_return"), "oos_trades": oos_m.get("trades"),
                     "oos_max_drawdown": oos_m.get("max_drawdown"), "run_id": final.get("run_id")})
        rid = final.get("run_id")
        if not rid:
            continue
        t = store.trades(rid)
        if t is not None and len(t) and "entry_date" in t.columns:
            d = pd.to_datetime(t["entry_date"])
            oos_trades.append(t[(d >= pd.Timestamp(test_start)) & (d <= pd.Timestamp(test_end))].assign(window=test_start[:4]))
        eq = store.equity(rid)
        if eq is not None and len(eq):
            s = eq.iloc[:, 0] if hasattr(eq, "columns") else eq
            s = s.copy()
            s.index = pd.to_datetime(s.index)
            r = s.astype(float).pct_change()
            oos_rets.append(r[(r.index >= pd.Timestamp(test_start)) & (r.index <= pd.Timestamp(test_end))].dropna())
    stitched = pd.concat(oos_trades, ignore_index=True) if oos_trades else pd.DataFrame({"pnl": []})
    oos = {"trades": len(stitched), "total_pnl": float(stitched["pnl"].sum()) if len(stitched) else 0.0,
           "win_rate": float((stitched["pnl"] > 0).mean()) if len(stitched) else None}
    rets = pd.concat(oos_rets) if oos_rets else pd.Series(dtype=float)
    if len(rets):
        oos["total_return"] = float((1 + rets).prod() - 1)
        oos["ann_vol"] = float(rets.std() * 252 ** 0.5) if len(rets) > 1 else None
        oos["days"] = int(len(rets))
    seen = [json.dumps(r["best_params"], sort_keys=True, default=str) for r in rows if r["best_params"]]
    stable = {"distinct_winners": len(set(seen)), "windows": len(rows)}
    decays = [r["is_sharpe"] - r["oos_sharpe"] for r in rows if r["is_sharpe"] is not None and r["oos_sharpe"] is not None]
    if decays:
        stable["mean_is_minus_oos_sharpe"] = sum(decays) / len(decays)
    return {"windows": rows, "oos": oos, "stable": stable, "oos_trades": stitched}
