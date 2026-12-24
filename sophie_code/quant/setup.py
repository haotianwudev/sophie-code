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
                    end: str | None = None, overwrite: bool = False) -> tuple[datasets.Dataset, dict]:
    """bars dataset -> qlib folder under SOPHIE_QUANT_DATA/qlib/<name>, registered as dataset <name>."""
    src = datasets.get(home, dataset)
    if src.role != "bars":
        raise datasets.DatasetError(f"{dataset} is a {src.role} dataset; build_qlib_data needs a bars dataset")
    name = (name or f"{dataset}_qlib").lower()
    df = datasets.load(src, start=start, end=end)
    if df.empty:
        raise datasets.DatasetError(f"{dataset} has no rows in {start} .. {end}")
    out = home.data_dir / "qlib" / name
    meta = qd.build(df, out, overwrite=overwrite, source=dataset)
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
    ds = datasets.list_datasets(home)
    lines.append(f"- datasets: {', '.join(f'`{d.name}` ({d.role})' for d in ds) or 'none yet'}")
    lines.append(f"- runs stored: {len(RunStore(home).list(limit=100000))}")
    return "\n".join(lines)
