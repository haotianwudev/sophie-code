"""The qlib engine: Microsoft qlib's alpha workflow, run OUT OF PROCESS in its own environment.

Why out of process: pyqlib pulls in mlflow, redis, pymongo, gym, cvxpy and jupyter, has wheels only
up to Python 3.12, and pins libraries SOPHIE uses differently. In SOPHIE's environment it would
break things; in its own (SOPHIE_HOME/quant/envs/qlib, made by `quant_setup install_qlib`) it
cannot. SOPHIE writes job.json, runs workers/qlib_worker.py with that environment's Python, and reads
back report.csv / ic.csv / result.json. A crash there is a failed run here, never a crashed SOPHIE.

The workflow (qlib's standard one): features from a handler (Alpha158 / Alpha360) over a `market`
(instrument list), a model (LightGBM or ridge) fit on `train` with early stopping on `valid`,
scores on `test`, then a TopkDropout portfolio (hold the top `topk`, swap at most `n_drop` a day)
backtested on `test` against `benchmark`, with costs.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import sophie_code.quant.qlib_data as qd
from sophie_code.quant.engines import Engine, EngineResult

WORKER = Path(__file__).resolve().parent.parent / "workers" / "qlib_worker.py"
HANDLERS = ("Alpha158", "Alpha360")
MODELS = ("lgbm", "linear")
KNOWN = {"market", "benchmark", "handler", "label", "segments", "model", "model_kwargs", "topk", "n_drop",
         "account", "open_cost", "close_cost", "min_cost", "deal_price", "seed", "kernels", "timeout"}

GUIDE = """## qlib engine (Microsoft qlib, in its own environment)

Dataset role: `qlib` (a provider folder). Make one from any `bars` dataset (date, symbol, OHLCV) with
`quant_setup("build_qlib_data", dataset=<bars>)`; install qlib once with `quant_setup("install_qlib")`.

params:
- `benchmark` (required): a symbol in the data, e.g. "SPY"
- `segments` (required): {{"train": [start, end], "valid": [start, end]}}; `test` defaults to the spec's
  start/end. Must be in time order and not overlap.
- `market`: instrument list name (default "all"; files in the folder's instruments/)
- `handler`: Alpha158 (default) | Alpha360; `label`: a qlib expression (default: next-day return,
  "Ref($close, -2)/Ref($close, -1) - 1")
- `model`: lgbm (default) | linear; `model_kwargs` to override
- portfolio: `topk` (50), `n_drop` (5), `account` (10000000)
- costs: `open_cost` (0.0005), `close_cost` (0.0005), `min_cost` (0); `deal_price` close | open
- `seed` (0), `kernels` (1; more = parallel feature loading), `timeout` seconds (3600)

Example:
```json
{{"name": "lgbm alpha158", "engine": "qlib", "data": "us_qlib", "start": "2022-01-01", "end": "2023-12-31",
 "params": {{"benchmark": "SPY", "topk": 10, "n_drop": 2,
            "segments": {{"train": ["2015-01-01", "2019-12-31"], "valid": ["2020-01-01", "2021-12-31"]}}}}}}
```
Read IC / rank IC first (is the signal real?), then excess return WITH cost (does it survive
trading?). A universe of today's survivors overstates every number.
"""


def _site_packages(python: Path) -> list[Path]:
    roots = [python.parent, python.parent.parent]
    found = []
    for r in roots:
        found += list(r.glob("Lib/site-packages")) + list(r.glob("lib/python3*/site-packages"))
    return found


class QlibEngine(Engine):
    name = "qlib"
    role = "qlib"
    summary = "Microsoft qlib alpha research: Alpha158/360 features, LightGBM/ridge, TopkDropout backtest"

    @property
    def python(self) -> Path | None:
        return self.home.qlib_python if self.home else None

    def available(self) -> tuple[bool, str]:
        if not self.python or not self.python.is_file():
            return False, f"no qlib environment at {self.python}; run quant_setup('install_qlib') first"
        return True, ""

    def version(self) -> str:
        for sp in _site_packages(self.python) if self.python else []:
            for d in sp.glob("pyqlib-*.dist-info"):
                return f"qlib-{d.name.split('-')[1].removesuffix('.dist-info')}/2"
        return "qlib-unknown/1"

    def guide(self) -> str:
        return GUIDE.format()

    def _segments(self, spec) -> dict:
        seg = dict(spec.params.get("segments") or {})
        if "test" not in seg and spec.start and spec.end:
            seg["test"] = [spec.start, spec.end]
        return seg

    def check(self, spec, ds) -> tuple[list[str], list[str]]:
        import pandas as pd

        errors, warns = [], []
        ok, why = self.available()
        if not ok:
            errors.append(why)
        p = spec.params
        unknown = sorted(set(p) - KNOWN)
        if unknown:
            errors.append(f"unknown params {unknown}; see backtest_guide('qlib')")
        if p.get("handler", "Alpha158") not in HANDLERS:
            errors.append(f"handler must be one of {HANDLERS}")
        if p.get("model", "lgbm") not in MODELS:
            errors.append(f"model must be one of {MODELS}")
        root = Path(ds.path)
        bench = p.get("benchmark")
        if not bench:
            errors.append("params.benchmark is required (a symbol in the data, e.g. SPY)")
        elif not (root / "features" / qd.code_to_fname(str(bench)).lower()).is_dir():
            errors.append(f"benchmark {bench} is not in {ds.name}")
        market = p.get("market", "all")
        inst_file = root / "instruments" / f"{market}.txt"
        if not inst_file.is_file():
            errors.append(f"no market {market!r} (instruments/{market}.txt) in {ds.name}")
        seg = self._segments(spec)
        names = ("train", "valid", "test")
        if any(k not in seg for k in names):
            errors.append("params.segments needs train and valid, and test (or the spec's start and end)")
            return errors, warns
        try:
            span = {k: (pd.Timestamp(seg[k][0]), pd.Timestamp(seg[k][1])) for k in names}
        except Exception:  # noqa: BLE001
            errors.append("each segment is [start, end] as YYYY-MM-DD")
            return errors, warns
        for k in names:
            if span[k][0] > span[k][1]:
                errors.append(f"segment {k} starts after it ends")
        for a, b in (("train", "valid"), ("valid", "test")):
            if span[b][0] <= span[a][1]:
                errors.append(f"{b} must start after {a} ends (look-ahead otherwise)")
            elif (span[b][0] - span[a][1]).days < 3:
                warns.append(f"{a}→{b} back to back: the default label looks 2 days ahead, so the last "
                             f"{a} labels overlap {b}; a gap of a few days is cleaner")
        cal = (root / "calendars" / "day.txt").read_text().split()
        if cal:
            if span["train"][0] < pd.Timestamp(cal[0]):
                warns.append(f"train starts before the data ({cal[0]})")
            if span["test"][1] > pd.Timestamp(cal[-1]):
                errors.append(f"test ends after the data ({cal[-1]})")
        if inst_file.is_file():
            rows = [ln.split("\t") for ln in inst_file.read_text().splitlines() if ln.strip()]
            topk, n_drop = int(p.get("topk", 50)), int(p.get("n_drop", 5))
            if topk >= len(rows):
                errors.append(f"topk {topk} must be below the market's {len(rows)} instruments")
            elif len(rows) < 3 * topk:
                warns.append(f"{len(rows)} instruments for topk {topk}: a thin cross-section")
            if not 0 < n_drop <= topk:
                errors.append("n_drop must be between 1 and topk")
            if cal and rows and all(r[-1].strip() == cal[-1] for r in rows):
                warns.append("every instrument trades to the last day: the universe is probably today's "
                             "survivors, which flatters every result")
        return errors, warns

    def run(self, spec, ds, workdir: Path) -> EngineResult:
        import pandas as pd

        p = spec.params
        job = {
            "provider_uri": str(Path(ds.path)), "region": "us", "market": p.get("market", "all"),
            "benchmark": p["benchmark"], "handler": p.get("handler", "Alpha158"), "label": p.get("label"),
            "segments": self._segments(spec), "model": p.get("model", "lgbm"), "model_kwargs": p.get("model_kwargs") or {},
            "topk": p.get("topk", 50), "n_drop": p.get("n_drop", 5), "account": p.get("account", 10_000_000),
            "open_cost": p.get("open_cost", 0.0005), "close_cost": p.get("close_cost", 0.0005),
            "min_cost": p.get("min_cost", 0.0), "deal_price": p.get("deal_price", "close"),
            "seed": p.get("seed", 0), "kernels": p.get("kernels", 1), "workdir": str(workdir),
        }
        job_file = workdir / "job.json"
        job_file.write_text(json.dumps(job, indent=2), encoding="utf-8")
        log = workdir / "worker.log"
        timeout = int(p.get("timeout", 3600))
        try:
            with log.open("w", encoding="utf-8", errors="replace") as fh:
                proc = subprocess.run([str(self.python), "-I", str(WORKER), str(job_file)], cwd=workdir,
                                      stdout=fh, stderr=subprocess.STDOUT, timeout=timeout,
                                      env=_clean_env())
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"qlib run took over {timeout} s and was stopped; see {log}") from None
        text = log.read_text(encoding="utf-8", errors="replace")
        if proc.returncode != 0 or "SOPHIE_WORKER_DONE" not in text:
            tail = "\n".join(text.strip().splitlines()[-25:])
            raise RuntimeError(f"qlib worker failed (exit {proc.returncode}); last lines of {log}:\n{tail}")
        report = pd.read_csv(workdir / "report.csv", index_col=0, parse_dates=True)
        result = json.loads((workdir / "result.json").read_text())
        metrics = dict(result.get("metrics", {}))
        if result.get("feature_importance"):
            metrics["top_features"] = result["feature_importance"]
        bench = (1.0 + report["bench"].fillna(0.0)).cumprod()
        metrics["benchmark_total_return"] = float(bench.iloc[-1] - 1.0) if len(bench) else None
        warns = []
        if metrics.get("rank_ic") is not None and abs(metrics["rank_ic"]) < 0.02:
            warns.append(f"rank IC {metrics['rank_ic']:.3f}: the model's ranking is close to noise")
        if metrics.get("excess_return_with_cost") is not None and metrics["excess_return_with_cost"] < 0:
            warns.append("does not beat the benchmark after costs; the strategy's own return is mostly market beta")
        return EngineResult(equity=report["account"].astype(float), trades=None, metrics=metrics,
                            notes=result.get("notes", []), warnings=warns)


def _clean_env() -> dict:
    """The parent's environment minus Python variables that would point the qlib interpreter at
    SOPHIE's packages."""
    import os

    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    env["PYTHONIOENCODING"] = "utf-8"
    return env
