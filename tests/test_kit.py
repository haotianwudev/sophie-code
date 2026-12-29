"""The plugin kit (v0.28.0): the pieces research plugins share instead of copying (docs/plans/plugin-kit.md)."""

from __future__ import annotations

import pytest

from sophie_code.config import Settings


def test_atomic_write_text_bytes_and_no_temp_left(tmp_path):
    from sophie_code.core.files import atomic_write

    f = atomic_write(tmp_path / "a" / "b.txt", "one\ntwo\n")
    assert f.read_bytes() == b"one\ntwo\n"  # newlines as given, on every platform
    atomic_write(f, b"\x00\x01")
    assert f.read_bytes() == b"\x00\x01" and [p.name for p in f.parent.iterdir()] == ["b.txt"]


def test_needs_require_api_and_the_loader_reports_an_old_kit(settings, workspace, monkeypatch):
    import sophie_code
    from sophie_code.extensions import plugins

    assert plugins.needs("json", "os") and not plugins.needs("json", "no_such_module_xyz")
    assert sophie_code.PLUGIN_API == plugins.PLUGIN_API >= 1
    plugins.require_api(1, "x")
    with pytest.raises(plugins.PluginError, match="needs SOPHIE's plugin kit 99"):
        plugins.require_api(99, "x")

    def too_new(ctx):
        plugins.require_api(99, "future-plugin")

    real = plugins._load_spec
    monkeypatch.setattr(plugins, "_load_spec", lambda spec: too_new if spec == "fake:load" else real(spec))
    found, errors = plugins.load_plugins(plugins.PluginContext(settings, None, workspace), extra=("fake:load",))
    assert any("future-plugin needs SOPHIE's plugin kit 99" in e for e in errors)


def test_list_command_numbers_cards_actions_and_all():
    from sophie_code.extensions.plugins import list_command

    class App:
        pick_command = None

        def __init__(self):
            self.out = []

        def plain(self, t):
            self.out.append(t)

        info = markdown = plain

    rows = [(f"k{i}", f"row {i}") for i in range(20)]
    cmd = list_command("/things", "[n | all]", "things", rows=lambda arg: [r for r in rows if arg in r[1]],
                       card=lambda k: f"card {k}", hint="type a number", default_rows=5,
                       actions={"status": lambda app: app.info("status!")})
    app = App()
    cmd.run(app, "")
    assert app.things_listing == ["k0", "k1", "k2", "k3", "k4"] and app.pick_command == "/things"
    assert "15 more: /things all" in app.out[-1] and app.out[-1].count("row") == 5
    cmd.run(app, "3")
    assert app.out[-1] == "card k2"  # the row that was shown as 3
    cmd.run(app, "all")
    assert len(app.things_listing) == 20
    cmd.run(app, "status")
    assert app.out[-1] == "status!"
    cmd.run(app, "nothing-matches")
    assert app.out[-1] == "nothing to list" and app.pick_command is None


def test_filter_dates_and_check_filter(tmp_path):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("duckdb")
    from sophie_code.quant import datasets
    from sophie_code.quant.engines.options import check_filter, filter_dates
    from sophie_code.quant.home import QuantHome

    home = QuantHome.from_settings(Settings(home=tmp_path / "home", entry_point_plugins=False, plugins=(),
                                            quant_data_dir=str(tmp_path / "big")))
    days = pd.bdate_range("2021-01-04", "2021-03-31")
    pd.DataFrame({"date": days, "x": range(len(days))}).to_parquet(tmp_path / "f.parquet", index=False)
    datasets.add(home, "feats", str(tmp_path / "f.parquet"), "series")
    pd.DataFrame({"date": days, "symbol": "A", "close": 1.0}).to_parquet(tmp_path / "b.parquet", index=False)
    datasets.add(home, "bars", str(tmp_path / "b.parquet"), "bars")
    got = filter_dates(home, "FEATS", "x < 3", "2021-01-01", "2021-12-31")
    assert sorted(got) == list(days[:3])
    assert check_filter(home, {}) == []
    assert "needs features" in check_filter(home, {"entry_filter": "x < 3"})[0]
    # features alone: allowed (a study's base sets it for every variant), but it must name a series dataset
    assert check_filter(home, {"features": "feats"}) == []
    assert check_filter(home, {"features": "featz"})  # a typo is still caught
    assert "series dataset" in check_filter(home, {"features": "bars"})[0]
    assert "series dataset" in check_filter(home, {"entry_filter": "x < 3", "features": "bars"})[0]
    assert "entry_filter" in check_filter(home, {"entry_filter": "nope > 1", "features": "feats"})[0]
    assert "matched no dates" in check_filter(home, {"entry_filter": "x > 1e9", "features": "feats"})[0]
    assert check_filter(home, {"entry_filter": "x > 5", "features": "feats"}, "2021-01-01", "2021-03-31") == []


def test_walkforward_windows_and_stitching_with_and_without_trades(tmp_path):
    pd = pytest.importorskip("pandas")
    from sophie_code.quant import walkforward

    assert walkforward.windows("2016-01-01", "2020-06-30", 3, 1) == [
        ("2016-01-01", "2019-01-01", "2019-12-31"), ("2017-01-01", "2020-01-01", "2020-06-30")]
    assert walkforward.windows("2016-01-01", "2019-02-15", 3, 1) == []  # a stub under MIN_TEST_DAYS is dropped

    eq = {}

    class Store:
        def trades(self, rid):
            return None if rid == "eq" else pd.DataFrame({"entry_date": ["2019-03-01", "2018-06-01"], "pnl": [5.0, 99.0]})

        def equity(self, rid):
            idx = pd.bdate_range("2018-01-01", "2020-12-31")
            return pd.Series([100.0 * 1.001 ** i for i in range(len(idx))], index=idx, name="equity")

    def sweep(home, spec, grid, oos_start, objective, study_name, project):
        eq["objective"] = objective
        return {"best_params": {"a": 1}, "dsr": 0.5, "final_run": {"run_id": spec["name"],
                "metrics": {"in_sample": {"sharpe": 1.0}, "out_of_sample": {"sharpe": 0.4, "trades": 1}}}}

    for rid in ("tr", "eq"):
        res = walkforward.walk_forward(None, {"name": rid, "start": "2016-01-01", "end": "2019-12-31"}, {"a": [1, 2]},
                                       3, 1, objective="calmar", sweep=sweep, store=Store())
        assert eq["objective"] == "calmar" and len(res["windows"]) == 1
        assert res["oos"]["days"] > 200 and res["oos"]["total_return"] > 0  # daily returns stitched for every engine
        assert res["oos"]["trades"] == (1 if rid == "tr" else 0)  # only the trade that entered in the test year
    assert res["stable"]["mean_is_minus_oos_sharpe"] == pytest.approx(0.6)


def test_study_walk_forward_on_a_named_variant(tmp_path):
    from sophie_code.quant.study import Study

    st = Study.create(tmp_path, "wf-test", "Short puts earn the variance premium when vol is rich.",
                      {"engine": "options", "data": "d", "start": "2016-01-01", "end": "2022-12-31"},
                      {"a": {}, "b": {"params": {"x": 2}}}, [{"metric": "sharpe", "op": ">", "value": 0}],
                      "2022-01-01", grid={"x": [1, 2]})
    seen = {}

    def walk(spec, grid, a, b):
        seen.update(spec)
        return {"windows": [{}], "oos": {"trades": 3}, "stable": {}, "oos_trades": None}

    st.run_walk_forward(walk, 3, 1, variant="b")
    assert seen["params"]["x"] == 2 and seen["end"] == "2021-12-31"
    assert st.data["runs"]["walk_forward"]["variant"] == "b" and "oos_trades" not in st.data["runs"]["walk_forward"]


def test_shared_tab_header_nav_and_common_js():
    from sophie_code.extensions.viewer import COMMON_JS, ViewerTab, nav_with_tabs, tab_html

    tabs = [ViewerTab("Papers", "/papers", lambda: "", "/api/papers", None, shared_header=True),
            ViewerTab("Options", "/options", lambda: "", "/api/options", None)]
    page = nav_with_tabs(tab_html("Papers", '<div class="layout">x</div>', active="/papers"), tabs)
    assert page.count("<header>") == 1 and page.count("<body>") == 1 and page.rstrip().endswith("</html>")
    assert '<a class="active" href="/papers">Papers</a><a href="/options">Options</a></nav>' in page
    assert 'id="wikiTab"' in page and "__HAS_" not in page and 'id="themeBtn"' in page
    old = tab_html("Old", "<body><header>mine</header></body></html>")  # a tab that brings its own header
    assert old.count("<header>") == 1 and "mine" in old
    assert "function mdRender(" in COMMON_JS and "function stageStrip(" in COMMON_JS and "/runs?id=$1" in COMMON_JS


def test_bundle_includes_study_records(tmp_path):
    from sophie_code.projects import bundle
    from sophie_code.projects.store import ProjectStore

    home = tmp_path / "home"
    store = ProjectStore(home)
    p = store.create("Opt study", str(tmp_path))
    rec = store.dir(p.slug) / "strategies" / "vrp-test" / "STRATEGY.md"
    rec.parent.mkdir(parents=True)
    rec.write_text("# vrp-test\n\n## Verdict\nrejected\n", encoding="utf-8")
    path, stats = bundle.build_bundle(home, p.slug)
    text = path.read_text(encoding="utf-8")
    assert stats["study_records"] == 1 and "## Study Records (1)" in text and "### Study: vrp-test" in text
    assert "#### Verdict" in text  # the record's headings sit under the bundle's


def test_plugin_tabs_load_when_the_viewer_runs_as_a_script_and_failures_are_kept(monkeypatch):
    """`python -m sophie_code.extensions.viewer` loads the file twice (as __main__ and as the module); plugins build
    the module's ViewerTab, so the check must use that class, or every plugin tab silently vanishes."""
    import importlib.metadata
    import importlib.util

    from sophie_code.extensions import viewer

    class EP:
        def __init__(self, name, fn):
            self.name, self.fn = name, fn

        def load(self):
            return self.fn

    def good():
        return viewer.ViewerTab("Good", "/good", lambda: "", "/api/good", None, shared_header=True)

    def broken():
        raise RuntimeError("no data")

    monkeypatch.setattr(importlib.metadata, "entry_points",
                        lambda group=None: [EP("good", good), EP("broken", broken), EP("odd", lambda: 42)])
    spec = importlib.util.spec_from_file_location("viewer_as_main", viewer.__file__)
    as_main = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(__import__("sys").modules, "viewer_as_main", as_main)
    spec.loader.exec_module(as_main)   # a second copy of the module, like __main__ under -m
    assert as_main.ViewerTab is not viewer.ViewerTab
    tabs = as_main.viewer_tabs()
    assert [t.path for t in tabs] == ["/good"]
    assert as_main.TAB_ERRORS == ["broken: RuntimeError: no data", "odd: returned int, not a ViewerTab"]


def test_engine_loading_retries_after_a_failure_and_the_guide_says_why(tmp_path, monkeypatch):
    """SOPHIE's proposal 20261225-160330: backtest_guide listed no engines at all. A failed first load used to leave
    the registry empty for the whole process; now it is recorded, reported and retried."""
    import importlib

    from sophie_code.quant import engines
    from sophie_code.quant import tools as qtools
    from sophie_code.quant.home import QuantHome

    monkeypatch.setattr(engines, "_REGISTRY", {})
    monkeypatch.setattr(engines, "_loaded", False)
    monkeypatch.setattr(engines, "_tried", float("-inf"))
    monkeypatch.setattr(engines, "RETRY_SECONDS", 0.0)
    real = importlib.import_module

    def broken(name, *a, **k):
        if name in engines.BUILTIN:
            raise ImportError("half-replaced package")
        return real(name, *a, **k)

    monkeypatch.setattr(engines.importlib, "import_module", broken)
    home = QuantHome.from_settings(Settings(home=tmp_path / "home", entry_point_plugins=False, plugins=(),
                                            quant_data_dir=str(tmp_path / "big")))
    guide = next(t for t in qtools.make_tools(home) if t.name == "backtest_guide")
    for m in engines.BUILTIN:  # make the built-in modules register again on import
        import sys
        sys.modules.pop(m, None)
    text = guide.invoke({"engine": "nope"})
    assert "No engine 'nope'" in text and "half-replaced package" in text and not engines._loaded
    monkeypatch.setattr(engines.importlib, "import_module", real)
    text = guide.invoke({"engine": ""})
    assert "`options`" in text and engines._loaded and not engines.LOAD_ERRORS


def test_engine_load_waits_for_a_load_in_progress(monkeypatch):
    """Parallel tool calls: while one thread is loading, another waits for it instead of seeing a half-filled
    registry (SOPHIE's proposal: backtest_guide said "no engine 'options'" when called three at a time)."""
    import importlib
    import threading
    import time

    from sophie_code.quant import engines

    monkeypatch.setattr(engines, "_REGISTRY", {})
    monkeypatch.setattr(engines, "_loaded", False)
    monkeypatch.setattr(engines, "_tried", float("-inf"))
    real = importlib.import_module

    class Slow(engines.Engine):
        name, role, equity_basis = "slow_engine", "series", "daily"

    def slow_import(name, *a, **k):
        if name in engines.BUILTIN:
            time.sleep(0.2)                       # a slow import: the other threads arrive meanwhile
            engines.register(Slow)
            return None
        return real(name, *a, **k)

    monkeypatch.setattr(engines.importlib, "import_module", slow_import)
    monkeypatch.setattr("importlib.metadata.entry_points", lambda group=None: [])
    seen = []
    threads = [threading.Thread(target=lambda: seen.append(set(engines.engine_classes()))) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(seen) == 4 and all("slow_engine" in s for s in seen) and engines._loaded


def test_a_research_project_loads_only_its_areas_tools(settings, workspace):
    from sophie_code.extensions.plugins import Plugin, fit, left_out_prompt
    from sophie_code.projects.store import ProjectStore

    store = ProjectStore(settings.home)
    store.create("spx", folder=workspace)
    ps = [Plugin("wiki", tools=[1]), Plugin("options", tools=[1, 2], prompt="o", kinds=("options",), commands=["/options"]),
          Plugin("factor", tools=[3], prompt="f", ask_before=["x"], kinds=("factors",), commands=["/factor"])]
    names = lambda s=settings.with_(project="spx"): [p.name for p in fit(ps, s) if p.tools]  # noqa: E731
    assert fit(ps, settings) is ps and names() == ["wiki", "options", "factor"]  # no project; a project without an area
    store.update("spx", kind="macro")
    assert len(names()) == 3  # an area no plugin is for
    store.update("spx", kind="options")
    assert names() == ["wiki", "options"]
    out = fit(ps, settings.with_(project="spx"))
    assert out[2].left_out and out[2].commands == ["/factor"] and not out[2].prompt and not out[2].ask_before
    assert "factor" in left_out_prompt(out) and "/project tools" in left_out_prompt(out) and ps[2].tools == [3]
    store.update("spx", tools=["factor"])
    assert len(names()) == 3
    store.update("spx", tools=["all"])
    assert len(names()) == 3


def test_project_tools_command(settings, workspace):
    from types import SimpleNamespace

    from sophie_code.core.command_bridge import access
    from sophie_code.extensions.plugins import Plugin
    from sophie_code.projects.store import ProjectStore
    from sophie_code.ui.commands import _project_tools

    store = ProjectStore(settings.home)
    store.create("spx", folder=workspace)
    ps = [Plugin("options", tools=[1], kinds=("options",)), Plugin("factor", kinds=("factors",), left_out=True)]
    said = []
    app = SimpleNamespace(agent=SimpleNamespace(plugins=ps), info=lambda t, *a: said.append(t), markdown=said.append,
                          rebuild=lambda **k: said.append(k["said"]))
    run = lambda *names: (_project_tools(app, store, store.get("spx"), list(names)), store.get("spx").tools)[1]  # noqa: E731
    assert run() == [] and "options 1" in said[-1] and "factor" in said[-1]
    assert run("nope") == [] and "factor" in said[-1]
    assert run("factor") == ["factor"] and run("all") == ["all"] and run("auto") == []
    assert access("/project", "tools")[0] == "read" and access("/project", "tools factor")[0] == "after"
