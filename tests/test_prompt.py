"""The multi-line prompt: Enter sends, Shift+Enter / Ctrl+J / backslash-Enter add a line."""

import asyncio

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent
from sophie_code.ui.app import SophieApp

from .conftest import scripted


def _app(settings, workspace, *replies):
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(),
                        llm=scripted(*(replies or (AIMessage(content="ok"),))))
    return SophieApp(agent, agent.graph.checkpointer)


def test_new_line_keys_then_enter_sends_the_whole_message(settings, workspace):
    app = _app(settings, workspace)

    async def go():
        async with app.run_test() as pilot:
            prompt = app.query_one("#prompt")
            await pilot.press(*"line one")
            await pilot.press("shift+enter")
            await pilot.press(*"line two")
            await pilot.press("ctrl+j")
            await pilot.press(*"line three\\")
            await pilot.press("enter")  # after a backslash: a new line, the backslash removed
            await pilot.press(*"four")
            before_send = prompt.value
            await pilot.press("enter")
            for _ in range(60):
                await pilot.pause(0.05)
                if not app.running and app.history(app.thread_id):
                    break
            return before_send, prompt.value, app.history(app.thread_id)

    before_send, after, msgs = asyncio.run(go())
    assert before_send == "line one\nline two\nline three\nfour"
    assert after == ""
    assert isinstance(msgs[0], HumanMessage) and msgs[0].content == "line one\nline two\nline three\nfour"


def test_value_setter_and_queue_restore_keep_lines(settings, workspace):
    app = _app(settings, workspace)

    async def go():
        async with app.run_test():
            prompt = app.query_one("#prompt")
            prompt.value = "a\nb"
            return prompt.value, prompt.cursor_location

    value, cursor = asyncio.run(go())
    assert value == "a\nb" and cursor == (1, 1)


def test_ctrl_c_copies_a_selection_instead_of_interrupting(settings, workspace, monkeypatch):
    from sophie_code.ui import clipboard

    copied = []
    monkeypatch.setattr(clipboard, "copy", lambda app, text: copied.append(text))
    app = _app(settings, workspace)

    async def go():
        async with app.run_test() as pilot:
            prompt = app.query_one("#prompt")
            prompt.value = "select me"
            prompt.select_all()
            await pilot.press("ctrl+c")
            return prompt.value

    assert asyncio.run(go()) == "select me" and copied == ["select me"]


def test_mouse_selection_is_copied_and_right_click_pastes(settings, workspace, monkeypatch):
    from textual import events

    from sophie_code.ui import clipboard

    copied = []
    monkeypatch.setattr(clipboard, "copy", lambda app, text: copied.append(text))
    monkeypatch.setattr(clipboard, "paste_text", lambda: "pasted\r\nline two")
    app = _app(settings, workspace)

    async def go():
        async with app.run_test() as pilot:
            banner = app.query_one(".banner")
            banner.text_select_all()          # what a mouse drag over the banner produces
            app.screen.post_message(events.TextSelected())
            await pilot.pause(0.1)
            await pilot.click("#prompt", button=3)  # right-click
            await pilot.pause(0.1)
            return app.query_one("#prompt").value

    pasted = asyncio.run(go())
    assert copied and "cwd" in copied[0]
    assert pasted == "pasted\nline two"
