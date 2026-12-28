"""The trial ledger and the program freeze (quant/trials.py) through run_spec, the one path every run takes."""

from __future__ import annotations

import pytest

pytest.importorskip("pandas")
pytest.importorskip("duckdb")

from sophie_code.quant import runner  # noqa: E402
from sophie_code.quant.spec import Spec  # noqa: E402
from sophie_code.quant.trials import FreezeError, TrialLedger  # noqa: E402
from tests import test_quant  # noqa: E402

SPEC, chain_home = test_quant.SPEC, test_quant.chain_home  # chain_home: the fixture, shared


def test_design_hash_ignores_dates_and_name():
    a = Spec.parse(SPEC)
    b = Spec.parse({**SPEC, "name": "other", "start": "2021-02-01", "end": "2021-04-30", "oos_start": "2021-03-01"})
    c = Spec.parse({**SPEC, "params": {**SPEC["params"], "exit_dte": 5}})
    assert a.design_hash() == b.design_hash() != c.design_hash()
    assert a.run_id("v", "fp") != b.run_id("v", "fp")


def test_runs_in_a_project_are_counted_once_per_design(chain_home):
    pytest.importorskip("optopsy")
    led = TrialLedger(chain_home)
    runner.run_spec(chain_home, SPEC)  # outside a project: not logged
    assert led.count("p1") == 0
    r1 = runner.run_spec(chain_home, SPEC, project="p1")
    assert r1["program_trials"] == 1 and r1["trial_kind"] == "selection"
    runner.run_spec(chain_home, {**SPEC, "end": "2021-04-30"}, project="p1")  # same design, other dates
    r3 = runner.run_spec(chain_home, {**SPEC, "params": {**SPEC["params"], "exit_dte": 5}}, project="p1")
    assert r3["program_trials"] == 2 and led.count("p2") == 0
    s = led.summary("p1")
    assert s["attempts"].get("cached") == 1 and s["attempts"].get("ok") == 2 and s["freeze"] is None
    assert "Trial ledger: 2 distinct designs" in runner.format_run(r3, chain_home)


def test_failed_engine_run_still_counts(chain_home, monkeypatch):
    from sophie_code.quant import engines

    eng = engines.get("options", chain_home)

    def boom(*a, **k):
        raise RuntimeError("engine fell over")

    monkeypatch.setattr(type(eng), "run", boom)
    with pytest.raises(RuntimeError):
        runner.run_spec(chain_home, {**SPEC, "params": {**SPEC["params"], "exit_dte": 7}}, project="pf")
    led = TrialLedger(chain_home)
    assert led.count("pf") == 1 and led.rows("pf")[0]["status"] == "failed"
    assert "engine fell over" in led.rows("pf")[0]["error"]


def test_freeze_refuses_runs_past_it_except_registered_designs(chain_home):
    pytest.importorskip("optopsy")
    led = TrialLedger(chain_home)
    keep = Spec.parse(SPEC)
    led.freeze("fz", "2021-04-30", [keep.design_hash()], note="test")
    with pytest.raises(runner.RunError, match="frozen at 2021-04-30"):
        runner.run_spec(chain_home, {**SPEC, "params": {**SPEC["params"], "exit_dte": 5}}, project="fz")
    with pytest.raises(runner.RunError, match="open, to the latest data"):
        runner.run_spec(chain_home, {**SPEC, "end": None, "params": {**SPEC["params"], "exit_dte": 5}}, project="fz")
    ok = runner.run_spec(chain_home, {**SPEC, "end": "2021-04-30", "params": {**SPEC["params"], "exit_dte": 5}},
                         project="fz")
    assert ok["trial_kind"] == "selection"
    fwd = runner.run_spec(chain_home, SPEC, project="fz")  # registered design, past the freeze
    assert fwd["trial_kind"] == "forward" and "forward-test run" in runner.format_run(fwd, chain_home)
    assert led.count("fz") == 1 and led.count("fz", "forward") == 1
    with pytest.raises(FreezeError, match="would unblind"):
        led.freeze("fz", "2021-05-31", [])
    assert led.freeze("fz", "2021-03-31", [])["freeze_date"] == "2021-03-31"  # earlier is allowed
    assert keep.design_hash() in led.frozen("fz")["designs"]  # registered designs are kept


def test_tools_report_and_freeze(chain_home):
    pytest.importorskip("optopsy")
    from sophie_code.quant.tools import ASK_BEFORE, make_tools

    tools = {t.name: t for t in make_tools(chain_home, project="pt")}
    assert "trials_freeze" in ASK_BEFORE
    assert "No trials logged" in tools["trials"].invoke({"action": "list"})
    out = tools["backtest"].invoke({"spec": SPEC})
    assert "Trial ledger: 1 distinct designs" in out
    run_id = TrialLedger(chain_home).rows("pt")[0]["run_id"]
    frozen = tools["trials_freeze"].invoke({"freeze_date": "2021-04-30", "forward_run_ids": [run_id]})
    assert "Frozen at 2021-04-30" in frozen and "1 designs registered" in frozen
    assert "1 distinct designs" in tools["trials"].invoke({"action": "status"})
    none = {t.name: t for t in make_tools(chain_home)}
    assert "No project open" in none["trials"].invoke({})


def test_engine_frames_are_saved_and_read_back(chain_home, monkeypatch):
    import pandas as pd

    from sophie_code.quant import engines
    from sophie_code.quant.engines import EngineResult
    from sophie_code.quant.store import RunStore

    eng = engines.get("options", chain_home)
    real = type(eng).run

    def with_frames(self, spec, ds, workdir):
        res = real(self, spec, ds, workdir)
        return EngineResult(equity=res.equity, trades=res.trades, metrics=res.metrics, notes=res.notes,
                            warnings=res.warnings, frames={"marks": pd.DataFrame({"date": [1, 2], "mark": [0.5, 0.4]})})

    pytest.importorskip("optopsy")
    monkeypatch.setattr(type(eng), "run", with_frames)
    run = runner.run_spec(chain_home, {**SPEC, "params": {**SPEC["params"], "exit_dte": 8}})
    store = RunStore(chain_home)
    assert store.frame_names(run["run_id"]) == ["marks"]
    assert list(store.frame(run["run_id"], "marks")["mark"]) == [0.5, 0.4] and store.frame(run["run_id"], "x") is None
    with pytest.raises(ValueError, match="frame name"):
        store.save("zz", {"engine": "e", "data": "d"}, {}, [], [], frames={"../bad": pd.DataFrame({"a": [1]})})


def test_diagnostic_runs_are_logged_but_not_counted(chain_home):
    pytest.importorskip("optopsy")
    led = TrialLedger(chain_home)
    runner.run_spec(chain_home, SPEC, project="p1")
    d = runner.run_spec(chain_home, {**SPEC, "params": {**SPEC["params"], "exit_dte": 5}}, project="p1",
                        trial_kind="diagnostic")
    assert d["trial_kind"] == "diagnostic" and led.count("p1") == 1 and led.count("p1", "diagnostic") == 1
    s = led.stats("p1")
    assert s["n"] == 1 and s["n_eff"] == 1.0
    r = runner.run_spec(chain_home, {**SPEC, "params": {**SPEC["params"], "exit_dte": 3}}, project="p1")
    assert led.count("p1") == 2
    assert led.relabel("p1", [r["run_id"]], "diagnostic") == 1 and led.count("p1") == 1


def test_stats_measures_sharpe_dispersion_within_groups(chain_home):
    pytest.importorskip("optopsy")
    led = TrialLedger(chain_home)
    for dte in (None, 5, 3):
        p = SPEC["params"] if dte is None else {**SPEC["params"], "exit_dte": dte}
        runner.run_spec(chain_home, {**SPEC, "params": p}, project="p1")
    s = led.stats("p1", group=lambda spec: "a" if spec.get("params", {}).get("exit_dte") == 5 else "b")
    if s["sr_std_pooled"] is None:
        pytest.skip("runs too short for a Sharpe")
    assert sum(s["groups"].values()) == s["runs"] and set(s["groups"]) <= {"a", "b"}
    assert s["sr_std"] == max(s["sr_std_within"], s["sr_std_null"]) and s["sr_std_null"] > 0
    assert "groups" not in led.stats("p1")
