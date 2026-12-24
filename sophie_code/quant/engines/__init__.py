"""Backtest engines. Each one turns a Spec plus a Dataset into an EngineResult.

Engines are a registry, like model providers and document readers. To add one, write a module with
a class like below and decorate it with @register; built-ins are listed in BUILTIN, and any
installed package can add engines through the `sophie_code.quant_engines` entry point group
(`myengine = "my_pkg.engine:MyEngine"`). Keep heavy imports inside the methods: SOPHIE imports this
module at startup.

    @register
    class MyEngine(Engine):
        name, role, summary = "my", "bars", "one line for the engine list"
        equity_basis = "daily"                       # or "closed_trades"
        def version(self): return "mylib-1.0/1"     # bump the /N when your code changes results
        def guide(self): return "Markdown: params, an example spec, pitfalls"
        def check(self, spec, ds): return errors, warnings
        def run(self, spec, ds, workdir): return EngineResult(equity=..., trades=..., metrics=...)

An engine whose library would clash with SOPHIE's dependencies subclasses isolated.IsolatedEngine
and runs a worker script in its own environment (see qlib.py).
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from pathlib import Path

ENTRY_POINT_GROUP = "sophie_code.quant_engines"
BUILTIN = ("sophie_code.quant.engines.options", "sophie_code.quant.engines.qlib")
EQUITY_BASES = ("daily", "closed_trades")


@dataclass
class EngineResult:
    equity: object                    # pandas Series: account value per day, indexed by date
    trades: object = None             # pandas DataFrame with at least a `pnl` column (+ entry_date), or None
    metrics: dict = field(default_factory=dict)   # engine-specific extras (IC, exit mix, ...)
    notes: list[str] = field(default_factory=list)    # caveats the reader must see
    warnings: list[str] = field(default_factory=list)


class Engine:
    name: str = ""
    role: str = ""        # the dataset role it reads (datasets.ROLES)
    summary: str = ""
    # "daily": equity is marked every day. "closed_trades": it moves only when a trade closes, so
    # volatility and drawdown are understated; runs with different bases are not comparable.
    equity_basis: str = "daily"
    # True when the engine's own params define the out-of-sample period (qlib's test segment).
    native_split: bool = False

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


_REGISTRY: dict[str, type[Engine]] = {}
LOAD_ERRORS: list[str] = []
_loaded = False


def register(cls: type[Engine]) -> type[Engine]:
    if not cls.name or cls.equity_basis not in EQUITY_BASES:
        raise ValueError(f"{cls.__name__}: needs a name and equity_basis in {EQUITY_BASES}")
    _REGISTRY[cls.name] = cls
    return cls


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    for module in BUILTIN:
        importlib.import_module(module)
    from importlib.metadata import entry_points

    for ep in entry_points(group=ENTRY_POINT_GROUP):
        try:
            cls = ep.load()
            if cls.name not in _REGISTRY:
                register(cls)
        except Exception as exc:  # noqa: BLE001 - one bad engine must not stop the others
            LOAD_ERRORS.append(f"engine {ep.name}: {type(exc).__name__}: {exc}")


def engine_classes() -> dict[str, type[Engine]]:
    _load()
    return dict(_REGISTRY)


def all_engines(home=None) -> dict[str, Engine]:
    return {name: cls(home) for name, cls in engine_classes().items()}


def get(name: str, home=None) -> Engine:
    classes = engine_classes()
    if name not in classes:
        raise KeyError(f"no engine {name!r}; engines: {', '.join(classes)}")
    return classes[name](home)
