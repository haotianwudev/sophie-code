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


def test_purge_lists_sophies_notebooks_first_and_the_cap_holds(settings, workspace, monkeypatch, tmp_path):
    home = settings.home
    (home / "papers").mkdir(parents=True)
    (home / "papers" / "notebooklm.json").write_text(json.dumps(
        {"notebooks": {"options-vol": "nb-paper"}, "sources": {"raw/a.pdf": "nb-paper/src-1"}}), encoding="utf-8")
    proj = home / "projects" / "spx"
    proj.mkdir(parents=True)
    (proj / "project.json").write_text(json.dumps({"slug": "spx", "name": "spx", "notebooks": [{"id": "nb-proj"}]}),
                                       encoding="utf-8")
    books = [
        {"id": "nb-proj", "title": "spx research", "modified_at": "2026-12-25T00:00:00+00:00"},
        {"id": "nb-paper", "title": "Paper library: options-vol", "modified_at": "2026-12-25T00:00:00+00:00"},
        {"id": "nb-empty", "title": "Scratch", "modified_at": "2026-12-20T00:00:00+00:00"},
        {"id": "nb-new", "title": "Machine Learning Assumptions for Quantitative Trading", "modified_at": "2026-12-01T00:00:00+00:00"},
        {"id": "nb-dup", "title": "*Machine Learning Assumptions in Quantitative Trading", "modified_at": "2025-10-01T00:00:00+00:00"},
        {"id": "nb-keep", "title": "The Black Swan", "modified_at": "2026-12-06T00:00:00+00:00"},
    ]
    deleted = []

    def fake_run(args, *, timeout=120, cwd=None):
        if args == ["list", "--json"]:
            return True, json.dumps({"notebooks": [b for b in books if b["id"] not in deleted], "count": len(books)})
        if args[:2] == ["source", "list"]:
            return True, json.dumps({"sources": [] if args[3] == "nb-empty" else [{"id": "s"}]})
        if args[0] == "delete":
            deleted.append(args[2])
            return True, "deleted"
        if args[0] == "create":
            return True, json.dumps({"notebook": {"id": "nb-created"}})
        return True, "ok"

    monkeypatch.setattr(notebooklm, "_cli_path", lambda: "notebooklm")
    monkeypatch.setattr(notebooklm, "_run_cli", fake_run)
    monkeypatch.setattr(notebooklm, "_home", lambda: home)

    r = notebooklm.purge_candidates(home, cap=80)
    ids = [c["id"] for c in r["candidates"]]
    assert ids[:2] == ["nb-proj", "nb-paper"] or ids[:2] == ["nb-paper", "nb-proj"]  # SOPHIE's notebooks first
    assert ids[2:] == ["nb-empty", "nb-dup"] and "nb-keep" not in ids and "nb-new" not in ids  # then empty, dup
    assert r["must_delete"] == 0 and "74 left before the cap" in notebooklm.purge_text(r)
    # over the cap: only as many of the oldest untouched as the gap needs (cap 1: 5 must go, 4 flagged + the oldest)
    over = [c["id"] for c in notebooklm.purge_candidates(home, cap=1)["candidates"]]
    assert over[-1] == "nb-new" and "nb-keep" not in over

    # the cap holds: no new notebook at it, from the kit or the tool
    monkeypatch.setenv("SOPHIE_NLM_MAX_NOTEBOOKS", "6")
    ok, why = notebooklm.create("one more")
    assert not ok and "at the cap of 6" in why and "nlm_purge" in why
    tools = {t.name: t for t in notebooklm.load(PluginContext(settings, llm=None, cwd=workspace)).tools}
    assert "at the cap" in tools["nlm_create"].invoke({"title": "one more"})
    # at the cap with notebooks SOPHIE made: the oldest of hers goes, the new one is made; the user's stay
    notebooklm.record_created("nb-empty", "Scratch", home)
    notebooklm.record_created("nb-dup", "dup", home)
    made = json.loads((home / "notebooklm" / "created.json").read_text(encoding="utf-8"))
    made["nb-dup"]["created"] = "2026-01-01T00:00:00"           # older than nb-empty
    (home / "notebooklm" / "created.json").write_text(json.dumps(made), encoding="utf-8")
    ok, nid = notebooklm.create("temp one")
    assert ok and nid == "nb-created" and "nb-dup" in deleted and "nb-empty" not in deleted and "nb-keep" not in deleted
    assert "nlm_purge" in {t for t in tools} and "Candidates" in tools["nlm_purge"].invoke({})

    # delete several at once; the plugin's record and the created list forget them
    monkeypatch.setenv("SOPHIE_NLM_MAX_NOTEBOOKS", "80")
    assert notebooklm.create("fresh") == (True, "nb-created")
    assert "nb-created" in notebooklm.sophie_created(home)
    out = tools["nlm_delete"].invoke({"notebook_id": "nb-paper, nb-created"})
    assert out.count("Deleted") == 2
    assert json.loads((home / "papers" / "notebooklm.json").read_text(encoding="utf-8")) == {"notebooks": {}, "sources": {}}
    assert "nb-created" not in notebooklm.sophie_created(home)


def test_sign_in_is_found_in_the_cli_profile_and_ready_explains(monkeypatch, tmp_path):
    d = tmp_path / "dot-notebooklm"
    monkeypatch.setattr(notebooklm, "NLM_DIR", d)
    monkeypatch.setattr(notebooklm, "_cli_path", lambda: "notebooklm")
    assert notebooklm.auth_state() is None
    ok, why = notebooklm.ready()
    assert not ok and "notebooklm login" in why  # not signed in: the sign-in hint, before anything else
    (d / "profiles" / "work").mkdir(parents=True)
    (d / "config.json").write_text(json.dumps({"default_profile": "work"}), encoding="utf-8")
    (d / "profiles" / "work" / "storage_state.json").write_text("{}", encoding="utf-8")
    assert notebooklm.auth_state() == d / "profiles" / "work" / "storage_state.json"
    monkeypatch.setattr(notebooklm, "_run_cli", lambda args, **kw: (True, "{}"))
    assert notebooklm.ready() == (True, "")
    monkeypatch.setattr(notebooklm, "_run_cli", lambda args, **kw: (False, notebooklm.DLL_HINT))
    ok, why = notebooklm.ready()
    assert not ok and "0xC0000142" in why and "not a sign-in problem" in why


def test_windows_dll_init_failure_is_named(monkeypatch):
    import subprocess

    monkeypatch.setattr(notebooklm, "_cli_path", lambda: "notebooklm")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 3221225794, "", ""))
    ok, out = notebooklm._run_cli(["status"])
    assert not ok and out == notebooklm.DLL_HINT
