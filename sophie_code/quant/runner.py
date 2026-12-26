"""run_spec: the one way any engine is run (tools, slash commands and scripts all come here)."""

from __future__ import annotations

import shutil
import time

from sophie_code.quant import datasets, engines, metrics
from sophie_code.quant.home import QuantHome
from sophie_code.quant.spec import Spec, SpecError
from sophie_code.quant.store import RunStore


class RunError(ValueError):
    pass


def check_spec(home: QuantHome, raw_spec) -> list[str]:
    """Everything run_spec checks before it runs, as a list of problems (empty: the spec would run). Nothing is
    run or stored; a study checks all its variants with it before it saves or runs any."""
    try:
        _validated(home, raw_spec)
    except (RunError, SpecError, datasets.DatasetError) as exc:
        text = str(exc)
        return text.split("spec problems:\n- ", 1)[1].split("\n- ") if text.startswith("spec problems:") else [text]
    return []


def _validated(home: QuantHome, raw_spec):
    """(spec, engine, dataset, warnings) or a RunError / SpecError / DatasetError."""
    spec = Spec.parse(raw_spec)
    try:
        engine = engines.get(spec.engine, home)
    except KeyError as exc:
        raise SpecError(str(exc.args[0])) from None
    ok, why = engine.available()
    if not ok:
        raise RunError(f"engine {engine.name} is not available: {why}")
    ds = datasets.get(home, spec.data)
    if ds.role != engine.role:
        raise RunError(f"engine {engine.name} reads a {engine.role} dataset; {ds.name} is {ds.role}")
    if spec.oos_start and ((spec.start and spec.oos_start <= spec.start) or (spec.end and spec.oos_start > spec.end)):
        raise RunError("oos_start must fall after start and on or before end")
    errors, warns = engine.check(spec, ds)
    if errors:
        raise RunError("spec problems:\n- " + "\n- ".join(errors))
    return spec, engine, ds, warns


def run_spec(home: QuantHome, raw_spec, force: bool = False, project: str | None = None,
             trial_kind: str | None = None) -> dict:
    """Validate, run (or fetch from the store) and save one spec. Returns the stored run record plus
    `cached` and `seconds`. Raises RunError / SpecError / DatasetError with a message for the model.
    `project`: the open project; the run (new or from the store) is tagged with it. `trial_kind` "diagnostic": a run
    made to check another (a stressed-fill or baseline twin, a P&L breakdown), not a candidate: logged in the ledger
    but not counted in the deflated Sharpe's trials. The freeze guard applies to it all the same."""
    spec, engine, ds, warns = _validated(home, raw_spec)
    run_id = spec.run_id(engine.version(), ds.fingerprint())
    store = RunStore(home)
    from sophie_code.core.files import file_lock
    from sophie_code.quant.trials import FreezeError, TrialLedger

    ledger = TrialLedger(home) if project else None
    try:
        kind = ledger.check(project, spec) if ledger else "selection"
        if kind == "selection" and trial_kind == "diagnostic":
            kind = "diagnostic"
    except FreezeError as exc:
        raise RunError(str(exc)) from None
    # Another SOPHIE window running the same spec would share (and clear) this run's folder: wait for it, then
    # its result is in the store.
    try:
        with file_lock(store.folder(run_id), timeout=RUN_LOCK_TIMEOUT):
            run = _run_locked(spec, engine, ds, warns, run_id, store, force, project)
    except Exception as exc:  # an engine failure is a trial too: its spec was tried and looked at
        if ledger:
            ledger.record(project, spec, run_id, "failed", kind, f"{type(exc).__name__}: {exc}")
        raise
    if ledger:
        ledger.record(project, spec, run_id, "cached" if run.get("cached") else "ok", kind)
        run["program_trials"] = ledger.count(project)
        run["trial_kind"] = kind
    return run


RUN_LOCK_TIMEOUT = 4 * 3600.0


def _run_locked(spec, engine, ds, warns, run_id, store, force, project) -> dict:
    if not force:
        hit = store.get(run_id)
        if hit and hit["run_id"] == run_id:
            if project:
                store.tag(run_id, project)
            return {**hit, "cached": True, "seconds": 0.0}
    workdir = store.folder(run_id)
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    result = engine.run(spec, ds, workdir)
    m = metrics.standard(result.equity, result.trades)
    m.update({k: v for k, v in result.metrics.items() if k not in m})
    m["equity_basis"] = engine.equity_basis
    notes = list(result.notes)
    all_warnings = warns + result.warnings + metrics.flags(m)
    if engine.native_split:
        notes.append("the whole result is out-of-sample: the engine's test segment")
    elif spec.oos_start:
        is_m, oos_m = split_metrics(result.equity, result.trades, spec.oos_start)
        m["in_sample"], m["out_of_sample"] = is_m, oos_m
        all_warnings += [f"out-of-sample: {f}" for f in metrics.flags(oos_m)]
    else:
        notes.append("in-sample only: no oos_start, so every choice was made with this period in view")
    record = {**spec.to_dict(), "engine_version": engine.version()}
    store.save(run_id, record, m, all_warnings, notes, equity=result.equity, trades=result.trades,
               frames=getattr(result, "frames", None))
    if project:
        store.tag(run_id, project)
    saved = store.get(run_id) or {}
    return {**saved, "cached": False, "seconds": round(time.monotonic() - t0, 1)}


def split_metrics(equity, trades, oos_start: str) -> tuple[dict, dict]:
    """Metrics before and from oos_start. Trades are assigned by entry date; the out-of-sample curve
    starts from the last in-sample value, so its first day's return is counted."""
    import pandas as pd

    cut = pd.Timestamp(oos_start)
    eq = equity.dropna().sort_index()
    before, after = eq[eq.index < cut], eq[eq.index >= cut]
    if len(before):
        after = pd.concat([before.iloc[-1:], after])
    t_before = t_after = None
    if trades is not None and "entry_date" in getattr(trades, "columns", ()):
        entry = pd.to_datetime(trades["entry_date"])
        t_before, t_after = trades[entry < cut], trades[entry >= cut]
    is_m, oos_m = metrics.standard(before, t_before), metrics.standard(after, t_after)
    first_oos = eq.index[eq.index >= cut]
    if len(first_oos) and "start" in oos_m:  # the curve borrows one in-sample point; the period does not
        oos_m["start"] = str(first_oos[0])[:10]
    return is_m, oos_m


def program_line(run: dict, home: QuantHome | None) -> str:
    """The project's trial count and this run's deflated Sharpe against it (out-of-sample part when split)."""
    n = int(run["program_trials"])
    text = f"Trial ledger: {n} distinct designs tried in this project"
    if run.get("trial_kind") == "forward":
        text += "; this is a registered forward-test run (after the freeze: blind)"
    eq = RunStore(home).equity(run["run_id"]) if home is not None else None
    if eq is not None and len(eq) > 10:
        oos = run.get("spec", {}).get("oos_start")
        part = eq[eq.index >= oos] if oos else eq
        d = metrics.dsr(part.pct_change().dropna(), n_trials=max(n, 1))
        if d is not None:
            text += f"; deflated Sharpe given {n} trials{' (out-of-sample part)' if oos else ''}: {d:.2f}"
    return text + "."


KEY_METRICS = ("total_return", "cagr", "sharpe", "psr", "max_drawdown", "ann_vol", "trades", "win_rate",
               "profit_factor", "avg_win", "avg_loss", "worst_trade", "ic", "rank_ic", "icir",
               "excess_return_with_cost", "information_ratio")


def format_run(run: dict, home: QuantHome | None = None) -> str:
    m = run.get("metrics", {})
    spec = run.get("spec", {})
    head = f"**run `{run['run_id']}`** {spec.get('name') or ''} — {run['engine']} on `{run['data']}`"
    span = f"{m.get('start', spec.get('start'))} → {m.get('end', spec.get('end'))}"
    tag = " (from the store: same spec and data as before)" if run.get("cached") else (
        f" ({run.get('seconds')} s)" if run.get("seconds") is not None else "")
    lines = [head + tag, span, "", "| metric | value |", "|---|---|"]
    for k in KEY_METRICS:
        if k in m and m[k] is not None:
            lines.append(f"| {k} | {metrics.fmt(m[k], k)} |")
    split = (m.get("in_sample"), m.get("out_of_sample"))
    for k, v in m.items():
        if k not in KEY_METRICS and k not in ("start", "end", "days") and not isinstance(v, (dict, list)):
            lines.append(f"| {k} | {metrics.fmt(v, k)} |")
    for k, v in m.items():
        if isinstance(v, dict) and v and k not in ("in_sample", "out_of_sample"):
            lines.append(f"| {k} | {', '.join(f'{a}: {metrics.fmt(b)}' for a, b in list(v.items())[:15])} |")
    if all(isinstance(x, dict) for x in split):
        is_m, oos_m = split
        lines += ["", f"In-sample {is_m.get('start')} → {is_m.get('end')} vs out-of-sample "
                      f"{oos_m.get('start')} → {oos_m.get('end')}:", "",
                  "| metric | in-sample | out-of-sample |", "|---|---|---|"]
        for k in KEY_METRICS:
            if is_m.get(k) is not None or oos_m.get(k) is not None:
                lines.append(f"| {k} | {metrics.fmt(is_m.get(k), k)} | {metrics.fmt(oos_m.get(k), k)} |")
    if run.get("program_trials"):
        lines += ["", program_line(run, home)]
    if run.get("warnings"):
        lines += ["", "**Warnings**"] + [f"- {w}" for w in run["warnings"]]
    if run.get("notes"):
        lines += ["", "Notes: " + "; ".join(run["notes"])]
    if home is not None:
        lines += ["", f"Files: `{RunStore(home).folder(run['run_id'])}`"]
    return "\n".join(lines)


def format_compare(runs: list[dict]) -> str:
    keys = [k for k in KEY_METRICS if any(r["metrics"].get(k) is not None for r in runs)]
    head = "| metric | " + " | ".join(f"`{r['run_id'][:8]}` {r['spec'].get('name', '')[:24]}" for r in runs) + " |"
    lines = [head, "|---|" + "---|" * len(runs)]
    lines.append("| period | " + " | ".join(f"{r['metrics'].get('start')}→{r['metrics'].get('end')}" for r in runs) + " |")
    for k in keys:
        lines.append(f"| {k} | " + " | ".join(metrics.fmt(r["metrics"].get(k), k) for r in runs) + " |")
    from sophie_code.quant.tearsheet import equity_basis

    bases = {equity_basis(r) for r in runs}
    if len(bases) > 1:
        lines += ["", "**Not like for like:** equity bases differ (" + ", ".join(sorted(bases)) + "). Closed-trade "
                  "equity hides open-position swings, so its volatility, drawdown and Sharpe are not "
                  "comparable with a daily-marked curve."]
    if len({r["engine"] for r in runs}) > 1:
        lines += ["", "Different engines: compare return and drawdown, not engine-specific metrics."]
    diffs = _param_diffs(runs)
    if diffs:
        lines += ["", "Params that differ:"] + [f"- {k}: " + " / ".join(v) for k, v in diffs.items()]
    return "\n".join(lines)


def _param_diffs(runs: list[dict]) -> dict:
    keys = set()
    for r in runs:
        keys |= set(r["spec"].get("params", {})) | {"data", "start", "end", "oos_start"}
    out = {}
    for k in sorted(keys):
        vals = [str(r["spec"].get("params", {}).get(k, r["spec"].get(k))) for r in runs]
        if len(set(vals)) > 1:
            out[k] = vals
    return out
