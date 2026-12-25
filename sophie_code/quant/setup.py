"""One-off setup: the separate qlib environment, and qlib data built from a bars dataset."""

from __future__ import annotations

import shutil
import subprocess

from sophie_code.quant import datasets, engines
from sophie_code.quant import qlib_data as qd
from sophie_code.quant.home import QuantHome

QLIB_PACKAGES = ["pyqlib==0.9.7", "pandas>=2.2,<3", "lightgbm", "pyarrow"]
QLIB_PYTHON_VERSION = "3.12"  # pyqlib 0.9.7 has wheels up to 3.12


def install_qlib(home: QuantHome, timeout: int = 1800) -> str:
    """Create SOPHIE_HOME/quant/envs/qlib with uv and install qlib into it. Safe to re-run."""
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv is not on PATH; install it (https://docs.astral.sh/uv/) and retry")
    env = home.qlib_env
    env.parent.mkdir(parents=True, exist_ok=True)
    steps = []
    if not home.qlib_python.is_file():
        steps.append([uv, "venv", str(env), "--python", QLIB_PYTHON_VERSION])
    steps.append([uv, "pip", "install", "--python", str(home.qlib_python), *QLIB_PACKAGES])
    steps.append([str(home.qlib_python), "-I", "-c", "import qlib, lightgbm; print('qlib', qlib.__version__)"])
    out = []
    for cmd in steps:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        text = (proc.stdout + proc.stderr).strip()
        out.append("$ " + " ".join(cmd[:4]) + " ...\n" + "\n".join(text.splitlines()[-6:]))
        if proc.returncode != 0:
            raise RuntimeError("qlib install failed:\n" + "\n\n".join(out))
    return f"qlib environment ready at {env}\n\n" + "\n\n".join(out)


def build_qlib_data(home: QuantHome, dataset: str, name: str | None = None, start: str | None = None,
                    end: str | None = None, overwrite: bool = False, markets: dict | None = None,
                    benchmark: str | None = None, fundamentals: str | None = None,
                    membership: str | None = None) -> tuple[datasets.Dataset, dict]:
    """bars dataset -> qlib folder under SOPHIE_QUANT_DATA/qlib/<name>, registered as dataset <name>.
    markets: extra instrument lists (qlib_data.build). benchmark: another bars dataset whose symbols
    (e.g. SPY) are added, for a stock universe that does not contain its own benchmark.
    fundamentals: a fundamentals dataset (point in time), each field written as a daily $<field>.
    membership: a membership dataset, each `index` (default: the dataset's name) an instrument list;
    members the prices lack (delisted) are skipped and counted."""
    import pandas as pd

    frames = []
    for ds_name in (dataset, benchmark):
        if not ds_name:
            continue
        src = datasets.get(home, ds_name)
        if src.role != "bars":
            raise datasets.DatasetError(f"{ds_name} is a {src.role} dataset; build_qlib_data needs bars datasets")
        frames.append(datasets.load(src, start=start, end=end))
    df = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
    if df.empty:
        raise datasets.DatasetError(f"{dataset} has no rows in {start} .. {end}")
    def _of_role(ds_name: str, role: str):
        src = datasets.get(home, ds_name)
        if src.role != role:
            raise datasets.DatasetError(f"{ds_name} is a {src.role} dataset; expected a {role} dataset")
        return src

    fund = None
    if fundamentals:  # no start filter: a filing before `start` is still the value known at `start`
        fund = datasets.load(_of_role(fundamentals, "fundamentals"), end=end)
    markets = dict(markets or {})
    lenient = set()
    if membership:
        mem = datasets.load(_of_role(membership, "membership"))
        idx = mem["index"] if "index" in mem.columns else pd.Series(membership, index=mem.index)
        for index_name, g in mem.assign(_index=idx.fillna(membership).astype(str).str.strip().str.lower()).groupby("_index"):
            if index_name in markets:
                raise datasets.DatasetError(f"market {index_name} is given twice (markets and {membership})")
            markets[index_name] = [[r.symbol, str(pd.Timestamp(r.start).date()),
                                    str(pd.Timestamp(r.end).date()) if "end" in g.columns and pd.notna(r.end) else None]
                                   for r in g.itertuples()]
            lenient.add(index_name)
    name = (name or f"{dataset}_qlib").lower()
    out = home.data_dir / "qlib" / name
    try:
        meta = qd.build(df, out, overwrite=overwrite, source=dataset + (f" + {benchmark}" if benchmark else ""),
                        markets=markets, fundamentals=fund, lenient=lenient)
    except ValueError as exc:
        raise datasets.DatasetError(str(exc)) from None
    ds, _ = datasets.add(home, name, str(out), "qlib",
                         description=f"qlib bins built from {dataset}: {meta['symbols']} symbols, "
                                     f"{meta['start']} to {meta['end']}")
    return ds, meta


def status(home: QuantHome) -> str:
    from sophie_code.quant.store import RunStore

    lines = ["**Quant**", f"- home: `{home.root}`", f"- big data: `{home.data_dir}`"]
    for name, eng in engines.all_engines(home).items():
        ok, why = eng.available()
        lines.append(f"- engine `{name}`: " + ("ready" if ok else f"not ready ({why})"))
    lines += [f"- {e}" for e in engines.LOAD_ERRORS]
    ds = datasets.list_datasets(home)
    lines.append(f"- datasets: {', '.join(f'`{d.name}` ({d.role})' for d in ds) or 'none yet'}")
    lines.append(f"- runs stored: {len(RunStore(home).list(limit=100000))}")
    return "\n".join(lines)
