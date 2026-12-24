"""Talking to SOPHIE while it works: mid-turn messages and /btw."""

import asyncio
import sys
import time
import types

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent
from sophie_code.core.midturn import Inbox, MIDTURN_TEMPLATE
from sophie_code.extensions.plugins import Plugin
from sophie_code.ui.app import SophieApp

from .conftest import ScriptedModel, scripted


@tool
def slow(seconds: float) -> str:
    """Wait, like a long test run."""
    time.sleep(seconds)
    return "finished waiting"


def _slow_plugin(monkeypatch):
    mod = types.ModuleType("slow_plugin")
    mod.load = lambda ctx: Plugin(name="slow", tools=[slow])
    monkeypatch.setitem(sys.modules, "slow_plugin", mod)
    return ("slow_plugin:load",)


def _call_slow(seconds=0.8):
    return AIMessage(content="", tool_calls=[{"name": "slow", "id": "s1", "args": {"seconds": seconds}}])


async def _wait(pilot, cond, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end and not cond():
        await pilot.pause(0.05)


def test_inbox_is_thread_safe_fifo():
    box = Inbox()
    box.put("a"), box.put("b")
    assert len(box) == 2 and box.drain() == ["a", "b"] and box.drain() == []


def test_message_typed_during_a_tool_reaches_the_model_before_its_next_step(settings, workspace, monkeypatch):
    llm = scripted(_call_slow(), AIMessage(content="Done, and I also handled the extra ask."))
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm,
                        plugin_specs=_slow_plugin(monkeypatch))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = "start the long job"
            await pilot.press("enter")
            await _wait(pilot, lambda: app.running and app.tool_widgets)
            app.query_one("#prompt").value = "also update the README"
            await pilot.press("enter")
            queued_while_running = len(app.queued) == 1
            await _wait(pilot, lambda: not app.running and not app.queued)
            return queued_while_running, app.history(app.thread_id), app.queued

    queued_while_running, msgs, still_queued = asyncio.run(go())
    assert queued_while_running and not still_queued
    kinds = [type(m).__name__ for m in msgs]
    assert kinds == ["HumanMessage", "AIMessage", "ToolMessage", "HumanMessage", "AIMessage"]
    assert isinstance(msgs[2], ToolMessage)  # delivered after the tool result, never inside the call
    assert msgs[3].content == MIDTURN_TEMPLATE.format(text="also update the README")


def test_message_after_the_last_step_starts_the_next_turn(settings, workspace):
    holder = {}

    class LateArrival(ScriptedModel):
        calls: int = 0

        def _generate(self, messages, *a, **k):
            self.calls += 1
            out = super()._generate(messages, *a, **k)
            if self.calls == 1:  # the user types while the model writes its final answer
                holder["app"].agent.inbox.put("one more thing")
            return out

    llm = LateArrival(messages=iter([AIMessage(content="First answer."), AIMessage(content="Second answer.")]),
                      disable_streaming=True)
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    app = holder["app"] = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = "question"
            await pilot.press("enter")
            await _wait(pilot, lambda: len(app.history(app.thread_id)) >= 4 and not app.running)
            return [(type(m).__name__, m.content) for m in app.history(app.thread_id)]

    assert asyncio.run(go()) == [
        ("HumanMessage", "question"), ("AIMessage", "First answer."),
        ("HumanMessage", "one more thing"), ("AIMessage", "Second answer."),
    ]


def test_esc_puts_queued_messages_back_in_the_prompt(settings, workspace, monkeypatch):
    llm = scripted(_call_slow(1.0), AIMessage(content="never reached"))
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm,
                        plugin_specs=_slow_plugin(monkeypatch))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = "start"
            await pilot.press("enter")
            await _wait(pilot, lambda: app.running and app.tool_widgets)
            app.query_one("#prompt").value = "change of plan"
            await pilot.press("enter")
            await pilot.press("escape")
            await _wait(pilot, lambda: not app.running)
            await pilot.pause(0.2)
            return app.query_one("#prompt").value, len(app.agent.inbox), app.queued

    prompt, waiting, queued = asyncio.run(go())
    assert prompt == "change of plan" and waiting == 0 and queued == []


def test_btw_answers_without_touching_the_conversation(settings, workspace):
    llm = scripted(AIMessage(content="You asked about stats.py."))
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = "/btw what file was that?"
            await pilot.press("enter")
            await _wait(pilot, lambda: bool(app.query(".btw")))
            return len(app.query(".btw")), app.history(app.thread_id)

    shown, msgs = asyncio.run(go())
    assert shown == 1 and msgs == []


def test_parallel_tool_calls_keep_the_spinner_on_a_running_tool(settings, workspace):
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test():
            two = AIMessage(content="", id="a1", tool_calls=[
                {"name": "grep", "id": "g1", "args": {}}, {"name": "web_search", "id": "w1", "args": {}}])
            app._apply_update({"messages": [two]})
            both = app.current_tool
            app._apply_update({"messages": [ToolMessage(content="ok", tool_call_id="w1")]})
            one_left = app.current_tool
            app._apply_update({"messages": [ToolMessage(content="ok", tool_call_id="g1")]})
            return both, one_left, app.current_tool

    assert asyncio.run(go()) == ("web_search", "grep", None)
