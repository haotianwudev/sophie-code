"""The viewer's Monitor tab: the cards of the user's strategies, made by the file SOPHIE_MONITORS names."""

from __future__ import annotations

import datetime as dt
import json
import urllib.request

import pytest

from sophie_code.extensions import monitor, viewer

FILE = '''
def good(home):
    return {"name": "Good one", "status": "ok", "next": ["2026-01-31", "make the list"], "kpis": [["gain", "+1%"], ["fall", float("nan")]],
            "chart": {"title": "Gain", "dates": ["2026-01-01", "2026-01-02"], "series": [{"name": "a", "values": [0, float("nan")]}]}}
def broken(home):
    raise KeyError("prices")
def odd(home):
    return {"status": "great"}
CARDS = {"good": good, "broken": broken, "odd": odd}
'''


@pytest.fixture
def cards_file(tmp_path, monkeypatch):
    f = tmp_path / "cards.py"
    f.write_text(FILE, encoding="utf-8")
    monkeypatch.setenv("SOPHIE_MONITORS", str(f))
    return f


def test_one_broken_strategy_never_hides_the_others(cards_file):
    r = monitor.cards(None, dt.date(2026, 1, 31))
    good, broken, odd = r["cards"]
    assert r["error"] == "" and good["name"] == "Good one" and not good["overdue"]
    assert good["kpis"][1] == ["fall", None] and good["chart"]["series"][0]["values"] == [0, None]  # no NaN in the JSON
    assert broken["status"] == "watch" and "prices" in broken["note"]
    assert "'great' is not one of" in odd["note"]
    assert monitor.cards(None, dt.date(2026, 2, 1))["cards"][0]["overdue"]


def test_the_file_is_read_again_and_its_errors_are_told(cards_file):
    cards_file.write_text("CARDS = {'x': lambda home: {'chart': {'title': '', 'dates': ['2026-01-01'], 'series': []}}}", encoding="utf-8")
    assert monitor.cards(None)["cards"][0]["chart"] is None  # one day is no line
    cards_file.write_text("nothing = 1", encoding="utf-8")
    assert "needs CARDS" in monitor.cards(None)["error"]
    cards_file.unlink()
    assert "FileNotFoundError" in monitor.cards(None)["error"]


def test_the_tab_shows_only_when_set(cards_file, tmp_path, monkeypatch):
    server = viewer.UnifiedViewerServer(home=tmp_path, cwd=tmp_path, self_wiki=None).start()
    try:
        get = lambda p: urllib.request.urlopen(server.url + p, timeout=5).read().decode("utf-8")  # noqa: E731
        assert 'class="active" href="/monitor">Monitor</a>' in get("/monitor")
        assert 'data-active-group="research"' in get("/monitor")
        assert 'data-group="research"' in get("/sqlite") and 'href="/monitor"' not in get("/sqlite")
        assert len(json.loads(get("/api/monitor"))["cards"]) == 3
    finally:
        server.stop()
    monkeypatch.delenv("SOPHIE_MONITORS")
    assert "Monitor" not in [t.name for t in viewer.viewer_tabs()]
