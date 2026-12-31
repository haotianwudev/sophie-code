"""Copy and paste: mouse selections and double-clicks in the transcript and the prompt, paste wherever the focus is, /copy."""

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from textual import events
from textual.widgets import Markdown

from sophie_code.core.agent import build_agent
from sophie_code.core.messages import copy_of
from sophie_code.ui import clipboard
from sophie_code.ui.app import SophieApp
from sophie_code.ui.approvals import approval_widget

from .conftest import scripted

ANSWER = "The **mean** is 3.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```python\nx = 1\nif x:\n    y = 2\n```\n\nDone."
CODE = "x = 1\nif x:\n    y = 2"


@pytest.fixture
def copied(monkeypatch):
    out = []
    monkeypatch.setattr(clipboard, "copy", lambda app, text: out.append(text))
    monkeypatch.setattr(clipboard, "paste_text", lambda: "from outside\r\nline two")
    return out


def _drive(settings, workspace, steps, size=(80, 50)):
    """Run `steps(app, pilot, prompt)` in a SOPHIE window."""
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content=ANSWER)))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await steps(app, pilot, app.query_one("#prompt"))

    asyncio.run(go())


async def _drag(pilot, a, b):
    await pilot.mouse_down(offset=a)
    await pilot.hover(offset=b)
    await pilot.mouse_up(offset=b)
    await pilot.pause(0.05)


async def _ask(app, pilot, prompt, text="what is the mean?"):
    prompt.value = text
    await pilot.press("enter")
    for _ in range(80):
        await pilot.pause(0.05)
        if not app.running and app.history(app.thread_id):
            break
    await pilot.pause(0.1)


def test_dragging_over_the_prompt_copies_what_was_selected(settings, workspace, copied):
    async def steps(app, pilot, prompt):
        prompt.value = "hello prompt text"
        await pilot.pause()
        x, y = prompt.content_region.offset
        await _drag(pilot, (x + 6, y), (x + 12, y))
        assert copied == ["prompt"]
        await pilot.click("#prompt", offset=(4, 1))  # a plain click copies nothing
        await pilot.pause(0.05)
        assert copied == ["prompt"] and prompt.value == "hello prompt text"

    _drive(settings, workspace, steps)


def test_double_click_copies_a_whole_message_or_a_code_block(settings, workspace, copied):
    async def steps(app, pilot, prompt):
        await _ask(app, pilot, prompt)
        await pilot.click(app.query(".user").last(), times=2)
        await pilot.pause(0.6)
        await pilot.click(app.query("MarkdownFence").last(), offset=(4, 2), times=2)
        await pilot.pause(0.6)
        await pilot.click(app.query("MarkdownParagraph").last(), times=2)
        await pilot.pause(0.6)
        prompt.value = "a draft\nof two lines"
        await pilot.pause()
        await pilot.click("#prompt", offset=(4, 1), times=2)
        await pilot.pause(0.05)
        assert copied == ["what is the mean?", CODE, ANSWER, "a draft\nof two lines"]

    _drive(settings, workspace, steps)


def test_after_selecting_in_the_transcript_typing_goes_to_the_prompt(settings, workspace, copied):
    async def steps(app, pilot, prompt):
        await _ask(app, pilot, prompt)
        row = app.query(".user").last().content_region
        await _drag(pilot, (row.x + 2, row.y), (row.x + 5, row.y))
        await pilot.press("o", "k")
        assert copied == ["what"] and prompt.value == "ok"

    _drive(settings, workspace, steps)


def test_right_click_pastes_over_the_selection_and_leaves_the_cursor(settings, workspace, copied):
    async def steps(app, pilot, prompt):
        prompt.value = "ab"
        await pilot.press("left")
        await pilot.click("#prompt", button=3, offset=(20, 1))
        await pilot.pause(0.05)
        assert prompt.value == "afrom outside\nline twob"
        await pilot.press("ctrl+a")
        await pilot.click("#prompt", button=3)
        await pilot.pause(0.05)
        assert prompt.value == "from outside\nline two"

    _drive(settings, workspace, steps)


def test_keys_use_the_system_clipboard(settings, workspace, copied):
    async def steps(app, pilot, prompt):
        prompt.value = "one\ntwo"
        await pilot.press("ctrl+a", "ctrl+x")
        assert copied == ["one\ntwo"] and prompt.value == ""
        await pilot.press("ctrl+v")
        assert prompt.value == "from outside\nline two"
        prompt.value = ""
        app.query_one("#log").focus()
        await pilot.press("ctrl+v")
        assert prompt.value == "from outside\nline two" and app.focused is prompt

    _drive(settings, workspace, steps)


def test_a_terminal_paste_reaches_the_prompt_once_from_anywhere(settings, workspace, copied):
    async def steps(app, pilot, prompt):
        app.post_message(events.Paste("x\r\ny"))
        await pilot.pause(0.05)
        assert prompt.value == "x\ny"
        app.query_one("#log").focus()
        await pilot.pause()
        app.post_message(events.Paste("\rz"))
        await pilot.pause(0.05)
        assert prompt.value == "x\ny\nz" and app.focused is prompt
        app._ask({"action_requests": [{"name": "execute", "args": {"command": "ls -la"}}]})  # y / n / a must still work
        await pilot.pause(0.05)
        app.post_message(events.Paste("!"))
        await pilot.pause(0.05)
        assert prompt.value == "x\ny\nz!" and app.focused is None
        await pilot.click(app.approval_widget, times=2)
        await pilot.pause(0.05)
        assert copied == ["ls -la"] and app.focused is not prompt

    _drive(settings, workspace, steps)


def test_a_side_answer_can_be_copied(settings, workspace, copied):
    async def steps(app, pilot, prompt):
        app._show_btw("it was `a.py`")
        await pilot.pause(0.1)
        await pilot.click(app.query_one(".btw").query_one(Markdown), offset=(2, 0), times=2)
        await pilot.pause(0.05)
        assert copied == ["it was `a.py`"]

    _drive(settings, workspace, steps)


def test_copy_command(settings, workspace, copied):
    async def steps(app, pilot, prompt):
        app.slash("/copy")  # nothing said yet
        assert copied == []
        await _ask(app, pilot, prompt)
        for line in ("/copy", "/copy code", "/copy me", "/copy nonsense"):
            app.slash(line)
        assert copied == [ANSWER, CODE, "what is the mean?"]

    _drive(settings, workspace, steps)


def test_copy_of_leaves_out_reminders_and_attached_files():
    msgs = [HumanMessage("<system-reminder>/model: x</system-reminder>\nread @a.py please\n\n<file path=\"a.py\">\nx\n</file>"),
            AIMessage("- so:\n  ```\n  a\n    b\n  ```\n~~~sh\nls\n~~~"), HumanMessage("thanks"), AIMessage("")]
    assert copy_of(msgs[:1], "me") == "read @a.py please" and copy_of(msgs, "me") == "thanks"
    assert copy_of(msgs, "code") == "a\n  b\n\nls"
    assert copy_of(msgs, "all").startswith("**You:**\n\nread @a.py please\n\n**SOPHIE:**\n\n- so:")
    assert copy_of(msgs, "all").endswith("**You:**\n\nthanks") and copy_of([], "") == ""


def test_the_approval_box_says_what_a_double_click_copies():
    def box(name, **args):
        return approval_widget({"action_requests": [{"name": name, "args": args}]}).copy_text

    assert box("execute", command="ls") == "ls" and box("exit_plan_mode", plan="# P") == "# P"
    assert box("edit_file", file_path="a", old_string="x", new_string="y") == "y"
    assert box("mcp__x", q=1) == 'mcp__x {"q": 1}'


def test_a_system_program_gets_the_text_when_the_terminal_ignores_osc_52(monkeypatch):
    calls = []
    monkeypatch.setattr(clipboard.os, "name", "posix")
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: name == "xclip")
    monkeypatch.setattr(clipboard.subprocess, "run", lambda cmd, **kw: calls.append((cmd[0], kw["input"])))

    class App:
        copy_to_clipboard = staticmethod(lambda text: calls.append(("osc52", text)))

    clipboard.copy(App, "é")
    assert calls == [("osc52", "é"), ("xclip", "é".encode())]
