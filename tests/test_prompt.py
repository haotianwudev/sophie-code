"""The multi-line prompt: Enter sends, Shift+Enter / Ctrl+J / backslash-Enter add a line, ↑ ↓ recall
the prompts sent before (core/prompt_history.py)."""

import asyncio

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core import prompt_history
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


def test_prompt_history_keeps_texts_once_and_caps_them(tmp_path):
    home = tmp_path / "home"
    for text in ("one", "two", "two", "  three  "):
        items = prompt_history.add(home, text)
    assert items == ["one", "two", "three"] and prompt_history.load(home) == items
    many = [prompt_history.add(home, f"p{i}") for i in range(prompt_history.LIMIT + 5)]
    assert len(many[-1]) == prompt_history.LIMIT and many[-1][0] == "p5"
    assert prompt_history.add(home, "   ") == many[-1]  # nothing typed, nothing kept
    (home / prompt_history.FILE).write_text("{not json", encoding="utf-8")
    assert prompt_history.load(home) == []  # a broken file is an empty history, not an error


def test_up_and_down_recall_the_prompts_sent(settings, workspace):
    """↑ on the first line gives the prompt before and ↓ the one after; ↓ past the newest brings back
    what was being typed. A multi-line prompt keeps ↑ ↓ for moving in the text, and the "/" menu has
    ↑ ↓ first. What is sent is remembered in SOPHIE_HOME/prompt_history.json."""
    app = _app(settings, workspace, *[AIMessage(content="ok")] * 5)

    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            prompt = app.query_one("#prompt")
            for text in ("first message", "second"):
                await pilot.press(*text)
                await pilot.press("enter")
                for _ in range(60):
                    await pilot.pause(0.05)
                    if not app.running and len(app.history(app.thread_id)) >= 2 * (1 if text == "first message" else 2):
                        break
                await pilot.pause(0.1)
            await pilot.press("up")
            up1 = prompt.value
            await pilot.press("up")
            up2 = prompt.value
            await pilot.press("up")  # nothing before the first
            up3 = prompt.value
            await pilot.press("down")
            down1 = prompt.value
            await pilot.press("down")  # past the newest: empty again
            down2 = prompt.value
            await pilot.press(*"typing")
            await pilot.press("up")
            on_draft = prompt.value
            await pilot.press("down")  # the draft comes back
            draft = prompt.value
            prompt.value = "line one\nline two"
            prompt.move_cursor((1, 3))
            await pilot.press("up")  # inside the text: moves the cursor, does not recall
            inside = (prompt.value, prompt.cursor_location)
            prompt.value = ""
            await pilot.press("/")  # the "/" menu takes ↑ ↓ first
            await pilot.press("up")
            menu = (prompt.value, app.query_one("#cmdmenu").display)
            await pilot.press("escape")
            return prompt.past, (up1, up2, up3, down1, down2), (on_draft, draft), inside, menu

    past, ups, draft, inside, menu = asyncio.run(go())
    assert past == ["first message", "second"]
    assert ups == ("second", "first message", "first message", "second", "")
    assert draft == ("second", "typing")
    assert inside == ("line one\nline two", (0, 3))
    assert menu == ("/", True)
    assert prompt_history.load(settings.home) == ["first message", "second"]


def test_prompt_box_does_not_shadow_a_textual_attribute():
    """`test_app_does_not_shadow_textual_names` reads class attributes, so it cannot see a name Textual
    sets on the *instance*: the recall list was called `history`, and `TextArea.history` is the undo
    history set in `__init__`. Focusing the box then called `list.checkpoint()` → AttributeError on every
    start (error report 2027-01-01T20:34:58). Every name PromptBox adds must stay clear of those."""
    from textual.widgets import TextArea

    from sophie_code.ui.prompt import PromptBox

    textual_instance_names = set(vars(TextArea()))
    mine = {n for cls in PromptBox.__mro__ if cls.__module__.startswith("sophie_code") for n in vars(cls)
            if not (n.startswith("__") and n.endswith("__")) or n == "__init__"}
    clashes = mine & textual_instance_names
    assert not clashes, f"rename these, Textual sets them on a TextArea itself: {sorted(clashes)}"


def test_the_prompt_keeps_textuals_own_undo_history(settings, workspace):
    """The prompt's undo history is Textual's (`EditHistory`); recall keeps its own list (`past`).
    A focus event calls `history.checkpoint()`, which is what the 2027-01-01 crash broke."""
    from textual.document._history import EditHistory

    app = _app(settings, workspace)

    async def go():
        async with app.run_test():
            prompt = app.query_one("#prompt")
            prompt.focus()
            return type(prompt.history), prompt.past

    history_type, past = asyncio.run(go())
    assert history_type is EditHistory and past == []


def test_the_prompts_of_the_last_window_can_be_recalled_at_start(settings, workspace):
    prompt_history.add(settings.home, "earlier question")
    app = _app(settings, workspace)

    async def go():
        async with app.run_test() as pilot:
            await pilot.press("up")
            return app.query_one("#prompt").value

    assert asyncio.run(go()) == "earlier question"

