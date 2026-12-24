"""Typing "/" shows the commands, filtered as you type; ↑ ↓ Tab Enter Esc work the menu."""

import asyncio

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent
from sophie_code.ui.app import SophieApp
from sophie_code.ui.command_menu import Entry, match_commands

from .conftest import scripted


def test_matching_puts_prefix_matches_first():
    entries = [Entry("/plan", "[task]", "plan mode"), Entry("/plugins", "", "list plugins"),
               Entry("/help", "", "this list"), Entry("/explain", "", "help me plan", "skill")]
    assert [e.name for e in match_commands("/pl", entries)] == ["/plan", "/plugins", "/explain"]
    assert [e.name for e in match_commands("/", entries)][:3] == ["/help", "/plan", "/plugins"]  # skills last
    assert match_commands("/zzz", entries) == []


def _app(settings, workspace):
    skill = workspace / ".agents" / "skills" / "greet"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: greet\ndescription: Greet someone.\n---\nSay hi.\n", encoding="utf-8")
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    return SophieApp(agent, agent.graph.checkpointer)


def test_slash_opens_the_menu_and_typing_filters_it(settings, workspace):
    app = _app(settings, workspace)

    async def go():
        async with app.run_test() as pilot:
            menu = app.query_one("#cmdmenu")
            await pilot.press("/")
            everything = [e.name for e in menu.entries] if menu.display else []
            await pilot.press("p", "l")
            filtered = [e.name for e in menu.entries]
            await pilot.press("space")
            closed_on_space = not menu.display
            app.query_one("#prompt").value = ""
            await pilot.press("/", "g", "r")
            skill = [(e.name, e.kind) for e in menu.entries]
            await pilot.press("escape")
            return everything, filtered, closed_on_space, skill, menu.display, app.query_one("#prompt").value

    everything, filtered, closed_on_space, skill, still_open, prompt = asyncio.run(go())
    assert "/help" in everything and "/plan" in everything and "/greet" in everything
    assert filtered[:2] == ["/plan", "/plugins"]
    assert closed_on_space
    assert skill[0] == ("/greet", "skill")
    assert not still_open and prompt == "/gr"  # Esc closes the menu, keeps what you typed


def test_enter_runs_the_highlighted_command_and_tab_completes(settings, workspace):
    app = _app(settings, workspace)
    ran = []

    async def go():
        async with app.run_test() as pilot:
            app.markdown = lambda text: ran.append(text)
            await pilot.press("/", "p", "l")
            await pilot.press("down", "enter")  # /plan → ↓ → /plugins, which takes no arguments: runs
            await pilot.pause(0.1)
            after_run = app.query_one("#prompt").value
            await pilot.press("/", "p", "l", "a")
            await pilot.press("tab")
            completed = app.query_one("#prompt").value
            app.query_one("#prompt").value = ""
            await pilot.press("/", "b", "t", "w")
            await pilot.press("enter")  # /btw <question> needs arguments: completes, does not run
            btw = app.query_one("#prompt").value
            return after_run, completed, btw, app.query_one("#cmdmenu").display

    after_run, completed, btw, menu_open = asyncio.run(go())
    assert ran and ("plugins" in ran[0].lower() or "subagents" in ran[0].lower())  # /plugins output
    assert after_run == ""
    assert completed == "/plan " and btw == "/btw " and not menu_open
