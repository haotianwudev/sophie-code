from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent, reject
from sophie_code.cli import run_once
from sophie_code.extensions.plugins import Plugin

from .conftest import scripted


def _cfg(tid="t1"):
    return {"configurable": {"thread_id": tid}, "recursion_limit": 50}


def test_plain_answer(settings, workspace, capsys):
    llm = scripted(AIMessage(content="All good."))
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    assert run_once(agent, "hi", auto_approve=False, quiet=True) == 0
    assert capsys.readouterr().out.strip() == "All good."


def test_edit_needs_approval_and_reject_keeps_file(settings, workspace):
    edit = AIMessage(
        content="",
        tool_calls=[{"name": "edit_file", "id": "c1", "args": {
            "file_path": "/hello.py", "old_string": "hi", "new_string": "bye"}}],
    )
    llm = scripted(edit, AIMessage(content="Left it alone."))
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    events = list(agent.graph.stream({"messages": [("user", "change it")]}, _cfg(), stream_mode="updates"))
    interrupts = [e["__interrupt__"] for e in events if "__interrupt__" in e]
    assert interrupts and interrupts[0][0].value["action_requests"][0]["name"] == "edit_file"
    list(agent.graph.stream(reject(1), _cfg(), stream_mode="updates"))
    assert (workspace / "hello.py").read_text(encoding="utf-8") == "print('hi')\n"


def test_auto_approve_applies_edit(settings, workspace, capsys):
    edit = AIMessage(
        content="",
        tool_calls=[{"name": "edit_file", "id": "c1", "args": {
            "file_path": "/hello.py", "old_string": "hi", "new_string": "bye"}}],
    )
    llm = scripted(edit, AIMessage(content="Done."))
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    assert run_once(agent, "change it", auto_approve=True, quiet=True) == 0
    assert "bye" in (workspace / "hello.py").read_text(encoding="utf-8")


def test_as_of_turns_shell_off(settings, workspace):
    agent = build_agent(settings, cwd=workspace, as_of="2023-06-30", llm=scripted(AIMessage(content="x")))
    assert agent.shell is False


def test_plugin_can_disable_shell_and_add_subagent(settings, workspace, monkeypatch):
    import sys
    import types

    mod = types.ModuleType("fake_plugin")
    mod.load = lambda ctx: Plugin(
        name="fake",
        subagents=[{"name": "helper", "description": "helps", "system_prompt": "help"}],
        disable_shell=True,
        prompt="## Fake\nuse helper",
    )
    monkeypatch.setitem(sys.modules, "fake_plugin", mod)
    agent = build_agent(settings, cwd=workspace, plugin_specs=("fake_plugin:load",),
                        llm=scripted(AIMessage(content="x")))
    assert agent.shell is False
    assert agent.subagents == ["helper"]
    assert agent.plugin_errors == []
