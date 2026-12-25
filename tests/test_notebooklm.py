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
    assert set(plug.ask_before) == {"nlm_use", "nlm_create", "nlm_add_source", "nlm_generate", "nlm_delete"}

    tools = {t.name: t for t in plug.tools}
    assert "nb-full-id-123" in tools["nlm_list"].invoke({})
    assert "Implied minus realized" in tools["nlm_ask"].invoke({"question": "What is VRP?"})
    tools["nlm_generate"].invoke({"kind": "audio", "format": "DEEP_DIVE"})
    assert "--no-wait" in calls[-1]
    assert "error:" in tools["nlm_generate"].invoke({"kind": "invalid"})


def test_project_links_notebooks_copies_generated_files_and_deletes(settings, workspace, monkeypatch):
    from sophie_code.projects.store import ProjectStore

    store = ProjectStore(settings.home)
    store.create("alpha", folder=workspace)
    calls = []

    def fake_run(args, *, timeout=120, cwd=None):
        calls.append(args)
        if args == ["status", "--json"]:
            return True, json.dumps({"notebook": {"id": "nb-1234567890", "title": "Alpha Research"}})
        if args == ["artifact", "list", "--json"]:
            return True, json.dumps({"notebook_id": "nb-1234567890", "notebook_title": "Alpha Research", "artifacts": [
                {"id": "a1", "title": "Deep dive", "type": "AUDIO_OVERVIEW", "status": "completed"},
                {"id": "a2", "title": "Briefing", "type": "report", "status": "in_progress"}]})
        if args[0] == "download":
            target = Path(args[3])
            (target / "deep-dive.mp3").write_bytes(b"ID3")
            return True, "downloaded"
        return True, "ok"

    from pathlib import Path

    monkeypatch.setattr(notebooklm, "_cli_path", lambda: "notebooklm")
    monkeypatch.setattr(notebooklm, "_run_cli", fake_run)
    tools = {t.name: t for t in notebooklm.make_tools(workspace, settings.with_(project="alpha"))[0]}
    tools["nlm_add_source"].invoke({"source": str(workspace / "bundle.md")})
    nb = store.get("alpha").notebooks
    assert nb[0]["id"] == "nb-1234567890" and nb[0]["title"] == "Alpha Research" and nb[0]["sources"][0]["title"] == "bundle.md"
    out = tools["nlm_artifacts"].invoke({})
    copied = store.notebooklm_dir("alpha") / "nb-12345" / "audio" / "deep-dive.mp3"
    assert copied.is_file() and "deep-dive.mp3" in out                 # finished audio copied; the report not yet
    assert ["download", "audio", "--all", str(copied.parent), "-n", "nb-1234567890"] in calls
    assert not any(c[:2] == ["download", "report"] for c in calls)
    assert "copied" in tools["nlm_generate"].invoke({"kind": "report"})
    assert tools["nlm_delete"].invoke({"notebook_id": "nb-1234567890"}).startswith("Deleted")
    assert ["delete", "-n", "nb-1234567890", "-y"] in calls and store.get("alpha").notebooks == []


def test_kit_functions_for_plugins(monkeypatch):
    """create / add_file / ask: plain calls a plugin uses, with full ids, never switching the active notebook."""
    calls = []

    def fake_run(args, *, timeout=120, cwd=None):
        calls.append(args)
        if args[0] == "create":
            return True, json.dumps({"notebook": {"id": "nb-new", "title": args[1]}})
        if args[:2] == ["source", "add"]:
            return True, "Matched: nb-1...\n" + json.dumps({"source": {"id": "src-1", "title": "p"}})
        if args[:2] == ["source", "wait"]:
            return True, "ready"
        if args[0] == "ask" and "--json" in args:
            return True, json.dumps({"answer": "Claim: puts are overpriced [1]."})
        return True, "ok"

    monkeypatch.setattr(notebooklm, "_cli_path", lambda: "notebooklm")
    monkeypatch.setattr(notebooklm, "_run_cli", fake_run)
    assert notebooklm.available() and notebooklm.create("Paper library: x") == (True, "nb-new")
    assert notebooklm.add_file("nb-1", "a.pdf", title="a") == (True, "src-1")
    assert ["source", "wait", "-n", "nb-1", "src-1"] in calls
    ok, answer = notebooklm.ask("Facts?", "nb-1", sources=["src-1"], new=True)
    assert ok and answer.endswith("[1].")
    assert calls[-1] == ["ask", "-n", "nb-1", "--json", "-s", "src-1", "--new", "-y", "Facts?"]
    assert not any(c[0] == "use" for c in calls)

    monkeypatch.setattr(notebooklm, "_run_cli", lambda args, **kw: (True, json.dumps(
        {"error": True, "code": "AUTH_ERROR", "message": "Authentication expired"})))
    ok, err = notebooklm.ask("Facts?", "nb-1")
    assert not ok and "notebooklm login" in err
    ok, err = notebooklm.add_file("nb-1", "a.pdf")
    assert not ok and "expired" in err


def test_nlm_ask_from_chosen_sources(settings, workspace, monkeypatch):
    calls = []
    monkeypatch.setattr(notebooklm, "_cli_path", lambda: "notebooklm")
    monkeypatch.setattr(notebooklm, "_run_cli", lambda args, **kw: (calls.append(args), (True, "answer"))[1])
    tools = {t.name: t for t in notebooklm.make_tools(workspace, settings)[0]}
    assert tools["nlm_ask"].invoke({"question": "Q?", "sources": ["s1", " ", "s2"]}) == "answer"
    assert calls[-1] == ["ask", "-s", "s1", "-s", "s2", "Q?"]
