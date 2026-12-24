"""SOPHIE sets herself up: settings in .env, MCP servers in mcp.json, applied with /reload."""

import asyncio
import json

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.config import Settings
from sophie_code.core.agent import build_agent
from sophie_code.tools.config import make_config_tools, set_value
from sophie_code.ui.app import SophieApp

from .conftest import scripted


def _tools(settings, workspace, local=True):
    return {t.name: t for t in make_config_tools(settings, workspace, local)}


def test_config_set_edits_env_in_place_and_quotes_windows_paths(settings, workspace, monkeypatch):
    settings.home.mkdir(parents=True, exist_ok=True)
    settings.env_file.write_text("# Model\n# model name\nSOPHIE_MODEL=qwen4\nSOPHIE_THINK=1\n", encoding="utf-8")
    monkeypatch.delenv("SOPHIE_WIKI_DIR", raising=False)
    t = _tools(settings, workspace)
    out = t["config_set"].invoke({"key": "sophie_model", "value": "qwen4-big"})
    assert "was SOPHIE_MODEL=qwen4" in out and "/reload" in out
    t["config_set"].invoke({"key": "SOPHIE_WIKI_DIR", "value": r"F:\workspace\quant-wiki"})
    t["config_set"].invoke({"key": "SOPHIE_THINK", "value": ""})
    text = settings.env_file.read_text(encoding="utf-8")
    assert "# model name\nSOPHIE_MODEL=qwen4-big\n" in text  # in place, comments kept
    assert "# --- Added by SOPHIE\nSOPHIE_WIKI_DIR='F:\\workspace\\quant-wiki'" in text
    assert "\nSOPHIE_THINK=\n" in text
    assert Settings(home=settings.home).wiki_dir == r"F:\workspace\quant-wiki"  # live in os.environ


def test_config_get_shows_sources_and_masks_keys_only_for_hosted_models(settings, workspace, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    settings.home.mkdir(parents=True, exist_ok=True)
    set_value(settings.env_file, "DEEPSEEK_API_KEY", "sk-abcdef123")
    local = _tools(settings, workspace, local=True)["config_get"].invoke({"key": "DEEPSEEK_API_KEY"})
    hosted = _tools(settings, workspace, local=False)["config_get"].invoke({"key": "DEEPSEEK_API_KEY"})
    assert "'sk-abcdef123'   [.env]" in local and "sk-abcdef123" not in hosted and "sk-a…(set)" in hosted
    everything = _tools(settings, workspace)["config_get"].invoke({})
    assert "SOPHIE_NUM_CTX = '32768'   [default]" in everything
    # it says what to set for each provider, and the helper
    assert "OPENCODE_API_KEY = ''   [default]" in everything and "SOPHIE_HELPER = 'auto'" in everything
    assert "SOPHIE_PROVIDER=opencode" in everything and "opencode:flint-v1.1-free" in everything
    assert "How to set things up" not in _tools(settings, workspace)["config_get"].invoke({"key": "SOPHIE_MODEL"})


def test_bad_names_and_bad_mcp_configs_are_refused(settings, workspace):
    t = _tools(settings, workspace)
    assert t["config_set"].invoke({"key": "not a key", "value": "x"}).startswith("error")
    assert "invalid server config" in t["mcp_add_server"].invoke({"name": "x", "server_config": "{\"type\": \"carrier-pigeon\"}"})
    assert "invalid server config" in t["mcp_add_server"].invoke({"name": "x", "server_config": "not json"})


def test_mcp_servers_are_added_and_removed(settings, workspace):
    t = _tools(settings, workspace)
    t["mcp_add_server"].invoke({"name": "files", "server_config": json.dumps({"command": "npx", "args": ["-y", "fs"]})})
    t["mcp_add_server"].invoke({"name": "proj", "server_config": json.dumps({"type": "http", "url": "https://h/mcp"}), "scope": "project"})
    assert json.loads((settings.home / "mcp.json").read_text())["mcpServers"]["files"]["command"] == "npx"
    assert "proj" in json.loads((workspace / ".mcp.json").read_text())["mcpServers"]
    assert "removed" in t["mcp_remove_server"].invoke({"name": "files"})
    assert "no MCP server" in t["mcp_remove_server"].invoke({"name": "files"})


def test_config_writes_need_approval_and_plan_mode_refuses_them(settings, workspace):
    call = AIMessage(content="", tool_calls=[{"name": "config_set", "id": "c1",
                                              "args": {"key": "SOPHIE_MODEL", "value": "other"}}])
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(call, AIMessage(content="ok")))
    events = list(agent.graph.stream({"messages": [("user", "switch model")]}, {"configurable": {"thread_id": "t"}},
                                     stream_mode="updates"))
    interrupts = [e["__interrupt__"] for e in events if "__interrupt__" in e]
    assert interrupts and interrupts[0][0].value["action_requests"][0]["name"] == "config_set"
    from sophie_code.core.agent import PLAN_BLOCKED

    assert {"config_set", "mcp_add_server", "mcp_remove_server"} <= set(PLAN_BLOCKED)


def test_reload_applies_new_settings(settings, workspace, monkeypatch):
    monkeypatch.setenv("SOPHIE_HOME", str(settings.home))
    monkeypatch.setenv("SOPHIE_NUM_CTX", "32768")
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    app = SophieApp(agent, agent.graph.checkpointer)
    monkeypatch.setattr("sophie_code.ui.app.build_agent",
                        lambda s, **kw: build_agent(s, llm=scripted(AIMessage(content="x")), **kw))

    async def go():
        async with app.run_test() as pilot:
            monkeypatch.setenv("SOPHIE_NUM_CTX", "65536")  # what config_set does
            app.query_one("#prompt").value = "/reload"
            await pilot.press("enter")
            await pilot.pause(0.2)
            return app.agent is not agent, app.agent.settings.num_ctx

    rebuilt, num_ctx = asyncio.run(go())
    assert rebuilt and num_ctx == 65536


def test_parallel_config_set_calls_never_lose_settings(settings, workspace):
    """The model may set several keys in one step; parallel tool calls run at the same time. A live
    run once wiped every other setting this way (a read during another call's rewrite)."""
    from concurrent.futures import ThreadPoolExecutor

    settings.home.mkdir(parents=True, exist_ok=True)
    original = [f"KEEP_{i}=value{i}" for i in range(40)]
    settings.env_file.write_text("# my settings\n" + "\n".join(original) + "\n", encoding="utf-8")
    config_set = _tools(settings, workspace)["config_set"]
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: config_set.invoke({"key": f"NEW_{i}", "value": str(i)}), range(24)))
    text = settings.env_file.read_text(encoding="utf-8")
    assert text.startswith("# my settings\n")
    assert all(line in text for line in original)                 # nothing lost
    assert all(f"NEW_{i}={i}" in text for i in range(24))         # everything written
    assert text.count("# --- Added by SOPHIE") == 1
