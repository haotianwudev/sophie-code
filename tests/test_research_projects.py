"""Research projects: an area with its own viewer tab, a state and a result, wiki pages with roles, followed strategies,
and the check that finds what is not connected (projects/check.py)."""

from __future__ import annotations

import json
import re
import urllib.error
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
    assert any(f["problem"] == f"1 stored run(s) belong to no project: {'b' * 12}" and "/quant tag" in f["fix"] for f in check.problems(home, {}))
    from sophie_code.core.command_bridge import access
    from sophie_code.quant.plugin import tag_runs

    assert "1 run(s) now belong to puts" in tag_runs(home, "puts", ["bbbb", "zzz"]) and "zzz" in tag_runs(home, "puts", ["zzz"])
    assert RunStore.open(home).loose() == [] and "No project" in tag_runs(home, "nope", ["bbbb"])
    assert access("/quant", "tag puts bbbb")[0] == "run" and access("/quant", "runs")[0] == "read"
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
        for path in [f"/api/{a}?slug={x}&id=t" for a in ("project", "thread") for x in ("PUTS", "-puts", "a" * 60, "..")]:
            with pytest.raises(urllib.error.HTTPError) as no:
                get(path)
            assert no.value.code == 404, path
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


def test_a_page_is_named_by_its_last_or_first_word():
    names = {"spx-methods": "methods", "trials-risk-models": "trials", "puts-research-plan": "plan", "spx-methods-draft": "", "plan-notes-conclusions": "conclusions"}
    assert {n: research.role("synthesis/" + n) for n in names} == names


def test_the_nav_takes_a_link_it_does_not_know():
    nav = '<nav class="tabs"><a href=\'/odd\'>Odd</a><a href="/runs">Runs</a><a href="/projects">Projects</a></nav>'
    assert re.findall(r">(\w+)</a>", viewer.ordered_nav(nav, [_tab()])) == ["Projects", "Odd", "Runs"]


def _project(home, wikis, slug):
    """The project's tools by name, and a function that gives its prompt."""
    from types import SimpleNamespace

    from sophie_code.projects import plugin

    ps, settings = ProjectStore(home), SimpleNamespace(home=home, wiki_dir=str(wikis[""].root), self_wiki_dir=str(wikis["sophie"].root), skills_dirs=())
    return {t.name: t for t in plugin.make_tools(ps, slug, settings, home)}, lambda: plugin.build_prompt(ps, slug, settings, home)


def test_a_new_project_is_led_to_the_rules_and_a_research_project_to_its_gaps(home, wikis, monkeypatch):
    from sophie_code.projects import plugin

    monkeypatch.setattr(plugin, "_skills", lambda *a: {})
    tools, prompt = _project(home, wikis, "notes")
    assert "If this project is research" in prompt() and plugin.RULES_PAGE in prompt()
    assert plugin.RULES_PAGE in tools["project_update"].invoke({"area": "options"})  # says what comes next, once
    assert plugin.RULES_PAGE not in tools["project_update"].invoke({"area": "options", "outcome": "x"})
    assert "no methods page in the wiki" in prompt()
    assert "its methods page lacks: Cleaning" in _project(home, wikis, "puts")[1]()


def test_project_update_empties_only_what_clear_names(home, wikis, monkeypatch):
    from sophie_code.projects import plugin

    monkeypatch.setattr(plugin, "_skills", lambda *a: {})
    update = _project(home, wikis, "puts")[0]["project_update"]
    update.invoke({"outcome": "", "monitors": [" puts", "puts", ""]})
    assert (ProjectStore(home).get("puts").outcome, ProjectStore(home).get("puts").monitors) == ("Works so far.", ["puts"])
    assert "Error" in update.invoke({"clear": ["name"]})
    update.invoke({"clear": ["outcome", "monitors"]})
    p = ProjectStore(home).get("puts")
    assert (p.outcome, p.monitors, p.kind) == ("", [], "options")


PLAN = """## Question
Does it work, and why?

## How others did it
| Source | Data |
|---|---|
| A paper | US stocks |

## Comparison and choice
- **We choose:** the simple one
"""
TEST = """## Simple test: x
- **Known result to reproduce:** 0.5 in the paper
- **Go on if:** 0.3
- **Stop if:** below 0.3
- **Result and decision:** (filled in afterwards)
"""


def test_a_page_that_is_only_the_template_counts_as_missing():
    assert research.missing_plan(PLAN) == []
    empty = PLAN.replace("| A paper | US stocks |\n", "").replace("Does it work, and why?", "<What we want to know.>").replace("the simple one", "<direction>")
    assert research.missing_plan(empty) == list(research.PLAN_SECTIONS)
    assert research.missing_test(TEST) == ["Result and decision"] and research.missing_test("") == list(research.TEST_LINES)
    assert research.missing_test(TEST.replace("(filled in afterwards)", "0.4, go on")) == []


def test_a_step_waits_for_what_the_ones_before_it_leave(home, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from sophie_code.projects import plugin, steps

    (tmp_path / "w" / "wiki").mkdir(parents=True)
    user, ps = WikiStore(tmp_path / "w"), ProjectStore(home)
    monkeypatch.setattr(research, "wikis", lambda settings, cwd: {"": user})
    settings = SimpleNamespace(home=home, project="notes", wiki_dir=None, self_wiki_dir=None)
    update = next(t for t in plugin.make_tools(ps, "notes", settings, tmp_path) if t.name == "project_update")
    say = lambda **kw: update.invoke(kw)  # noqa: E731
    save = lambda topic, body: research.save_research(user, "notes", topic, topic, "S.", body)  # noqa: E731

    assert "only research has steps" in say(step=1) and ps.get("notes").step == 0
    assert "step 1 of 9: Question" in say(area="options", step=1) and "no plan page" in say(step=2)
    save("plan", PLAN.split("## Comparison")[0])
    assert "step 3 of 9" in say(step=3) and "Comparison and choice" in say(step=4) and ps.get("notes").step == 3
    assert "step 3 of 9" in steps.study_gate(settings)
    save("plan", PLAN)
    save("methods", "## Data\n\nPrices from one source.\n\n## Cleaning\n\nNothing removed.")
    assert "step 5 of 9" in say(step=5) and steps.study_gate(settings) == ""
    save("simple-test", TEST)
    assert "Result and decision" in say(step=6)
    save("simple-test", TEST.replace("(filled in afterwards)", "0.4, go on"))
    assert "its methods page lacks: Signals and models" in say(step=6)  # said as the step's own work still to do
    pages = research.pages_by_project({"": user})["notes"]
    assert check.project_gaps(ps.get("notes"), pages) == []  # an active project owes only what its finished steps leave
    assert "**Research step 6 of 9: Detailed research" in plugin.build_prompt(ps, "notes", settings, tmp_path)
    p = ps.update("notes", state="closed")
    assert {a for a, _ in check.project_gaps(p, pages)} >= {"it does not say what came out", "no conclusions page in the wiki"}
    assert "step 1 of 9" in say(step=1, state="active")  # a new study may start over
    assert say(step=10).startswith("Error: step is 1 to 9")


def test_sections_come_from_the_core_and_from_plugins(home):
    from sophie_code.extensions.viewer import COMMON_JS

    ProjectStore(home).update("puts", step=2, state="active")
    mine = {"id": "margin", "title": "Margin", "kind": "kpis", "items": [["Highest", "12%"]]}
    got = views.project_payload(home, "puts", {}, [_tab(sections=lambda h, slug: [mine])])["sections"]
    assert [s["id"] for s in got] == ["steps", "margin"] and got[0]["rows"][0][2] == {"state": "missing"} and got[0]["rows"][1][2] == {"state": "now"}

    def broken(h, slug):
        raise RuntimeError("no margin")

    got = views.project_payload(home, "puts", {}, [_tab(sections=broken)])["sections"]
    assert got[-1]["kind"] == "error" and "no margin" in got[-1]["text"]
    assert views.project_payload(home, "calls", {}, [_tab()])["sections"] == []  # a project without steps shows none
    for kind in ("kpis", "table", "text", "chart", "error"):
        assert f"  {kind}: s =>" in COMMON_JS
