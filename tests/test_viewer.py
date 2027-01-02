"""Offline tests for the unified `/viewer` (Wiki + read-only SQLite explorer)."""

import asyncio
import http.client
import json
import re
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent
from sophie_code.extensions import viewer, wiki
from sophie_code.ui.app import SophieApp
from sophie_code.ui.commands import COMMANDS

from .conftest import scripted


def _seed_db(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(path)) as conn:
        conn.execute("CREATE TABLE quotes (dt TEXT, sym TEXT, close REAL)")
        conn.executemany(
            "INSERT INTO quotes VALUES (?, ?, ?)",
            [("2026-01-02", "SPY", 500.0), ("2026-01-03", "SPY", 502.5), ("2026-01-04", "QQQ", 420.0)],
        )
        conn.commit()
    return path


def _seed_wiki(root: Path) -> wiki.WikiStore:
    (root / "wiki" / "core").mkdir(parents=True, exist_ok=True)
    (root / "wiki" / "core" / "kelly.md").write_text(
        "---\ntitle: \"Kelly Criterion\"\nfield: core\ntype: concept\ndate: 2026-12-23\n---\n\nSizing rule.\n",
        encoding="utf-8",
    )
    store = wiki.WikiStore(root)
    store.write_index()
    return store


def _get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def _post_json(url: str, body: dict) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_unified_viewer_serves_wiki_and_sqlite_safely(tmp_path):
    home = tmp_path / "home"
    cwd = tmp_path / "ws"
    cwd.mkdir()
    _seed_db(home / "threads.sqlite")
    db_path = _seed_db(cwd / "data" / "market.sqlite")
    store = _seed_wiki(cwd)

    server = viewer.UnifiedViewerServer(home=home, cwd=cwd, store=store, port=0).start()
    try:
        # Both HTML pages load (2-level nav: Research | Library | Lab)
        code, wiki_html = _get(f"{server.url}/")
        assert code == 200 and "SOPHIE Wiki Viewer" in wiki_html
        assert 'data-active-group="library"' in wiki_html and 'data-group="lab"' in wiki_html
        assert 'data-group="research"' in wiki_html and '<nav class="subtabs"' in wiki_html
        code, sql_html = _get(f"{server.url}/sqlite")
        assert code == 200 and "SOPHIE Viewer" in sql_html and "read-only" in sql_html

        # Wiki API still works
        code, raw = _get(f"{server.url}/api/meta")
        assert code == 200 and json.loads(raw)["total_pages"] == 1

        # SQLite discovery finds both home and workspace DBs
        code, raw = _get(f"{server.url}/api/sqlite/dbs")
        dbs = json.loads(raw)["dbs"]
        assert code == 200 and len(dbs) >= 2
        market = next(d for d in dbs if d["path"] == str(db_path.resolve()))
        did = market["id"]

        # Unknown DB id is refused
        assert _get(f"{server.url}/api/sqlite/schema?db=does-not-exist")[0] == 404

        # Schema & paginated rows
        code, raw = _get(f"{server.url}/api/sqlite/schema?db={did}")
        schema = json.loads(raw)
        assert code == 200 and schema["objects"][0]["name"] == "quotes"
        assert schema["objects"][0]["approx_rows"] == 3

        code, raw = _get(f"{server.url}/api/sqlite/rows?db={did}&table=quotes&limit=2&offset=0")
        page = json.loads(raw)
        assert code == 200 and len(page["rows"]) == 2 and page["more"] is True

        # Read-only SQL works; writes are rejected
        code, res = _post_json(f"{server.url}/api/sqlite/query", {"db": did, "sql": "SELECT sym, COUNT(*) AS n FROM quotes GROUP BY sym"})
        assert code == 200 and res["count"] == 2

        code, res = _post_json(f"{server.url}/api/sqlite/query", {"db": did, "sql": "DELETE FROM quotes"})
        assert code == 400 and "read-only" in res["error"]

        # DNS rebinding guard
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
        conn.request("GET", "/api/sqlite/dbs", headers={"Host": "evil.example.com"})
        assert conn.getresponse().status == 403
        conn.close()

        # Interactive push from SOPHIE -> /api/sqlite/state
        assert json.loads(_get(f"{server.url}/api/sqlite/state?since=0")[1])["changed"] is False
        pushed = server.push_sql(db_path, sql="SELECT sym, close FROM quotes WHERE sym='SPY'", note="SPY quotes")
        assert pushed["seq"] == 1 and pushed["result"]["count"] == 2
        st = json.loads(_get(f"{server.url}/api/sqlite/state?since=0")[1])
        assert st["changed"] is True and st["note"] == "SPY quotes" and st["result"]["count"] == 2
        assert json.loads(_get(f"{server.url}/api/sqlite/state?since=1")[1])["changed"] is False
    finally:
        server.stop()


def test_slash_viewer_replaces_wiki_viewer(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(viewer.webbrowser, "open", lambda url: opened.append(url) or True)
    home = tmp_path / "home"
    cwd = tmp_path / "ws"
    cwd.mkdir()
    db_path = _seed_db(tmp_path / "external.sqlite")

    class FakeSettings:
        def __init__(self):
            self.home = home
            self.wiki_dir = None

    class FakeAgent:
        def __init__(self):
            self.settings = FakeSettings()
            self.cwd = cwd

    class FakeApp:
        def __init__(self):
            self.agent = FakeAgent()
            self.msgs = []

        def markdown(self, text):
            self.msgs.append(("md", text))

        def info(self, text):
            self.msgs.append(("info", text))

    app = FakeApp()
    cmd = COMMANDS["/viewer"]
    try:
        cmd.run(app, f"sql {db_path}")
        assert opened and "/sqlite?db=" in opened[-1]
        assert app.msgs and "SOPHIE Viewer started" in app.msgs[-1][1]
        # a plugin tab by name: /viewer <tab> opens its page (any query after it is passed on)
        tab = viewer.ViewerTab(name="Gadgets", path="/gadgets", body=lambda: "<main>g</main>", api_prefix="/api/gadgets",
                               api=lambda *a: (200, {}), shared_header=True)
        monkeypatch.setattr(viewer, "viewer_tabs", lambda home=None: [tab])
        cmd.run(app, "gadgets id=x/y")
        assert opened[-1].endswith("/gadgets?id=x/y")
        cmd.run(app, "nonsense")
        assert "gadgets" in app.msgs[-1][1]  # the usage lists the installed plugin tabs
        cmd.run(app, "off")
        assert app.msgs[-1] == ("info", "viewer stopped")
        cmd.run(app, "stop")  # stop and close still work, and say so when nothing is running
        assert app.msgs[-1] == ("info", "viewer is not running")
    finally:
        viewer.stop_viewer(cwd)


def _post_raw(port: int, body: bytes, headers: dict) -> int:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("POST", "/api/sqlite/query", body=body, headers={"Host": f"127.0.0.1:{port}", **headers})
    code = conn.getresponse().status
    conn.close()
    return code


def test_cross_site_posts_and_non_finite_values(tmp_path):
    cwd = tmp_path / "ws"
    db = _seed_db(cwd / "m.sqlite")
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO quotes VALUES ('2026-01-05', 'INF', 9e999)")
    server = viewer.UnifiedViewerServer(home=tmp_path / "home", cwd=cwd, port=0).start()
    try:
        did = json.loads(_get(f"{server.url}/api/sqlite/dbs")[1])["dbs"][0]["id"]
        body = json.dumps({"db": did, "sql": "SELECT * FROM quotes"}).encode()
        # a cross-site "simple" POST (no preflight) and a foreign Origin are refused before running
        assert _post_raw(server.port, body, {"Content-Type": "text/plain"}) == 403
        assert _post_raw(server.port, body, {"Content-Type": "application/json", "Origin": "https://evil.example"}) == 403
        assert _post_raw(server.port, body, {"Content-Type": "application/json", "Origin": server.url}) == 200
        code, res = _post_json(f"{server.url}/api/sqlite/query", {"db": did, "sql": "SELECT close FROM quotes WHERE sym='INF'"})
        assert code == 200 and res["rows"] == [["inf"]]  # valid JSON, not a bare Infinity
    finally:
        server.stop()


def test_runs_tab_lists_and_shows_quant_runs(tmp_path):
    import pytest

    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    from sophie_code.quant.home import QuantHome
    from sophie_code.quant.store import RunStore

    home = tmp_path / "home"
    qh = QuantHome(root=home / "quant", data_dir=home, qlib_python=home)
    idx = pd.bdate_range("2021-01-04", periods=900)
    eq = pd.Series([100_000.0 + i for i in range(900)], index=idx)
    trades = pd.DataFrame({"entry_date": idx[:3], "exit_date": idx[3:6], "description": ["p 3500"] * 3,
                           "exit_type": ["take_profit"] * 3, "pnl": [10.0, -5.0, float("nan")]})
    metrics = {"sharpe": 1.2, "total_return": 0.009, "trades": 3, "equity_basis": "closed_trades",
               "in_sample": {"sharpe": 1.5}, "out_of_sample": {"sharpe": 0.4}, "start": "2021-01-04"}
    RunStore(qh).save("abcdef123456", {"name": "toy put", "engine": "options", "data": "spx", "params": {},
                                       "oos_start": "2022-06-01"}, metrics, ["only 3 trades"], ["closed-trade"],
                      equity=eq, trades=trades)
    server = viewer.UnifiedViewerServer(home=home, cwd=tmp_path, port=0).start()
    try:
        assert server.has_runs
        code, html = _get(f"{server.url}/runs")
        assert code == 200 and "Backtest runs" in html and "__HAS_" not in html
        runs = json.loads(_get(f"{server.url}/api/runs")[1])["runs"]
        assert runs[0]["id"] == "abcdef123456" and runs[0]["oos"] is True
        run = json.loads(_get(f"{server.url}/api/run?id=abcdef123456")[1])
        assert run["equity_basis"] == "closed_trades" and len(run["equity"]) <= 601
        assert run["equity"][-1][0] == str(idx[-1])[:10]  # downsampling keeps the last point
        assert run["trades"]["total"] == 3 and run["trades"]["rows"][2][-1] == "nan"
        assert _get(f"{server.url}/api/run?id=nope")[0] == 404
        assert _get(f"{server.url}/runs/tearsheet?id=..%2F..%2Fx")[0] == 404
        assert _get(f"{server.url}/runs/tearsheet?id=abcdef123456")[0] == 404  # none built yet
        (home / "quant" / "runs" / "abcdef123456" / "tearsheet.html").write_text("<html>ts</html>")
        assert _get(f"{server.url}/runs/tearsheet?id=abcdef123456") == (200, "<html>ts</html>")
        assert 'href="/runs"' in _get(f"{server.url}/sqlite")[1]
    finally:
        server.stop()


def test_viewer_sql_tool_takes_dataset_names_and_keeps_the_wiki(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(viewer.webbrowser, "open", lambda url: opened.append(url) or True)
    home, cwd, wiki_root = tmp_path / "home", tmp_path / "ws", tmp_path / "wiki"
    cwd.mkdir()
    db = _seed_db(tmp_path / "far" / "chain.sqlite")
    (home / "quant").mkdir(parents=True)
    (home / "quant" / "datasets.json").write_text(json.dumps({"toy": {"path": str(db), "role": "table"}}))
    _seed_wiki(wiki_root)
    tool = viewer.make_viewer_tools(home, cwd, wiki_dir=str(wiki_root))[0]
    try:
        out = tool.invoke({"path": "toy", "sql": "SELECT COUNT(*) FROM quotes"})
        assert "Updated the data viewer" in out and len(opened) == 1  # first push opens the tab
        tool.invoke({"path": "toy", "table": "quotes"})
        assert len(opened) == 1  # later pushes reuse it
        server = viewer._ACTIVE[str(cwd.resolve())]
        assert server.store is not None  # the configured wiki, not only one found in cwd
        assert "error" in tool.invoke({"path": "no_such_thing"})
    finally:
        viewer.stop_viewer(cwd)


def test_project_viewer_command_keeps_the_wiki(tmp_path):
    home, cwd, wiki_root = tmp_path / "home", tmp_path / "ws", tmp_path / "wiki"
    cwd.mkdir()
    _seed_wiki(wiki_root)

    class App:
        def __init__(self):
            settings = type("S", (), {"home": home, "project": None, "wiki_dir": str(wiki_root),
                                      "project_viewer": False})()
            self.agent = type("A", (), {"settings": settings, "cwd": cwd})()
            self.msgs = []

        def markdown(self, t):
            self.msgs.append(t)

        def info(self, t, *a):
            self.msgs.append(t)

    app = App()
    try:
        COMMANDS["/project"].run(app, "viewer")  # explicit: opens even with SOPHIE_PROJECT_VIEWER=0
        assert "Projects in the viewer" in app.msgs[-1]
        assert viewer._ACTIVE[str(cwd.resolve())].store is not None  # the Wiki tab is there
    finally:
        viewer.stop_viewer(cwd)


def test_data_tab_serves_parquet_and_csv_datasets_sandboxed(tmp_path, no_browser):
    import pytest

    pd = pytest.importorskip("pandas")
    pytest.importorskip("duckdb")
    home, cwd = tmp_path / "home", tmp_path / "ws"
    cwd.mkdir()
    # a year-partitioned Parquet dataset, a CSV dataset, and a qlib folder that must not be listed
    for y in (2021, 2022):
        f = tmp_path / "chain" / f"year={y}" / "data.parquet"
        f.parent.mkdir(parents=True)
        pd.DataFrame({"quote_date": [f"{y}-03-01", f"{y}-03-02"], "strike": [4000.0, 4010.0],
                      "bid": [float("nan"), 1.0]}).to_parquet(f)
    csv = tmp_path / "vix.csv"
    csv.write_text("date,vix\n2021-01-04,22.5\n2021-01-05,21.0\n")
    secret = tmp_path / "secret.txt"
    secret.write_text("api key")
    (home / "quant").mkdir(parents=True)
    (home / "quant" / "datasets.json").write_text(json.dumps({
        "chain": {"path": str(tmp_path / "chain"), "role": "option_chain"},
        "vix": {"path": str(csv), "role": "series"},
        "q": {"path": str(tmp_path / "chain"), "role": "qlib"},
    }))
    server = viewer.UnifiedViewerServer(home=home, cwd=cwd, port=0).start()
    try:
        dbs = json.loads(_get(f"{server.url}/api/sqlite/dbs")[1])["dbs"]
        by_name = {d["name"]: d for d in dbs}
        assert set(by_name) == {"chain (option_chain)", "vix (series)"}  # the qlib entry is skipped
        chain, vix = by_name["chain (option_chain)"], by_name["vix (series)"]
        assert chain["kind"] == "parquet" and chain["table"] == "chain" and vix["kind"] == "csv"

        schema = json.loads(_get(f"{server.url}/api/sqlite/schema?db={chain['id']}")[1])
        obj = schema["objects"][0]
        assert obj["name"] == "chain" and obj["approx_rows"] == 4 and "year" in [c["name"] for c in obj["columns"]]
        assert "2021..2022 (2 folders)" in schema["note"]

        page = json.loads(_get(f"{server.url}/api/sqlite/rows?db={chain['id']}&table=chain&limit=3")[1])
        assert len(page["rows"]) == 3 and page["more"] is True
        assert _get(f"{server.url}/api/sqlite/rows?db={chain['id']}&table=other")[0] == 400

        code, res = _post_json(f"{server.url}/api/sqlite/query",
                               {"db": chain["id"], "sql": "SELECT year, COUNT(*) n, MAX(bid) b FROM chain GROUP BY year ORDER BY year"})
        assert code == 200 and res["rows"][0][:2] == [2021, 2]
        code, res = _post_json(f"{server.url}/api/sqlite/query", {"db": vix["id"], "sql": "SELECT AVG(vix) FROM vix"})
        assert code == 200 and res["rows"][0][0] == pytest.approx(21.75)
        # the sandbox: the dataset is readable, nothing else on disk is
        for bad in (f"SELECT * FROM read_text('{secret.as_posix()}')", f"SELECT * FROM read_csv('{secret.as_posix()}')"):
            code, res = _post_json(f"{server.url}/api/sqlite/query", {"db": chain["id"], "sql": bad})
            assert code == 400 and "api key" not in json.dumps(res)
        code, res = _post_json(f"{server.url}/api/sqlite/query", {"db": chain["id"], "sql": "COPY chain TO 'x.csv'"})
        assert code == 400 and "read-only" in res["error"]
        assert "Data</a>" in _get(f"{server.url}/sqlite")[1]
    finally:
        server.stop()


def test_viewer_sql_pushes_a_parquet_dataset(tmp_path, no_browser):
    import pytest

    pd = pytest.importorskip("pandas")
    pytest.importorskip("duckdb")
    home, cwd = tmp_path / "home", tmp_path / "ws"
    cwd.mkdir()
    f = tmp_path / "feats.parquet"
    pd.DataFrame({"date": pd.to_datetime(["2021-01-04", "2021-01-05"]), "vix_rank": [0.2, 0.9]}).to_parquet(f)
    (home / "quant").mkdir(parents=True)
    (home / "quant" / "datasets.json").write_text(json.dumps({"spx_features": {"path": str(f), "role": "series"}}))
    tool = viewer.make_viewer_tools(home, cwd)[0]
    try:
        out = tool.invoke({"path": "spx_features", "sql": "SELECT * FROM spx_features WHERE vix_rank > 0.5"})
        assert "Updated the data viewer" in out and "table `spx_features`" in out and "1 row(s)" in out
    finally:
        viewer.stop_viewer(cwd)


def test_a_folder_of_parquet_files_is_listed_once(tmp_path):
    import pytest

    pd = pytest.importorskip("pandas")
    pytest.importorskip("duckdb")
    cwd = tmp_path / "ws"
    chunks = cwd / "data" / "processed"
    chunks.mkdir(parents=True)
    for m in range(1, 6):
        pd.DataFrame({"m": [m]}).to_parquet(chunks / f"spx_eod_2021{m:02d}.parquet")
    found = viewer.discover_sqlite_dbs(None, cwd)
    names = [d["name"] for d in found.values()]
    assert names == ["data/processed/ (5 files)"]
    entry = next(iter(found.values()))
    assert viewer.duck_query(entry, "SELECT SUM(m) FROM processed")["rows"] == [[15]]


def test_light_mode_is_saved_across_viewers_and_ports(tmp_path):
    home, cwd = tmp_path / "home", tmp_path / "ws"
    cwd.mkdir()
    store = _seed_wiki(tmp_path / "wikiroot")

    def post(url: str, body: dict, origin: str | None = None) -> tuple[int, str]:
        u = urllib.request.urlparse(url)
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=5)
        headers = {"Content-Type": "application/json", **({"Origin": origin} if origin else {})}
        conn.request("POST", u.path, json.dumps(body), headers)
        r = conn.getresponse()
        return r.status, r.read().decode("utf-8")

    first = viewer.UnifiedViewerServer(home=home, cwd=cwd, store=store, port=0).start()
    try:
        assert json.loads(_get(f"{first.url}/api/prefs")[1]) == {"theme": "dark", "wiki_sort": "mtime"}
        page = _get(f"{first.url}/sqlite")[1]
        assert 'data-theme="dark" data-wiki-sort="mtime" data-prefs="new"' in page and "sophie-wiki-theme" in page  # adopts an old choice
        assert 'data-prefs="new"' in _get(f"{first.url}/")[1]
        assert post(f"{first.url}/api/prefs", {"theme": "light"}, origin="http://evil.example")[0] == 403
        status, body = post(f"{first.url}/api/prefs", {"theme": "light", "wiki_sort": "title", "bogus": "x"})
        assert status == 200 and json.loads(body) == {"theme": "light", "wiki_sort": "title"}
        assert post(f"{first.url}/api/prefs", {"theme": "purple", "wiki_sort": "nope"})[0] == 200  # bad values ignored
        assert json.loads((home / "viewer.json").read_text()) == {"theme": "light", "wiki_sort": "title"}
    finally:
        first.stop()
    second = viewer.UnifiedViewerServer(home=home, cwd=cwd, store=store, port=0).start()  # a new port
    try:
        for route in ("/", "/sqlite", "/projects"):
            page = _get(f"{second.url}{route}")[1]
            assert '<html lang="en" data-theme="light" data-wiki-sort="title">' in page and 'id="themeBtn"' in page, route  # saved: not new
        assert "/api/prefs" in _get(f"{second.url}/sqlite")[1]          # the toggle saves on the server
    finally:
        second.stop()


def test_wiki_tab_switches_to_sophies_own_wiki(tmp_path):
    user, own = _seed_wiki(tmp_path / "quant-wiki"), _seed_wiki(tmp_path / "own")
    (own.root / "wiki" / "core" / "viewer.md").write_text(
        "---\ntitle: Viewer\ntype: concept\ncategory: core\n---\n# Viewer\n", encoding="utf-8")
    server = viewer.UnifiedViewerServer(home=None, cwd=tmp_path, store=user, self_wiki=own).start()
    try:
        _, page = _get(f"{server.url}/")
        assert 'id="wikiSwitch"' in page and "SOPHIE&#x27;s own wiki" in page and "quant-wiki" in page
        assert page.index("const WIKI") < page.index('api("/api/meta")')  # every API call carries the choice
        assert json.loads(_get(f"{server.url}/api/meta")[1])["total_pages"] == 1               # the user's
        meta = json.loads(_get(f"{server.url}/api/meta?wiki=sophie")[1])
        assert meta["total_pages"] == 2 and "SOPHIE" in meta["about"]  # SOPHIE's own
        code, _ = _get(f"{server.url}/api/page?path=core/viewer&wiki=sophie")
        assert code == 200 and _get(f"{server.url}/api/page?path=core/viewer")[0] == 404
    finally:
        server.stop()

    alone = viewer.UnifiedViewerServer(home=None, cwd=tmp_path, store=None, self_wiki=own).start()
    try:  # no wiki of the user's: the Wiki tab shows SOPHIE's, with no switch
        _, page = _get(f"{alone.url}/")
        assert "SOPHIE Wiki Viewer" in page and 'id="wikiSwitch"' not in page
        assert json.loads(_get(f"{alone.url}/api/meta")[1])["total_pages"] == 2
    finally:
        alone.stop()


def test_two_level_nav_groups_tabs_and_preserves_wiki_buttons():
    tabs = [
        viewer.ViewerTab("Factors", "/factors", lambda: "", "/api/factors", None, shared_header=True, kind="factor"),
        viewer.ViewerTab("Papers", "/papers", lambda: "", "/api/papers", None, shared_header=True),
        viewer.ViewerTab("Repos", "/repos", lambda: "", "/api/repos", None, shared_header=True),
    ]
    html = viewer.tab_html("Papers", '<div class="layout">x</div>', active="/papers")
    out = viewer.two_level_nav(viewer.ordered_nav(viewer.nav_with_tabs(html, tabs), tabs), tabs)
    assert 'data-active-group="library"' in out
    assert '<nav class="subtabs"' in out
    assert 'data-group="research"' in out and 'data-group="library"' in out and 'data-group="lab"' in out
    # Active group shows only its own subtabs
    sub = out.split('<nav class="subtabs"', 1)[1].split("</nav>", 1)[0]
    assert 'href="/papers"' in sub and 'href="/repos"' in sub and 'href="/factors"' not in sub and 'href="/sqlite"' not in sub
    # Wiki inner buttons stay accessible in the subtabs bar
    wiki = ('<header><nav class="tabs" id="tabs"><button data-tab="home" class="active">Home</button>'
            '<a href="/projects">Projects</a><a href="/sqlite">Data</a></nav></header>')
    wout = viewer.two_level_nav(viewer.ordered_nav(viewer.nav_with_tabs(wiki, tabs), tabs), tabs, default_active="/")
    assert 'data-active-group="library"' in wout
    assert 'data-tab="home"' in wout and 'href="/"' in wout and 'href="/papers"' in wout


def test_nav_leaves_out_wiki_and_runs_this_viewer_does_not_have():
    html = viewer.tab_html("Data", '<div class="layout">x</div>', active="/sqlite")
    links = lambda **has: re.findall(r'href="([^"]*)"', viewer.two_level_nav(viewer.ordered_nav(html, []), [], **has))  # noqa: E731
    assert links() == ["/projects", "/", "/runs", "/runs", "/sqlite"]
    assert links(has_wiki=False, has_runs=False) == ["/projects", "/sqlite", "/sqlite"]  # no Library, Lab opens on Data
    assert "getElementById" not in html.split("</header>", 1)[1]  # no script looks for a link that may not be there


@pytest.mark.parametrize("broken", [False, True])
def test_the_viewer_opens_at_startup_and_never_stops_it(settings, workspace, no_browser, monkeypatch, broken):
    """The suite turns SOPHIE_VIEWER_ON_START off; this is the one test of the real startup path."""
    if broken:
        monkeypatch.setattr(viewer, "start_viewer", lambda **k: 1 / 0)
    agent = build_agent(settings.with_(viewer_on_start=True), cwd=workspace, checkpointer=InMemorySaver(),
                        llm=scripted(AIMessage(content="x")))
    app, said = SophieApp(agent, agent.graph.checkpointer), []
    monkeypatch.setattr(app, "info", lambda text, *a: said.append(text))

    async def go():
        async with app.run_test() as pilot:
            await pilot.pause()
            return app.is_running

    try:
        assert asyncio.run(go())
        assert len(no_browser) == (0 if broken else 1)
        assert any(("ZeroDivisionError" if broken else no_browser[0]) in t for t in said)
    finally:
        viewer.stop_viewer(workspace)
