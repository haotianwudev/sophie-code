"""Offline tests for plan-and-handoff to a fresh session (`handoff_to_new_session` and `/handoff`)."""

import asyncio

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core import command_bridge as bridge
from sophie_code.core.agent import APPROVAL_TOOLS, PLAN_BLOCKED, build_agent
from sophie_code.core.prompts import CODING
from sophie_code.telegram import approval_keyboard, format_approval
from sophie_code.tools.plan import handoff_prompt, handoff_to_new_session, save_plan_file
from sophie_code.ui.app import SophieApp
from sophie_code.ui.approvals import approval_widget
from sophie_code.ui.commands import COMMANDS

from .conftest import scripted


async def _drive_until_settled(app, text, answers=()):
    """Drive the app through a turn plus any automatic handoff turn that starts right after it."""
    async with app.run_test(size=(110, 40)) as pilot:
        app.query_one("#prompt").value = text
        await pilot.press("enter")
        answers = list(answers)
        idle = 0
        for _ in range(300):
            await pilot.pause(0.05)
            if app.pending is not None and answers:
                idle = 0
                await pilot.press(answers.pop(0))
            elif not app.running and app.pending is None and app.pending_handoff is None:
                idle += 1
                if idle >= 6:
                    break
            else:
                idle = 0


def test_handoff_registration_bridge_and_prompt():
    assert "handoff_to_new_session" in APPROVAL_TOOLS
    assert "handoff_to_new_session" not in PLAN_BLOCKED
    assert bridge.access("/handoff") == ("never", "use handoff_to_new_session")
    assert bridge.access("/fresh", "new task") == ("never", "use handoff_to_new_session")
    assert "/handoff" in COMMANDS and COMMANDS["/fresh"] is COMMANDS["/handoff"]
    assert "handoff_to_new_session" in CODING and "/handoff" in CODING


def test_handoff_without_window_and_helpers(tmp_path):
    bridge.HOST = None
    out = handoff_to_new_session.invoke({"plan": "# Plan\n- step 1", "title": "Refactor"})
    assert "need" in out.lower() and "window" in out.lower()

    path = save_plan_file(tmp_path, "# My Plan\n- step 1\n", thread_id="t1", cwd=tmp_path, title="Fix Bug")
    assert path.is_file() and "fix-bug.md" in path.name
    body = path.read_text(encoding="utf-8")
    assert "thread t1" in body and "# My Plan" in body

    prompt = handoff_prompt("# My Plan\n- step 1", path)
    assert str(path) in prompt and "# My Plan" in prompt and "write_todos" in prompt


def test_llm_handoff_starts_fresh_session_with_light_context(settings, workspace):
    handoff = AIMessage(content="", tool_calls=[{
        "name": "handoff_to_new_session",
        "id": "h1",
        "args": {"title": "New Task", "plan": "# Plan\n1. Update hello.py\n2. Verify"},
    }])
    llm = scripted(
        handoff,
        AIMessage(content="Plan saved — handing off to a fresh session."),
        AIMessage(content="Executed the plan in the fresh session."),
    )
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    app = SophieApp(agent, agent.graph.checkpointer)
    first_thread = app.thread_id

    asyncio.run(_drive_until_settled(app, "New task: update hello.py", answers=["y"]))

    assert app.thread_id != first_thread
    assert app.pending_handoff is None
    plans = list(settings.plans_dir.glob("*-new-task.md"))
    assert len(plans) == 1
    assert "1. Update hello.py" in plans[0].read_text(encoding="utf-8")

    # Old thread kept its conversation; new thread only has the handoff prompt + fresh execution
    old_humans = [m.content for m in app.history(first_thread) if isinstance(m, HumanMessage)]
    new_humans = [m.content for m in app.history(app.thread_id) if isinstance(m, HumanMessage)]
    new_ais = [m.content for m in app.history(app.thread_id) if isinstance(m, AIMessage)]
    assert len(old_humans) == 1 and "New task: update hello.py" in old_humans[0]
    assert len(new_humans) == 1 and "Carry out this plan in a fresh session" in new_humans[0]
    assert "New task: update hello.py" not in new_humans[0]
    assert any("Executed the plan in the fresh session." in c for c in new_ais)


def test_slash_handoff_command_in_auto_mode_and_plan_mode(settings, workspace):
    handoff = AIMessage(content="", tool_calls=[{
        "name": "handoff_to_new_session",
        "id": "h1",
        "args": {"title": "Add Cache", "plan": "# Cache Plan\n- add cache"},
    }])
    llm = scripted(
        handoff,
        AIMessage(content="Handing off."),
        AIMessage(content="Cache added in fresh session."),
    )
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    app = SophieApp(agent, agent.graph.checkpointer, auto_approve=True)
    first_thread = app.thread_id

    asyncio.run(_drive_until_settled(app, "/handoff add a response cache"))

    assert app.thread_id != first_thread
    old_humans = [m.content for m in app.history(first_thread) if isinstance(m, HumanMessage)]
    assert "add a response cache" in old_humans[0] and "handoff_to_new_session" in old_humans[0]
    new_ais = [m.content for m in app.history(app.thread_id) if isinstance(m, AIMessage)]
    assert any("Cache added in fresh session." in c for c in new_ais)

    # In plan mode, approving handoff_to_new_session leaves plan mode and starts the fresh session
    llm2 = scripted(
        handoff,
        AIMessage(content="Handing off from plan mode."),
        AIMessage(content="Done in new session."),
    )
    agent2 = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm2)
    app2 = SophieApp(agent2, agent2.graph.checkpointer)
    app2.mode = "plan"
    plan_thread = app2.thread_id

    asyncio.run(_drive_until_settled(app2, "/fresh", answers=["y"]))

    assert app2.mode == "ask"
    assert app2.thread_id != plan_thread
    old2 = [m.content for m in app2.history(plan_thread) if isinstance(m, HumanMessage)]
    assert "Summarize the current task" in old2[0]


def test_approval_widget_and_telegram_format_for_handoff():
    req = {"action_requests": [{"name": "handoff_to_new_session", "args": {"title": "Build X", "plan": "1. Step one"}}]}
    w = approval_widget(req)
    assert "new session" in str(w.border_title).lower()
    assert w.copy_text == "1. Step one"
    tg_text = format_approval(req)
    assert "Plan → New Session (Build X)" in tg_text and "1. Step one" in tg_text
    kb = approval_keyboard(req)
    assert kb["inline_keyboard"][0][2]["text"] == "Keep planning"
