"""Offline tests for the unified `/viewer` (Wiki + read-only SQLite explorer)."""

import http.client
import json
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path

from sophie_code.extensions import viewer, wiki
from sophie_code.ui.commands import COMMANDS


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
        # Both HTML pages load
        code, wiki_html = _get(f"{server.url}/")
        assert code == 200 and "SOPHIE Wiki Viewer" in wiki_html and 'href="/sqlite"' in wiki_html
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
        assert "Updated the SQLite viewer" in out and len(opened) == 1  # first push opens the tab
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
