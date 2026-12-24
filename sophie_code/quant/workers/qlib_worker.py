"""Runs ONE qlib job, inside the separate qlib environment, as a plain script:

    <qlib python> -I qlib_worker.py <job.json>

It must not import sophie_code (that package and its dependencies are not in the qlib environment);
only the standard library, qlib and what qlib brings (pandas, numpy, lightgbm).

job.json (written by engines/qlib.py):
    provider_uri, region, market, universe_size, benchmark, handler, label,
    segments {train, valid, test}, model, model_kwargs, topk, n_drop, account, open_cost,
    close_cost, min_cost, deal_price, limit_threshold, kernels, seed, workdir

Writes to workdir:
    report.csv    daily: account, return, bench, cost, turnover (the test segment's backtest)
    ic.csv        daily IC and rank IC of the predictions against the label
    result.json   {"metrics": {...}, "notes": [...], "warnings": [...], "feature_importance": {...}}
and prints SOPHIE_WORKER_DONE as its last line on success.
"""

from __future__ import annotations

import json
import math
import os
import sys
import warnings
from pathlib import Path

LGBM_DEFAULTS = {  # qlib's published Alpha158 LightGBM settings, tuned on CSI300 (300 stocks)
    "loss": "mse", "colsample_bytree": 0.8879, "learning_rate": 0.2, "subsample": 0.8789,
    "lambda_l1": 205.6999, "lambda_l2": 580.9768, "max_depth": 8, "num_leaves": 210,
}
# Below SMALL_UNIVERSE instruments those L1/L2 penalties swamp the few rows per day and trees stop
# splitting (near-constant scores); a lightly regularised, slower-learning set instead.
SMALL_UNIVERSE = 200
LGBM_SMALL = {
    "loss": "mse", "colsample_bytree": 0.8, "learning_rate": 0.05, "subsample": 0.8,
    "lambda_l1": 1.0, "lambda_l2": 1.0, "max_depth": 6, "num_leaves": 31, "min_data_in_leaf": 100,
}


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def main(job_path: str) -> int:
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    out = Path(job["workdir"])
    warnings.filterwarnings("ignore")
    import numpy as np
    import pandas as pd
    import qlib
    from qlib.constant import REG_CN, REG_US
    from qlib.utils import init_instance_by_config

    qlib.init(
        provider_uri=job["provider_uri"],
        region=REG_US if job.get("region", "us") == "us" else REG_CN,
        kernels=int(job.get("kernels") or 1),
        exp_manager={"class": "MLflowExpManager", "module_path": "qlib.workflow.expm",
                     # recent mlflow refuses the old ./mlruns file store; a SQLite file per run is fine
                     "kwargs": {"uri": "sqlite:///" + (out / "mlflow.db").as_posix(), "default_exp_name": "sophie"}},
    )
    seg = {k: tuple(v) for k, v in job["segments"].items()}
    model_name = job.get("model", "lgbm")
    handler_kwargs = {
        "start_time": seg["train"][0], "end_time": seg["test"][1],
        "fit_start_time": seg["train"][0], "fit_end_time": seg["train"][1],
        "instruments": job.get("market", "all"),
    }
    if job.get("label"):
        handler_kwargs["label"] = ([job["label"]], ["LABEL0"])
    if model_name == "linear" or job.get("handler") == "Alpha360":
        handler_kwargs["infer_processors"] = [
            {"class": "RobustZScoreNorm", "kwargs": {"fields_group": "feature", "clip_outlier": True}},
            {"class": "Fillna", "kwargs": {"fields_group": "feature"}},
        ]
        handler_kwargs["learn_processors"] = [{"class": "DropnaLabel"},
                                              {"class": "CSZScoreNorm", "kwargs": {"fields_group": "label"}}]
    dataset = init_instance_by_config({
        "class": "DatasetH", "module_path": "qlib.data.dataset",
        "kwargs": {"handler": {"class": job.get("handler", "Alpha158"),
                               "module_path": "qlib.contrib.data.handler", "kwargs": handler_kwargs},
                   "segments": seg},
    })
    warns, notes = [], []
    if model_name == "lgbm":
        small = int(job.get("universe_size") or 0) < SMALL_UNIVERSE
        preset = LGBM_SMALL if small else LGBM_DEFAULTS
        notes.append(f"LightGBM defaults: {'small-universe' if small else 'qlib CSI300'} preset"
                     + (" (overridden by model_kwargs)" if job.get("model_kwargs") else ""))
        kwargs = {**preset, "num_threads": os.cpu_count() or 4, "seed": int(job.get("seed", 0)),
                  **(job.get("model_kwargs") or {})}
        model = init_instance_by_config({"class": "LGBModel", "module_path": "qlib.contrib.model.gbdt", "kwargs": kwargs})
    elif model_name == "linear":
        kwargs = {"estimator": "ridge", "alpha": 0.05, **(job.get("model_kwargs") or {})}
        model = init_instance_by_config({"class": "LinearModel", "module_path": "qlib.contrib.model.linear", "kwargs": kwargs})
    else:
        raise SystemExit(f"unknown model {model_name}")
    model.fit(dataset)
    pred = model.predict(dataset, segment="test")
    if isinstance(pred, pd.DataFrame):
        pred = pred.iloc[:, 0]
    pred = pred.rename("score")

    from qlib.data.dataset.handler import DataHandlerLP

    label = dataset.prepare("test", col_set="label", data_key=DataHandlerLP.DK_R).iloc[:, 0].rename("label")
    both = pd.concat([pred, label], axis=1).dropna()
    by_day = both.groupby(level="datetime")
    ic = by_day.apply(lambda g: g["score"].corr(g["label"]))
    ric = by_day.apply(lambda g: g["score"].corr(g["label"], method="spearman"))
    pd.DataFrame({"ic": ic, "rank_ic": ric}).to_csv(out / "ic.csv")
    # A day whose scores are all equal has no IC (corr is NaN); the means skip it, so say how many.
    flat_days = int(ic.isna().sum())
    if flat_days:
        warns.append(f"{flat_days} of {len(ic)} test days had constant scores (no IC): the model barely "
                     "separates stocks; the IC averages cover the other days only")

    from qlib.backtest import backtest
    from qlib.contrib.evaluate import risk_analysis
    from qlib.contrib.strategy import TopkDropoutStrategy

    strategy = TopkDropoutStrategy(signal=pred, topk=int(job.get("topk", 50)), n_drop=int(job.get("n_drop", 5)))
    executor = {"class": "SimulatorExecutor", "module_path": "qlib.backtest.executor",
                "kwargs": {"time_per_step": "day", "generate_portfolio_metrics": True}}
    exchange = {"freq": "day", "deal_price": job.get("deal_price", "close"), "limit_threshold": job.get("limit_threshold"),
                "open_cost": float(job.get("open_cost", 0.0005)), "close_cost": float(job.get("close_cost", 0.0005)),
                "min_cost": float(job.get("min_cost", 0.0))}
    portfolio, _ = backtest(start_time=seg["test"][0], end_time=seg["test"][1], strategy=strategy,
                            executor=executor, benchmark=job["benchmark"], account=float(job.get("account", 10_000_000)),
                            exchange_kwargs=exchange)
    report = portfolio["1day"][0]
    report.index.name = "date"
    report.to_csv(out / "report.csv")

    excess = risk_analysis(report["return"] - report["bench"], freq="day")["risk"]
    excess_cost = risk_analysis(report["return"] - report["bench"] - report["cost"], freq="day")["risk"]
    bench = risk_analysis(report["bench"], freq="day")["risk"]
    metrics = {
        "ic": _num(ic.mean()), "icir": _num(ic.mean() / ic.std()) if ic.std() else None,
        "rank_ic": _num(ric.mean()), "rank_icir": _num(ric.mean() / ric.std()) if ric.std() else None,
        "excess_return": _num(excess["annualized_return"]),
        "excess_return_with_cost": _num(excess_cost["annualized_return"]),
        "information_ratio": _num(excess_cost["information_ratio"]),
        "excess_max_drawdown": _num(excess_cost["max_drawdown"]),
        "benchmark_return": _num(bench["annualized_return"]),
        "avg_turnover": _num(report["turnover"].mean()),
        "instruments_scored": int(pred.index.get_level_values("instrument").nunique()),
        "ic_days": int(ic.notna().sum()), "flat_score_days": flat_days,
        "train_rows": int(len(dataset.prepare("train", col_set="label"))),
    }
    importance = {}
    if hasattr(model, "get_feature_importance"):
        try:
            imp = model.get_feature_importance()
            # LightGBM names features Column_<i>; map back to the handler's names (KMID, ROC5, ...)
            names = list(dataset.prepare("train", col_set="feature").columns.get_level_values(-1))
            def _name(k):
                k = str(k)
                i = k.removeprefix("Column_")
                return names[int(i)] if i.isdigit() and int(i) < len(names) else k
            importance = {_name(k): float(v) for k, v in imp.sort_values(ascending=False).head(15).items()}
        except Exception:  # noqa: BLE001 - optional extra
            importance = {}
    notes += ["annualised excess figures are qlib's (sum of daily excess x 252), not compounded",
              "IC is the daily cross-sectional correlation of the score with the label over the test segment"]
    (out / "result.json").write_text(json.dumps({"metrics": metrics, "notes": notes, "warnings": warns,
                                                 "feature_importance": importance}, indent=2))
    _ = np  # numpy is qlib's; imported to fail early if the environment is broken
    print("SOPHIE_WORKER_DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
