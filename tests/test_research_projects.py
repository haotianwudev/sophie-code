"""Research projects: an area with its own viewer tab, a state and a result, wiki pages with roles, followed strategies,
and the check that finds what is not connected (projects/check.py)."""

from __future__ import annotations

import json
import re
import urllib.request

import pytest

from sophie_code.extensions import monitor, viewer
from sophie_code.extensions.wiki import WikiStore
from sophie_code.projects import check, research, views
from sophie_code.projects.store import ProjectError, ProjectStore

METHODS = "\n\n".join(f"## {s}\n\nText." for s in research.METHODS_SECTIONS)


@pytest.fixture
def home(tmp_path, monkeypatch):
    cards = tmp_path / "cards.py"
    cards.write_text('CARDS = {"puts": lambda home: {"name": "Puts"}, "lost": lambda home: {"name": "Lost"}}\n', encoding="utf-8")
    monkeypatch.setenv("SOPHIE_MONITORS", str(cards))
    ps = ProjectStore(tmp_path / "home")
    ps.create("notes")
    ps.create("puts")
    ps.update("puts", kind="options", state="paper", outcome="Works so far.", monitors=["puts"])
    ps.create("calls")
    ps.update("calls", kind="options", state="closed")
    return tmp_path / "home"


@pytest.fixture
def wikis(tmp_path):
    (tmp_path / "w" / "wiki").mkdir(parents=True)
    (tmp_path / "own" / "wiki").mkdir(parents=True)
    user, own = WikiStore(tmp_path / "w"), WikiStore(tmp_path / "own")
    research.save_research(user, "puts", "methods", "Puts: methods", "How.", METHODS.replace("## Cleaning", "## Something else"))
    research.save_research(user, "puts", "conclusions", "Puts: conclusions", "What.", "What we know now, in enough words to be a page.")
    own.write_page(path="how-to-develop/puts-research-plan", title="Plan", body="The plan.", extra={"project": "puts"})
    own.write_page(path="how-to-develop/odd-one", title="Odd", body="Text.", extra={"project": "gone"})
    return {"": user, "sophie": own}


def _tab(**kw):
    return viewer.ViewerTab(name="Options", path="/options", body=lambda: '<main id="x"></main>', api_prefix="/api/options",
                            api=lambda *a: (200, {}), shared_header=True, kind="options", **kw)


def test_pages_come_from_both_wikis_in_reading_order(wikis):
    pages = research.pages_by_project(wikis)["puts"]
    assert [(p["role"], p["wiki"]) for p in pages] == [("conclusions", ""), ("methods", ""), ("plan", "sophie")]
    two = [{"role": "trials", "path": "x/trials-risk-models"}, {"role": "trials", "path": "x/trials-factors"}, {"role": "", "path": "x/insider-study"}, {"role": "plan", "path": "x/my-plan"}]
    assert [research.label(p, two) for p in two] == ["trials: risk models", "trials: factors", "insider study", "plan"]
    assert pages[1]["missing"] == ["Cleaning"] and research.missing_sections(METHODS + "\n## Data: more") == []


def test_the_check_names_everything_that_is_not_connected(home, wikis):
    found = check.problems(home, research.pages_by_project(wikis), {"options"}, monitor.card_ids())
    said = [(f["project"], f["problem"]) for f in found]
    assert ("puts", "its methods page lacks: Cleaning") in said and len([s for s in said if s[0] == "puts"]) == 1
    assert [p for s, p in said if s == "calls"] == ["it does not say what came out", "no conclusions page in the wiki", "no methods page in the wiki"]
    assert any("'lost'" in p for s, p in said if not s) and any("'gone'" in p for s, p in said if not s)
    assert not any(s == "notes" for s, _ in said)  # an ordinary project owes nothing
    assert "no viewer tab shows the area 'options'" in json.dumps(check.problems(home, {}, set(), None))
    assert check.text([]).startswith("Every research project is connected")


def test_a_run_without_a_project_is_reported(home):
    pytest.importorskip("duckdb")
    from sophie_code.quant.home import QuantHome
    from sophie_code.quant.store import RunStore

    q = home / "quant"
    rs = RunStore(QuantHome(root=q, data_dir=q, qlib_python=q))
    for rid in ("a" * 12, "b" * 12):
        rs.save(rid, {"name": rid, "engine": "e", "data": "d"}, {}, [], [])
    rs.tag("a" * 12, "puts")
    assert RunStore.open(home).counts() == {"puts": 1, "": 1} and views.run_counts(home)["puts"] == 1
    assert any(f["problem"].startswith("1 stored run(s) belong to no project") for f in check.problems(home, {}))
    assert RunStore.open(home / "nowhere") is None


def test_state_and_area_are_checked_and_lists_group_by_area(home):
    ps = ProjectStore(home)
    with pytest.raises(ProjectError):
        ps.update("puts", state="done")
    with pytest.raises(ProjectError):
        ps.update("puts", kind="../x")
    assert [p.slug for p in views.listed(ps)[0]] == ["puts", "calls", "notes"]  # areas first, a closed one after the open
    assert "Options: puts · paper · " in views.list_text(ps) and "Works so far." in views.list_text(ps)


def test_the_viewer_shows_areas_studies_and_owners(home, wikis, tmp_path, monkeypatch):
    seen = []

    def studies(h, slug):
        seen.append(slug)
        return [{"name": "s01", "status": "accepted", "note": "n", "href": "/options?id=puts/s01"}]

    monkeypatch.setattr(viewer, "viewer_tabs", lambda: [monitor.tab(), _tab(studies=studies)])
    server = viewer.UnifiedViewerServer(home=home, cwd=tmp_path, store=wikis[""], self_wiki=wikis["sophie"], port=0).start()
    try:
        def get(path):
            with urllib.request.urlopen(server.url + path, timeout=5) as r:
                return r.read().decode("utf-8")

        data = json.loads(get("/api/projects"))
        puts = data["projects"][0]
        assert (puts["slug"], puts["area"], puts["tab"]["path"], len(puts["pages"])) == ("puts", "Options", "/options", 3)
        assert any(f["project"] == "calls" for f in data["problems"])
        one = json.loads(get("/api/project?slug=puts"))
        assert one["studies"][0]["name"] == "s01" and seen == ["puts"] and one["state"] == "paper"
        owner = {c["id"]: c["project"] for c in json.loads(get("/api/monitor"))["cards"]}
        assert owner == {"puts": {"slug": "puts", "name": "puts"}, "lost": None}
        # the area's tab gets the bar of its projects; every page has its links in the same order
        assert 'data-kind="options" data-path="/options"' in get("/options") and "data-kind=" not in get("/sqlite")
        want = ["/projects", "/options", "/monitor", "/", "/runs", "/sqlite"]
        for page in ("/options", "/projects", "/monitor", "/sqlite"):
            nav = re.search(r'<nav class="tabs".*?</nav>', get(page), re.S)[0]
            assert re.findall(r'href="([^"]*)"', nav) == want, page
            assert nav.count('class="active"') == 1
        wiki_nav = re.search(r'<nav class="tabs".*?</nav>', get("/"), re.S)[0]
        assert re.findall(r'href="([^"]*)"', wiki_nav) == [x for x in want if x != "/"] and "<button" in wiki_nav
    finally:
        server.stop()


def test_a_broken_study_list_does_not_take_the_page_down(home):
    def studies(h, slug):
        raise RuntimeError("no records")

    assert views.project_payload(home, "puts", {}, [_tab(studies=studies)])["studies_error"] == "RuntimeError: no records"
