"""The thinking text is hidden until the user asks for it (a click, Ctrl+R, SOPHIE_SHOW_THINKING)."""

import asyncio
from dataclasses import replace

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.config import Settings
from sophie_code.core.agent import build_agent
from sophie_code.ui.app import SophieApp
from sophie_code.ui.widgets import Thinking

from .conftest import scripted


def _app(settings, workspace):
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    return SophieApp(agent, agent.graph.checkpointer)


def _piece(app, text):
    if app.thinking is not None:
        app.thinking.flushed = 0.0  # as if 80 ms had passed
    app._stream(text, "")


def test_the_model_thinks_but_its_text_is_hidden_by_default(monkeypatch):
    monkeypatch.delenv("SOPHIE_SHOW_THINKING", raising=False)
    monkeypatch.delenv("SOPHIE_THINK", raising=False)
    assert Settings().show_thinking is False and Settings().think is True
    monkeypatch.setenv("SOPHIE_SHOW_THINKING", "1")
    assert Settings().show_thinking is True


def test_hidden_thinking_is_one_line_and_ctrl_r_shows_all_of_it_while_it_streams(settings, workspace):
    app = _app(replace(settings, show_thinking=False), workspace)

    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            log = app.query_one("#log")
            await pilot.pause(0.1)
            _piece(app, "line\n" * 60)
            _piece(app, "more\n" * 60)
            await pilot.pause(0.1)
            block = app.thinking
            hidden = (block.collapsed, block.outer_size.height)
            await pilot.press("ctrl+r")
            await pilot.pause(0.1)
            shown = (block.collapsed, block.body.shown.plain == block.buf)
            _piece(app, "last")
            await pilot.pause(0.3)
            follows = log.scroll_y == log.max_scroll_y > 0
            app._end_thinking()
            await pilot.pause(0.1)
            stays_open = not block.collapsed
            await pilot.press("ctrl+r")
            await pilot.pause(0.1)
            app._stream("a second thought", "")
            await pilot.pause(0.1)
            return hidden, shown, follows, stays_open, [w.collapsed for w in app.query(Thinking)]

    hidden, shown, follows, stays_open, after = asyncio.run(go())
    assert hidden == (True, 1)
    assert shown == (False, True)
    assert follows and stays_open
    assert after == [True, True]


def test_a_block_opened_after_it_was_hidden_has_its_whole_text(settings, workspace):
    app = _app(replace(settings, show_thinking=False), workspace)

    async def go():
        async with app.run_test() as pilot:
            await pilot.pause(0.1)
            _piece(app, "first ")
            _piece(app, "second")
            block = app.thinking
            app._end_thinking()
            await pilot.pause(0.1)
            folded = block.collapsed
            block.collapsed = False  # what a click on the title does
            await pilot.pause(0.1)
            return folded, block.body.shown.plain, block.body.size.height

    assert asyncio.run(go()) == (True, "first second", 1)
