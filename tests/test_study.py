"""The shared study record (quant/study.py): set up before testing, in-sample, a holdout scored once, a verdict
from the kill criteria; the kind each plugin stamps on it and the listing by kind."""

from __future__ import annotations

import json

import pytest

from sophie_code.quant import study

KILL = [{"metric": "sharpe", "op": ">", "value": 0.5}, {"metric": "cagr", "op": ">=", "value": 0.0}]
BASE = {"engine": "fake", "data": "d", "start": "2020-01-01", "end": "2021-12-31", "params": {"x": 1}}


class FactorLike(study.Study):
    KIND = "factor"


def _make(tmp_path, cls=study.Study, **over):
    args = dict(name="mom-test", hypothesis="Momentum earns a spread in large caps after costs, out of sample.",
                base_spec=BASE, variants={"a": {}, "b": {"params": {"x": 2}}}, kill=KILL, holdout_start="2021-07-01")
    args.update(over)
    return cls.create(tmp_path / "strategies", **args)


def test_create_refuses_what_a_study_must_have(tmp_path):
    for over, match in (({"hypothesis": "short"}, "hypothesis"), ({"kill": []}, "kill criteria"),
                        ({"kill": [{"metric": "luck", "op": ">", "value": 1}]}, "kill criterion"),
                        ({"holdout_start": "2030-01-01"}, "holdout_start"), ({"name": "Bad Name"}, "name")):
        with pytest.raises(study.StudyError, match=match):
            _make(tmp_path, **over)
    _make(tmp_path)
    with pytest.raises(study.StudyError, match="exists"):
        _make(tmp_path)


def test_stages_in_order_and_the_holdout_scored_once(tmp_path):
    runs = []

    def run(spec):
        runs.append(spec)
        oos = {"sharpe": 0.8, "cagr": 0.03} if spec.get("oos_start") else {}
        return {"run_id": f"r{len(runs)}", "metrics": {"out_of_sample": oos}}

    st = _make(tmp_path)
    with pytest.raises(study.StudyError, match="in-sample stage first"):
        st.run_holdout("a", run, lambda *a: None)
    ids = st.run_in_sample(run)
    assert set(ids) == {"a", "b"} and st.data["status"] == "in_sample"
    assert all(s["end"] == "2021-06-30" and not s["oos_start"] for s in runs)  # nothing from the holdout
    assert runs[1]["params"] == {"x": 2} and runs[1]["name"] == "mom-test:b"
    v = st.run_holdout("b", run, lambda *a: None)
    assert v["pass"] and st.data["status"] == "accepted" and runs[-1]["oos_start"] == "2021-07-01"
    with pytest.raises(study.StudyError, match="scored once"):
        st.run_holdout("a", run, lambda *a: None)
    with pytest.raises(study.StudyError, match="holdout has run"):
        st.run_in_sample(run)
    saved = json.loads((st.folder / "strategy.json").read_text())
    assert saved["runs"]["holdout"]["run_id"] == "r3" and len(saved["changelog"]) == 3


def test_kind_and_listing_by_kind(tmp_path):
    home = tmp_path / "home"
    proj = home / "projects" / "p1"
    opt = study.Study.create(proj / "strategies", "old-put", "An options study made before kinds existed, for listing.",
                             BASE, {}, KILL, "2021-07-01")
    opt.data.pop("kind")
    opt.save()  # as option studies were written before 0.27.5
    fac = FactorLike.create(proj / "strategies", "mom", "A factor strategy that should be listed as a factor one.",
                            BASE, {}, KILL, "2021-07-01")
    loose = FactorLike.create(home / "factor" / "strategies", "loose", "A factor strategy made outside any project.",
                              BASE, {}, KILL, "2021-07-01")
    assert fac.data["kind"] == "factor" and loose.data["kind"] == "factor"
    assert [sid for sid, _ in study.study_dirs(home, "factor/strategies", "factor")] == ["p1/mom", "_/loose"]
    assert [sid for sid, _ in study.study_dirs(home, "options/studies", "options")] == ["p1/old-put"]
    assert {r["name"]: r["kind"] for r in study.Study.list(proj / "strategies")} == {"mom": "factor", "old-put": "options"}


def test_root_is_the_open_project_else_the_plugins_folder(tmp_path):
    from types import SimpleNamespace

    assert study.root(SimpleNamespace(home=tmp_path, project=None), "factor/strategies") == tmp_path / "factor" / "strategies"
    assert study.root(SimpleNamespace(home=tmp_path, project="p1"), "x").parts[-2:] == ("p1", "strategies")


def test_variants_are_checked_before_anything_is_saved_or_run(tmp_path):
    """A bad variant spec fails create without writing the study, and in_sample checks every variant before running
    the first (a later bad one once left an orphan run and a study stuck in `proposed`)."""
    def check(spec):
        return ["x must be below 2"] if spec["params"]["x"] >= 2 else []

    with pytest.raises(study.StudyError, match=r"(?s)nothing was run.*- b: x must be below 2"):
        _make(tmp_path, check=check)
    assert not (tmp_path / "strategies" / "mom-test").exists()
    st = _make(tmp_path)  # no check at create: saved
    ran = []
    with pytest.raises(study.StudyError, match="- b: x must be below 2"):
        st.run_in_sample(lambda s: ran.append(s) or {"run_id": "r"}, check=check)
    assert ran == [] and st.data["status"] == "proposed"
    out = st.run_in_sample(lambda s: {"run_id": s["name"]}, check=lambda s: [])
    assert set(out) == {"a", "b"} and st.data["status"] == "in_sample"


def test_check_spec_lists_problems_without_running(tmp_path):
    from sophie_code.config import Settings
    from sophie_code.quant import runner
    from sophie_code.quant.home import QuantHome

    home = QuantHome.from_settings(Settings(home=tmp_path / "home", entry_point_plugins=False, plugins=(),
                                            quant_data_dir=str(tmp_path / "big")))
    probs = runner.check_spec(home, {"engine": "options", "data": "nope", "start": "2020-01-01", "end": "2020-12-31",
                                     "params": {"strategy": "short_puts"}})
    assert probs and "nope" in probs[0]
