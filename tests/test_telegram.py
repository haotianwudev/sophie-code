"""Offline tests for the Telegram bridge (mocked Bot API, no network)."""

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent
from sophie_code.telegram import TelegramBridge, chunk_text, format_approval

from .conftest import scripted


class FakeAPI:
    def __init__(self):
        self.sent = []
        self.edited = []
        self.answered = []

    def send(self, chat_id, text, reply_markup=None):
        self.sent.append((chat_id, text, reply_markup))
        return [{"message_id": len(self.sent)}]

    def edit(self, chat_id, message_id, text):
        self.edited.append((chat_id, message_id, text))

    def answer_callback(self, callback_id, text=""):
        self.answered.append((callback_id, text))

    def typing(self, chat_id):
        pass


def test_chunk_text_splits_long_replies():
    big = "\n\n".join(["paragraph " * 100] * 10)
    chunks = chunk_text(big, limit=1000)
    assert len(chunks) > 1 and all(len(c) <= 1000 for c in chunks)


def test_allowlist_fail_closed_when_unset_or_wrong_user(settings, workspace):
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="secret")))
    api = FakeAPI()
    bridge = TelegramBridge(agent, agent.graph.checkpointer, api, allowed_user_id=None)
    bridge.handle_update({"message": {"from": {"id": 12345}, "chat": {"id": 99}, "text": "hi"}})
    assert "12345" in api.sent[0][1] and "SOPHIE_TELEGRAM_USER_ID" in api.sent[0][1]

    api2 = FakeAPI()
    bridge2 = TelegramBridge(agent, agent.graph.checkpointer, api2, allowed_user_id=12345)
    bridge2.handle_update({"message": {"from": {"id": 99999}, "chat": {"id": 77}, "text": "hi"}})
    assert api2.sent == []


def test_message_turn_and_approval_buttons(settings, workspace):
    edit = AIMessage(content="", tool_calls=[{"name": "execute", "id": "x1", "args": {"command": "echo hi"}}])
    llm = scripted(edit, AIMessage(content="Ran the command."))
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    api = FakeAPI()
    bridge = TelegramBridge(agent, agent.graph.checkpointer, api, allowed_user_id=42, mode="ask")

    bridge.handle_update({"message": {"from": {"id": 42}, "chat": {"id": 1}, "text": "run echo"}})
    assert len(api.sent) == 1
    assert "echo hi" in api.sent[0][1] and api.sent[0][2]["inline_keyboard"]
    assert bridge.pending is not None

    # Tap Approve button
    bridge.handle_update({
        "callback_query": {
            "id": "cb1",
            "from": {"id": 42},
            "data": "approve",
            "message": {"chat": {"id": 1}, "message_id": 1, "text": api.sent[0][1]},
        }
    })
    assert bridge.pending is None
    assert api.answered[-1] == ("cb1", "approved")
    assert "Ran the command." in api.sent[-1][1]


def test_format_approval_handles_plan():
    text = format_approval({"action_requests": [{"name": "exit_plan_mode", "args": {"plan": "1. Do X"}}]})
    assert "Plan:" in text and "1. Do X" in text


def test_lock_enforces_single_owner_and_recovers_stale(tmp_path):
    import os
    import pytest
    from sophie_code import telegram

    home = tmp_path / "home"
    lock_path = telegram.acquire_lock(home)
    assert lock_path.is_file() and lock_path.read_text(encoding="utf-8").strip() == str(os.getpid())
    telegram.release_lock(home)
    assert not lock_path.exists()

    # Stale PID is overwritten cleanly
    lock_path.write_text("99999999", encoding="utf-8")
    telegram.acquire_lock(home)
    assert lock_path.read_text(encoding="utf-8").strip() == str(os.getpid())
    telegram.release_lock(home)

    # Active other PID is rejected
    orig = telegram._pid_alive
    telegram._pid_alive = lambda pid: pid == 123456
    try:
        lock_path.write_text("123456", encoding="utf-8")
        with pytest.raises(RuntimeError, match="already active"):
            telegram.acquire_lock(home)
    finally:
        telegram._pid_alive = orig
        lock_path.unlink(missing_ok=True)


def test_remote_command_blocks_missing_token_and_attaches(settings, workspace, monkeypatch):
    import asyncio
    from sophie_code import telegram
    from sophie_code.ui.app import SophieApp

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="ok")))
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go_missing():
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = "/remote on"
            await pilot.press("enter")
            await pilot.pause(0.1)
            return app.remote_active

    assert asyncio.run(go_missing()) is False

    # With token + stubbed poller, /remote on acquires lock and /remote off releases it
    class StubPoller:
        def __init__(self, *a, **k):
            self.running = False

        def start(self):
            self.running = True

        def stop(self, timeout=2.0):
            self.running = False

        @property
        def alive(self):
            return self.running

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake-token")
    monkeypatch.setenv("SOPHIE_TELEGRAM_USER_ID", "42")
    monkeypatch.setattr("sophie_code.ui.remote.RemotePoller", StubPoller)

    async def go_toggle():
        async with app.run_test():
            app.toggle_remote("on")
            on_state = app.remote_active
            has_lock = (settings.home / telegram.LOCK_FILE).is_file()
            app.toggle_remote("off")
            return on_state, has_lock, app.remote_active, (settings.home / telegram.LOCK_FILE).is_file()

    assert asyncio.run(go_toggle()) == (True, True, False, False)


def test_groups_are_never_answered_even_for_the_allowed_user(settings, workspace):
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="secret")))
    api = FakeAPI()
    bridge = TelegramBridge(agent, agent.graph.checkpointer, api, allowed_user_id=42)
    bridge.handle_update({"message": {"from": {"id": 42}, "chat": {"id": -100123, "type": "supergroup"}, "text": "hi"}})
    locked = TelegramBridge(agent, agent.graph.checkpointer, FakeAPI(), allowed_user_id=None)
    locked.handle_update({"message": {"from": {"id": 7}, "chat": {"id": -5, "type": "group"}, "text": "hi"}})
    assert api.sent == [] and locked.api.sent == []  # no reply, not even the id hint


def test_bot_token_never_appears_in_errors():
    import httpx
    import pytest

    from sophie_code.telegram import TelegramAPI, TelegramError

    token = "123456:SECRET-token-value"
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(502, request=req)))
    api = TelegramAPI(token, client=client)
    with pytest.raises(TelegramError) as info:
        api.get_updates(None, timeout=1)
    assert token not in str(info.value) and "<token>" in str(info.value)
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_auto_mode_runs_many_approvals_without_recursing(settings, workspace):
    import sys

    calls = [AIMessage(content="", tool_calls=[{"name": "execute", "id": f"x{i}", "args": {"command": "echo hi"}}])
             for i in range(30)]
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(*calls, AIMessage(content="all done")))
    api = FakeAPI()
    bridge = TelegramBridge(agent, agent.graph.checkpointer, api, allowed_user_id=42, mode="auto")
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(400)  # a recursive _run would blow through this with 30 approvals
    try:
        bridge.handle_update({"message": {"from": {"id": 42}, "chat": {"id": 42, "type": "private"}, "text": "go"}})
    finally:
        sys.setrecursionlimit(old)
    assert api.sent[-1][1] == "all done"


def test_turn_in_a_project_is_tracked_and_autosaved(settings, workspace):
    from sophie_code.projects.store import ProjectStore

    llm = scripted(AIMessage(content="Done on the phone."),  # no title call: the in-memory checkpointer has none
                   AIMessage(content='{"summary": "phone work done", "next_steps": ["check it"]}'))
    agent = build_agent(settings.with_(project="alpha"), cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    store = ProjectStore(settings.home)
    store.create("alpha", folder=workspace)
    api = FakeAPI()
    bridge = TelegramBridge(agent, agent.graph.checkpointer, api, allowed_user_id=42)
    bridge.handle_update({"message": {"from": {"id": 42}, "chat": {"id": 1}, "text": "do it"}})
    assert "Done on the phone." in api.sent[-1][1]
    assert [t["id"] for t in store.get("alpha").threads] == [bridge.thread_id]
    entries = store.progress("alpha")
    assert len(entries) == 1 and entries[0].summary == "phone work done" and store.is_auto(entries[0], bridge.thread_id)


def test_bridge_without_a_project_never_autosaves(settings, workspace):
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="hi")))
    api = FakeAPI()
    bridge = TelegramBridge(agent, agent.graph.checkpointer, api, allowed_user_id=42)
    bridge.handle_update({"message": {"from": {"id": 42}, "chat": {"id": 1}, "text": "hello"}})
    assert "hi" in api.sent[-1][1] and not (settings.home / "projects").exists()
