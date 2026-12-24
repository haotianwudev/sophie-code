"""Deleting a project and everything SOPHIE keeps about it (projects/purge.py), the viewer's delete,
bundle, file and conversation routes, and commands recorded with the conversation. Offline."""

from __future__ import annotations

import asyncio
import http.client
import json
import urllib.error
import urllib.request

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from sophie_code.core import transcript
from sophie_code.core.threads import checkpointer_for
from sophie_code.projects import purge
from sophie_code.projects.store import ProjectStore


def _seed(tmp_path):
    """A project with a conversation, an owned and a shared run, a NotebookLM file, a linked notebook and
    a trash copy; another project shares one run."""
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    from sophie_code.quant import datasets, engines, runner
    from sophie_code.quant.home import QuantHome

    class Flat(engines.Engine):
        name, role, summary = "flat_purge", "bars", "x"

        def version(self):
            return "flatp/1"

        def guide(self):
            return ""

        def run(self, spec, ds, workdir):
            idx = pd.bdate_range("2023-01-02", periods=10)
            return engines.EngineResult(equity=pd.Series(range(100, 110), index=idx, dtype=float))

    home = tmp_path / "home"
    store = ProjectStore(home)
    store.create("alpha")
    store.create("beta")
    engines.engine_classes()
    engines.register(Flat)
    try:
        qh = QuantHome(root=home / "quant", data_dir=tmp_path, qlib_python=tmp_path)
        f = tmp_path / "b.csv"
        f.write_text("date,symbol,close\n2023-01-02,SPY,1\n")
        datasets.add(qh, "b", str(f), "bars")
        own = runner.run_spec(qh, {"engine": "flat_purge", "data": "b", "name": "own", "params": {}}, project="alpha")
        shared = runner.run_spec(qh, {"engine": "flat_purge", "data": "b", "name": "shared", "params": {"x": 1}}, project="alpha")
        runner.run_spec(qh, {"engine": "flat_purge", "data": "b", "name": "shared", "params": {"x": 1}}, project="beta")
    finally:
        engines._REGISTRY.pop("flat_purge", None)
    cp = checkpointer_for(home / "threads.sqlite")
    cp.conn.execute("INSERT INTO checkpoints (thread_id, checkpoint_ns, checkpoint_id, type, checkpoint, metadata) "
                    "VALUES ('t-alpha', '', 'c1', 'msgpack', x'00', x'00')")
    cp.conn.commit()
    transcript.record_command(cp, "t-alpha", 0, "/project bundle", "built")
    transcript.record_command(cp, "t-beta", 0, "/model", "list")
    store.touch_thread("alpha", "t-alpha")
    store.link_notebook("alpha", "nb-1", "Alpha Research", "bundle.md")
    (store.notebooklm_dir("alpha") / "nb-1" / "audio").mkdir(parents=True)
    (store.notebooklm_dir("alpha") / "nb-1" / "audio" / "deep-dive.mp3").write_bytes(b"ID3")
    (store.root / ".trash" / "alpha-20261201-000000").mkdir(parents=True)
    return home, store, own["run_id"], shared["run_id"], cp


def test_plan_then_purge_deletes_everything_but_shared_runs_and_unticked_notebooks(tmp_path):
    from sophie_code.quant.home import QuantHome
    from sophie_code.quant.store import RunStore

    home, store, own, shared, cp = _seed(tmp_path)
    pl = purge.plan(home, "alpha")
    assert pl["runs_deleted"] == [own] and pl["runs_untagged"] == [shared] and pl["threads"] == ["t-alpha"]
    assert pl["notebooks"] == [{"id": "nb-1", "title": "Alpha Research"}] and pl["notebooklm_files"] == ["nb-1/audio/deep-dive.mp3"]
    deleted = []
    report = purge.purge(home, "alpha", notebooklm=False, delete_notebook=lambda nid: deleted.append(nid) or (True, ""))
    assert deleted == [] and report["notebooks_kept"] == pl["notebooks"]          # not ticked: kept, and said so
    rs = RunStore(QuantHome(root=home / "quant", data_dir=tmp_path, qlib_python=tmp_path))
    assert rs.get(own) is None and rs.get(shared) is not None and rs.projects_of(shared) == ["beta"]
    assert not (home / "quant" / "runs" / own).exists()
    assert store.get("alpha") is None and not (store.root / "alpha").exists() and not any((store.root / ".trash").iterdir())
    rows = cp.conn.execute("SELECT count(*) FROM checkpoints WHERE thread_id='t-alpha'").fetchone()[0]
    assert rows == 0 and transcript.read(home / "threads.sqlite", "t-alpha") == []
    assert transcript.read(home / "threads.sqlite", "t-beta")[0]["text"] == "/model"   # other conversations untouched
    assert "NotebookLM notebooks kept: Alpha Research (nb-1)" in purge.summary(report)


def test_purge_deletes_linked_notebooks_when_asked(tmp_path):
    home, store, *_ = _seed(tmp_path)
    deleted = []
    report = purge.purge(home, "alpha", notebooklm=True, delete_notebook=lambda nid: deleted.append(nid) or (True, "ok"))
    assert deleted == ["nb-1"] and report["notebooks_deleted"][0]["id"] == "nb-1" and "1 NotebookLM notebooks" in purge.summary(report)


def test_viewer_delete_bundle_file_and_conversation_routes(tmp_path, monkeypatch):
    from sophie_code.extensions import viewer

    home, store, *_ = _seed(tmp_path)
    (store.dir("alpha") / "bundle.md").write_text("# Research Bundle: alpha\n\n## Progress Log\n", encoding="utf-8")
    server = viewer.UnifiedViewerServer(home=home, cwd=tmp_path, port=0).start()

    def get(path):
        try:
            with urllib.request.urlopen(server.url + path, timeout=5) as r:
                return r.status, r.read().decode("utf-8", "replace"), r.headers.get("Content-Type")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), ""

    def post(body, origin=None):
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
        conn.request("POST", "/api/project/delete", json.dumps(body),
                     {"Content-Type": "application/json", **({"Origin": origin} if origin else {})})
        r = conn.getresponse()
        return r.status, json.loads(r.read().decode())

    try:
        code, body, ctype = get("/projects/bundle?slug=alpha")
        assert code == 200 and body.startswith("# Research Bundle") and ctype.startswith("text/plain")
        assert get("/projects/file?slug=alpha&path=nb-1/audio/deep-dive.mp3")[0] == 200
        assert get("/projects/file?slug=alpha&path=../project.json")[0] == 404              # only NotebookLM files
        assert get("/projects/bundle?slug=../x")[0] == 404
        conv = json.loads(get("/api/thread?slug=alpha&id=t-alpha")[1])
        assert [e["text"] for e in conv["events"]] == ["/project bundle"]
        assert get("/api/thread?slug=alpha&id=t-beta")[0] == 404                            # not this project's
        assert json.loads(get("/api/project/delete-plan?slug=alpha")[1])["runs_deleted"]
        assert post({"slug": "alpha", "confirm": "alph"})[0] == 400                          # must type the slug
        assert post({"slug": "alpha", "confirm": "alpha"}, origin="http://evil.example")[0] == 403
        assert store.get("alpha") is not None
        code, res = post({"slug": "alpha", "confirm": "alpha", "notebooklm": False})
        assert code == 200 and res["summary"].startswith("deleted project alpha") and store.get("alpha") is None
        page = get("/projects")[1]
        assert "confirmDelete" in page and "showConversation" in page and "open the full bundle.md" in page
    finally:
        server.stop()


def test_commands_are_part_of_the_conversation(settings, workspace):
    from sophie_code.core.agent import build_agent
    from sophie_code.ui.app import SophieApp

    from .conftest import scripted

    llm = scripted(AIMessage(content="Noted."), AIMessage(content="title"))
    cp = checkpointer_for(settings.home / "threads.sqlite")
    agent = build_agent(settings, cwd=workspace, checkpointer=cp, llm=llm)
    app = SophieApp(agent, cp)

    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            app.query_one("#prompt").value = "/tokens"
            await pilot.press("enter")
            await pilot.pause(0.2)
            app.query_one("#prompt").value = "what did I just run?"
            await pilot.press("enter")
            for _ in range(100):
                await pilot.pause(0.05)
                if not app.running:
                    break

    asyncio.run(go())
    events = transcript.read(settings.home / "threads.sqlite", app.thread_id)
    assert [e["kind"] for e in events][:3] == ["command", "user", "assistant"]
    assert events[0]["text"] == "/tokens" and "tokens" in events[0]["output"]
    human = [m for m in app.history(app.thread_id) if isinstance(m, HumanMessage)][0]
    assert "the user ran `/tokens` showed" in human.content                 # SOPHIE knows about it too
