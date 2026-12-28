"""The study record: one research question, written down before it is tested, run in a fixed order. Shared by
the research plugins (sophie-option-research's option studies, sophie-factor-research's factor strategies), each
through a subclass that sets KIND and picks its fallback folder; each plugin renders its own STRATEGY.md.

A folder `<project>/strategies/<study>/` (or `SOPHIE_HOME/<fallback>/<study>/` outside a project) holds
`strategy.json` (everything needed to reproduce every number) and `STRATEGY.md` (regenerated after each stage).

Stages, in order (none moves back):
- **proposed**: hypothesis, kill criteria, the base spec, the variants, the holdout start. Nothing run yet.
- **in_sample**: every variant run on the data before the holdout.
- **walk_forward** (optional): the grid tuned window by window on the data before the holdout.
- **holdout**: ONE chosen variant run over the whole period with `oos_start` = holdout start. Scored once:
  a second holdout of the same study is refused, whatever its result.
- **accepted / rejected**: the kill criteria applied to the holdout's out-of-sample numbers.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

STAGES = ["proposed", "in_sample", "walk_forward", "holdout", "accepted", "rejected"]
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,47}$")
OPS = {">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b}
METRICS = ("sharpe", "total_return", "max_drawdown", "win_rate", "psr", "trades", "profit_factor", "cagr", "ann_vol")


class StudyError(ValueError):
    pass


def root(settings, fallback: str) -> Path:
    """Where a plugin's study folders live: the open project's strategies/ folder, else SOPHIE_HOME/<fallback>
    (e.g. "options/studies")."""
    if getattr(settings, "project", None):
        from sophie_code.projects.store import ProjectStore

        return ProjectStore(settings.home).dir(settings.project) / "strategies"
    return Path(settings.home) / fallback


def study_dirs(home: Path, fallback: str, kind: str):
    """(id, folder) of every study of one kind: in projects as <project>/<name>, under SOPHIE_HOME/<fallback> as
    _/<name>. A record without a kind is an options study (they came first)."""
    home = Path(home)
    found = [(f"{f.parents[2].name}/{f.parent.name}", f) for f in sorted((home / "projects").glob("*/strategies/*/strategy.json"))]
    found += [(f"_/{f.parent.name}", f) for f in sorted((home / fallback).glob("*/strategy.json"))]
    for sid, f in found:
        try:
            k = json.loads(f.read_text(encoding="utf-8")).get("kind") or "options"
        except (OSError, ValueError):
            continue
        if k == kind:
            yield sid, f.parent


ID_RE = re.compile(r"^(_|[a-z0-9][a-z0-9_\-]*)/[a-z0-9][a-z0-9_\-]{0,47}$")  # an id as study_dirs makes them


def study_rows(home: Path, fallback: str, kind: str, project: str = "") -> list[dict]:
    """The studies of one kind as a viewer tab lists them; with `project`, only that project's."""
    out = []
    for sid, folder in study_dirs(home, fallback, kind):
        owner = sid.split("/")[0]
        if project and owner != project:
            continue
        d = json.loads((folder / "strategy.json").read_text(encoding="utf-8"))
        out.append({"id": sid, "project": owner, "name": d["name"], "status": d["status"], "hypothesis": d["hypothesis"],
                    "updated": d.get("updated", ""), "verdict": (d.get("verdict") or {}).get("pass")})
    return out


def _day_before(d: str) -> str:
    return (date.fromisoformat(str(d)[:10]) - timedelta(days=1)).isoformat()


def _write(path: Path, text: str) -> None:
    from sophie_code.core.files import atomic_write

    atomic_write(path, text)


class Study:
    KIND = ""  # set by each plugin's subclass ("options", "factor"): which viewer tab and tools own the study

    def __init__(self, folder: Path, data: dict):
        self.folder, self.data = folder, data

    # ---- files ----
    @classmethod
    def load(cls, base: Path, name: str) -> "Study":
        f = base / name / "strategy.json"
        if not f.is_file():
            known = sorted(p.parent.name for p in base.glob("*/strategy.json")) if base.is_dir() else []
            raise StudyError(f"no study {name!r} (studies: {', '.join(known) or 'none yet'})")
        return cls(base / name, json.loads(f.read_text(encoding="utf-8")))

    @staticmethod
    def list(base: Path) -> list[dict]:
        out = []
        for f in sorted(base.glob("*/strategy.json")) if base.is_dir() else []:
            d = json.loads(f.read_text(encoding="utf-8"))
            out.append({"name": d["name"], "status": d["status"], "hypothesis": d["hypothesis"][:120],
                        "updated": d.get("updated", ""), "kind": d.get("kind") or "options"})
        return out

    def save(self) -> None:
        self.data["updated"] = datetime.now().isoformat(timespec="seconds")
        _write(self.folder / "strategy.json", json.dumps(self.data, indent=2, default=str) + "\n")

    def log(self, text: str) -> None:
        self.data.setdefault("changelog", []).append(f"{date.today().isoformat()} {text}")

    # ---- create ----
    @classmethod
    def create(cls, base: Path, name: str, hypothesis: str, base_spec: dict, variants: dict, kill: list,
               holdout_start: str, grid: dict | None = None, check=None) -> "Study":
        """check: spec -> list of problems (runner.check_spec bound to a home); every variant's in-sample spec is
        checked before anything is written, so a bad spec never leaves a study that cannot run."""
        name = name.strip().lower()
        if not NAME_RE.match(name):
            raise StudyError("name: lowercase letters, digits, - and _ (e.g. vrp-filter-short-put)")
        if (base / name / "strategy.json").exists():
            raise StudyError(f"study {name!r} exists; a study is not rewritten after it is set up (make a new one)")
        if len(hypothesis.strip()) < 20:
            raise StudyError("write the hypothesis first: what should happen and why (a sentence or two)")
        if not kill:
            raise StudyError('kill criteria are required, e.g. [{"metric": "sharpe", "op": ">", "vs": "cboe_put"}]')
        for k in kill:
            if k.get("metric") not in METRICS or k.get("op") not in OPS or ("value" not in k and "vs" not in k):
                raise StudyError(f"kill criterion {k}: metric one of {', '.join(METRICS)}, op one of {', '.join(OPS)}, "
                                 'and "value" or "vs" (a benchmark series dataset)')
        for key in ("engine", "data", "start", "end"):
            if not base_spec.get(key):
                raise StudyError(f"the base spec needs {key}")
        if not base_spec["start"] < holdout_start <= base_spec["end"]:
            raise StudyError("holdout_start must fall inside the base spec's start..end")
        if not variants:
            variants = {"base": {}}
        data = {"name": name, "kind": cls.KIND, "status": "proposed", "hypothesis": hypothesis.strip(), "kill": kill,
                "base": base_spec, "variants": variants, "grid": grid or {}, "holdout_start": holdout_start,
                "runs": {"in_sample": {}, "walk_forward": None, "holdout": None}, "verdict": None,
                "created": datetime.now().isoformat(timespec="seconds")}
        st = cls(base / name, data)
        if check is not None:
            st.check_variants(check)
        st.log("proposed")
        st.save()
        return st

    # ---- specs ----
    def spec(self, variant: str, end: str | None = None, oos_start: str | None = None) -> dict:
        if variant not in self.data["variants"]:
            raise StudyError(f"no variant {variant!r}; variants: {', '.join(self.data['variants'])}")
        b = self.data["base"]
        over = dict(self.data["variants"][variant])
        params = {**b.get("params", {}), **over.pop("params", {}), **over}
        s = {**b, "name": f"{self.data['name']}:{variant}", "params": params, "oos_start": oos_start}
        if end:
            s["end"] = end
        return s

    @property
    def in_sample_end(self) -> str:
        return _day_before(self.data["holdout_start"])

    def advance(self, stage: str) -> None:
        if STAGES.index(stage) > STAGES.index(self.data["status"]):
            self.data["status"] = stage

    def check_variants(self, check) -> None:
        """StudyError naming every variant whose in-sample spec has problems (check: spec -> list of problems)."""
        bad = [f"- {v}: {e}" for v in self.data["variants"] for e in check(self.spec(v, end=self.in_sample_end))]
        if bad:
            raise StudyError("spec problems (nothing was run or saved):\n" + "\n".join(bad))

    # ---- stages ----
    def run_in_sample(self, run_spec, check=None) -> dict:
        """Run every variant to the day before holdout_start. check (as in create): all variants are checked
        first, so a bad one stops the stage before any variant runs."""
        if self.data["status"] in ("holdout", "accepted", "rejected"):
            raise StudyError("the holdout has run; in-sample runs would now be chosen with the answer in view")
        if check is not None:
            self.check_variants(check)
        out = {}
        for v in self.data["variants"]:
            r = run_spec(self.spec(v, end=self.in_sample_end))
            out[v] = r["run_id"]
        self.data["runs"]["in_sample"] = out
        self.advance("in_sample")
        self.log(f"in-sample: {len(out)} variant(s) to {self.in_sample_end}")
        self.save()
        return out

    def run_walk_forward(self, walk, train_years: int, test_years: int, variant: str | None = None) -> dict:
        """Tune the study's grid window by window on the in-sample years, on `variant` (default: the first one).
        `walk(spec, grid, train_years, test_years)` runs it, normally quant/walkforward.py:walk_forward."""
        if not self.data["grid"]:
            raise StudyError("no grid in this study: walk-forward tunes a grid (set one at create)")
        if self.data["status"] in ("holdout", "accepted", "rejected"):
            raise StudyError("the holdout has run; walk-forward now would be chosen with the answer in view")
        variant = variant or next(iter(self.data["variants"]))
        spec = {**self.spec(variant, end=self.in_sample_end), "oos_start": None}
        res = walk(spec, self.data["grid"], train_years, test_years)
        keep = {k: v for k, v in res.items() if k != "oos_trades"}
        keep["variant"] = variant
        self.data["runs"]["walk_forward"] = keep
        self.advance("walk_forward")
        self.log(f"walk-forward ({variant}): {len(keep['windows'])} window(s), OOS {keep['oos']['trades']} trades")
        self.save()
        return res

    def run_holdout(self, variant: str, run_spec, benchmark_sharpe) -> dict:
        if self.data["runs"]["holdout"]:
            raise StudyError(f"the holdout already ran ({self.data['runs']['holdout']['run_id']}): it is scored once. "
                             "A new idea is a new study.")
        if self.data["status"] == "proposed":
            raise StudyError("run the in-sample stage first, then choose the variant for the holdout")
        r = run_spec(self.spec(variant, oos_start=self.data["holdout_start"]))
        oos = (r.get("metrics") or {}).get("out_of_sample") or {}
        verdicts = [self._judge(k, oos, benchmark_sharpe) for k in self.data["kill"]]
        passed = all(v["pass"] for v in verdicts)
        self.data["runs"]["holdout"] = {"variant": variant, "run_id": r["run_id"], "out_of_sample": oos}
        self.data["verdict"] = {"pass": passed, "criteria": verdicts}
        self.data["status"] = "accepted" if passed else "rejected"
        self.log(f"holdout {variant}: {'accepted' if passed else 'rejected'}")
        self.save()
        return self.data["verdict"]

    def _judge(self, k: dict, oos: dict, benchmark_sharpe) -> dict:
        got = oos.get(k["metric"])
        if "vs" in k:
            target, against = benchmark_sharpe(k["vs"], self.data["holdout_start"], self.data["base"]["end"]), k["vs"]
        else:
            target, against = k["value"], str(k["value"])
        ok = got is not None and target is not None and OPS[k["op"]](got, target)
        return {"criterion": f"{k['metric']} {k['op']} {against}", "value": got, "target": target, "pass": bool(ok)}
