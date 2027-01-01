"""Projects: the store, the plugin (prompt, tools, skills), quant run tagging, /project, the TUI
flow (open, track threads, leave) and the viewer's Projects tab. Offline."""

from __future__ import annotations

import re
import asyncio
import json
import urllib.request

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent, skill_sources
from sophie_code.extensions.plugins import PluginContext
from sophie_code.projects import plugin as project_plugin
from sophie_code.projects import views
from sophie_code.projects.store import ProjectError, ProjectStore, slugify
from sophie_code.ui.app import SophieApp

from .conftest import scripted


def _skill(folder, name, desc="does a thing"):
    d = folder / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n\nSteps.\n", encoding="utf-8")


# ---- store -------------------------------------------------------------------------------------

def test_store_create_find_threads_and_progress(tmp_path):
    store = ProjectStore(tmp_path / "home")
    assert slugify("SPX Put Writing!") == "spx-put-writing"
    with pytest.raises(ProjectError):
        slugify("list")
    p = store.create("SPX Put Writing", folder=tmp_path, description="short puts on SPX")
    assert store.find("spx put writing").slug == p.slug == "spx-put-writing"
    with pytest.raises(ProjectError, match="exists"):
        store.create("spx-put-writing")
    store.touch_thread(p.slug, "t1")
    store.touch_thread(p.slug, "t2")
    store.touch_thread(p.slug, "t1")  # back to t1: it becomes the newest
    assert [t["id"] for t in store.get(p.slug).threads] == ["t2", "t1"]
    store.add_progress(p.slug, "loaded the chain", done=["registered spx_2021"], next_steps=["run the 30d put"],
                       notes="delta bands wide", thread_id="t1")
    store.add_progress(p.slug, "first backtest", next_steps=["sweep exit_dte", "check OOS"])
    entries = store.progress(p.slug)
    assert [e.summary for e in entries] == ["loaded the chain", "first backtest"]
    assert views.next_steps(entries[-1].body) == ["sweep exit_dte", "check OOS"]
    assert "_thread t1_" in entries[0].body
    with pytest.raises(ProjectError):
        store.add_progress(p.slug, "  ")


# ---- plugin ------------------------------------------------------------------------------------

def test_plugin_prompt_tools_and_project_skills(settings, workspace):
    store = ProjectStore(settings.home)
    p = store.create("alpha", folder=workspace)
    _skill(settings.home / "skills", "quant-rules")
    store.update(p.slug, skills=["quant-rules", "gone-skill"])
    store.add_progress(p.slug, "set up", next_steps=["run the baseline"])
    s = settings.with_(project=p.slug)
    assert skill_sources(s, workspace)[0][0] == "project"  # the project's own skills come first

    plug = project_plugin.load(PluginContext(s, llm=None, cwd=workspace))
    assert "## Project: alpha" in plug.prompt and "run the baseline" in plug.prompt
    assert "/~sophie/skills/quant-rules/SKILL.md" in plug.prompt and "gone-skill`: (not found" in plug.prompt
    assert plug.ask_before == ["project_skill_save"] and plug.status() == "project alpha"
    tools = {t.name: t for t in plug.tools}

    out = tools["project_progress"].invoke({"summary": "baseline done", "done": ["ran it"], "next_steps": ["sweep"]},
                                           config={"configurable": {"thread_id": "th-9"}})
    assert "Saved progress" in out and "_thread th-9_" in store.progress(p.slug)[-1].body
    out = tools["project_skill_save"].invoke({"name": "spx-layout", "description": "where the chain lives",
                                              "body": "D:/sophie-data"})
    assert (store.skills_dir(p.slug) / "spx-layout" / "SKILL.md").is_file() and "spx-layout" in store.get(p.slug).skills
    assert "Error" in tools["project_skill_save"].invoke({"name": "Bad Name", "description": "x", "body": "y"})
    out = tools["project_update"].invoke({"description": "SPX research", "add_skills": ["nope"], "remove_skills": ["gone-skill"]})
    assert "Not found (not added): nope" in out
    assert store.get(p.slug).description == "SPX research" and "gone-skill" not in store.get(p.slug).skills

    assert project_plugin.load(PluginContext(settings, llm=None, cwd=workspace)) is None  # no project open
    with pytest.raises(ProjectError):
        project_plugin.load(PluginContext(settings.with_(project="missing"), llm=None, cwd=workspace))


def test_quant_runs_are_tagged_with_the_project(tmp_path):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    from sophie_code.quant import datasets, engines, runner
    from sophie_code.quant.home import QuantHome
    from sophie_code.quant.store import RunStore

    class Flat(engines.Engine):
        name, role, summary = "flat_test", "bars", "x"

        def version(self):
            return "flat/1"

        def guide(self):
            return ""

        def run(self, spec, ds, workdir):
            idx = pd.bdate_range("2023-01-02", periods=30)
            return engines.EngineResult(equity=pd.Series(range(100, 130), index=idx, dtype=float))

    engines.engine_classes()
    engines.register(Flat)
    try:
        home = QuantHome(root=tmp_path / "home" / "quant", data_dir=tmp_path, qlib_python=tmp_path)
        f = tmp_path / "b.csv"
        f.write_text("date,symbol,close\n2023-01-02,SPY,1\n")
        datasets.add(home, "b", str(f), "bars")
        spec = {"engine": "flat_test", "data": "b", "params": {}}
        run = runner.run_spec(home, spec, project="alpha")
        runner.run_spec(home, spec, project="beta")  # same run from the store, tagged again
        runner.run_spec(home, {**spec, "params": {"x": 1}})  # outside any project
        store = RunStore(home)
        assert store.projects_of(run["run_id"]) == ["alpha", "beta"]
        assert [r["run_id"] for r in store.list(project="alpha")] == [run["run_id"]]
        assert len(store.list()) == 2
        assert len(views.project_runs(tmp_path / "home", "beta")) == 1
    finally:
        engines._REGISTRY.pop("flat_test", None)


# ---- /project and the TUI ------------------------------------------------------------------------

def test_project_command_opens_tracks_and_leaves(settings, workspace, tmp_path, no_browser):
    from sophie_code.extensions import viewer

    other = tmp_path / "elsewhere"
    other.mkdir()
    llm = scripted(AIMessage(content="Picking up: run the baseline."), AIMessage(content="ok"))
    agent = build_agent(settings, cwd=other, checkpointer=InMemorySaver(), llm=llm)
    store = ProjectStore(settings.home)
    p = store.create("alpha", folder=workspace)
    store.add_progress(p.slug, "set up", next_steps=["run the baseline"])
    app = SophieApp(agent, agent.graph.checkpointer)
    shown = []

    async def go():
        from textual.widgets import Markdown

        async with app.run_test(size=(110, 40)) as pilot:
            app.query_one("#prompt").value = "/project alpha"
            await pilot.press("enter")
            await pilot.pause(0.3)
            assert app.agent.settings.project == "alpha" and app.agent.cwd == workspace.resolve()
            # the card lands in the new conversation, after its banner (not wiped by the log reset)
            log = list(app.query_one("#log").children)
            assert "banner" in log[0].classes
            shown.extend(w.source for w in log if isinstance(w, Markdown))
            assert any(pl.name == "project" for pl in app.agent.plugins)
            first_thread = app.thread_id
            app.query_one("#prompt").value = "continue"
            await pilot.press("enter")
            for _ in range(100):
                await pilot.pause(0.05)
                if not app.running:
                    break
            infos = []
            real_info = app.info
            app.info = lambda text, *a: (infos.append(str(text)), real_info(text, *a))
            app.running = True  # mid-turn: leaving is refused, and says nothing about having left
            app.query_one("#prompt").value = "/project off"
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert app.agent.settings.project == "alpha" and not any("left project" in t for t in infos)
            app.running = False
            app.query_one("#prompt").value = "/project off"
            await pilot.press("enter")
            await pilot.pause(0.3)
            assert any("left project alpha" in t for t in infos)
            return first_thread

    try:
        first_thread = asyncio.run(go())
    finally:
        viewer.stop_viewer(workspace)
    assert any(u.endswith("/projects?slug=alpha") for u in no_browser)  # the project's page opened
    assert any("Project alpha" in t and "run the baseline" in t for t in shown)  # the card with Next
    assert [t["id"] for t in store.get("alpha").threads] == [first_thread]
    assert app.agent.settings.project is None


def test_project_command_creates_lists_saves(monkeypatch, tmp_path):
    from sophie_code.ui.commands import COMMANDS

    home, cwd = tmp_path / "home", tmp_path / "ws"
    cwd.mkdir()

    class FakeApp:
        def __init__(self):
            self.agent = type("A", (), {"settings": type("S", (), {"home": home, "project": None})(), "cwd": cwd})()
            self.checkpointer = None
            self.msgs, self.opened, self.submitted = [], [], []

        def markdown(self, t):
            self.msgs.append(t)

        def info(self, t, *a):
            self.msgs.append(t)

        def open_project(self, slug, then=None):
            self.opened.append(slug)
            self.agent.settings.project = slug
            if then:
                then()
            return True

        def leave_project(self, then=None):
            self.agent.settings.project = None
            if then:
                then()
            return True

        def submit(self, text, shown=None):
            self.submitted.append(shown)

        def show_project_viewer(self):
            self.submitted.append("viewer")

    app, cmd = FakeApp(), COMMANDS["/project"]
    cmd.run(app, "")
    assert "No projects yet" in app.msgs[-1]
    cmd.run(app, "Vol Study")
    assert app.opened == ["vol-study"] and "created" in app.msgs[-1] and app.submitted == ["viewer"]
    app.submitted.clear()
    assert ProjectStore(home).get("vol-study").folder == str(cwd.resolve())
    cmd.run(app, "list")
    assert "Vol Study" in app.msgs[-1] and "◀" in app.msgs[-1]
    cmd.run(app, "save")
    assert app.submitted == ["/project save"]
    cmd.run(app, "list!")  # punctuation only differs: still a name, and a reserved one
    assert "subcommand" in app.msgs[-1]
    # archive hides it from the list; list all shows it; opening unarchives
    cmd.run(app, "archive")
    assert "archived project Vol Study" in app.msgs[-1]
    cmd.run(app, "list")
    assert "Vol Study" not in app.msgs[-1] and "archived" in app.msgs[-1]
    cmd.run(app, "list all")
    assert "Vol Study" in app.msgs[-1]
    cmd.run(app, "vol study")
    assert ProjectStore(home).get("vol-study").archived is False
    # delete says what goes and waits for "yes"; then the open project is left and deleted for good
    cmd.run(app, "delete vol study")
    assert "for good?" in app.msgs[-1] and "delete vol study yes" in app.msgs[-1]
    assert ProjectStore(home).get("vol-study") is not None
    cmd.run(app, "delete vol study yes")
    assert "deleted project Vol Study" in app.msgs[-1] and ProjectStore(home).get("vol-study") is None
    assert app.agent.settings.project is None
    assert not (home / "projects" / "vol-study").exists()
    cmd.run(app, "delete")
    assert "usage" in app.msgs[-1]
    cmd.run(app, "delete nope")
    assert "no project 'nope'" in app.msgs[-1]


def test_project_list_is_numbered_and_numbers_open_and_delete(tmp_path):
    import time

    from sophie_code.ui.commands import COMMANDS

    home = tmp_path / "home"
    store = ProjectStore(home)
    for name in ("old", "mid", "newest"):
        store.create(name)
        time.sleep(1.05)  # `updated` has one-second resolution; the list is newest first

    class FakeApp:
        def __init__(self):
            self.agent = type("A", (), {"settings": type("S", (), {"home": home, "project": None})(), "cwd": tmp_path})()
            self.checkpointer, self.msgs, self.opened = None, [], []

        def markdown(self, t):
            self.msgs.append(t)

        def info(self, t, *a):
            self.msgs.append(t)

        def open_project(self, slug, then=None):
            self.opened.append(slug)
            return True

        def show_project_viewer(self):
            pass

    app, cmd = FakeApp(), COMMANDS["/project"]
    cmd.run(app, "")  # a bare /project lists every project, numbered
    table = app.msgs[-1]
    assert table.splitlines()[0].startswith(" 1  newest · ") and " 2  mid · " in table and " 3  old · " in table
    assert "|" not in table and "\n\n" not in table      # one plain line per project
    store.update("old")  # the order changes on disk; the numbers still mean what was shown
    cmd.run(app, "2")
    assert app.opened == ["mid"]
    cmd.run(app, "delete 3")
    assert "Delete old for good?" in app.msgs[-1]
    cmd.run(app, "delete 3 yes")
    assert "deleted project old" in app.msgs[-1] and store.get("old") is None
    cmd.run(app, "list")
    assert " 2  mid · " in app.msgs[-1] and " old · " not in app.msgs[-1]
    cmd.run(app, "status")
    assert "no project is open" in app.msgs[-1]
    cmd.run(app, "7")  # a number outside the list would be a project name, and digits only are refused
    assert "would read as a number" in app.msgs[-1] and store.get("7") is None


# ---- auto-save -------------------------------------------------------------------------------------

def test_auto_entry_is_rewritten_per_conversation(tmp_path):
    store = ProjectStore(tmp_path)
    store.create("alpha")
    store.add_progress("alpha", "by hand", next_steps=["a"])
    store.add_progress("alpha", "auto one", thread_id="t1", auto=True)
    store.add_progress("alpha", "auto two", thread_id="t1", auto=True)  # replaces auto one
    assert [e.summary for e in store.progress("alpha")] == ["by hand", "auto two"]
    store.add_progress("alpha", "other thread", thread_id="t2", auto=True)
    store.add_progress("alpha", "model saved", thread_id="t2")
    store.add_progress("alpha", "auto three", thread_id="t2", auto=True)  # after a model save: appended
    assert [e.summary for e in store.progress("alpha")] == ["by hand", "auto two", "other thread", "model saved",
                                                           "auto three"]
    assert store.is_auto(store.progress("alpha")[-1], "t2")
    assert store.progress_file("alpha").read_text(encoding="utf-8").startswith("# alpha — progress")


def test_autosave_summarises_unless_the_model_saved(tmp_path):
    from langchain_core.messages import HumanMessage, ToolMessage

    from sophie_code.projects import autosave

    store = ProjectStore(tmp_path)
    store.create("alpha")
    seen = []

    class LLM:
        def invoke(self, msgs):
            seen.append(msgs[0].content)
            return AIMessage(content='Here: {"summary": "parser fixed", "done": ["fix"], "next_steps": ["ship"], '
                                     '"notes": ""}')

    edit = AIMessage(content="", tool_calls=[{"name": "edit_file", "args": {"file_path": "/a.py"}, "id": "1"}])
    msgs = [HumanMessage(content="fix the parser"), edit,
            ToolMessage(content="ok", tool_call_id="1", name="edit_file"), AIMessage(content="Fixed.")]
    e = autosave.autosave(store, "alpha", LLM(), msgs, "t1")
    assert e.summary == "parser fixed" and "**Next**\n- ship" in e.body and store.is_auto(e, "t1")
    assert "/a.py" in seen[0] and "fix the parser" in seen[0]
    saved = [HumanMessage(content="save"), AIMessage(content="", tool_calls=[
        {"name": "project_progress", "args": {}, "id": "2"}]),
        ToolMessage(content="Saved", tool_call_id="2", name="project_progress"), AIMessage(content="done")]
    assert autosave.autosave(store, "alpha", LLM(), saved, "t1") is None and len(seen) == 1
    assert autosave.parse("no json here\nmore")["summary"] == "no json here"


def test_tui_turn_in_a_project_autosaves(settings, workspace):
    llm = scripted(AIMessage(content="Did the thing."), AIMessage(content="a title"),
                   AIMessage(content='{"summary": "thing done", "next_steps": ["next thing"]}'))
    agent = build_agent(settings.with_(project="alpha"), cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    store = ProjectStore(settings.home)
    store.create("alpha", folder=workspace)
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            app.query_one("#prompt").value = "do the thing"
            await pilot.press("enter")
            for _ in range(100):
                await pilot.pause(0.05)
                if store.progress("alpha"):
                    break

    asyncio.run(go())
    entries = store.progress("alpha")
    assert len(entries) == 1 and store.is_auto(entries[0], app.thread_id)


def test_store_guards_paths_and_reads_hand_edited_entries(tmp_path):
    import time

    store = ProjectStore(tmp_path / "home")
    p = store.create("alpha")
    assert store.get("../alpha") is None and store.get("") is None
    with pytest.raises(ProjectError):
        store.dir("../../etc")
    with store.progress_file(p.slug).open("a", encoding="utf-8") as fh:
        fh.write("\n## 2026-12-25 - hand edited with a hyphen\n\nbody\n"
                 "\n## 2026-12-26 09:00 \u2013 en dash\n\n**Next**\n- do it\n")
    entries = store.progress(p.slug)
    assert [e.summary for e in entries] == ["hand edited with a hyphen", "en dash"]
    assert views.next_steps(entries[-1].body) == ["do it"]
    before = store.get(p.slug).updated
    time.sleep(1.1)
    store.add_progress(p.slug, "stamped")
    assert store.get(p.slug).updated > before  # stamped under the same lock as the append


def test_skill_save_says_created_or_updated(settings, workspace):
    store = ProjectStore(settings.home)
    store.create("alpha", folder=workspace)
    plug = project_plugin.load(PluginContext(settings.with_(project="alpha"), llm=None, cwd=workspace))
    save = {t.name: t for t in plug.tools}["project_skill_save"]
    first = save.invoke({"name": "layout", "description": "d", "body": "b"})
    assert first.startswith("Created") and "next /project open or /reload" in first
    second = save.invoke({"name": "layout", "description": "d", "body": "b2"})
    assert second.startswith("Updated") and "already a default" in second


# ---- viewer ------------------------------------------------------------------------------------

def test_viewer_projects_tab(tmp_path):
    from sophie_code.extensions import viewer

    home = tmp_path / "home"
    store = ProjectStore(home)
    p = store.create("alpha", folder=tmp_path, description="desc <b>")
    store.touch_thread(p.slug, "th-1")
    store.add_progress(p.slug, "did **things**", done=["a"], next_steps=["b"])
    server = viewer.UnifiedViewerServer(home=home, cwd=tmp_path, port=0).start()
    try:
        def get(path):
            try:
                with urllib.request.urlopen(server.url + path, timeout=5) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as exc:
                return exc.code, exc.read().decode()

        code, html = get("/projects")
        assert code == 200 and "SOPHIE Viewer — Projects" in html and "__HAS_" not in html
        listing = json.loads(get("/api/projects")[1])["projects"]
        assert listing[0]["slug"] == "alpha" and listing[0]["entries"] == 1 and listing[0]["threads"] == 1
        detail = json.loads(get("/api/project?slug=alpha")[1])
        assert detail["description"] == "desc <b>" and detail["progress"][0]["summary"] == "did **things**"
        assert detail["threads"][0]["id"] == "th-1"
        assert get("/api/project?slug=../x")[0] == 404 and get("/api/project?slug=nope")[0] == 404
        assert 'href="/projects"' in get("/sqlite")[1]
    finally:
        server.stop()


def test_a_projects_audio_gets_a_button_per_file(tmp_path):
    """A project result read aloud (projects/<slug>/notebooklm/audio/*.mp3) is one big button each on its page: one click
    plays it. The page code is in viewer_projects.BODY; only the data and the link need the server."""
    from sophie_code.extensions import viewer, viewer_projects

    home = tmp_path / "home"
    store = ProjectStore(home)
    store.create("spoken", folder=tmp_path, description="a result read aloud")
    store.create("quiet", folder=tmp_path)
    for name in ("summary_en.mp3", "summary_zh.mp3"):
        folder = store.notebooklm_dir("spoken") / "audio"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"ID3" + b"\0" * 1024)
    server = viewer.UnifiedViewerServer(home=home, cwd=tmp_path, port=0).start()
    try:
        def get(path):
            with urllib.request.urlopen(server.url + path, timeout=5) as r:
                return r.status, r.read(), r.headers.get("Content-Type")

        spoken = json.loads(get("/api/project?slug=spoken")[1])["notebooklm_files"]
        assert [(f["path"], f["kind"]) for f in spoken] == [("audio/summary_en.mp3", "audio"), ("audio/summary_zh.mp3", "audio")]
        assert json.loads(get("/api/project?slug=quiet")[1])["notebooklm_files"] == []  # no audio: no buttons
        code, page, _ = get("/projects")
        body = page.decode("utf-8")
        assert code == 200 and 'id: "audio", html: audioPart' in body and 'class="audio-btn"' in body
        assert "Listen to the summary" in body and "AUDIO_LANG" in body
        code, audio, ctype = get("/projects/file?slug=spoken&path=audio/summary_en.mp3")
        assert code == 200 and ctype == "audio/mpeg" and audio.startswith(b"ID3")
        assert "function audioPart(" in viewer_projects.BODY and "function audioName(" in viewer_projects.BODY
        # the language comes from the file name's suffix, and an unknown suffix still says something
        assert "{en: \"English\"" in viewer_projects.BODY and "<strong>${esc(a.lang)}</strong>" in viewer_projects.BODY
    finally:
        server.stop()


def test_one_shot_runs_are_project_conversations(settings, workspace, capsys):
    from sophie_code.cli import run_once

    store = ProjectStore(settings.home)
    store.create("alpha", folder=workspace)
    agent = build_agent(settings.with_(project="alpha"), cwd=workspace, checkpointer=InMemorySaver(),
                        llm=scripted(AIMessage(content="done")))
    assert run_once(agent, "continue", auto_approve=False, quiet=True) == 0
    assert len(store.get("alpha").threads) == 1


def test_project_viewer_can_be_turned_off(settings, workspace, no_browser):
    from sophie_code.extensions import viewer

    ProjectStore(settings.home).create("alpha", folder=workspace)
    assert viewer.open_project_viewer(settings.with_(project_viewer=False), workspace, "alpha") is None
    assert no_browser == []
    try:
        url = viewer.open_project_viewer(settings, workspace, "alpha")
        assert url.endswith("/projects?slug=alpha") and no_browser == [url]
    finally:
        viewer.stop_viewer(workspace)


def test_resume_and_skills_lists_are_numbered(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from sophie_code.ui import commands
    from sophie_code.ui.commands import COMMANDS

    monkeypatch.setattr(commands, "recent_threads", lambda cp: ["t-new", "t-old"])
    skills = [SimpleNamespace(name="alpha", source="personal", path="/a", description="does a | b"),
              SimpleNamespace(name="beta", source="project", path="/b", description="other")]
    monkeypatch.setattr(commands, "body", lambda s: f"body of {s.name}")

    class FakeApp:
        thread_id = "t-old"
        checkpointer = None
        agent = SimpleNamespace(skills=lambda: skills)

        def __init__(self):
            self.msgs, self.resumed = [], []

        def markdown(self, t):
            self.msgs.append(t)

        def info(self, t, *a):
            self.msgs.append(t)

        def code(self, t, lexer="text"):
            self.msgs.append(t)

        def history(self, tid):
            return []

        def background(self, fn, then):
            then(fn())

        def resume(self, tid):
            self.resumed.append(tid)

    app = FakeApp()
    COMMANDS["/resume"].run(app, "")
    table = next(m for m in app.msgs if " 1  " in m)
    assert table.startswith(" 1  (empty) · 0 turns · t-new") and " 2  (empty)  ◀ open · 0 turns · t-old" in table
    monkeypatch.setattr(commands, "recent_threads", lambda cp: ["t-newer", "t-new", "t-old"])
    COMMANDS["/resume"].run(app, "2")  # what the list showed as 2, not the current second
    assert app.resumed == ["t-old"]
    COMMANDS["/skills"].run(app, "")
    assert " 1  /alpha · SOPHIE (personal) — does a | b" in app.msgs[-1] and " 2  /beta · open project" in app.msgs[-1]
    COMMANDS["/skills"].run(app, "2")
    assert app.msgs[-1] == "body of beta"


def test_skills_from_claude_code_and_antigravity(monkeypatch, tmp_path, settings):
    """SOPHIE_SKILL_DIRS (default: Claude Code's and Antigravity's folders) are read in place, mounted for
    the file tools as /~skills/<label>/, listed by folder in /skills; a folder named twice is listed once."""
    from types import SimpleNamespace

    from sophie_code.core import agent
    from sophie_code.ui.commands import COMMANDS

    home = tmp_path / "user"
    for rel, name in ((".claude/skills", "shared"), (".claude/skills", "from-claude"),
                      (".gemini/config/skills", "shared"), (".gemini/config/skills", "from-agy")):
        (home / rel / name).mkdir(parents=True, exist_ok=True)
        (home / rel / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {rel}: x\n---\nbody", encoding="utf-8")
    for var in ("USERPROFILE", "HOME"):   # what ~ expands to, for SOPHIE_SKILL_DIRS and Path.home()
        monkeypatch.setenv(var, str(home))
    from sophie_code import config

    monkeypatch.delenv("SOPHIE_SKILL_DIRS")   # unset: the default, Claude Code's then Antigravity's
    assert config._skill_dirs() == tuple(config.DEFAULT_SKILL_DIRS.split(";"))
    s = settings.with_(skill_dirs=config._skill_dirs() + (str(home / ".claude" / "skills"),))   # named twice
    labels = [lbl for lbl, _, _ in agent.skill_sources(s, tmp_path)]
    assert "extra" not in labels and labels.index("claude") < labels.index("antigravity")
    monkeypatch.setenv("SOPHIE_SKILL_DIRS", "")
    assert config._skill_dirs() == ()                                       # empty in the .env: none
    found = {sk.name: sk for sk in agent.discover(agent.skill_sources(s, tmp_path))}
    assert found["shared"].source == "claude" and found["from-agy"].source == "antigravity"
    assert found["from-agy"].virtual_path == "/~skills/antigravity/from-agy/SKILL.md"

    msgs = []
    fake = SimpleNamespace(skills=lambda: list(found.values()), skill_sources=lambda: agent.skill_sources(s, tmp_path))
    app = SimpleNamespace(agent=fake, info=lambda t, *a: msgs.append(t), markdown=msgs.append, code=lambda *a: None)
    COMMANDS["/skills"].run(app, "")
    view = msgs[-1]
    assert view.startswith("Skill folders") and "Claude Code" in view and re.search(r"~/.gemini/config/skills +1 skill\n", view)
    assert view.index("/from-claude · Claude Code") < view.index("/from-agy · Antigravity")
    assert app.skills_listing == ["from-claude", "shared", "from-agy"]


# ---- research bundle and panel -----------------------------------------------------------------

def test_research_bundle_runs_staleness_panel_and_command(tmp_path, monkeypatch):
    import os
    import time

    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    from sophie_code.projects import bundle
    from sophie_code.quant import datasets, engines, runner
    from sophie_code.quant.home import QuantHome

    class Flat(engines.Engine):
        name, role, summary = "flat_bundle", "bars", "x"

        def version(self):
            return "flatb/1"

        def guide(self):
            return ""

        def run(self, spec, ds, workdir):
            idx = pd.bdate_range("2023-01-02", periods=30)
            trades = pd.DataFrame({"entry_date": idx[:3], "exit_date": idx[1:4], "pnl": [10.0, -4.0, 6.0]})
            return engines.EngineResult(equity=pd.Series(range(100, 130), index=idx, dtype=float), trades=trades)

    home = tmp_path / "home"
    store = ProjectStore(home)
    store.create("alpha", description="Short puts, 45 DTE.")
    _skill(store.skills_dir("alpha"), "short-put-protocol", "the protocol")
    store.add_progress("alpha", "baseline done", next_steps=["try a stop"])
    assert bundle.bundle_status(home, "alpha") is None
    engines.engine_classes()
    engines.register(Flat)
    try:
        qh = QuantHome(root=home / "quant", data_dir=tmp_path, qlib_python=tmp_path)
        f = tmp_path / "b.csv"
        f.write_text("date,symbol,close\n2023-01-02,SPY,1\n")
        datasets.add(qh, "b", str(f), "bars")
        runner.run_spec(qh, {"engine": "flat_bundle", "data": "b", "name": "base", "params": {}}, project="alpha")
        runner.run_spec(qh, {"engine": "flat_bundle", "data": "b", "name": "study#3", "params": {"x": 1}}, project="alpha")
        path, stats = bundle.build_bundle(home, "alpha")
        text = path.read_text(encoding="utf-8")
        assert path == store.dir("alpha") / "bundle.md" and stats["runs"] == 1          # the sweep trial left out
        assert "Short puts, 45 DTE." in text and "### Skill: short-put-protocol" in text and "baseline done" in text
        assert "## Backtest Results (1 runs)" in text and "Sample trades (first 10 of 3)" in text and "study#3" not in text
        status = bundle.bundle_status(home, "alpha")
        assert status["stale"] is False and status["bytes"] == stats["bytes"]
        # the panel: bundle preview, tearsheet flag
        payload = views.project_payload(home, "alpha")
        assert payload["bundle"]["preview"].startswith("# Research Bundle: alpha") and payload["bundle"]["stale"] is False
        assert all(r["has_tearsheet"] is False for r in payload["runs"])
        # a newer progress entry makes it out of date
        old = time.time() - 3600
        os.utime(path, (old, old))
        assert bundle.bundle_status(home, "alpha")["stale"] is True
    finally:
        engines._REGISTRY.pop("flat_bundle", None)

    # /project bundle: off the UI thread, refused outside a project; "bundle" is not a project name
    from sophie_code.ui.commands import COMMANDS

    with pytest.raises(ProjectError):
        slugify("bundle")
    msgs = []

    class FakeApp:
        def __init__(self, active):
            self.agent = type("A", (), {"settings": type("S", (), {"home": home, "project": active})(), "cwd": tmp_path})()
            self.checkpointer = None

        def info(self, t, *a):
            msgs.append(t)

        markdown = info

        def background(self, fn, then):
            then(fn())

    COMMANDS["/project"].run(FakeApp(None), "bundle")
    assert "open a project first" in msgs[-1]
    COMMANDS["/project"].run(FakeApp("alpha"), "bundle")
    assert "Research bundle built" in msgs[-1] and "summarize it" in msgs[-1]


def test_command_notes_reach_the_model_with_the_next_message(settings, workspace):
    from langchain_core.messages import HumanMessage

    llm = scripted(AIMessage(content="Got it: the bundle is ready."), AIMessage(content="title"))
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    app = SophieApp(agent, agent.graph.checkpointer)
    shown = []

    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            app.tell_model("/project bundle compiled the research bundle `x/bundle.md`. Next: offer NotebookLM.")
            app.query_one("#prompt").value = "what next?"
            await pilot.press("enter")
            for _ in range(100):
                await pilot.pause(0.05)
                if not app.running:
                    break
            assert app.model_notes == []                       # delivered once
            app.resume(app.thread_id)                          # the replay keeps the note off screen
            await pilot.pause(0.3)
            shown.extend(str(w.render()) for w in app.query(".user"))

    asyncio.run(go())
    human = [m for m in app.history(app.thread_id) if isinstance(m, HumanMessage)][0]
    assert human.content.startswith("<system-reminder>Since your last turn the user ran these SOPHIE commands")
    assert "x/bundle.md" in human.content and human.content.rstrip().endswith("what next?")
    assert any("what next?" in s for s in shown) and not any("system-reminder" in s for s in shown)


def test_bundle_note_prompt_and_tool(tmp_path, settings, workspace):
    from sophie_code.ui.commands import COMMANDS

    home = settings.home
    store = ProjectStore(home)
    store.create("alpha", folder=workspace)
    store.add_progress("alpha", "set up")
    notes, msgs = [], []

    class FakeApp:
        def __init__(self):
            self.agent = type("A", (), {"settings": type("S", (), {"home": home, "project": "alpha"})(),
                                        "cwd": workspace, "plugins": [type("P", (), {"name": "notebooklm"})()]})()
            self.checkpointer = None

        def info(self, t, *a):
            msgs.append(t)

        markdown = info

        def background(self, fn, then):
            then(fn())

        def tell_model(self, note):
            notes.append(note)

    COMMANDS["/project"].run(FakeApp(), "bundle")
    assert len(notes) == 1 and "bundle.md" in notes[0] and "nlm_add_source" in notes[0] and "nlm_create" in notes[0]
    assert "used once" in notes[0] and "cap" in notes[0]
    assert "made for Google NotebookLM" in notes[0] and "nlm_ask for a summary" in notes[0]
    # the project prompt knows the bundle; the model can compile one itself
    prompt = project_plugin.build_prompt(store, "alpha", settings, workspace)
    assert "Research bundle (for Google NotebookLM): `/~sophie/projects/alpha/bundle.md`" in prompt
    assert "project_bundle" in prompt and "nlm_ask NotebookLM for a summary" in prompt
    tools = {t.name: t for t in project_plugin.make_tools(store, "alpha", settings, workspace)}
    out = tools["project_bundle"].invoke({})
    assert out.startswith("Compiled ") and "nlm_add_source" in out and "summary" in out
