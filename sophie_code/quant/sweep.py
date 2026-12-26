"""Parameter sweeps: Optuna over a grid of engine params, scored strictly in-sample, the winner then
run once over the whole period with `oos_start`, so its out-of-sample column is the honest result.

    sweep(spec, grid, oos_start=…)
      ├─ study = <name>-<hash(spec minus name, grid, oos_start, objective, engine version, data)>
      │    the same experiment resumes its study; a changed grid or spec is a new study, never mixed
      ├─ sampler: every grid value a list -> GridSampler (each combination once, all by default);
      │           any {low, high[, step]} range -> TPE (seeded), n_trials default 20
      ├─ each trial: runner.run_spec(spec + params, end = day before oos_start)
      │    scored on equity BEFORE oos_start and trades that also CLOSED before it: a trade opened
      │    in-sample but closed out-of-sample is not known at the cut, so it cannot pick the winner
      │    failures and zero-trade trials are recorded as failed and skipped, never stop the sweep
      ├─ DSR of the winner: PSR against the expected best Sharpe of N distinct trials, with the
      │    trials' own Sharpe dispersion (Bailey & Lopez de Prado)
      └─ final: runner.run_spec(spec + best params, start..end, oos_start) -> IS / OOS columns

Engines whose params define their own out-of-sample period (native_split: qlib's segments) are not
swept here: cutting their end date would change what the trials are tested on.
Every trial is in SOPHIE_HOME/quant/sweeps.sqlite (Optuna storage); a summary of each sweep is
written to SOPHIE_HOME/quant/sweeps/<study>.json.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from typing import Any

from sophie_code.quant import datasets, engines, metrics, runner
from sophie_code.quant.home import QuantHome
from sophie_code.quant.spec import Spec, SpecError
from sophie_code.quant.store import RunStore

OBJECTIVES = ("sharpe", "cagr", "psr", "total_return")
DEFAULT_TPE_TRIALS = 20
MAX_GRID = 500


class NoScore(Exception):
    """A trial that ran but has nothing to score (zero trades, too short): failed, not fatal."""


def _space(key: str, space: Any):
    if isinstance(space, list) and space:
        return ("list", space)
    if isinstance(space, dict) and "low" in space and "high" in space:
        return ("range", space)
    raise SpecError(f"grid[{key!r}] must be a non-empty list of values or {{'low': …, 'high': …, 'step': …}}")


def _suggest(trial, key: str, kind: str, space: Any):
    if kind == "list":
        return trial.suggest_categorical(key, space)
    lo, hi, step = space["low"], space["high"], space.get("step")
    if all(isinstance(x, int) and not isinstance(x, bool) for x in (lo, hi) + ((step,) if step is not None else ())):
        return trial.suggest_int(key, lo, hi, step=step or 1)
    return trial.suggest_float(key, float(lo), float(hi), step=float(step) if step is not None else None)


def _day_before(iso: str) -> str:
    return (dt.date.fromisoformat(iso) - dt.timedelta(days=1)).isoformat()


def _jsonable(values: list) -> list:
    """GridSampler wants plain values; a dict (a delta band) is passed as a JSON string."""
    return [json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else v for v in values]


def _decode(v):
    if isinstance(v, str) and v[:1] in "{[":
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    return v


def study_key(spec: Spec, grid: dict, oos_start: str | None, objective: str, engine_version: str,
              fingerprint: str) -> str:
    blob = {"spec": {k: v for k, v in spec.to_dict().items() if k not in ("name", "notes", "oos_start")},
            "grid": grid, "oos_start": oos_start, "objective": objective, "v": engine_version, "fp": fingerprint}
    return hashlib.sha256(json.dumps(blob, sort_keys=True, default=str).encode()).hexdigest()[:10]


def score_in_sample(store: RunStore, run: dict, cut: str | None, objective: str) -> tuple[float, float | None, int]:
    """(objective value, per-period Sharpe, n returns) on equity before `cut`, with trades that
    closed before it. Raises NoScore when there is nothing to judge."""
    import pandas as pd

    if run["metrics"].get("trades") == 0:
        raise NoScore("no trades")
    run_id = run["run_id"]
    eq = store.equity(run_id)
    if eq is None or len(eq) < 2:
        raise NoScore("no equity curve")
    eq = eq.sort_index()
    trades = store.trades(run_id)
    if cut:
        # The curve before the cut holds only P&L realised before it (closed-trade equity jumps on
        # the exit day); daily-marked equity is cut the same way.
        c = pd.Timestamp(cut)
        eq = eq[eq.index < c]
        if trades is not None and "exit_date" in trades.columns:
            trades = trades[pd.to_datetime(trades["exit_date"]) < c]
    if trades is not None and "pnl" in getattr(trades, "columns", ()) and len(trades) == 0:
        raise NoScore("no trades closed in-sample")
    m = metrics.standard(eq, trades)
    value = m.get(objective)
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        raise NoScore(f"{objective} undefined in-sample")
    rets = eq.pct_change().dropna()
    sd = rets.std(ddof=1)
    sr = float(rets.mean() / sd) if len(rets) > 1 and sd else None
    return float(value), sr, len(rets)


def run_sweep(home: QuantHome, base_spec: dict | str, grid: dict[str, Any], *, oos_start: str | None = None,
              n_trials: int | None = None, objective: str = "sharpe", study_name: str | None = None,
              project: str | None = None) -> dict:
    import optuna

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    spec = Spec.parse(base_spec)
    oos = oos_start or spec.oos_start
    if oos:
        oos = Spec.parse({"engine": "x", "data": "x", "oos_start": oos}).oos_start
    if not isinstance(grid, dict) or not grid:
        raise SpecError("grid must be a non-empty object mapping param names to lists or {low, high, step}")
    if objective not in OBJECTIVES:
        raise SpecError(f"objective must be one of {', '.join(OBJECTIVES)}")
    try:
        engine = engines.get(spec.engine, home)
    except KeyError as exc:
        raise SpecError(str(exc.args[0])) from None
    if engine.native_split:
        raise SpecError(f"the {engine.name} engine defines its out-of-sample period in its own params "
                        "(segments); sweeping it by date is not supported. Run its variants with backtest.")
    if oos and ((spec.start and oos <= spec.start) or (spec.end and oos > spec.end)):
        raise SpecError("oos_start must fall after start and on or before end")
    ds = datasets.get(home, spec.data)
    spaces = {k: _space(k, v) for k, v in grid.items()}
    all_lists = all(kind == "list" for kind, _ in spaces.values())

    key = study_key(spec, grid, oos, objective, engine.version(), ds.fingerprint())
    base = (study_name or spec.name or f"{spec.engine}-{spec.data}").strip().replace(" ", "_")[:60]
    name = f"{base}-{key}"
    storage_path = home.root / "sweeps.sqlite"
    home.root.mkdir(parents=True, exist_ok=True)
    if all_lists:
        search = {k: _jsonable(v) for k, (_, v) in spaces.items()}
        combos = math.prod(len(v) for v in search.values())
        if combos > MAX_GRID:
            raise SpecError(f"the grid has {combos} combinations (max {MAX_GRID}); use ranges or fewer values")
        sampler = optuna.samplers.GridSampler(search, seed=0)
    else:
        search, combos = None, None
        sampler = optuna.samplers.TPESampler(seed=0)
    study = optuna.create_study(study_name=name, direction="maximize", sampler=sampler, load_if_exists=True,
                                storage=f"sqlite:///{storage_path.as_posix()}")
    store = RunStore(home)
    is_end = _day_before(oos) if oos else spec.end

    def objective_fn(trial):
        params = dict(spec.params)
        for k, (kind, space) in spaces.items():
            if search is not None:  # grid: suggest from the encoded values, decode dicts back
                params[k] = _decode(trial.suggest_categorical(k, search[k]))
            else:
                params[k] = _suggest(trial, k, kind, space)
        trial_spec = {**spec.to_dict(), "name": f"{name}#{trial.number}", "end": is_end, "oos_start": None,
                      "params": params}
        try:
            run = runner.run_spec(home, trial_spec, project=project)
        except (SpecError, runner.RunError, datasets.DatasetError) as exc:
            trial.set_user_attr("error", str(exc)[:300])
            raise
        trial.set_user_attr("run_id", run["run_id"])
        try:
            value, sr, n = score_in_sample(store, run, oos, objective)
        except NoScore as exc:
            trial.set_user_attr("error", str(exc))
            raise
        trial.set_user_attr("sr_period", sr)
        trial.set_user_attr("n_returns", n)
        return value

    if all_lists:
        done = {tuple(sorted(t.params.items())) for t in study.trials
                if t.state in (optuna.trial.TrialState.COMPLETE, optuna.trial.TrialState.FAIL)}
        todo = max(0, combos - len(done))
        n_run = min(todo, int(n_trials)) if n_trials else todo
    else:
        n_run = int(n_trials or DEFAULT_TPE_TRIALS)
    if n_run:
        study.optimize(objective_fn, n_trials=n_run,
                       catch=(SpecError, runner.RunError, datasets.DatasetError, NoScore, RuntimeError))

    complete = [t for t in study.trials if t.state == optuna.trial.TrialState.COMPLETE]
    failed = [t for t in study.trials if t.state == optuna.trial.TrialState.FAIL]
    # N for deflation = distinct parameter sets tried (TPE can propose the same one twice)
    distinct = {tuple(sorted(t.params.items())) for t in complete}
    out = {"study": name, "objective": objective, "oos_start": oos, "grid_size": combos,
           "trials_new": n_run, "trials_complete": len(complete), "trials_distinct": len(distinct),
           "trials_failed": len(failed),
           "failures": sorted({t.user_attrs.get("error", "?") for t in failed})[:5],
           "storage": str(storage_path), "best_params": None, "best_value": None, "dsr": None,
           "final_run": None, "warnings": []}
    if not complete:
        out["warnings"].append("no trial produced a score; see failures")
        _save(home, out)
        return out
    best = max(complete, key=lambda t: t.value)
    best_params = {k: _decode(v) for k, v in best.params.items()}
    out.update(best_params=best_params, best_value=float(best.value), best_trial_run=best.user_attrs.get("run_id"))

    srs = [t.user_attrs.get("sr_period") for t in complete if t.user_attrs.get("sr_period") is not None]
    best_run_id = best.user_attrs.get("run_id")
    if best_run_id:
        eq = store.equity(best_run_id)
        if eq is not None:
            eq = eq.sort_index()
            if oos:
                import pandas as pd

                eq = eq[eq.index < pd.Timestamp(oos)]
            sr_std = float(_std(srs)) if len(srs) >= 3 else None
            n_eff = len(distinct)
            if project:  # the project's ledger counts every design tried there, this sweep's included
                from sophie_code.quant.trials import TrialLedger

                n_eff = max(n_eff, TrialLedger(home).count(project))
            out["trials_ledger"] = n_eff
            out["dsr"] = metrics.dsr(eq.pct_change().dropna(), n_trials=max(1, n_eff), sr_std=sr_std)
            out["dsr_sr_std"] = "trials" if sr_std else "standard error"

    final = {**spec.to_dict(), "name": f"{base} best", "oos_start": oos, "params": {**spec.params, **best_params}}
    out["final_run"] = runner.run_spec(home, final, project=project)
    if engine.equity_basis == "closed_trades":
        out["warnings"].append("equity moves only when trades close: Sharpe, PSR and DSR are inflated; "
                               "use them to rank trials, not as absolute numbers")
    if out["dsr"] is not None and out["dsr"] < 0.95:
        out["warnings"].append(f"DSR {out['dsr']:.2f} < 0.95: the best trial's Sharpe may be selection luck "
                               f"among {out.get('trials_ledger') or len(distinct)} tried")
    if not oos:
        out["warnings"].append("no oos_start: the winner was chosen and judged on the same data (in-sample only)")
    if len(distinct) == 1:
        out["warnings"].append("only one distinct parameter set scored: nothing was compared")
    _save(home, out)
    return out


def _std(xs: list[float]) -> float:
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _save(home: QuantHome, out: dict) -> None:
    folder = home.root / "sweeps"
    folder.mkdir(parents=True, exist_ok=True)
    slim = {k: v for k, v in out.items() if k != "final_run"}
    slim["final_run_id"] = (out.get("final_run") or {}).get("run_id")
    (folder / f"{out['study']}.json").write_text(json.dumps(slim, indent=2, default=str), encoding="utf-8")


def format_sweep(res: dict, home: QuantHome | None = None) -> str:
    grid = f" of {res['grid_size']} combinations" if res.get("grid_size") else ""
    lines = [f"**Sweep `{res['study']}`** — objective `{res['objective']}`, "
             f"{res['trials_distinct']} distinct parameter sets scored{grid} ({res['trials_new']} run now, "
             f"{res['trials_failed']} failed)"]
    if res.get("failures"):
        lines.append("Failures: " + "; ".join(res["failures"]))
    if res.get("best_params") is None:
        lines += ["", "**Warnings**"] + [f"- {w}" for w in res["warnings"]]
        return "\n".join(lines)
    cut = f"before {res['oos_start']}" if res.get("oos_start") else "over the whole period"
    lines += ["", f"Best params (chosen on in-sample {res['objective']} {metrics.fmt(res['best_value'], res['objective'])}, "
                  f"scored {cut} on trades closed by then): `{json.dumps(res['best_params'], sort_keys=True)}`"]
    if res.get("dsr") is not None:
        lines.append(f"Deflated Sharpe (N = {res.get('trials_ledger') or res['trials_distinct']}, dispersion from {res.get('dsr_sr_std')}): "
                     f"{res['dsr']:.3f}")
    if res.get("final_run"):
        lines += ["", "The winner over the whole period:", "", runner.format_run(res["final_run"], home)]
    if res.get("warnings"):
        lines += ["", "**Sweep warnings**"] + [f"- {w}" for w in res["warnings"]]
    lines.append(f"\nTrials: `{res['storage']}` (study `{res['study']}`)")
    return "\n".join(lines)
