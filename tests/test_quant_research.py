"""Sweeps (study identity, exhaustive grids, strict in-sample scoring, failures, DSR, the final
IS/OOS run) and tearsheets (equity-basis warning, no duplicated metrics, thread safety). Offline."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from sophie_code.quant import datasets, engines, metrics, sweep, tearsheet
from sophie_code.quant.home import QuantHome
from sophie_code.quant.spec import SpecError
from sophie_code.quant.store import RunStore


def _home(tmp_path) -> QuantHome:
    return QuantHome(root=tmp_path / "quant", data_dir=tmp_path / "data", qlib_python=tmp_path / "no-py")


def _seed_run(home: QuantHome, run_id: str, basis: str = "daily", flat: bool = False) -> None:
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2023-01-02", periods=260)
    rets = 0.0008 + 0.01 * rng.standard_normal(len(idx))
    if flat:
        rets[np.arange(len(idx)) % 5 != 0] = 0.0  # moves one day in five, like closed-trade equity
    eq = pd.Series(100_000.0 * np.cumprod(1.0 + rets), index=idx)
    m = {**metrics.standard(eq), "equity_basis": basis}
    RunStore(home).save(run_id, {"name": "demo", "engine": "options", "data": "syn", "params": {}}, m, [], [],
                        equity=eq)


# ---- DSR ---------------------------------------------------------------------------------------

def test_dsr_reduces_to_psr_and_deflates_with_trials_and_dispersion():
    rng = np.random.default_rng(42)
    rets = pd.Series(0.001 + 0.01 * rng.standard_normal(252))
    assert metrics.dsr(rets, n_trials=1) == pytest.approx(metrics.psr(rets, 0.0))
    d20 = metrics.dsr(rets, n_trials=20)
    assert d20 < metrics.dsr(rets, n_trials=1)
    assert metrics.dsr(rets, n_trials=20, sr_std=0.2) < d20  # wider trial dispersion, bigger luck bar


# ---- tearsheets --------------------------------------------------------------------------------

def test_tearsheet_summary_flags_closed_trade_equity_and_skips_duplicates(tmp_path):
    pytest.importorskip("quantstats")
    home = _home(tmp_path)
    _seed_run(home, "daily1")
    _seed_run(home, "closed1", basis="closed_trades", flat=True)
    d = tearsheet.summary(home, "daily1")
    assert d["warning"] is None and "sharpe" not in d and "max_drawdown" not in d
    c = tearsheet.summary(home, "closed1")
    assert c["flat_days"] == pytest.approx(0.8, abs=0.01) and "80% of days are flat" in c["warning"]
    text = tearsheet.format_summary({**c, "tail_ratio": None})
    assert "**Warning:**" in text and "| tail_ratio | - |" in text and "nan" not in text
    path = tearsheet.html_report(home, "closed1")
    assert path.is_file() and path.stat().st_size > 1000


def test_tearsheets_in_parallel_threads(tmp_path):
    import concurrent.futures

    pytest.importorskip("quantstats")
    home = _home(tmp_path)
    _seed_run(home, "t1")
    _seed_run(home, "t2")
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        paths = list(pool.map(lambda rid: tearsheet.html_report(home, rid), ["t1", "t2"]))
    assert all(p.is_file() and p.stat().st_size > 1000 for p in paths)


# ---- sweeps ------------------------------------------------------------------------------------

class FakeEngine(engines.Engine):
    """k sets the in-sample drift; k=3 also books a huge trade that closes after the spec's end.
    k=99 is rejected by check(); k=0 produces no trades."""

    name, role, summary = "fake_sweep", "bars", "fake"
    equity_basis = "closed_trades"

    def version(self):
        return "fake/1"

    def guide(self):
        return "fake"

    def check(self, spec, ds):
        return (["k=99 is not allowed"], []) if spec.params.get("k") == 99 else ([], [])

    def run(self, spec, ds, workdir):
        k = int(spec.params.get("k", 1))
        end = pd.Timestamp(spec.end)
        idx = pd.bdate_range(spec.start, end + pd.Timedelta(days=40))
        drift = {1: 0.0004, 2: 0.0010, 3: 0.0001}.get(k, 0.0003)
        rng = np.random.default_rng(k)
        rets = drift + 0.004 * rng.standard_normal(len(idx))
        eq = pd.Series(100_000.0 * np.cumprod(1.0 + rets), index=idx)
        trades = pd.DataFrame({"entry_date": [idx[5], idx[20]], "exit_date": [idx[15], idx[-5]], "pnl": [100.0, 0.0]})
        if k == 3:  # a trade entered in-sample that closes out-of-sample with a fortune
            eq[eq.index >= idx[-5]] += 1_000_000.0
            trades.loc[1, "pnl"] = 1_000_000.0
        if k == 0:
            trades = trades.iloc[0:0]
        return engines.EngineResult(equity=eq, trades=trades)


@pytest.fixture
def fake_home(tmp_path):
    engines.engine_classes()
    engines.register(FakeEngine)
    home = _home(tmp_path)
    f = tmp_path / "bars.csv"
    f.write_text("date,symbol,close\n2023-01-02,SPY,100\n", encoding="utf-8")
    datasets.add(home, "syn", str(f), "bars")
    yield home
    engines._REGISTRY.pop("fake_sweep", None)


BASE = {"name": "t", "engine": "fake_sweep", "data": "syn", "start": "2023-01-02", "end": "2023-12-29", "params": {}}


def test_sweep_scores_in_sample_only_and_runs_the_winner_with_oos(fake_home):
    pytest.importorskip("optuna")
    res = sweep.run_sweep(fake_home, BASE, {"k": [1, 2, 3]}, oos_start="2023-09-01", objective="total_return")
    assert res["grid_size"] == 3 and res["trials_new"] == 3 and res["trials_distinct"] == 3
    assert res["best_params"] == {"k": 2}  # k=3's fortune closes after the cut, so it cannot win
    final = res["final_run"]
    assert final["spec"]["oos_start"] == "2023-09-01" and "out_of_sample" in final["metrics"]
    assert res["dsr"] is not None and res["dsr_sr_std"] == "trials"
    assert any("inflated" in w for w in res["warnings"])  # closed-trade engine
    text = sweep.format_sweep(res)
    assert "Deflated Sharpe" in text and "in-sample" in text and "out-of-sample" in text


def test_sweep_study_identity_resume_and_no_mixing(fake_home):
    pytest.importorskip("optuna")
    a = sweep.run_sweep(fake_home, BASE, {"k": [1, 2]}, oos_start="2023-09-01")
    again = sweep.run_sweep(fake_home, BASE, {"k": [1, 2]}, oos_start="2023-09-01")
    assert again["study"] == a["study"] and again["trials_new"] == 0 and again["trials_distinct"] == 2
    other = sweep.run_sweep(fake_home, BASE, {"k": [1, 3]}, oos_start="2023-09-01")
    assert other["study"] != a["study"] and other["trials_distinct"] == 2 and other["best_params"]["k"] in (1, 3)
    later = sweep.run_sweep(fake_home, BASE, {"k": [1, 2]}, oos_start="2023-10-02")
    assert later["study"] != a["study"]


def test_sweep_survives_failed_and_empty_trials(fake_home):
    pytest.importorskip("optuna")
    res = sweep.run_sweep(fake_home, BASE, {"k": [99, 0, 1]}, oos_start="2023-09-01")
    assert res["trials_failed"] == 2 and res["trials_distinct"] == 1 and res["best_params"] == {"k": 1}
    assert any("k=99" in f for f in res["failures"]) and any("no trades" in f for f in res["failures"])
    assert any("only one distinct" in w for w in res["warnings"])


def test_sweep_refusals(fake_home):
    pytest.importorskip("optuna")
    with pytest.raises(SpecError, match="segments"):
        sweep.run_sweep(fake_home, {"engine": "qlib", "data": "syn"}, {"topk": [5, 10]})
    with pytest.raises(SpecError, match="oos_start"):
        sweep.run_sweep(fake_home, BASE, {"k": [1]}, oos_start="2024-06-01")
    with pytest.raises(SpecError, match="grid"):
        sweep.run_sweep(fake_home, BASE, {"k": []})
    res = sweep.run_sweep(fake_home, BASE, {"k": [1, 2]})
    assert any("in-sample only" in w for w in res["warnings"])


def test_old_runs_take_their_engines_equity_basis():
    old = {"engine": "options", "metrics": {}}
    assert tearsheet.equity_basis(old) == "closed_trades"
    assert tearsheet.equity_basis({"engine": "unknown", "metrics": {}}) == "daily"
