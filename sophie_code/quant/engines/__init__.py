"""Backtest engines. Each one turns a Spec plus a Dataset into an EngineResult.

To add an engine: a module here with a class like below, then one line in engine_classes(). Keep heavy
imports inside the methods: SOPHIE imports this module at startup.

    class MyEngine(Engine):
        name, role, summary = "my", "bars", "one line for the engine list"
        def version(self): return "mylib-1.0/1"     # bump the /N when your code changes results
        def guide(self): return "Markdown: params, an example spec, pitfalls"
        def check(self, spec, ds): return errors, warnings
        def run(self, spec, ds, workdir): return EngineResult(equity=..., trades=..., metrics=...)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class EngineResult:
    equity: object                    # pandas Series: account value per day, indexed by date
    trades: object = None             # pandas DataFrame with at least a `pnl` column, or None
    metrics: dict = field(default_factory=dict)   # engine-specific extras (IC, exit mix, ...)
    notes: list[str] = field(default_factory=list)    # caveats the reader must see
    warnings: list[str] = field(default_factory=list)


class Engine:
    name: str = ""
    role: str = ""        # the dataset role it reads (datasets.ROLES)
    summary: str = ""

    def __init__(self, home=None):
        self.home = home  # QuantHome, for engines that keep state there (qlib: its environment)

    def version(self) -> str:
        raise NotImplementedError

    def available(self) -> tuple[bool, str]:
        """(usable now, why not)."""
        return True, ""

    def guide(self) -> str:
        raise NotImplementedError

    def check(self, spec, ds) -> tuple[list[str], list[str]]:
        return [], []

    def run(self, spec, ds, workdir: Path) -> EngineResult:
        raise NotImplementedError


def engine_classes() -> dict[str, type[Engine]]:
    from sophie_code.quant.engines.options import OptionsEngine
    from sophie_code.quant.engines.qlib import QlibEngine

    return {cls.name: cls for cls in (OptionsEngine, QlibEngine)}


def all_engines(home=None) -> dict[str, Engine]:
    return {name: cls(home) for name, cls in engine_classes().items()}


def get(name: str, home=None) -> Engine:
    classes = engine_classes()
    if name not in classes:
        raise KeyError(f"no engine {name!r}; engines: {', '.join(classes)}")
    return classes[name](home)
