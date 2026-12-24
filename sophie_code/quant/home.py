"""Where quant state lives: SOPHIE_HOME/quant/ for small things (dataset registry, run index, run
folders, the qlib environment), SOPHIE_QUANT_DATA for big built data (it may be on another drive)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _venv_python(env: Path) -> Path:
    return env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


@dataclass(frozen=True)
class QuantHome:
    root: Path
    data_dir: Path
    qlib_python: Path

    @classmethod
    def from_settings(cls, settings) -> "QuantHome":
        root = Path(settings.home) / "quant"
        data = getattr(settings, "quant_data_dir", None)
        qpy = getattr(settings, "qlib_python", None)
        return cls(
            root=root,
            data_dir=Path(data).expanduser() if data else root / "data",
            qlib_python=Path(qpy).expanduser() if qpy else _venv_python(root / "envs" / "qlib"),
        )

    @property
    def datasets_file(self) -> Path:
        return self.root / "datasets.json"

    @property
    def runs_db(self) -> Path:
        return self.root / "runs.sqlite"

    @property
    def runs_dir(self) -> Path:
        return self.root / "runs"

    @property
    def qlib_env(self) -> Path:
        return self.root / "envs" / "qlib"
