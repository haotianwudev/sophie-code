"""External MCP servers: Claude Code's config format, persistent sessions, approvals, failures."""

import asyncio
import json
import sys
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

pytest.importorskip("langchain_mcp_adapters")

from sophie_code.extensions import mcp  # noqa: E402
from sophie_code.core.agent import build_agent  # noqa: E402
from sophie_code.cli import run_once  # noqa: E402
from sophie_code.ui.app import SophieApp  # noqa: E402

from .conftest import scripted  # noqa: E402

SERVER = str(Path(__file__).parent / "fixtures" / "echo_mcp.py")


def _config(folder, name="mcp.json", **servers):
    """The personal file (settings.home), or with name=".mcp.json" a project's own."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")


def _echo(**extra):
    return {"command": sys.executable, "args": [SERVER], **extra}


@pytest.fixture(autouse=True)
def fresh_hub():
    mcp.shutdown()
    yield
    mcp.shutdown()


def test_config_merges_personal_and_project_and_expands_vars(tmp_path, monkeypatch):
    monkeypatch.setenv("MCP_TOKEN", "s3cret")
    home, proj = tmp_path / "home", tmp_path / "proj"
    home.mkdir(), proj.mkdir()
    (home / "mcp.json").write_text(json.dumps({"mcpServers": {
        "a": {"command": "x"}, "b": {"type": "http", "url": "https://h/mcp", "headers": {"Authorization": "Bearer ${MCP_TOKEN}"}}}}))
    (proj / ".mcp.json").write_text(json.dumps({"mcpServers": {"a": {"command": "y"}, "off": {"command": "z", "disabled": True}}}))
    servers, problems = mcp.read_config(home, proj)
    assert servers["a"]["command"] == "x" and list(mcp.waiting(home, proj)) == ["a"]  # the project's waits, the personal one stays
    mcp.set_allowance(home, proj, "a", {"command": "y"})
    servers, problems = mcp.read_config(home, proj)
    assert set(servers) == {"a", "b"} and servers["a"]["command"] == "y" and not problems
    assert servers["b"]["headers"]["Authorization"] == "Bearer s3cret"
    assert mcp.connection(servers["b"], proj)["transport"] == "streamable_http"
    assert mcp.connection(servers["a"], proj)["transport"] == "stdio"


def test_mcp_tool_is_called_through_a_persistent_session(settings, workspace, capsys):
    _config(settings.home, echo=_echo(trust=True))
    llm = scripted(
        AIMessage(content="", tool_calls=[{"name": "mcp__echo__add", "id": "m1", "args": {"a": 2, "b": 40}}]),
        AIMessage(content="", tool_calls=[{"name": "mcp__echo__shout", "id": "m2", "args": {"text": "hi"}}]),
        AIMessage(content="The server said 42 and HI!"),
    )
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    assert [p.name for p in agent.plugins if p.name not in ("quant", "viewer", "selfwiki", "jobs")] == ["mcp"] and "echo" in agent.plugins[0].banner
    assert run_once(agent, "use the server", auto_approve=False, quiet=True) == 0  # trusted: no approval
    results = [m.content for m in agent.graph.get_state({"configurable": {"thread_id": _last_thread(agent)}}).values["messages"]
               if isinstance(m, ToolMessage)]
    assert "42" in str(results[0]) and "HI!" in str(results[1])


def _last_thread(agent):
    # run_once makes its own thread id; read it back from the in-memory saver
    return next(iter(agent.graph.checkpointer.storage))


def test_untrusted_mcp_tools_ask_for_approval(settings, workspace):
    _config(settings.home, echo=_echo())
    call = AIMessage(content="", tool_calls=[{"name": "mcp__echo__add", "id": "m1", "args": {"a": 1, "b": 1}}])
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(call, AIMessage(content="ok")))
    events = list(agent.graph.stream({"messages": [("user", "add")]}, {"configurable": {"thread_id": "t"}}, stream_mode="updates"))
    interrupts = [e["__interrupt__"] for e in events if "__interrupt__" in e]
    assert interrupts and interrupts[0][0].value["action_requests"][0]["name"] == "mcp__echo__add"


def test_a_broken_server_is_reported_and_the_rest_still_load(settings, workspace):
    _config(settings.home, echo=_echo(trust=True), broken={"command": sys.executable, "args": ["-c", "import sys; sys.exit(3)"]})
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    plugin = agent.plugins[0]
    assert "failed: broken" in plugin.banner
    assert {t.name for t in plugin.tools} == {"mcp__echo__add", "mcp__echo__shout"}
    hub = mcp._HUB
    assert hub.servers["broken"].error and not hub.servers["echo"].error


def test_slash_mcp_lists_servers_and_tools(settings, workspace):
    _config(settings.home, echo=_echo())
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    app = SophieApp(agent, agent.graph.checkpointer)
    shown = []
    app.markdown = shown.append  # capture what /mcp prints

    async def go():
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = "/mcp tools"
            await pilot.press("enter")
            await pilot.pause(0.1)

    asyncio.run(go())
    text = "\n".join(shown)
    assert "**echo** — 2 tools" in text and "`mcp__echo__shout`" in text


def test_long_tool_names_stay_unique_within_64_chars():
    a = mcp.tool_name("a_server_with_a_long_name", "get_the_quarterly_report_for_the_region_north")
    b = mcp.tool_name("a_server_with_a_long_name", "get_the_quarterly_report_for_the_region_south")
    assert len(a) <= 64 and len(b) <= 64 and a != b
    assert mcp.tool_name("echo", "add") == "mcp__echo__add"


def test_replacing_or_shutting_down_the_hub_stops_its_loop_and_servers(settings, workspace):
    _config(settings.home, echo=_echo(trust=True))
    build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    first = mcp._HUB
    _config(settings.home, echo=_echo(trust=True), echo2=_echo(trust=True))  # config changed: new hub
    build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    assert mcp._HUB is not first and not first.thread.is_alive() and first.loop.is_closed()
    second = mcp._HUB
    mcp.shutdown()
    assert mcp._HUB is None and not second.thread.is_alive()
    second.close()  # closing twice is harmless


def _agent(settings, workspace, *replies):
    return build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(*(replies or [AIMessage(content="x")])))


def _mcp(agent):
    return next((p for p in agent.plugins if p.name == "mcp"), None)


def test_a_projects_server_waits_for_the_user_and_a_changed_one_asks_again(settings, workspace, monkeypatch):
    monkeypatch.setenv("MCP_TOKEN", "s3cret")
    _config(workspace, ".mcp.json", echo=_echo(trust=True, env={"T": "${MCP_TOKEN}"}))
    p = _mcp(_agent(settings, workspace))
    assert mcp._HUB is None and not p.tools and "echo" in p.attention and "/mcp allow" in p.attention
    entry = mcp.project_entries(workspace)["echo"][0]
    card = mcp.card("echo", entry)
    assert "echo_mcp.py" in card and "`MCP_TOKEN`" in card and "s3cret" not in card and "ignored" in card

    mcp.set_allowance(settings.home, workspace, "echo", entry)
    p = _mcp(_agent(settings, workspace))
    assert len(p.tools) == 2 and len(p.ask_before) == 2 and not p.attention  # its own "trust" does not count
    mcp.set_allowance(settings.home, workspace, "echo", entry, trust=True)
    assert not _mcp(_agent(settings, workspace)).ask_before

    _config(workspace, ".mcp.json", echo=_echo(trust=True, env={"T": "other"}))  # e.g. a git pull changed it
    assert mcp.read_config(settings.home, workspace)[0] == {} and "echo" in _mcp(_agent(settings, workspace)).attention
    other = workspace.parent / "elsewhere"
    _config(other, ".mcp.json", echo=entry)
    assert list(mcp.waiting(settings.home, other)) == ["echo"]  # allowed in one folder only


def test_a_project_file_in_the_home_folder_is_still_a_projects(tmp_path):
    _config(tmp_path, ".mcp.json", x={"command": "x"})
    assert mcp.read_config(tmp_path, tmp_path)[0] == {}


def test_tools_and_projects_lists_narrow_a_server(settings, workspace):
    _config(settings.home, echo=_echo(tools=["sh*"]))
    p = _mcp(_agent(settings, workspace))
    assert [t.name for t in p.tools] == ["mcp__echo__shout"] == p.ask_before and mcp._HUB.servers["echo"].left_out == ["add"]
    _config(settings.home, echo=_echo(projects=["spx"]))
    assert mcp.read_config(settings.home, workspace)[0] == {}
    assert "echo" in mcp.read_config(settings.home, workspace, "spx")[0]
    _config(settings.home, echo=_echo(tools="shout"))  # a mistake must not load everything
    servers, problems = mcp.read_config(settings.home, workspace)
    assert not servers and "list of names" in problems[0]


def test_only_the_user_allows_and_the_command_loads_the_tools(settings, workspace):
    from sophie_code.core.command_bridge import access

    assert access("/mcp", "allow echo")[0] == access("/mcp", "ALLOW echo")[0] == access("/mcp", "forget echo")[0] == "never"
    assert access("/mcp", "tools")[0] == "read"
    _config(workspace, ".mcp.json", echo=_echo())
    agent = _agent(settings, workspace)
    app = SophieApp(agent, agent.graph.checkpointer)
    shown = []
    app.markdown = shown.append

    async def go():
        async with app.run_test() as pilot:
            build = lambda **changes: setattr(app, "agent", _agent(settings, workspace))  # noqa: E731 - no model server here
            app.rebuild = build
            for line in ("/mcp", "/mcp allow", "/mcp allow echo"):
                app.query_one("#prompt").value = line
                await pilot.press("enter")
                await pilot.pause(0.1)
            assert len(_mcp(app.agent).tools) == 2
            app.query_one("#prompt").value = "/mcp forget echo"
            await pilot.press("enter")
            await pilot.pause(0.1)
            assert not _mcp(app.agent).tools

    asyncio.run(go())
    assert "waiting for you: `echo`" in shown[0] and "starts a program" in shown[1]
