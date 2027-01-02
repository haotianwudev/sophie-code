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
    for slug in ("puts", "calls"):
        ProjectStore(home).update(slug, created="2026-12-01T00:00:00")  # from before the steps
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
    from sophie_code.projects import steps
    seen = []

    def studies(h, slug):
        seen.append(slug)
        return [{"name": "s01", "status": "accepted", "note": "n", "href": "/options?id=puts/s01"}]

    monkeypatch.setattr(viewer, "viewer_tabs", lambda home=None: [monitor.tab(), _tab(studies=studies)])
    server = viewer.UnifiedViewerServer(home=home, cwd=tmp_path, store=wikis[""], self_wiki=wikis["sophie"], port=0).start()
    try:
        def get(path):
            with urllib.request.urlopen(server.url + path, timeout=5) as r:
                return r.read().decode("utf-8")

        data = json.loads(get("/api/projects"))
        puts = data["projects"][0]
        assert (puts["slug"], puts["area"], puts["tab"]["path"], len(puts["pages"])) == ("puts", "Options", "/options", 3)
        assert puts["steps"] == len(steps.STEPS) and "step ${p.step} of ${p.steps}" in get("/projects")  # the total is never typed in the page
        assert any(f["project"] == "calls" for f in data["problems"])
        one = json.loads(get("/api/project?slug=puts"))
        assert one["studies"][0]["name"] == "s01" and seen == ["puts"] and one["state"] == "paper"
        owner = {c["id"]: c["project"] for c in json.loads(get("/api/monitor"))["cards"]}
        assert owner == {"puts": {"slug": "puts", "name": "puts"}, "lost": None}
        for path in [f"/api/{a}?slug={x}&id=t" for a in ("project", "thread") for x in ("PUTS", "-puts", "a" * 60, "..")]:
            with pytest.raises(urllib.error.HTTPError) as no:
                get(path)
            assert no.value.code == 404, path
        # the area's tab gets the bar of its projects; every page uses the 2-level nav (Research | Library | Lab)
        assert 'data-kind="options" data-path="/options"' in get("/options") and "data-kind=" not in get("/sqlite")
        expected_sub = {
            "/options": ("research", ["/projects", "/ideas", "/options", "/monitor"]),
            "/projects": ("research", ["/projects", "/ideas", "/options", "/monitor"]),
            "/monitor": ("research", ["/projects", "/ideas", "/options", "/monitor"]),
            "/sqlite": ("lab", ["/runs", "/sqlite"]),
            "/": ("library", ["/"]),
        }
        for page, (grp, sub_want) in expected_sub.items():
            html = get(page)
            nav = re.search(r'<nav class="tabs"[^>]*>.*?</nav>', html, re.S)[0]
            assert f'data-active-group="{grp}"' in nav and nav.count('class="active"') == 1, page
            sub = re.search(r'<nav class="subtabs"[^>]*>.*?</nav>', html, re.S)[0]
            assert re.findall(r'href="([^"]*)"', sub) == sub_want, page
            if page == "/":
                assert "<button" in sub
    finally:
        server.stop()


def test_a_broken_study_list_does_not_take_the_page_down(home):
    def studies(h, slug):
        raise RuntimeError("no records")

    assert views.project_payload(home, "puts", {}, [_tab(studies=studies)])["studies_error"] == "RuntimeError: no records"


def test_a_page_is_named_by_its_last_or_first_word():
    names = {"spx-methods": "methods", "trials-risk-models": "trials", "puts-research-plan": "plan", "spx-methods-draft": "", "spx-simple-test-v2": "test", "plan-notes-conclusions": "conclusions"}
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
    assert "step 1 of 10" in prompt() and "no plan page in the wiki" in prompt()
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
def RESULTS(*steps):  # noqa: N802
    return "\n\n".join(f"## Step {n}: x\n- **Result:** found {n}\n- **Decision:** go on\n- **Detail:** the page" for n in steps)


TEST = """## Simple test: x
- **Known result to reproduce:** 0.5 in the paper
- **Plainest version of our idea:** buy the losers
- **Data used, data reserved:** 2000 to 2015; 2016 on is kept
- **Costs:**
  10 basis points a trade
- **Smallest edge this data can show:** 0.25
- **Go on if:** 0.3
- **Stop if:** <0.3
- **Tries so far, this one included:** 1
- **Result and decision:** (filled in afterwards)
"""


def test_a_page_that_is_only_the_template_counts_as_missing():
    assert research.missing_plan(PLAN) == []
    empty = PLAN.replace("| A paper | US stocks |\n", "").replace("Does it work, and why?", "<What we want to know.>").replace("the simple one", "<direction>")
    assert research.missing_plan(empty) == list(research.PLAN_SECTIONS)
    assert research.missing_plan(PLAN.replace("| A paper | US stocks |", "| | |\n| <link> | <years> |")) == ["How others did it"]
    assert research.missing_sections("## Data\n\n## Cleaning\n\n### Prices\nNone removed.")[:2] == ["Data", "Signals and models"]
    assert research.missing_test(TEST) == ["Result and decision"] and research.missing_test("") == list(research.TEST_LINES)
    assert research.missing_test(TEST.replace("(filled in afterwards)", "0.4, go on")) == []


def test_a_label_may_carry_a_note_in_brackets():
    page = TEST.replace("- **Go on if:**", "- **Go on if (all three):**").replace("- **Result and decision:** (filled in afterwards)", "- **Result and decision (2026-12-29): FAILS.** t 0.4")
    assert page != TEST and research.missing_test(page) == []
    assert research.bar_sha(TEST) == research.bar_sha(TEST.replace("(filled in afterwards)", "done"))  # the result is not part of the rule


def test_a_step_result_needs_its_three_lines():
    assert research.missing_results(RESULTS(1, 2)) == [f"Step {n}" for n in range(3, 10)]
    assert "Step 1" in research.missing_results(RESULTS(1).replace("go on", "<go on, change or stop>"))
    assert research.missing_results("## Step 1: x\n\nIt works.")[0] == "Step 1"
    assert research.role("synthesis/idea-step-results") == "results"


def test_new_research_must_follow_the_steps_and_shows_each_result(home):
    from sophie_code.projects import steps

    ps = ProjectStore(home)
    ps.create("late")
    p = ps.update("late", kind="options")  # made without project_update: nothing started the steps
    assert any("not held to the ten steps" in a for a, _ in check.project_gaps(p, []))
    assert not any("ten steps" in a for a, _ in check.project_gaps(ps.update("late", created="2026-12-28T00:00:00"), []))
    pages = [{"role": "results", "path": "x", "missing": [], "results": {"Step 1": "found 1", "Step 3": "early"}},
             {"role": "plan", "path": "y", "missing": []}]
    rows = steps.section(ps.update("late", step=2), pages)["rows"]
    assert rows[0][3] == "found 1" and rows[1][3] == steps.STEPS[1].leaves and rows[2][3] == steps.STEPS[2].leaves


def test_a_step_waits_for_what_the_ones_before_it_leave(home, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from sophie_code.projects import plugin, steps

    (tmp_path / "w" / "wiki").mkdir(parents=True)
    user, ps = WikiStore(tmp_path / "w"), ProjectStore(home)
    monkeypatch.setattr(research, "wikis", lambda settings, cwd: {"": user, "sophie": None})
    settings = SimpleNamespace(home=home, project="notes", wiki_dir=None, self_wiki_dir=None)
    update = next(t for t in plugin.make_tools(ps, "notes", settings, tmp_path) if t.name == "project_update")
    say = lambda **kw: update.invoke(kw)  # noqa: E731
    save = lambda topic, body: research.save_research(user, "notes", topic, topic, "S.", body)  # noqa: E731

    assert "only research has steps" in say(step=1) and ps.get("notes").step == 0
    assert "step 1 of 10: Question" in say(area="options", step=1) and "no plan page" in say(step=2)
    ps.create("fresh")
    fresh = next(t for t in plugin.make_tools(ps, "fresh", settings, tmp_path) if t.name == "project_update")
    assert "step 1 of 10" in fresh.invoke({"area": "factors"}) and ps.get("fresh").step == 1  # becoming research starts the steps
    save("plan", PLAN.split("## Comparison")[0])
    assert "no step-results page" in say(step=3)
    save("step-results", RESULTS(1))
    assert "its step-results page lacks: Step 2" in say(step=3) and ps.get("notes").step == 1
    save("step-results", RESULTS(*range(1, 7)))
    assert "step 3 of 10" in say(step=3) and "Comparison and choice" in say(step=4) and ps.get("notes").step == 3
    assert "step 3 of 10" in steps.study_gate(settings)
    save("plan", PLAN)
    save("methods", "## Data\n\nPrices from one source.\n\n## Cleaning\n\nNothing removed.")
    assert "step 5 of 10" in say(step=5) and "stop-or-go rule" in steps.study_gate(settings)
    save("simple-test", TEST)
    assert steps.study_gate(settings) == ""
    assert "Result and decision" in say(step=6)
    save("simple-test", TEST.replace("(filled in afterwards)", "0.4, go on"))
    assert "its methods page lacks: Signals and models" in say(step=6)  # said as the step's own work still to do
    pages = research.pages_by_project({"": user})["notes"]
    assert check.project_gaps(ps.get("notes"), pages) == []  # an active project owes only what its finished steps leave
    assert "**Research step 6 of 10: Detailed research" in plugin.build_prompt(ps, "notes", settings, tmp_path)
    p = ps.update("notes", state="closed")
    assert {a for a, _ in check.project_gaps(p, pages)} >= {"it does not say what came out", "no conclusions page in the wiki"}
    save("conclusions", "## Overview\n\nIt failed: the lead was too small to tell from luck.")  # a closed result says why it differs from the papers (the user's call, 2026-12-30)
    paper_gap = lambda: [a for a, _ in check.project_gaps(ps.get("notes"), research.pages_by_project({"": user})["notes"]) if "papers" in a]  # noqa: E731
    assert paper_gap() == ["its conclusions do not say why the result differs from the papers"]
    ps.update("notes", state="active")
    assert "Why it differs from the papers" in say(state="closed", outcome="Failed.") and ps.get("notes").state == "active"
    save("conclusions", "## Overview\n\nIt failed: the lead was too small to tell from luck.\n\n## Why it differs from the papers\n\nThey used small caps and no costs.")
    assert not say(state="closed", outcome="Failed.").startswith("Error") and ps.get("notes").state == "closed" and paper_gap() == []
    assert "step 1 of 10" in say(step=1, state="active")  # a new study may start over
    assert say(step=11).startswith("Error: step is 1 to 10")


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
    for kind in ("kpis", "table", "steps", "text", "chart", "error"):
        assert f"  {kind}: s =>" in COMMON_JS


def test_the_steps_are_a_list_whose_results_are_markdown(home, tmp_path):
    """A step's result is Markdown written for a wiki page: the page renders it as such, not as a table cell of raw text."""
    from sophie_code.extensions.viewer import COMMON_JS

    ps, settings, say, save = _research(home, tmp_path)
    say(area="options")
    save("plan", PLAN)
    save("step-results", RESULTS(1))
    ps.update("idea", step=1)
    sec = views.project_payload(home, "idea", research.wikis(settings, tmp_path))["sections"][0]
    assert sec["kind"] == "steps" and sec["rows"][0][0] == "1" and sec["rows"][0][3] == "found 1"  # the same row data as before
    assert "columns" not in sec  # a list of steps, not a table
    assert "const stepsHtml = s =>" in COMMON_JS and "function wireClamps(" in COMMON_JS  # the page draws it, no page code
    assert 'wireClamps(el);' in COMMON_JS  # a clamped result gets its Show all once the page is there


def _research(home, tmp_path, slug="idea"):
    from types import SimpleNamespace

    from sophie_code.projects import plugin

    (tmp_path / "u" / "wiki").mkdir(parents=True)
    ps = ProjectStore(home)
    ps.create(slug)
    settings = SimpleNamespace(home=home, project=slug, wiki_dir=str(tmp_path / "u"), self_wiki_dir=str(tmp_path / "none"), skills_dirs=())
    tools = {t.name: t for t in plugin.make_tools(ps, slug, settings, tmp_path)}
    save = lambda topic, body, **kw: tools["project_research_save"].invoke({"topic": topic, "title": topic, "summary": "S.", "body": body, **kw})  # noqa: E731
    return ps, settings, lambda **kw: tools["project_update"].invoke(kw), save


def test_a_project_goes_from_the_question_to_followed_forward(home, tmp_path):
    from sophie_code.projects import plugin, steps

    ps, settings, say, save = _research(home, tmp_path)
    assert "not ready to be followed forward" in say(area="options", state="paper", outcome="Great.", monitors=["lost"]) and ps.get(
        "idea").kind == ""  # becoming research and followed forward in one go is no way around the steps
    out = say(area="options")
    assert "## How others did it" in say(step=1) and "step 1 of 10" in out
    assert "not ready to be followed forward" in say(state="paper", outcome="Great.") and "say what came out" in say(state="closed")
    assert "with Step 1" in save("plan", PLAN)  # the page is there, its result is not
    assert "next, project_update(step=2)" in save("step-results", RESULTS(*range(1, 7)))
    assert "Template for topic 'methods'" in say(step=4)
    save("methods", METHODS)
    assert all(f"**{s}:**" in say(step=5) for s in research.TEST_LINES)
    done = TEST.replace("(filled in afterwards)", "0.4, go on")
    assert "The rule is recorded" in save("simple-test", TEST)
    assert "Nothing was changed" in save("simple-test", done.replace("**Go on if:** 0.3", "**Go on if:** 0.1"))
    assert "next, project_update(step=6)" in save("simple-test", done)
    assert "was not saved before its result" in save("simple-test-other", done, role="test")
    save("momentum-rule", TEST, role="test")  # known only by its role, also when it is saved again without saying so
    assert "Nothing was changed" in save("momentum-rule", done.replace("**Go on if:** 0.3", "**Go on if:** 0.1"))
    assert not say(step=6).startswith("Error") and not say(step=7).startswith("Error")
    assert "no conclusions page" in say(step=8) and "lacks: Step 7" in say(step=8)
    save("conclusions", "It works a little, in the years we kept aside.")
    save("step-results", RESULTS(*range(1, 9)))
    assert not say(step=8).startswith("Error") and "no second-opinion page" in say(step=9)
    save("second-opinion", "Antigravity: read two more papers; the work holds. Decision: go on.")
    save("step-results", RESULTS(*range(1, 10)))
    assert not say(step=9).startswith("Error") and not say(step=10).startswith("Error")
    assert "no strategy on the Monitor tab" in say(state="paper", outcome="Works a little.")
    assert not say(state="paper", outcome="Works a little.", monitors=["lost"]).startswith("Error")
    say(clear=["area"])
    say(area="options")
    assert ps.get("idea").step == 10  # its area was only corrected: the steps do not start over
    p, pages = ps.get("idea"), research.pages_by_project(research.wikis(settings, tmp_path), "idea")["idea"]
    assert check.project_gaps(p, pages, {"options"}, {"lost"}) == [] and list(p.reached) == ["1", "4", "5", "6", "7", "8", "9", "10"]
    assert steps.lacking(pages, 5) == [] and "followed" not in plugin.step_text(p, pages).lower().split("do:")[0].replace("freeze and follow forward", "")


def test_a_second_study_needs_its_own_step_results(home, tmp_path):
    from sophie_code.projects import plugin, steps

    ps, settings, say, save = _research(home, tmp_path)
    pages = lambda: research.pages_by_project(research.wikis(settings, tmp_path))["idea"]  # noqa: E731
    say(area="options")
    say(step=1)
    assert ps.get("idea").study == 1  # still the first: nothing was done yet
    save("plan", PLAN)
    save("step-results", RESULTS(1, 2))
    assert not say(step=3).startswith("Error")

    out = say(step=1)
    assert ps.get("idea").study == 2 and "study 2" in out and "on topic 'step-results-2'" in out
    refused = say(step=2)
    assert refused.startswith("Error") and "no step-results-2 page" in refused and ps.get("idea").step == 1
    assert steps.section(ps.get("idea"), pages())["rows"][0][3] != "found 1"  # the first study's result is not shown as this one's
    assert "`step-results-2`" in plugin.build_prompt(ps, "idea", settings, tmp_path)
    save("step-results", RESULTS(*range(1, 10)))  # rewriting the first study's page is no way around it
    assert say(step=2).startswith("Error")
    save("step-results-2", RESULTS(1))
    assert not say(step=2).startswith("Error")
    assert "its step-results-2 page lacks: Step 2" in say(step=3)
    ps.update("idea", step=3)
    # The page: a studies card, the study in focus, then the other one; study 1 is open (at step 3), so it is not folded away.
    secs = views.project_payload(home, "idea", research.wikis(settings, tmp_path))["sections"]
    assert [s["id"] for s in secs] == ["studies", "steps", "steps-study-1"]
    one, two = secs[0]["rows"]
    assert secs[0]["kind"] == "table" and one[:3] == ["Study 1", "open", "step 3 of 10"] and two[:3] == ["Study 2", "in focus", "step 3 of 10"]
    assert one[3] != "–" and one[5]["href"].endswith("idea-step-results")
    assert not secs[2].get("collapsed") and "study 1, open" in secs[2]["title"] and secs[2]["rows"][0][3] == "found 1"
    from sophie_code.extensions.viewer import COMMON_JS
    assert "s.collapsed" in COMMON_JS
    assert any("step-results-2 page lacks: Step 2" in a for a, _ in check.project_gaps(ps.get("idea"), pages()))


def test_studies_run_side_by_side(home, tmp_path):
    from sophie_code.projects import plugin, research_cli, steps

    ps, settings, say, save = _research(home, tmp_path)
    pages = lambda: research.pages_by_project(research.wikis(settings, tmp_path))["idea"]  # noqa: E731
    say(area="options")
    save("plan", PLAN)
    save("step-results", RESULTS(1, 2))
    assert not say(step=3).startswith("Error")
    first = dict(ps.get("idea").reached)
    say(step=1)  # a second study starts; the first waits at step 3, its times kept
    p = ps.get("idea")
    assert (p.study, p.step) == (2, 1) and p.other_studies["1"]["step"] == 3 and p.other_studies["1"]["reached"] == first
    assert "Other studies wait, side by side: study 1 at step 3" in plugin.step_text(p, pages())
    save("step-results-2", RESULTS(1))
    assert not say(step=2).startswith("Error")

    assert say(study=9).startswith("Error: there is no study 9")
    assert say(study=1, step=1).startswith("Error")  # an existing study, or a new one: not both
    assert not say(study=1).startswith("Error")  # study 1 into focus, where it was; study 2 waits at step 2
    p = ps.get("idea")
    assert (p.study, p.step, p.reached) == (1, 3, first) and p.other_studies["2"]["step"] == 2
    refused = say(step=4)  # the gates are study 1's own: its page lacks Step 3
    assert refused.startswith("Error") and "Step 3" in refused and ps.get("idea").step == 3
    save("step-results", RESULTS(1, 2, 3))
    assert not say(step=4).startswith("Error") and ps.get("idea").other_studies["2"]["step"] == 2  # the other is untouched

    # a waiting study's gaps are in the check, named by its number
    ps.update("idea", other_studies={"2": {**ps.get("idea").other_studies["2"], "step": 3}})
    assert any(a.startswith("study 2:") and "Step 2" in a for a, _ in check.project_gaps(ps.get("idea"), pages()))
    assert steps.next_study(ps.get("idea"), pages()) == 3  # a new one never takes a number that is there

    # from the shell: --study brings a study into focus, and the reply names the shell command
    code, out = research_cli.run(["update", "idea", "--study", "2"], settings, tmp_path)
    assert code == 0 and ps.get("idea").study == 2
    code, out = research_cli.run(["status", "idea"], settings, tmp_path)
    assert "study 1 at step 4" in out and "`sophie research update idea --study n`" in out


def test_a_study_is_counted_once_and_never_gets_a_page_that_is_there(home, tmp_path):
    ps, settings, say, save = _research(home, tmp_path)
    say(area="options")
    save("step-results", RESULTS(1))
    say(state="closed", outcome="Not worth it.")
    say(step=1)
    say(step=1, state="active")  # reopened in two calls: one new study, not two
    assert ps.get("idea").study == 2
    save("step-results-3", RESULTS(1, 2))  # numbered by hand
    ps.update("idea", step=2)
    say(step=1)
    assert ps.get("idea").study == 4
    assert [research.study_of(f"synthesis/idea-{t}") for t in ("step-results", "step-results-2", "step-results-v3", "results-2025")] == [1, 2, 3, 1]


def test_the_first_study_still_takes_a_page_numbered_by_hand(home, tmp_path):
    ps, settings, say, save = _research(home, tmp_path)
    say(area="options")
    save("plan", PLAN)
    save("step-results-2", RESULTS(1))
    assert not say(step=2).startswith("Error") and ps.get("idea").study == 1


def test_a_weak_idea_closes_early_and_owes_only_what_it_did(home, tmp_path):
    ps, settings, say, save = _research(home, tmp_path)
    say(area="options")
    save("plan", PLAN)
    save("step-results", RESULTS(1, 2))
    say(step=3)
    closed = say(state="closed", outcome="Too small to pay the costs.")
    assert not closed.startswith("Error") and "to-do list" in closed
    pages = research.pages_by_project(research.wikis(settings, tmp_path))["idea"]
    assert [a for a, _ in check.project_gaps(ps.get("idea"), pages)] == ["no conclusions page in the wiki"]


def test_without_a_wiki_the_project_says_so_once(home, tmp_path):
    from sophie_code.projects import plugin

    ps, settings, say, _ = _research(home, tmp_path)
    settings.wiki_dir = str(tmp_path / "nowhere")
    assert "SOPHIE_WIKI_DIR" in say(area="options", step=1) and say(step=2).startswith("Error: there is no wiki")
    assert [a for a, _ in check.project_gaps(ps.get("idea"), [], has_wiki=False)] == ["there is no wiki to keep its pages in"]
    assert "project_research_save(topic='plan')" not in plugin.build_prompt(ps, "idea", settings, tmp_path)


def test_runs_before_the_rule_are_counted(home, tmp_path):
    from types import SimpleNamespace

    from sophie_code.projects import steps
    from sophie_code.quant.home import QuantHome
    from sophie_code.quant.trials import TrialLedger

    ps, settings, say, save = _research(home, tmp_path)
    say(area="options")
    ledger = TrialLedger(QuantHome(root=home / "quant", data_dir=home, qlib_python=home))
    ledger.record("idea", SimpleNamespace(design_hash=lambda: "d1", to_dict=dict), "r1", "ok")
    ps.update("idea", step=5)
    ps.update("idea", reached={"1": "2020-01-01T00:00:00", "5": "2099-01-01T00:00:00"})
    assert steps.early_runs(home, ps.get("idea")) == 1 and "1 design(s)" in steps.run_note(home, "idea")
    ps.update("idea", bars={"synthesis/idea-simple-test": {"at": "2020-01-02T00:00:00", "sha": "x"}})
    assert steps.early_runs(home, ps.get("idea")) == 0 and steps.run_note(home, None) == ""


def test_the_store_checks_the_step(home):
    from sophie_code.projects import steps, store

    assert store.LAST_STEP == len(steps.STEPS)
    assert list(ProjectStore(home).update("puts", step=2).reached) == ["1", "2"]  # it began somewhere: runs are counted from then
    for bad in (-1, 11, "3", True):
        with pytest.raises(ProjectError):
            ProjectStore(home).update("puts", step=bad)


def test_projects_saved_with_nine_steps_are_renumbered(home):
    import json

    ps = ProjectStore(home)
    for slug, step, reached in (("old-ai", 8, {"1": "a", "8": "b"}), ("old-freeze", 9, {"1": "a", "9": "c"}), ("old-test", 5, {"5": "d"})):
        ps.create(slug)
        f = ps.dir(slug) / "project.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        data.pop("steps_version", None)
        f.write_text(json.dumps({**data, "kind": "factors", "step": step, "reached": reached}), encoding="utf-8")
    assert (ps.get("old-ai").step, ps.get("old-ai").reached) == (9, {"1": "a", "9": "b"})  # AI is step 9 now
    assert (ps.get("old-freeze").step, ps.get("old-freeze").reached) == (10, {"1": "a", "10": "c"})
    assert ps.get("old-test").step == 5 and ps.get("old-test").reached == {"5": "d"}
    ps.update("old-freeze", outcome="x")  # saved once in the new numbering, it is not moved again
    assert ps.get("old-freeze").step == 10 and ps.get("new-one") is None
    assert ps.create("new-one").steps_version == 2
