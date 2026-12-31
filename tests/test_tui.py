"""The TUI driven headlessly with a scripted model: no server needed."""

import asyncio

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent
from sophie_code.ui.app import SophieApp

from .conftest import scripted


async def _drive(app, text, answers=()):
    async with app.run_test(size=(110, 40)) as pilot:
        app.query_one("#prompt").value = text
        await pilot.press("enter")
        answers = list(answers)
        for _ in range(200):
            await pilot.pause(0.05)
            if app.pending is not None and answers:
                await pilot.press(answers.pop(0))
            elif not app.running and app.pending is None and _ > 3:
                break


def test_plan_mode_refuses_edits_then_approved_plan_leaves_plan_mode(settings, workspace):
    edit = AIMessage(content="", tool_calls=[{"name": "edit_file", "id": "e1", "args": {
        "file_path": "/hello.py", "old_string": "hi", "new_string": "bye"}}])
    plan = AIMessage(content="", tool_calls=[{"name": "exit_plan_mode", "id": "p1", "args": {
        "plan": "1. change hi to bye in /hello.py\n2. run it"}}])
    llm = scripted(edit, plan, AIMessage(content="Plan approved, starting."))
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    app = SophieApp(agent, agent.graph.checkpointer)

    asyncio.run(_drive(app, "/plan change the greeting", answers=["y"]))

    assert (workspace / "hello.py").read_text(encoding="utf-8") == "print('hi')\n"  # refused in plan mode
    assert app.mode == "ask"  # approving the plan left plan mode
    msgs = app.history(app.thread_id)
    first_human = next(m for m in msgs if isinstance(m, HumanMessage))
    assert "Plan mode is on" in first_human.content
    tool_results = [m.content for m in msgs if m.type == "tool"]
    assert any("Plan mode is on: no edits yet" in c for c in tool_results)
    assert any("approved the plan" in c for c in tool_results)


def test_shift_tab_cycles_ask_auto_plan(settings, workspace):
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test() as pilot:
            seen = [app.mode]
            for _ in range(3):
                await pilot.press("shift+tab")
                seen.append(app.mode)
            return seen

    assert asyncio.run(go()) == ["ask", "auto", "plan", "ask"]


def test_ctrl_c_never_quits_ctrl_d_does(settings, workspace):
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = "half-typed"
            await pilot.press("ctrl+c")
            cleared = app.query_one("#prompt").value == ""
            await pilot.press("ctrl+c")  # idle and empty: still running afterwards
            alive = app.is_running
            await pilot.press("ctrl+d")
            await pilot.pause(0.1)
            return cleared, alive, app.is_running

    assert asyncio.run(go()) == (True, True, False)


def test_auto_key_on_a_command_does_not_leave_plan_mode(settings, workspace):
    run = AIMessage(content="", tool_calls=[{"name": "execute", "id": "x1", "args": {"command": "echo hi"}}])
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(),
                        llm=scripted(run, AIMessage(content="looked around")))
    app = SophieApp(agent, agent.graph.checkpointer)
    asyncio.run(_drive(app, "/plan look around", answers=["a"]))
    assert app.mode == "plan"


def test_resume_on_start_replays_the_conversation(settings, workspace):
    saver = InMemorySaver()
    first = build_agent(settings, cwd=workspace, checkpointer=saver, llm=scripted(AIMessage(content="first answer")))
    first.graph.invoke({"messages": [HumanMessage(content="first question")]}, {"configurable": {"thread_id": "t-old"}})
    agent = build_agent(settings, cwd=workspace, checkpointer=saver, llm=scripted(AIMessage(content="x")))
    app = SophieApp(agent, saver, resume="t-old")

    async def go():
        async with app.run_test() as pilot:
            await pilot.pause(0.1)
            return app.thread_id, [m.content for m in app.history(app.thread_id)]

    tid, contents = asyncio.run(go())
    assert tid == "t-old" and contents == ["first question", "first answer"]


def test_app_does_not_shadow_textual_names():
    """Three bugs so far came from naming an attribute like one of Textual's (MODES, title, _context).
    Every name SophieApp defines that App already has must be a deliberate override listed here."""
    from textual.app import App

    class Empty(App):  # what Textual's metaclass adds to any subclass on its own
        pass

    deliberate = {"__init__", "TITLE", "CSS", "BINDINGS", "compose", "on_mount", "_handle_exception"}
    generated = set(vars(Empty))
    mine = {n for cls in SophieApp.__mro__ if cls.__module__.startswith("sophie_code") for n in vars(cls)
            if not (n.startswith("__") and n.endswith("__")) or n == "__init__"}  # Python's own dunders
    clashes = {n for n in mine if hasattr(App, n)} - generated - deliberate
    assert not clashes, f"rename these, Textual already uses them: {sorted(clashes)}"
    # Textual also calls `_on_<event>` / `on_<event>` methods when that event fires (a `_on_ready`
    # helper ran on Textual's Ready event before the agent existed). Only real handlers may use them.
    handlers = {"on_mount", "on_unmount", "on_prompt_box_submitted", "on_prompt_box_selected", "on_text_selected", "on_click",
                "on_mouse_down", "on_paste", "on_text_area_changed"}
    stray = {n for n in mine if (n.startswith("_on_") or n.startswith("on_")) and n not in handlers}
    assert not stray, f"`on_*`/`_on_*` names are Textual event handlers; rename: {sorted(stray)}"


def test_busy_turn_blocks_switching_conversation(settings, workspace):
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test() as pilot:
            before = app.thread_id
            app.running = True
            app.new_thread()
            await pilot.pause(0.05)
            app.running = False
            return before == app.thread_id

    assert asyncio.run(go())


def test_approval_keeps_focus_off_the_prompt_and_accepts_uppercase_or_submitted_answer(settings, workspace):
    """Clicking the prompt during an approval must not trap y/n/a inside it; uppercase Y/N/A and
    a queued PromptBox.Submitted with y/n/a both resolve the approval and re-enable the prompt."""
    edit = AIMessage(content="", tool_calls=[{"name": "edit_file", "id": "e1", "args": {
        "file_path": "/hello.py", "old_string": "hi", "new_string": "bye"}}])
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(),
                        llm=scripted(edit, AIMessage(content="done")))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            prompt = app.query_one("#prompt")
            prompt.value = "change hi to bye"
            await pilot.press("enter")
            for _ in range(100):
                await pilot.pause(0.05)
                if app.pending is not None:
                    break
            assert app.pending is not None
            assert prompt.can_focus is False
            await pilot.click("#prompt")
            assert app.focused is not prompt
            await pilot.press("Y")  # uppercase key also works
            for _ in range(100):
                await pilot.pause(0.05)
                if not app.running and app.pending is None:
                    break
            return prompt.can_focus, app.focused is prompt

    can_focus_after, focused_after = asyncio.run(go())
    assert can_focus_after is True
    assert focused_after is True
    assert (workspace / "hello.py").read_text(encoding="utf-8") == "print('bye')\n"


def test_submitted_approval_answer_resolves_pending(settings, workspace):
    """Defense in depth: if a PromptBox.Submitted event arrives while an approval is pending,
    y/yes/n/no/a/auto resolves it instead of looping on 'Answer the approval first'."""
    from sophie_code.ui.prompt import PromptBox

    edit = AIMessage(content="", tool_calls=[{"name": "edit_file", "id": "e1", "args": {
        "file_path": "/hello.py", "old_string": "hi", "new_string": "bye"}}])
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(),
                        llm=scripted(edit, AIMessage(content="ok")))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            prompt = app.query_one("#prompt")
            prompt.value = "change hi to bye"
            await pilot.press("enter")
            for _ in range(100):
                await pilot.pause(0.05)
                if app.pending is not None:
                    break
            assert app.pending is not None
            prompt.post_message(PromptBox.Submitted(prompt, "y"))
            for _ in range(100):
                await pilot.pause(0.05)
                if not app.running and app.pending is None:
                    break

    asyncio.run(go())
    assert (workspace / "hello.py").read_text(encoding="utf-8") == "print('bye')\n"
