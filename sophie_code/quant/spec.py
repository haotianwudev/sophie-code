"""A run's spec: which engine, which dataset, which dates, and the engine's own params.

    {"name": "short put 30d", "engine": "options", "data": "spx_2021",
     "start": "2021-01-01", "end": "2021-12-31", "oos_start": "2021-10-01",
     "params": {"strategy": "short_puts", "max_entry_dte": 45, ...}}

`oos_start` is the first date the choices in params were NOT tuned on. The runner then reports
in-sample and out-of-sample metrics separately for every engine; an engine with its own split
(qlib's test segment) uses it as the test start instead.

The run id is a hash of everything that changes the result (engine and its version, dataset and its
fingerprint, dates, params), not of the name or notes, so the same experiment always maps to the
same id and is served from the store instead of being run twice.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

FIELDS = ("name", "engine", "data", "start", "end", "oos_start", "params", "notes")


class SpecError(ValueError):
    pass


@dataclass
class Spec:
    engine: str
    data: str
    params: dict = field(default_factory=dict)
    start: str | None = None
    end: str | None = None
    oos_start: str | None = None
    name: str = ""
    notes: str = ""

    @classmethod
    def parse(cls, raw) -> "Spec":
        """From a dict, or a JSON / YAML string (a small model sometimes sends either)."""
        if isinstance(raw, str):
            text = raw.strip()
            try:
                raw = json.loads(text)
            except json.JSONDecodeError:
                try:
                    import yaml

                    raw = yaml.safe_load(text)
                except Exception as exc:  # noqa: BLE001
                    raise SpecError(f"spec is neither JSON nor YAML: {exc}") from None
        if not isinstance(raw, dict):
            raise SpecError("spec must be an object with engine, data and params")
        unknown = sorted(set(raw) - set(FIELDS))
        if unknown:
            raise SpecError(f"unknown spec fields {unknown}; allowed: {', '.join(FIELDS)} "
                            "(engine settings go inside params)")
        for req in ("engine", "data"):
            if not raw.get(req):
                raise SpecError(f"spec needs {req!r}")
        params = raw.get("params") or {}
        if not isinstance(params, dict):
            raise SpecError("params must be an object")
        return cls(engine=str(raw["engine"]).strip().lower(), data=str(raw["data"]).strip().lower(),
                   params=params, start=_date(raw.get("start")), end=_date(raw.get("end")),
                   oos_start=_date(raw.get("oos_start")),
                   name=str(raw.get("name") or ""), notes=str(raw.get("notes") or ""))

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in FIELDS}

    def run_id(self, engine_version: str, data_fingerprint: str) -> str:
        blob = {"engine": self.engine, "v": engine_version, "data": self.data, "fp": data_fingerprint,
                "start": self.start, "end": self.end, "params": self.params}
        if self.oos_start:  # only when set, so ids of runs without a split stay what they were
            blob["oos_start"] = self.oos_start
        blob = json.dumps(blob, sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]

    def design_hash(self) -> str:
        """The strategy without its dates (engine, dataset, params): one trial in the ledger however many periods
        it is run over, and what a program freeze registers for the forward test."""
        blob = json.dumps({"engine": self.engine, "data": self.data, "params": self.params}, sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]


def _date(value) -> str | None:
    if value in (None, ""):
        return None
    import datetime as dt

    text = str(value)[:10]
    try:
        dt.date.fromisoformat(text)
    except ValueError:
        raise SpecError(f"dates are YYYY-MM-DD, got {value!r}") from None
    return text
