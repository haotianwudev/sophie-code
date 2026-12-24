"""Offline tests for the built-in NotebookLM plugin (mocked `notebooklm` CLI)."""

import json

from sophie_code.extensions import notebooklm
from sophie_code.extensions.plugins import PluginContext


def test_load_returns_none_when_cli_missing(settings, workspace, monkeypatch):
    monkeypatch.setattr(notebooklm, "_cli_path", lambda: None)
    assert notebooklm.load(PluginContext(settings, llm=None, cwd=workspace)) is None


def test_tools_and_approval_gating(settings, workspace, monkeypatch):
    calls = []

    def fake_run(args, *, timeout=120, cwd=None):
        calls.append(args)
        if args == ["list", "--json"]:
            return True, json.dumps({"notebooks": [{"id": "nb-full-id-123", "title": "Quant Research"}]})
        if args == ["status"]:
            return True, "Authenticated"
        if args == ["ask", "What is VRP?"]:
            return True, "Implied minus realized volatility."
        if args[0] == "generate":
            return True, "submitted"
        return True, "ok"

    monkeypatch.setattr(notebooklm, "_cli_path", lambda: "notebooklm")
    monkeypatch.setattr(notebooklm, "_run_cli", fake_run)

    plug = notebooklm.load(PluginContext(settings, llm=None, cwd=workspace))
    assert plug is not None and plug.name == "notebooklm"
    assert set(plug.ask_before) == {"nlm_use", "nlm_create", "nlm_add_source", "nlm_generate"}

    tools = {t.name: t for t in plug.tools}
    assert "nb-full-id-123" in tools["nlm_list"].invoke({})
    assert "Implied minus realized" in tools["nlm_ask"].invoke({"question": "What is VRP?"})
    tools["nlm_generate"].invoke({"kind": "audio", "format": "DEEP_DIVE"})
    assert "--no-wait" in calls[-1]
    assert "error:" in tools["nlm_generate"].invoke({"kind": "invalid"})
