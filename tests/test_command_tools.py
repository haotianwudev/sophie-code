"""SOPHIE runs slash commands herself: command_view (read-only, at once) and command_run (asks first;
switching commands wait for the turn to end). core/command_bridge.py, tools/commands.py, ui/app.py."""

import asyncio

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core import command_bridge as bridge
from sophie_code.core.agent import build_agent
from sophie_code.tools.commands import command_run, command_view
from sophie_code.ui.app import SophieApp

from .conftest import scripted
from .test_tui import _drive


def test_access_levels():
    a = bridge.access
    assert a("/help")[0] == a("/model")[0] == a("/model", "all")[0] == a("/resume")[0] == "read"
    assert a("/project")[0] == a("/project", "status")[0] == a("/papers", "3")[0] == "read"
    assert a("/pipeline")[0] == a("/pipeline", "2")[0] == a("/options", "1")[0] == "read" and a("/pipeline", "status")[0] == "run"
    assert a("/model", "3")[0] == a("/resume", "2")[0] == a("/clear")[0] == a("/project", "spx puts")[0] == "after"
    assert a("/think", "off")[0] == "after" and a("/think")[0] == "read"
    assert a("/viewer")[0] == a("/project", "bundle")[0] == a("/terminal", "gh auth login")[0] == "run"
    assert a("/nlm", "status")[0] == "read" and a("/nlm", "use abc")[0] == "run"
    assert a("/remote", "status")[0] == "read" and a("/remote", "on")[0] == a("/remote", "off")[0] == "run"
    for never in (("/quit",), ("/mode",), ("/plan", "x"), ("/project", "delete 2 yes"),
                  ("/project", "save"), ("/papers", "import")):
        assert a(*never)[0] == "never", never
    assert a("/someplugin", "x")[0] == "run"   # unknown plugin commands ask first


def test_without_a_window():
    bridge.HOST = None
    assert "need the SOPHIE window" in command_view.invoke({"command": "/help"})
    assert "need the SOPHIE window" in command_run.invoke({"command": "/clear"})


def test_view_runs_at_once_and_returns_the_output(settings, workspace):
    view = AIMessage(content="", tool_calls=[{"name": "command_view", "id": "v1", "args": {"command": "/help"}}])
    wrong = AIMessage(content="", tool_calls=[{"name": "command_view", "id": "v2", "args": {"command": "/clear"}}])
    never = AIMessage(content="", tool_calls=[{"name": "command_run", "id": "v3", "args": {"command": "/mode"}}])
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(),
                        llm=scripted(view, wrong, never, AIMessage(content="done")))
    app = SophieApp(agent, agent.graph.checkpointer)
    asyncio.run(_drive(app, "what commands are there?", answers=["y"]))   # command_run asks first, even to be refused
    results = {m.tool_call_id: m.content for m in app.history(app.thread_id) if m.type == "tool"}
    assert "/model" in results["v1"] and "/project" in results["v1"]      # /help's text came back
    assert "use command_run" in results["v2"] and "not yours to run" in results["v3"]
    assert bridge.HOST is None                                             # the window detached on exit


def test_run_asks_then_a_switching_command_waits_for_the_turn(settings, workspace):
    run = AIMessage(content="", tool_calls=[{"name": "command_run", "id": "r1", "args": {"command": "/clear"}}])
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(),
                        llm=scripted(run, AIMessage(content="A new conversation starts after this answer.")))
    app = SophieApp(agent, agent.graph.checkpointer)
    first = app.thread_id
    asyncio.run(_drive(app, "start fresh please", answers=["y"]))     # approved
    results = [m.content for m in app.history(first) if m.type == "tool"]
    assert any("will run when this turn ends" in c for c in results)
    assert app.thread_id != first and app.after_turn == []                # /clear ran after the turn
    assert any("you asked for this after your last turn" in n for n in app.model_notes)


def test_view_waits_for_a_commands_background_part(settings, workspace, monkeypatch):
    from sophie_code.ui import commands

    monkeypatch.setattr(commands, "recent_threads", lambda cp: ["t-1"])
    view = AIMessage(content="", tool_calls=[{"name": "command_view", "id": "v1", "args": {"command": "/resume"}}])
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(),
                        llm=scripted(view, AIMessage(content="ok")))
    app = SophieApp(agent, agent.graph.checkpointer)
    asyncio.run(_drive(app, "which conversations do I have?"))
    out = next(m.content for m in app.history(app.thread_id) if m.type == "tool")
    assert out.startswith(" 1  (empty)") and "t-1" in out                # the list /resume builds in the background
