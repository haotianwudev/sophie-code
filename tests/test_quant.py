"""Quant: datasets, specs, metrics, the options engine on a synthetic chain, qlib data and checks,
the store, the tools and the plugin. Offline; the qlib engine's real run needs its own environment
and is exercised by hand (see docs/DESIGN.md, Quant)."""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path

import pytest

pd = pytest.importorskip("pandas")
pytest.importorskip("duckdb")

from sophie_code.config import Settings  # noqa: E402
from sophie_code.quant import datasets, metrics, qlib_data, runner  # noqa: E402
from sophie_code.quant.engines.qlib import QlibEngine  # noqa: E402
from sophie_code.quant.home import QuantHome  # noqa: E402
from sophie_code.quant.spec import Spec, SpecError  # noqa: E402
from sophie_code.quant.store import RunStore  # noqa: E402


def _home(tmp_path, qlib_python: str | None = None) -> QuantHome:
    s = Settings(home=tmp_path / "home", entry_point_plugins=False, plugins=(),
                 quant_data_dir=str(tmp_path / "big"), qlib_python=qlib_python)
    return QuantHome.from_settings(s)


def _bs_put(s, k, t, vol=0.18):
    if t <= 0:
        return max(k - s, 0.0), -1.0 if k > s else 0.0
    d1 = (math.log(s / k) + 0.5 * vol * vol * t) / (vol * math.sqrt(t))
    d2 = d1 - vol * math.sqrt(t)
    n = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))  # noqa: E731
    return k * n(-d2) - s * n(-d1), n(d1) - 1.0


def _chain_sqlite(path: Path) -> Path:
    """Puts and calls on a slowly rising index: three monthly expiries, strikes every 25 points."""
    days = pd.bdate_range("2021-01-04", "2021-06-30")
    expiries = [pd.Timestamp(x) for x in ("2021-02-19", "2021-03-19", "2021-04-16", "2021-05-21", "2021-06-18",
                                          "2021-07-16", "2021-08-20")]
    rows = []
    for i, d in enumerate(days):
        spot = 3700 + 2.0 * i
        for e in expiries:
            dte = (e - d).days
            if not 0 <= dte <= 60:
                continue
            for k in range(3300, 4200, 25):
                p, delta = _bs_put(spot, k, dte / 365)
                c, cd = p + spot - k, delta + 1.0
                for typ, price, dl in (("P", p, delta), ("C", c, cd)):
                    rows.append(("SPX", spot, typ, e.strftime("%Y-%m-%d"), d.strftime("%Y-%m-%d"), float(k),
                                 max(price - 0.1, 0.0), price + 0.1, dl))
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE chain (underlying_symbol, underlying_price, type, expiration, biz_date, strike, bid, ask, delta)")
    conn.executemany("INSERT INTO chain VALUES (?,?,?,?,?,?,?,?,?)", rows)
    conn.execute("CREATE INDEX ix ON chain (biz_date)")
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def chain_home(tmp_path):
    home = _home(tmp_path)
    db = _chain_sqlite(tmp_path / "chain.sqlite")
    datasets.add(home, "toy", str(db), "option_chain",
                 columns={"quote_date": "biz_date", "option_type": "type"}, description="toy chain")
    return home


# ---- datasets ----------------------------------------------------------------------------------

def test_dataset_registry_mapping_and_pushdown(chain_home, tmp_path):
    ds = datasets.get(chain_home, "toy")
    assert ds.kind == "sqlite" and ds.table == "chain"
    d = datasets.describe(ds)
    assert d["start"] == "2021-01-04" and d["end"] == "2021-06-30" and d["rows"] > 1000
    puts = datasets.load(ds, start="2021-02-01", end="2021-02-28", max_dte=30, option_types=("p",))
    assert set(puts["option_type"]) == {"p"}
    assert ((puts["expiration"] - puts["quote_date"]).dt.days <= 30).all()
    assert puts["quote_date"].min() >= pd.Timestamp("2021-02-01")
    assert str(puts["quote_date"].dtype) == "datetime64[ns]" and puts["underlying_symbol"].iloc[0] == "SPX"
    with pytest.raises(datasets.DatasetError, match="needs columns"):
        datasets.add(chain_home, "bad", str(tmp_path / "chain.sqlite"), "option_chain")  # unmapped names
    with pytest.raises(datasets.DatasetError, match="name"):
        datasets.add(chain_home, "Bad Name", str(tmp_path / "chain.sqlite"), "table")
    with pytest.raises(datasets.DatasetError, match="no dataset named"):
        datasets.get(chain_home, "nope")
    assert datasets.remove(chain_home, "toy") and not datasets.list_datasets(chain_home)


def test_parquet_bars_and_qlib_build(tmp_path):
    home = _home(tmp_path)
    days = pd.bdate_range("2020-01-01", periods=30)
    frames = []
    for j, sym in enumerate(("AAA", "CON", "SPY")):
        d = days[2:] if sym == "AAA" else days  # AAA starts two days later
        frames.append(pd.DataFrame({"dt": d, "ticker": sym, "close": [100.0 + j + i for i in range(len(d))], "volume": 1e6}))
    pq = tmp_path / "bars.parquet"
    pd.concat(frames).to_parquet(pq, index=False)
    datasets.add(home, "bars", str(pq), "bars", columns={"date": "dt", "symbol": "ticker"})
    from sophie_code.quant import setup

    ds, meta = setup.build_qlib_data(home, "bars")
    root = Path(ds.path)
    assert root == tmp_path / "big" / "qlib" / "bars_qlib" and meta["symbols"] == 3
    assert (root / "calendars" / "day.txt").read_text().split()[0] == "2020-01-01"
    assert (root / "features" / "_qlib_con").is_dir()  # Windows device name, as qlib names it
    start, values = qlib_data.read_bin(root / "features" / "aaa" / "close.day.bin")
    assert start == 2 and len(values) == 28 and values[0] == pytest.approx(100.0)
    _, factor = qlib_data.read_bin(root / "features" / "spy" / "factor.day.bin")
    assert (factor == 1.0).all()
    _, change = qlib_data.read_bin(root / "features" / "spy" / "change.day.bin")
    assert math.isnan(change[0]) and change[1] == pytest.approx(103 / 102 - 1, rel=1e-5)
    assert datasets.describe(datasets.get(home, "bars_qlib"))["instruments"] == 3
    with pytest.raises(FileExistsError):
        setup.build_qlib_data(home, "bars")


# ---- spec and metrics --------------------------------------------------------------------------

def test_spec_parsing_and_run_id():
    s = Spec.parse('{"engine": "Options", "data": "toy", "start": "2021-01-04", "params": {"a": 1}}')
    assert s.engine == "options" and s.start == "2021-01-04"
    y = Spec.parse("engine: options\ndata: toy\nstart: 2021-01-04\nparams: {a: 1}\nname: other")
    assert s.run_id("v1", "fp") == y.run_id("v1", "fp")  # name does not change the id
    assert s.run_id("v1", "fp") != s.run_id("v2", "fp") != s.run_id("v1", "fp2")
    with pytest.raises(SpecError, match="unknown spec fields"):
        Spec.parse({"engine": "options", "data": "toy", "strategy": "short_puts"})
    with pytest.raises(SpecError, match="YYYY-MM-DD"):
        Spec.parse({"engine": "options", "data": "toy", "start": "Jan 2021"})


def test_metrics_and_flags():
    idx = pd.bdate_range("2021-01-01", periods=300)
    eq = pd.Series([100.0 * (1.0005 ** i) * (1 + 0.01 * ((-1) ** i)) for i in range(300)], index=idx)
    m = metrics.standard(eq, pd.DataFrame({"pnl": [10.0, -5.0, 3.0]}))
    assert m["trades"] == 3 and m["win_rate"] == pytest.approx(2 / 3) and m["profit_factor"] == pytest.approx(13 / 5)
    assert m["max_drawdown"] < 0 and 0 <= m["psr"] <= 1
    assert any("too few" in f for f in metrics.flags(m))
    assert any("ZERO TRADES" in f for f in metrics.flags({"trades": 0}))
    assert metrics.fmt(0.1234, "total_return") == "12.3%" and metrics.fmt(None) == "-"


# ---- the options engine, the runner and the store ---------------------------------------------

SPEC = {"name": "toy short put", "engine": "options", "data": "toy", "start": "2021-01-04", "end": "2021-05-31",
        "params": {"strategy": "short_puts", "max_entry_dte": 45, "exit_dte": 10,
                   "leg1_delta": {"min": 0.15, "target": 0.3, "max": 0.45}, "slippage": "mid"}}


def test_options_engine_runs_caches_and_compares(chain_home):
    pytest.importorskip("optopsy")
    run = runner.run_spec(chain_home, SPEC)
    m = run["metrics"]
    assert not run["cached"] and m["trades"] > 0 and "win_rate" in m and m["start"] >= "2021-01-04"
    assert any("closed-trade" in n for n in run["notes"])
    store = RunStore(chain_home)
    trades = store.trades(run["run_id"])
    assert (trades["entry_date"] <= pd.Timestamp("2021-05-31")).all()  # entries inside [start, end]
    again = runner.run_spec(chain_home, {**SPEC, "name": "renamed"})
    assert again["cached"] and again["run_id"] == run["run_id"]
    other = runner.run_spec(chain_home, {**SPEC, "params": {**SPEC["params"], "leg1_delta": 0.25}})
    assert other["run_id"] != run["run_id"] and any("read as the band" in n for n in other["notes"])
    table = runner.format_compare([store.get(run["run_id"]), store.get(other["run_id"])])
    assert "leg1_delta" in table and "sharpe" in table
    assert len(store.list()) == 2 and store.delete(other["run_id"]) and len(store.list()) == 1


def test_options_engine_rejects_the_silent_mistakes(chain_home):
    pytest.importorskip("optopsy")
    bad = {**SPEC, "params": {**SPEC["params"], "stop_loss": 2.0, "colour": "red"}}
    with pytest.raises(runner.RunError) as err:
        runner.run_spec(chain_home, bad)
    assert "NEGATIVE" in str(err.value) and "colour" in str(err.value)
    with pytest.raises(runner.RunError, match="strategy must be one of"):
        runner.run_spec(chain_home, {**SPEC, "params": {"strategy": "moon_shot"}})
    with pytest.raises(SpecError, match="no engine"):
        runner.run_spec(chain_home, {**SPEC, "engine": "nope"})


# ---- qlib engine checks (no qlib needed) -------------------------------------------------------

def _qlib_folder(tmp_path) -> QuantHome:
    home = _home(tmp_path, qlib_python=__import__("sys").executable)
    days = pd.bdate_range("2015-01-01", "2016-12-30")
    df = pd.concat([pd.DataFrame({"date": days, "symbol": s, "close": 10.0 + i}) for i, s in
                    enumerate(["SPY"] + [f"S{i:02d}" for i in range(30)])])
    out = tmp_path / "q"
    qlib_data.build(df, out)
    datasets.add(home, "q", str(out), "qlib")
    return home


def test_qlib_engine_checks_catch_lookahead_and_bad_params(tmp_path):
    home = _qlib_folder(tmp_path)
    eng, ds = QlibEngine(home), datasets.get(home, "q")
    good = Spec.parse({"engine": "qlib", "data": "q", "start": "2016-07-01", "end": "2016-12-30",
                       "params": {"benchmark": "SPY", "topk": 5, "n_drop": 1,
                                  "segments": {"train": ["2015-01-01", "2015-12-31"],
                                               "valid": ["2016-01-05", "2016-06-28"]}}})
    errors, warns = eng.check(good, ds)
    assert errors == [] and any("survivors" in w for w in warns)
    overlap = Spec.parse({**good.to_dict(), "params": {**good.params, "benchmark": "QQQ", "topk": 40,
                          "segments": {"train": ["2015-01-01", "2016-03-01"], "valid": ["2016-01-05", "2016-06-28"]}}})
    errors, _ = eng.check(overlap, ds)
    text = " ".join(errors)
    assert "look-ahead" in text and "QQQ" in text and "topk 40" in text
    missing = QlibEngine(_home(tmp_path / "x"))
    assert not missing.available()[0] and "install_qlib" in missing.available()[1]


def test_qlib_worker_stays_importable_without_sophie_code():
    src = (Path(__file__).parent.parent / "sophie_code" / "quant" / "workers" / "qlib_worker.py").read_text(encoding="utf-8")
    imports = [ln for ln in src.splitlines() if ln.lstrip().startswith(("import ", "from "))]
    assert imports and not any("sophie_code" in ln for ln in imports)


# ---- tools and plugin --------------------------------------------------------------------------

def test_tools_and_plugin(chain_home, tmp_path):
    from sophie_code.extensions.plugins import PluginContext
    from sophie_code.quant import plugin
    from sophie_code.quant.tools import ASK_BEFORE, make_tools

    tools = {t.name: t for t in make_tools(chain_home)}
    assert set(tools) == {"datasets", "dataset_add", "backtest_guide", "backtest", "sweep", "runs", "quant_setup", "trials", "trials_freeze"}
    assert "toy" in tools["datasets"].invoke({"action": "list"})
    assert "rows" in tools["datasets"].invoke({"action": "describe", "name": "toy"})
    assert "options" in tools["backtest_guide"].invoke({}) and "qlib" in tools["backtest_guide"].invoke({})
    assert tools["backtest"].invoke({"spec": {"engine": "options", "data": "missing"}}).startswith("Error")
    assert "No runs" in tools["runs"].invoke({"action": "list"})
    assert set(ASK_BEFORE) == {"dataset_add", "quant_setup", "trials_freeze"}
    s = Settings(home=chain_home.root.parent, entry_point_plugins=False, plugins=())
    p = plugin.load(PluginContext(s, llm=None, cwd=tmp_path))
    assert p.name == "quant" and p.commands[0].name == "/quant" and "backtest" in p.prompt
    assert "1 dataset " in p.banner + " "


# ---- review fixes (v0.13.1) ---------------------------------------------------------------------

def test_option_type_pushdown_is_an_exact_allowlist():
    pytest.importorskip("optopsy")
    from sophie_code.quant.engines.options import CALL_ONLY, PUT_ONLY, option_types_for, strategies

    assert PUT_ONLY | CALL_ONLY <= set(strategies())  # every listed name is a real strategy
    assert option_types_for("short_puts") == ("p",) and option_types_for("short_call_condor") == ("c",)
    for both in ("iron_condor", "short_strangles", "collar", "covered_call", "a_future_put_and_call_thing"):
        assert option_types_for(both) is None


def test_empty_weekdays_and_split_metrics(chain_home):
    pytest.importorskip("optopsy")
    with pytest.raises(runner.RunError, match="entry_weekdays"):
        runner.run_spec(chain_home, {**SPEC, "params": {**SPEC["params"], "entry_weekdays": []}})
    with pytest.raises(runner.RunError, match="oos_start"):
        runner.run_spec(chain_home, {**SPEC, "oos_start": "2020-01-01"})
    run = runner.run_spec(chain_home, {**SPEC, "oos_start": "2021-04-01"})
    m = run["metrics"]
    assert m["equity_basis"] == "closed_trades"
    assert m["in_sample"]["end"] < "2021-04-01" <= m["out_of_sample"]["start"]
    assert m["in_sample"]["trades"] + m["out_of_sample"]["trades"] == m["trades"]
    assert "| metric | in-sample | out-of-sample |" in runner.format_run(run)
    plain = runner.run_spec(chain_home, SPEC)
    assert plain["run_id"] != run["run_id"] and any("in-sample only" in n for n in plain["notes"])


def test_compare_warns_when_equity_bases_differ():
    a = {"run_id": "a" * 12, "engine": "options", "spec": {"name": "a", "params": {}},
         "metrics": {"sharpe": 2.0, "equity_basis": "closed_trades"}}
    b = {"run_id": "b" * 12, "engine": "qlib", "spec": {"name": "b", "params": {}},
         "metrics": {"sharpe": 1.0, "equity_basis": "daily"}}
    out = runner.format_compare([a, b])
    assert "Not like for like" in out and "Different engines" in out


def test_bad_quotes_dropped_and_cache_not_shared(chain_home):
    ds = datasets.get(chain_home, "toy")
    conn = sqlite3.connect(ds.path)
    conn.executemany("INSERT INTO chain VALUES (?,?,?,?,?,?,?,?,?)", [
        ("SPX", 3700.0, "P", "2021-02-19", "2021-02-01", 3000.0, 5.0, 4.0, -0.01),   # bid above ask
        ("SPX", 3700.0, "P", "2021-02-19", "2021-02-01", 3005.0, -1.0, 2.0, -0.01),  # negative bid
    ])
    conn.commit()
    conn.close()
    df = datasets.load(ds, start="2021-02-01", end="2021-02-01")
    assert not ((df["bid"] > df["ask"]) & (df["ask"] > 0)).any() and (df["bid"] >= 0).all()
    df["bid"] = -99.0  # a caller mutating its frame must not change the cached one
    again = datasets.load(ds, start="2021-02-01", end="2021-02-01")
    assert (again["bid"] >= 0).all()


def test_metrics_sort_their_input():
    idx = pd.bdate_range("2021-01-01", periods=50)
    eq = pd.Series(range(100, 150), index=idx, dtype=float)
    m1, m2 = metrics.standard(eq), metrics.standard(eq.iloc[::-1])
    assert m1["cagr"] == pytest.approx(m2["cagr"]) and m2["total_return"] > 0


def test_qlib_markets_benchmark_and_fast_fingerprint(tmp_path):
    from sophie_code.quant import setup

    home = _home(tmp_path)
    days = pd.bdate_range("2020-01-01", periods=40)
    stocks = pd.concat([pd.DataFrame({"date": days, "symbol": s, "close": 10.0}) for s in ("AAA", "BBB", "CCC")])
    bench = pd.DataFrame({"date": days, "symbol": "SPY", "close": 300.0})
    stocks.to_parquet(tmp_path / "s.parquet", index=False)
    bench.to_parquet(tmp_path / "b.parquet", index=False)
    datasets.add(home, "stocks", str(tmp_path / "s.parquet"), "bars")
    datasets.add(home, "bench", str(tmp_path / "b.parquet"), "bars")
    ds, meta = setup.build_qlib_data(home, "stocks", benchmark="bench", markets={
        "pair": ["AAA", "BBB"], "pit": [["AAA", "2020-01-10", "2020-01-31"], ["CCC", "2020-02-03", None]]})
    root = Path(ds.path)
    assert meta["symbols"] == 4 and (root / "features" / "spy").is_dir()
    assert meta["markets"] == {"all": 4, "pair": 2, "pit": 2}
    pit = (root / "instruments" / "pit.txt").read_text().splitlines()
    assert pit[0] == "AAA\t2020-01-10\t2020-01-31" and pit[1].startswith("CCC\t2020-02-03")
    fp = ds.fingerprint()
    assert fp.startswith("qlib:") and "features=" in fp
    with pytest.raises(datasets.DatasetError, match="ZZZ"):
        setup.build_qlib_data(home, "stocks", name="x", markets={"bad": ["ZZZ"]})
    eng = QlibEngine(_home(tmp_path, qlib_python=__import__("sys").executable))
    spec = Spec.parse({"engine": "qlib", "data": ds.name, "start": "2020-02-10", "end": "2020-02-25",
                       "params": {"benchmark": "SPY", "market": "pair", "topk": 1, "n_drop": 1, "region": "jp",
                                  "segments": {"train": ["2020-01-01", "2020-01-20"], "valid": ["2020-01-24", "2020-02-05"]}}})
    errors, _ = eng.check(spec, ds)
    assert any("region" in e for e in errors)


def test_engine_registry_and_isolated_worker_protocol(tmp_path):
    import sys

    from sophie_code.quant import engines
    from sophie_code.quant.engines.isolated import IsolatedEngine

    worker = tmp_path / "w.py"
    worker.write_text("import json, sys, pathlib\n"
                      "job = json.loads(pathlib.Path(sys.argv[1]).read_text())\n"
                      "if job.get('fail'): raise SystemExit('boom')\n"
                      "pathlib.Path(job['workdir'], 'out.txt').write_text(str(job['x'] * 2))\n"
                      "print('SOPHIE_WORKER_DONE')\n")

    @engines.register
    class Echo(IsolatedEngine):
        name, role, summary = "echo_test", "table", "test engine"
        python = Path(sys.executable)

    Echo.worker = worker
    try:
        eng = engines.get("echo_test")
        assert eng.available()[0] and eng.package_version("no_such_dist") == "unknown"
        eng.run_worker({"x": 21}, tmp_path, timeout=60)
        assert (tmp_path / "out.txt").read_text() == "42"
        with pytest.raises(RuntimeError, match="boom"):
            eng.run_worker({"fail": True}, tmp_path, timeout=60)
    finally:
        engines._REGISTRY.pop("echo_test", None)
    with pytest.raises(ValueError):
        engines.register(type("Bad", (engines.Engine,), {"name": "bad", "equity_basis": "weekly"}))


# ---- migration features: series role, spot join, entry filters (v0.16) ---------------------------

def test_series_spot_join_and_entry_filter(tmp_path):
    pytest.importorskip("optopsy")
    home = _home(tmp_path)
    db = _chain_sqlite(tmp_path / "chain.sqlite")
    conn = sqlite3.connect(db)  # a copy of the chain without its price column, like the unified archive
    conn.execute("CREATE TABLE bare AS SELECT underlying_symbol, type, expiration, biz_date, strike, bid, ask, delta FROM chain")
    conn.commit()
    conn.close()
    days = pd.bdate_range("2021-01-04", "2021-06-30")
    feats = pd.DataFrame({"dt": days, "spx": [3700 + 2.0 * i for i in range(len(days))],
                          "signal": [i % 3 == 0 for i in range(len(days))]})
    feats.to_parquet(tmp_path / "f.parquet", index=False)
    datasets.add(home, "feats", str(tmp_path / "f.parquet"), "series", columns={"date": "dt"})
    f = datasets.load(datasets.get(home, "feats"))
    assert list(f.columns) == ["date", "spx", "signal"] and str(f["date"].dtype) == "datetime64[ns]"
    with pytest.raises(datasets.DatasetError, match="no column"):
        datasets.add(home, "bad", str(db), "option_chain", table="bare",
                     columns={"quote_date": "biz_date", "option_type": "type"}, spot={"dataset": "feats", "column": "nope"})
    datasets.add(home, "bare", str(db), "option_chain", table="bare",
                  columns={"quote_date": "biz_date", "option_type": "type"}, spot={"dataset": "feats", "column": "spx"})
    chain = datasets.load(datasets.get(home, "bare"), start="2021-02-01", end="2021-02-05", home=home)
    assert (chain["underlying_price"] == chain["quote_date"].map(dict(zip(f["date"], f["spx"])))).all()

    spec = {**SPEC, "data": "bare", "params": {**SPEC["params"], "features": "feats", "entry_filter": "signal"}}
    run = runner.run_spec(home, spec)
    entries = set(RunStore(home).trades(run["run_id"])["entry_date"])
    allowed = set(f.loc[f["signal"], "date"])
    assert entries and entries <= allowed and any("entries limited" in n for n in run["notes"])
    with pytest.raises(runner.RunError, match="needs features"):
        runner.run_spec(home, {**SPEC, "data": "bare", "params": {**SPEC["params"], "entry_filter": "signal"}})
    with pytest.raises(runner.RunError, match="entry_filter"):
        runner.run_spec(home, {**spec, "params": {**spec["params"], "entry_filter": "no_such_col > 1"}})


def test_parallel_dataset_calls_do_not_share_a_duckdb_connection(tmp_path):
    """Two tools in one model step (e.g. two dataset_add) run in parallel threads; DuckDB's module-wide
    connection refuses a second caller ("connection is busy"), so every call opens its own."""
    import concurrent.futures

    home = _home(tmp_path)
    paths = []
    for i in range(6):
        f = tmp_path / f"s{i}.parquet"
        pd.DataFrame({"date": pd.bdate_range("2020-01-01", periods=2000), "close": range(2000)}).to_parquet(f)
        paths.append(f)

    def add(i):
        ds, _ = datasets.add(home, f"s{i}", str(paths[i]), "series")
        return len(datasets.load(ds)), datasets.describe(ds)["rows"]

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(add, range(6)))
    assert results == [(2000, 2000)] * 6 and len(datasets.list_datasets(home)) == 6


def test_qlib_build_point_in_time_fundamentals_sectors_and_membership(tmp_path):
    from sophie_code.quant import setup
    import numpy as np

    from sophie_code.quant.tools import format_qlib_build

    home = _home(tmp_path)
    days = pd.bdate_range("2020-01-01", periods=30)  # 2020-01-01 .. 2020-02-11
    bars = pd.concat([pd.DataFrame({"date": days, "symbol": s, "close": 10.0, "sector": sec})
                      for s, sec in (("AAA", "Tech"), ("BBB", "Energy"))])
    bars.to_parquet(tmp_path / "bars.parquet", index=False)
    fund = pd.DataFrame([
        # filed before the bars start: known from the first day
        {"symbol": "AAA", "field": "bm", "value": 0.5, "available": "2019-12-15", "period_end": "2019-09-30"},
        # filed on a Saturday: usable from Monday 2020-01-06
        {"symbol": "AAA", "field": "bm", "value": 0.7, "available": "2020-01-04", "period_end": "2019-12-31"},
        # two values known the same day: the last row wins
        {"symbol": "BBB", "field": "roe", "value": 0.1, "available": "2020-01-08", "period_end": "2019-12-31"},
        {"symbol": "BBB", "field": "roe", "value": 0.2, "available": "2020-01-08", "period_end": "2019-12-31"},
        # after the data ends: never used
        {"symbol": "BBB", "field": "bm", "value": 9.0, "available": "2021-01-01", "period_end": "2020-12-31"},
    ])
    fund.to_parquet(tmp_path / "fund.parquet", index=False)
    mem = pd.DataFrame([
        {"symbol": "AAA", "start": "2020-01-01", "end": None, "index": "SP500"},
        {"symbol": "BBB", "start": "2020-01-10", "end": "2020-01-31", "index": "SP500"},
        {"symbol": "GONE", "start": "2020-01-01", "end": "2020-01-20", "index": "SP500"},  # delisted, no prices
    ])
    mem.to_parquet(tmp_path / "mem.parquet", index=False)
    datasets.add(home, "bars", str(tmp_path / "bars.parquet"), "bars")
    datasets.add(home, "fund", str(tmp_path / "fund.parquet"), "fundamentals")
    datasets.add(home, "mem", str(tmp_path / "mem.parquet"), "membership")

    ds, meta = setup.build_qlib_data(home, "bars", fundamentals="fund", membership="mem")
    root = Path(ds.path)
    assert meta["markets"] == {"all": 2, "sp500": 2} and meta["missing"] == {"sp500": 1}
    assert meta["sectors"] == {"1": "Energy", "2": "Tech"} and meta["fundamentals"] == {"bm": 1, "roe": 1}
    assert {"sector", "bm", "roe"} <= set(meta["fields"])
    assert (root / "instruments" / "sp500.txt").read_text().splitlines()[1] == "BBB\t2020-01-10\t2020-01-31"
    _, bm = qlib_data.read_bin(root / "features" / "aaa" / "bm.day.bin")
    assert bm[0] == pytest.approx(0.5) and bm[2] == pytest.approx(0.5)  # Jan 1-3
    assert bm[3] == pytest.approx(0.7) and bm[-1] == pytest.approx(0.7)  # from Mon Jan 6
    _, roe = qlib_data.read_bin(root / "features" / "bbb" / "roe.day.bin")
    assert np.isnan(roe[:5]).all() and roe[5] == pytest.approx(0.2)  # Jan 8 is the 6th day
    assert not (root / "features" / "bbb" / "bm.day.bin").exists()
    _, sec = qlib_data.read_bin(root / "features" / "bbb" / "sector.day.bin")
    assert set(sec) == {1.0}
    reply = format_qlib_build(ds, meta)
    assert "sp500 1" in reply and "$bm (1 symbols)" in reply and "Next:" in reply

    # a stale filing stops after max_age trading days
    out = tmp_path / "short_age"
    m2 = qlib_data.build(bars, out, fundamentals=datasets.load(datasets.get(home, "fund")), max_age=3)
    _, bm2 = qlib_data.read_bin(out / "features" / "aaa" / "bm.day.bin")
    assert bm2[6] == pytest.approx(0.7) and np.isnan(bm2[7]) and m2["max_age"] == 3
    # a field name that would overwrite a price field is refused
    bad = fund.assign(field="close")
    with pytest.raises(ValueError, match="close"):
        qlib_data.build(bars, tmp_path / "bad", fundamentals=bad)
    # a strict market still refuses an unknown member
    with pytest.raises(datasets.DatasetError, match="ZZZ"):
        setup.build_qlib_data(home, "bars", name="y", markets={"x": ["ZZZ"]})


def test_every_engine_guide_renders(tmp_path):
    """backtest_guide(engine) for every registered engine: a guide built with str.format breaks on a literal {} in
    its text (options, v0.28.17: "unfiltered `{}` variant"), and the model is left without the spec it needs."""
    from sophie_code.quant import engines

    home = QuantHome.from_settings(Settings(home=tmp_path / "home", entry_point_plugins=False, plugins=()))
    for name, eng in engines.all_engines(home).items():
        text = eng.guide()
        assert isinstance(text, str) and len(text) > 100, name
    assert "unfiltered `{}` variant" in engines.get("options", home).guide()
