"""SOPHIE's side of the job desk (sophie_code/jobs, ui/jobs.py, extensions/viewer_jobs.py): a client of the desk's service,
which is sophie-pipeline's jobdesk (its own tests are there). Here a fake service answers, so nothing needs the pipeline."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from sophie_code.jobs import client, plugin

BOARD = {"text": "no trouble · 1 waiting\n… prices  waiting  for 2026-12-30", "desk_line": "", "error": "", "headline": "no trouble · 1 waiting",
         "lines": ["… prices  waiting  for 2026-12-30"], "names": ["prices"], "desk": True}


class FakeDesk:
    """A stand-in for the desk's service: canned answers, and what it was asked."""

    def __init__(self):
        self.posts, self.alerts, self.last = [], [], 7
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, obj):
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                if u.path == "/api/jobs/text":
                    what = q.get("what")
                    if what == "board":
                        return self._json(200, BOARD)
                    if q.get("name") == "ghost":
                        return self._json(200, {"text": "No job ghost."})
                    return self._json(200, {"text": f"**{q.get('name')}**" if what == "card" else f"{what} of {q.get('name')}, {q.get('lines')} lines"})
                if u.path == "/api/jobs/trouble":
                    return self._json(200, {"failed": 1, "late": 0, "running": 0})
                if u.path == "/api/jobs/alerts":
                    after = int(q.get("after", 0))
                    return self._json(200, {"alerts": [a for a in fake.alerts if a["id"] > after], "last": fake.last})
                if u.path in ("/api/jobs", "/api/jobs/one", "/api/jobs/run", "/api/jobs/day"):
                    return self._json(200, {"route": u.path, "query": q, "jobs": []})
                self._json(404, {"error": "unknown route"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.posts.append((self.path, body))
                if body.get("name") == "ghost":
                    return self._json(400, {"error": "no job 'ghost'; jobs: prices"})
                if self.path == "/api/jobs/save":
                    return self._json(200, {"said": f"{body['name']} is changed: weekdays 18:00 UTC.", "new": False, "desk_line": ""})
                self._json(200, {"said": f"{body['name']}: {body['action']} for {body.get('day') or 'its last day'}"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def desk(monkeypatch):
    d = FakeDesk()
    monkeypatch.setenv("SOPHIE_DESK_URL", d.url)
    yield d
    d.httpd.shutdown()
    d.httpd.server_close()


@pytest.fixture
def no_desk(monkeypatch):
    monkeypatch.setenv("SOPHIE_DESK_URL", "http://127.0.0.1:9")   # nothing answers there


def test_the_tools_speak_to_the_desk_service(desk, tmp_path):
    view, save, action = plugin.make_tools(tmp_path)
    assert view.invoke({}).startswith("no trouble · 1 waiting") and "Next: jobs_view(name)" in view.invoke({})
    assert view.invoke({"name": "prices", "log_lines": 5}) == "**prices**\n\nlog of prices, 5 lines"
    said = save.invoke({"name": "prices", "retries": 2, "clear": ["due_by"]})
    assert said.startswith("prices is changed: weekdays 18:00 UTC.") and "job_action('prices', 'run') tries it now" in said
    assert desk.posts[-1] == ("/api/jobs/save", {"name": "prices", "values": {"retries": 2}, "clear": ["due_by"], "who": "SOPHIE"})
    assert save.invoke({"name": "prices", "clear": ["colour"]}) == "Error: clear: no field 'colour'"
    assert action.invoke({"name": "prices", "action": "run", "date": "2026-12-30"}) == "prices: run for 2026-12-30 See it with jobs_view."
    assert desk.posts[-1][1]["who"] == "SOPHIE"
    assert action.invoke({"name": "ghost", "action": "run"}) == "Error: no job 'ghost'; jobs: prices"


def test_without_the_service_every_tool_says_how_to_start_it(no_desk, tmp_path):
    view, save, action = plugin.make_tools(tmp_path)
    for out in (view.invoke({}), save.invoke({"name": "x", "run": ["y"]}), action.invoke({"name": "x", "action": "hold"})):
        assert out.startswith("Error: the job desk service is not running") and "SOPHIE job desk" in out
    p = plugin.load(SimpleNamespace(settings=SimpleNamespace(home=tmp_path)))   # loading never asks the desk
    assert p.badge == "" and p.attention == "" and len(p.tools) == 3


def test_the_jobs_command(desk, tmp_path):
    from sophie_code.core.command_bridge import access

    out = []
    app = SimpleNamespace(info=lambda t, c="": out.append(t), plain=out.append, markdown=out.append, code=out.append)
    cmd = plugin.command(tmp_path)
    cmd.run(app, "")
    assert app.pick_command == "/jobs" and app.jobs_listing == ["prices"] and "prices" in out[-1]
    cmd.run(app, "1")
    assert out[-1] == "**prices**"
    cmd.run(app, "hold 1")
    assert desk.posts[-1] == ("/api/jobs/action", {"name": "prices", "action": "hold", "day": "", "who": "user"})
    cmd.run(app, "log 1")
    assert out[-1].startswith("log of prices")
    cmd.run(app, "run ghost")
    assert "no job 'ghost'" in out[-1]
    assert access("/jobs")[0] == access("/jobs", "log prices")[0] == "read" and access("/jobs", "remove prices")[0] == "never"
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "jobs.json").write_text('{"jobs": {"prices": {}}}', encoding="utf-8")
    assert plugin.load(SimpleNamespace(settings=SimpleNamespace(home=tmp_path))).badge == "1 scheduled"


def test_the_viewer_tab_passes_on_its_data_and_buttons(desk, tmp_path, monkeypatch):
    from sophie_code.extensions import viewer, viewer_jobs

    assert "/jobs" not in [t.path for t in viewer.viewer_tabs(tmp_path)]
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "jobs.json").write_text('{"jobs": {}}', encoding="utf-8")
    assert "/jobs" in [t.path for t in viewer.viewer_tabs(tmp_path)]
    code, data = viewer_jobs.api("/api/jobs/one", {"name": ["prices"]}, tmp_path, None)
    assert code == 200 and data["route"] == "/api/jobs/one" and data["query"] == {"name": "prices"}
    assert viewer_jobs.api("/api/jobs/day", {"day": ["2026-12-31"]}, tmp_path, None)[1]["query"] == {"day": "2026-12-31"}
    assert viewer_jobs.api("/api/jobs/anything", {}, tmp_path, None)[0] == 404
    assert 'data-act="run"' in viewer_jobs.BODY and "/api/jobs/day?day=" in viewer_jobs.BODY   # the buttons and the day view
    assert viewer_jobs.action({"name": "prices", "action": "run", "day": "2026-12-30"})[0] == 200
    assert desk.posts[-1] == ("/api/jobs/action", {"name": "prices", "action": "run", "day": "2026-12-30", "who": "user (dashboard)"})
    assert viewer_jobs.action({"name": "prices", "action": "remove"})[0] == 400   # no remove button
    monkeypatch.setenv("SOPHIE_DESK_URL", "http://127.0.0.1:9")
    code, data = viewer_jobs.api("/api/jobs", {}, tmp_path, None)
    assert code == 503 and data["down"] and "not running" in data["error"]


def test_the_window_shows_trouble_and_tells_her_each_new_alert_once(desk):
    from sophie_code.ui.jobs import JobsMixin

    shown = []
    w = JobsMixin()
    w._jobs_init()
    w.call_from_thread = lambda f, *a: f(*a)
    w.info = lambda text, style="": shown.append(("info", text))
    w.tell_model = lambda text: shown.append(("her", text))
    desk.alerts = [{"id": 5, "text": "FAILED old"}]
    w._jobs_fetch()   # a new window: old alerts are not repeated
    assert "1 failed" in w.jobs_status() and shown == []
    desk.alerts.append({"id": 8, "text": "FAILED prices for 2026-12-30 (exit 1)"})
    desk.last = 8
    w._jobs_fetch()
    assert [k for k, _ in shown] == ["info", "her"] and "FAILED prices for 2026-12-30" in shown[1][1]
    w._jobs_fetch()
    assert len(shown) == 2   # once


def test_sophie_jobs_needs_the_pipeline(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SOPHIE_PIPELINE_DIR", str(tmp_path))
    assert client.command_line([]) == 1 and "no job desk at" in capsys.readouterr().out


def test_a_window_uses_the_running_dashboard_instead_of_a_viewer_of_its_own(tmp_path, monkeypatch, no_browser):
    from sophie_code.extensions import viewer

    class Prefs(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            raw = b'{"theme": "dark"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    dash = ThreadingHTTPServer(("127.0.0.1", 0), Prefs)
    threading.Thread(target=dash.serve_forever, daemon=True).start()
    monkeypatch.setenv("SOPHIE_DASHBOARD", "1")
    monkeypatch.setenv("SOPHIE_DASHBOARD_PORT", str(dash.server_address[1]))
    try:
        server, reused, url = viewer.start_viewer(home=tmp_path, cwd=tmp_path, route="/jobs")
        assert reused and isinstance(server, viewer.SharedViewer) and url == f"http://127.0.0.1:{dash.server_address[1]}/jobs"
        assert no_browser[-1] == url and viewer.active_port(tmp_path) is None   # nothing started here
        local, reused, _ = viewer.start_viewer(home=tmp_path, cwd=tmp_path, open_browser=False, shared=False)   # a push needs its own
        assert not reused and local.port != dash.server_address[1]
        local.stop()
    finally:
        dash.shutdown()
        dash.server_close()
    monkeypatch.setenv("SOPHIE_DASHBOARD_PORT", "9")   # no dashboard: quickly on to a viewer of its own
    t0 = __import__("time").monotonic()
    assert viewer.running_dashboard() is None and __import__("time").monotonic() - t0 < 1.5
