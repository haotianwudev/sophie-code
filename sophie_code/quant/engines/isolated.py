"""IsolatedEngine: the shared half of every engine that runs in its own Python environment.

A library whose dependencies would clash with SOPHIE's (qlib today; vectorbt, backtrader or torch
models tomorrow) runs as a worker script under another interpreter. The protocol, identical for all:

    SOPHIE: write <run>/job.json  ->  <python> -I <worker.py> <run>/job.json   (cwd = <run>)
    worker: read job.json, write its outputs into the run folder, print WORKER_DONE as the last line
    SOPHIE: <run>/worker.log holds stdout+stderr; exit 0 and WORKER_DONE, or the run failed

The worker must import nothing from sophie_code (that package is not in its environment). `-I` and
the cleaned environment keep SOPHIE's PYTHONPATH / venv from leaking into the other interpreter.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from sophie_code.quant.engines import Engine

WORKER_DONE = "SOPHIE_WORKER_DONE"


def clean_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def site_packages(python: Path) -> list[Path]:
    """site-packages of a venv (python in Scripts/ or bin/) or a conda env (python.exe at the root)."""
    found = []
    for root in (python.parent, python.parent.parent):
        found += list(root.glob("Lib/site-packages")) + list(root.glob("lib/python3*/site-packages"))
    return found


class IsolatedEngine(Engine):
    worker: Path            # the worker script
    setup_hint: str = ""    # how to create the environment, shown when it is missing

    @property
    def python(self) -> Path | None:
        """The other environment's interpreter; subclasses read it from settings."""
        raise NotImplementedError

    def available(self) -> tuple[bool, str]:
        if not self.python or not Path(self.python).is_file():
            return False, f"no environment at {self.python}" + (f"; {self.setup_hint}" if self.setup_hint else "")
        return True, ""

    def package_version(self, dist: str) -> str:
        """A distribution's version in the other environment, from its dist-info folder (no process)."""
        for sp in site_packages(Path(self.python)) if self.python else []:
            for d in sp.glob(f"{dist}-*.dist-info"):
                return d.name[len(dist) + 1:].removesuffix(".dist-info")
        return "unknown"

    def run_worker(self, job: dict, workdir: Path, timeout: int) -> str:
        """Run the worker on job; return its log text. Raises RuntimeError with the log's tail."""
        job_file = workdir / "job.json"
        job_file.write_text(json.dumps({**job, "workdir": str(workdir)}, indent=2, default=str), encoding="utf-8")
        log = workdir / "worker.log"
        try:
            with log.open("w", encoding="utf-8", errors="replace") as fh:
                proc = subprocess.run([str(self.python), "-I", str(self.worker), str(job_file)], cwd=workdir,
                                      stdout=fh, stderr=subprocess.STDOUT, timeout=timeout, env=clean_env())
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{self.name} worker took over {timeout} s and was stopped; see {log}") from None
        text = log.read_text(encoding="utf-8", errors="replace")
        if proc.returncode != 0 or WORKER_DONE not in text:
            tail = "\n".join(text.strip().splitlines()[-25:])
            raise RuntimeError(f"{self.name} worker failed (exit {proc.returncode}); last lines of {log}:\n{tail}")
        return text
