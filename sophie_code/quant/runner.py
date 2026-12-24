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


def run_spec(home: QuantHome, raw_spec, force: bool = False) -> dict:
    """Validate, run (or fetch from the store) and save one spec. Returns the stored run record plus
    `cached` and `seconds`. Raises RunError / SpecError / DatasetError with a message for the model."""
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
    errors, warns = engine.check(spec, ds)
    if errors:
        raise RunError("spec problems:\n- " + "\n- ".join(errors))
    run_id = spec.run_id(engine.version(), ds.fingerprint())
    store = RunStore(home)
    if not force:
        hit = store.get(run_id)
        if hit and hit["run_id"] == run_id:
            return {**hit, "cached": True, "seconds": 0.0}
    workdir = store.folder(run_id)
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    result = engine.run(spec, ds, workdir)
    m = metrics.standard(result.equity, result.trades)
    m.update({k: v for k, v in result.metrics.items() if k not in m})
    all_warnings = warns + result.warnings + metrics.flags(m)
    record = {**spec.to_dict(), "engine_version": engine.version()}
    store.save(run_id, record, m, all_warnings, result.notes, equity=result.equity, trades=result.trades)
    saved = store.get(run_id) or {}
    return {**saved, "cached": False, "seconds": round(time.monotonic() - t0, 1)}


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
    for k, v in m.items():
        if k not in KEY_METRICS and k not in ("start", "end", "days") and not isinstance(v, (dict, list)):
            lines.append(f"| {k} | {metrics.fmt(v, k)} |")
    for k, v in m.items():
        if isinstance(v, dict) and v:
            lines.append(f"| {k} | {', '.join(f'{a}: {metrics.fmt(b)}' for a, b in list(v.items())[:15])} |")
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
    diffs = _param_diffs(runs)
    if diffs:
        lines += ["", "Params that differ:"] + [f"- {k}: " + " / ".join(v) for k, v in diffs.items()]
    return "\n".join(lines)


def _param_diffs(runs: list[dict]) -> dict:
    keys = set()
    for r in runs:
        keys |= set(r["spec"].get("params", {})) | {"data", "start", "end"}
    out = {}
    for k in sorted(keys):
        vals = [str(r["spec"].get("params", {}).get(k, r["spec"].get(k))) for r in runs]
        if len(set(vals)) > 1:
            out[k] = vals
    return out
