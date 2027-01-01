"""Questions to the user (core/ask.py) and live to-do progress (core/progress.py), in every way in, offline."""

import asyncio
from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.cli import run_once
from sophie_code.core import ask, progress
from sophie_code.core.agent import build_agent, reject
from sophie_code.projects.store import ProjectStore
from sophie_code.telegram import TelegramBridge
from sophie_code.ui.app import SophieApp

from .conftest import scripted
from .test_telegram import FakeAPI

Q = {"question": "Which costs?", "options": ["2 bps", "5 bps"], "checked": "the plan page names none", "default": 2}


def calls(*tools):
    return AIMessage(content="", tool_calls=[{"name": n, "id": f"c{i}-{n}", "args": a} for i, (n, a) in enumerate(tools)])


def todos(*items):
    return calls(("write_todos", {"todos": [{"content": c, "status": s, **({"note": n} if n else {})} for c, s, n in items]}))


EDIT = ("edit_file", {"file_path": "/hello.py", "old_string": "hi", "new_string": "bye"})


def make(settings, workspace, *replies, saver=None):
    return build_agent(settings, cwd=workspace, checkpointer=saver or InMemorySaver(), llm=scripted(*replies))


def results(agent, tid, name="ask_user"):
    msgs = agent.graph.get_state({"configurable": {"thread_id": tid}}).values["messages"]
    return [m.content for m in msgs if isinstance(m, ToolMessage) and m.name == name]


async def until(pilot, done, tries=200):
    for _ in range(tries):
        await pilot.pause(0.03)
        if done():
            return
    raise AssertionError("it never happened")


def drive(app, answer, start="go"):
    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            if start:
                app.query_one("#prompt").value = start
                await pilot.press("enter")
            await until(pilot, lambda: app.question is not None)
            await answer(pilot)
            await until(pilot, lambda: not app.running and app.pending is None)
            return [str(w.border_subtitle) for w in app.query(".question")]

    return asyncio.run(go())


# ---- the pause itself ----------------------------------------------------------------------------------------------------

def test_answers_and_approvals_go_back_in_the_order_of_the_calls():
    p = ask.Pause({"action_requests": [{"name": n, "args": a} for n, a in (EDIT, ("ask_user", Q), EDIT, ("ask_user", {**Q, "question": "And?"}))]})
    assert p.answer("1") == "2 bps" and p.question.text == "And?"
    assert p.answer(None) == "5 bps" and p.question is None and len(p.gated["action_requests"]) == 2
    kinds = [d["type"] for d in p.resume(reject(2)).resume["decisions"]]
    assert kinds == ["reject", "respond", "reject", "respond"]


@pytest.mark.parametrize("typed, taken", [("2", "5 bps"), ("5 BPS", "5 bps"), ("7", "7"), ("3 bps, as last time", "3 bps, as last time")])
def test_a_number_the_words_or_free_text(typed, taken):
    assert ask.Question.of(Q).pick(typed) == taken


@pytest.mark.parametrize("bad", [{"options": ["one"]}, {"options": list("abcde")}, {"options": "a, b"}, {"default": 3}, {"checked": " "}, {"question": ""}])
def test_a_question_that_cannot_be_shown_never_pauses_and_says_what_to_fix(bad, settings, workspace):
    agent = make(settings, workspace, calls(("ask_user", {**Q, **bad})), AIMessage(content="ok"))
    cfg = {"configurable": {"thread_id": "t"}}
    out = agent.graph.invoke({"messages": [("user", "go")]}, cfg)
    assert "__interrupt__" not in out and out["messages"][-1].content == "ok"
    assert "rror" in results(agent, "t")[0]


def test_a_subagent_reports_the_question_instead_of_asking(settings, workspace):
    agent = make(settings, workspace, calls(("task", {"description": "look", "subagent_type": "general-purpose"})),
                 calls(("ask_user", Q)), AIMessage(content="open question: which costs?"), AIMessage(content="done"))
    out = agent.graph.invoke({"messages": [("user", "go")]}, {"configurable": {"thread_id": "t"}})
    assert "__interrupt__" not in out and out["messages"][-1].content == "done"


def test_without_a_checkpointer_there_is_no_question_to_pause_on(settings, workspace):
    agent = build_agent(settings, cwd=workspace, llm=scripted(AIMessage(content="x")))
    assert "ask_user" not in agent.graph.nodes["tools"].bound.tools_by_name


# ---- the window ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("auto", [False, True])
def test_the_window_waits_for_a_typed_answer_in_auto_mode_too(auto, settings, workspace):
    agent = make(settings, workspace, calls(("ask_user", Q)), AIMessage(content="used it"))
    app = SophieApp(agent, agent.graph.checkpointer, auto_approve=auto)

    async def answer(pilot):
        prompt = app.query_one("#prompt")
        assert app.focused is prompt
        await pilot.press("enter")            # a second Enter on the message before is no answer
        assert app.question is not None
        prompt.value = "/new"                 # a command is no answer either
        await pilot.press("enter")
        assert app.question is not None and prompt.value.startswith("/")   # the menu may complete it
        prompt.value = "3 bps [net]"
        await pilot.press("enter")

    assert "answered: 3 bps" in drive(app, answer)[0]
    assert "in their own words: 3 bps [net]" in results(agent, app.thread_id)[0]


def test_esc_takes_the_suggestion_and_then_the_edit_still_asks(settings, workspace):
    agent = make(settings, workspace, calls(("ask_user", Q), EDIT), AIMessage(content="done"))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def answer(pilot):
        await pilot.press("escape")
        await until(pilot, lambda: app.pending is not None and app.question is None)
        assert "hi" in (workspace / "hello.py").read_text(encoding="utf-8")
        await pilot.press("y")

    assert "assumed: 5 bps" in drive(app, answer)[0]
    assert results(agent, app.thread_id)[0].startswith("Assumption (no answer from the user): Which costs? → 5 bps\n")
    assert "bye" in (workspace / "hello.py").read_text(encoding="utf-8")


def test_nobody_answers_in_time(settings, workspace):
    agent = make(replace(settings, ask_timeout=0.01), workspace, calls(("ask_user", Q)), AIMessage(content="done"))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def answer(pilot):
        await until(pilot, lambda: app.question is None)

    assert "assumed: 5 bps" in drive(app, answer)[0]


def test_a_question_outlives_the_window(settings, workspace):
    saver = InMemorySaver()
    first = make(settings, workspace, calls(("ask_user", Q)), saver=saver)
    first.graph.invoke({"messages": [("user", "go")]}, {"configurable": {"thread_id": "t-old"}})
    agent = make(replace(settings, ask_timeout=0.001), workspace, AIMessage(content="on with 2 bps"), saver=saver)
    app = SophieApp(agent, saver, resume="t-old")

    async def answer(pilot):
        await pilot.pause(0.3)                # no clock on a question someone opened to read
        assert app.question is not None
        app.query_one("#prompt").value = "/new"  # and it does not hold the window
        await pilot.press("enter")
        await until(pilot, lambda: app.thread_id != "t-old" and app.question is None)
        app.resume("t-old")
        await until(pilot, lambda: app.question is not None)
        app.query_one("#prompt").value = "1"
        await pilot.press("enter")

    drive(app, answer, start="")
    assert "chose: 2 bps" in results(agent, "t-old")[0]
    assert app.history("t-old")[-1].content == "on with 2 bps"


# ---- the phone and the one-shot run --------------------------------------------------------------------------------------

def tap(data, mid=1):
    return {"callback_query": {"id": "cb", "from": {"id": 42}, "data": data, "message": {"chat": {"id": 1}, "message_id": mid}}}


def say(text):
    return {"message": {"from": {"id": 42}, "chat": {"id": 1}, "text": text}}


def test_the_phone_answers_with_a_button_or_words(settings, workspace):
    agent = make(settings, workspace, calls(("ask_user", Q)), calls(("ask_user", Q)), AIMessage(content="done"))
    api = FakeAPI()
    bridge = TelegramBridge(agent, agent.graph.checkpointer, api, allowed_user_id=42, mode="auto")
    bridge.handle_update(say("go"))
    rows = api.sent[-1][2]["inline_keyboard"]
    first = rows[0][0]["callback_data"]
    assert "Which costs?" in api.sent[-1][1] and len(rows) == 3 and len(first.encode()) <= 64
    bridge.handle_update(tap(first))
    assert api.edited[-1][3] == "answered: 2 bps"
    bridge.handle_update(tap(first))          # the old button does not answer the new question
    assert api.answered[-1][1] == "That question is closed" and bridge.asking is not None
    thread = bridge.thread_id
    bridge.handle_update(say("/new"))         # refused, as in the window
    assert bridge.thread_id == thread and "first" in api.sent[-1][1] and bridge.asking is not None
    bridge.handle_update(say("4 bps"))
    assert api.sent[-1][1] == "done"
    got = results(agent, bridge.thread_id)
    assert "chose: 2 bps" in got[0] and "own words: 4 bps" in got[1]


def test_a_question_reopened_on_the_phone_can_be_left(settings, workspace):
    agent = make(settings, workspace, calls(("ask_user", Q)), AIMessage(content="done"))
    agent.graph.invoke({"messages": [("user", "go")]}, {"configurable": {"thread_id": "t-old"}})
    bridge = TelegramBridge(agent, agent.graph.checkpointer, FakeAPI(), allowed_user_id=42)
    bridge.handle_update(say("/resume t-old"))
    assert bridge.asking is not None and bridge.reopened
    bridge.handle_update(say("/new"))
    assert bridge.asking is None and bridge.thread_id != "t-old"
    bridge.handle_update(say("/resume t-old"))
    bridge.handle_update(say("/data/costs.csv"))   # a path is an answer
    assert "own words: /data/costs.csv" in results(agent, "t-old")[0]


def test_the_phone_bridge_goes_on_when_nobody_answers(settings, workspace):
    agent = make(replace(settings, ask_timeout=0.0001), workspace, calls(("ask_user", Q)), AIMessage(content="done"))
    api = FakeAPI()
    bridge = TelegramBridge(agent, agent.graph.checkpointer, api, allowed_user_id=42)
    bridge.handle_update(say("go"))
    import time

    time.sleep(0.02)
    bridge.check_clock()
    assert api.edited[-1][3] == "assumed: 5 bps" and api.sent[-1][1] == "done"


def test_a_window_on_the_phone_takes_the_answer_from_either(settings, workspace, monkeypatch):
    agent = make(settings, workspace, calls(("ask_user", Q)), AIMessage(content="done"))
    app = SophieApp(agent, agent.graph.checkpointer)
    api = FakeAPI()

    async def answer(pilot):
        await until(pilot, lambda: api.sent)
        assert "waiting for your answer: Which costs?" in app._remote_progress()
        app._remote_receive(say("/new"))
        await until(pilot, lambda: "first" in api.sent[-1][1])
        assert app.question is not None
        app._remote_receive(tap(f"ask:{app.question.token}:1"))

    app._remote_api, app._remote_uid, app._remote_chat_id = api, 42, 1
    app._remote_poller = type("P", (), {"alive": True, "stop": lambda self: None})()
    api.answer_callback = lambda *a: None
    assert "answered: 2 bps" in drive(app, answer)[0]


def test_a_one_shot_run_assumes_and_logs_it(settings, workspace, capsys):
    agent = make(settings, workspace, calls(("ask_user", Q), EDIT), AIMessage(content="done"))
    assert run_once(agent, "go", auto_approve=True, quiet=False) == 0
    out = capsys.readouterr()
    assert "Which costs? → assumed: 5 bps" in out.err and out.out.strip() == "done"
    assert "bye" in (workspace / "hello.py").read_text(encoding="utf-8")


def test_with_both_wikis_she_looks_asks_and_writes_the_page(settings, workspace, tmp_path):
    from sophie_code.extensions.wiki import WikiStore

    for name, page, title in (("mine", "synthesis/costs", "Costs"), ("own", "research/rules", "Rules")):
        (tmp_path / name / "wiki").mkdir(parents=True)
        (tmp_path / name / "raw").mkdir()
        (tmp_path / name / "index.md").write_text("# Index\n", encoding="utf-8")
        WikiStore(tmp_path / name).write_page(path=page, title=title, body=f"## Overview\nThe {title} page names no cost.")
    s = replace(settings, wiki_dir=str(tmp_path / "mine"), self_wiki_dir=str(tmp_path / "own"))
    agent = make(s, workspace, calls(("wiki_read", {"path": "synthesis/costs"}), ("sophie_wiki_read", {"path": "research/rules"})),
                 calls(("ask_user", Q), ("wiki_write_page", {"path": "synthesis/costs", "title": "Costs", "body": "## Overview\n5 bps, assumed."})),
                 AIMessage(content="done"))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def answer(pilot):
        await pilot.press("escape")
        await until(pilot, lambda: app.pending is not None and app.question is None)   # the page is approved on its own
        await pilot.press("y")

    drive(app, answer)
    assert "names no cost" in results(agent, app.thread_id, "wiki_read")[0] and "names no cost" in results(agent, app.thread_id, "sophie_wiki_read")[0]
    assert "5 bps, assumed" in (tmp_path / "mine/wiki/synthesis/costs.md").read_text(encoding="utf-8")


# ---- the assumptions in the project's notes ------------------------------------------------------------------------------

def test_assumptions_reach_the_project_notes_whoever_saves_them(settings, workspace):
    from sophie_code.projects import autosave
    from sophie_code.projects.store import ProjectStore

    store = ProjectStore(settings.home)
    store.create("alpha", folder=workspace)
    agent = make(settings.with_(project="alpha"), workspace, calls(("ask_user", Q)), calls(("project_progress", {"summary": "tested", "notes": "run 7"})),
                 calls(("ask_user", {**Q, "question": "Which years?"})), AIMessage(content="done"))
    assert run_once(agent, "go", auto_approve=False, quiet=True) == 0   # auto-saves with the scripted model: it has no reply left
    assert "run 7\n\nAssumptions (the user did not answer):\n- Which costs? → 5 bps" in store.progress("alpha")[-1].body
    msgs = [HumanMessage("go"), *[ToolMessage(ask.Question.of(Q).reply(None), name="ask_user", tool_call_id="1")], AIMessage("done")]
    autosave.autosave(store, "alpha", scripted(AIMessage(content='{"summary": "s", "notes": "n"}')), msgs, "t")
    assert "- Which costs? → 5 bps" in store.progress("alpha")[-1].body
    saved = ToolMessage("Saved progress for project alpha", name="project_progress", tool_call_id="2")
    assert ask.assumptions([*msgs, saved]) == [] and not autosave.due([*msgs[:2], saved, msgs[2]])
    assert autosave.due([msgs[0], saved, *msgs[1:]])


# ---- progress ------------------------------------------------------------------------------------------------------------

def test_finished_items_stream_with_their_notes(settings, workspace, capsys):
    replies = (todos(("Check the data", "in_progress", ""), ("Run [it]", "pending", "")),
               todos(("Check the data", "completed", "14 days\nare missing"), ("Run [it]", "in_progress", "")),
               todos(("Check the data", "completed", ""), ("Run [it]", "completed", "")), AIMessage(content="done"))
    agent = make(settings, workspace, *replies)
    app = SophieApp(agent, agent.graph.checkpointer)
    lines, phone = [], []
    info = app.info
    app.info = lambda text, *a, **k: (lines.append(text), info(text, *a, **k))[1]
    app._remote_notice = phone.append

    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            app.query_one("#prompt").value = "go"
            await pilot.press("enter")
            await until(pilot, lambda: len(app.history(app.thread_id)) == 8 and not app.running)
            return str(app.query_one("#todos").render())

    panel = asyncio.run(go())
    assert "Check the data · 14 days are missing" in panel and "2/2" in panel   # the note stays when an update drops it
    assert [t for t in lines if "✔" in t] == ["  [green]✔[/] 1/2 Check the data: 14 days are missing", "  [green]✔[/] 2/2 Run \\[it]"]
    assert phone == ["To do:\n1. Check the data\n2. Run [it]", "✔ 1/2 Check the data: 14 days are missing", "✔ 2/2 Run [it]"]
    assert "No note on: Run [it]" in results(agent, app.thread_id, "write_todos")[-1]

    agent = make(settings, workspace, *replies)
    assert run_once(agent, "go", auto_approve=False, quiet=False) == 0
    assert "✔ 1/2 Check the data: 14 days are missing" in capsys.readouterr().err


@pytest.mark.parametrize("last, state, shown", [("completed", "", False), ("in_progress", "", True),
                                                ("in_progress", "active", True), ("in_progress", "closed", False)])
def test_the_to_do_panel_goes_away_when_the_work_is_done(settings, workspace, last, state, shown):
    if state:
        ProjectStore(settings.home).create("alpha", str(workspace))
        ProjectStore(settings.home).update("alpha", state=state)
        settings = replace(settings, project="alpha", project_autosave=False)
    agent = make(settings, workspace, todos(("Check", "completed", "ok"), ("Run", last, "ok")), AIMessage(content="done"))
    app = SophieApp(agent, agent.graph.checkpointer)
    during, move = [], app._todos_moved
    app._todos_moved = lambda new: (move(new), during.append(app.query_one("#todos").display))

    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            app.query_one("#prompt").value = "go"
            await pilot.press("enter")
            await until(pilot, lambda: len(app.history(app.thread_id)) == 4 and not app.running)
            ended = app.query_one("#todos").display
            app.query_one("#todos").display = not ended
            said, info = [], app.info
            app.info = lambda text, *a, **k: (said.append(text), info(text, *a, **k))[1]
            app.resume(app.thread_id)
            await until(pilot, lambda: any(t.startswith("resumed") for t in said))
            return ended, app.query_one("#todos").display

    assert asyncio.run(go()) == (shown, shown) and during == [True]
    assert ("Still open: Run." in results(agent, app.thread_id, "write_todos")[-1]) == (last != "completed")


def test_the_to_do_tool_the_prompt_names_exists(settings, workspace):
    agent = make(settings, workspace, AIMessage(content="x"))
    assert "`note`" in agent.graph.nodes["tools"].bound.tools_by_name["write_todos"].description


def test_two_items_with_the_same_words_keep_their_own_notes():
    old = [{"content": "test", "status": "completed", "note": "a"}, {"content": "test", "status": "in_progress"}]
    new = progress.merged(old, [{"content": "test", "status": "completed"}, {"content": "test", "status": "completed", "note": "b"}])
    assert [t["note"] for t in new] == ["a", "b"] and progress.tick_lines(old, new) == ["2/2 test: b"]


def test_where_the_list_stands():
    assert progress.now_at([]) == "" and progress.now_at([{"content": "a", "status": "completed"}]) == ""
    assert progress.now_at([{"content": "a", "status": "completed"}, {"content": "b", "status": "in_progress"}]) == "1 of 2 done, now: b"
