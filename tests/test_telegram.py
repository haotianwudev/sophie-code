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

    send_md = send

    def mark_decided(self, chat_id, message_id, body, label):
        self.edited.append((chat_id, message_id, body, label))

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
    assert "echo hi" in api.edited[-1][2] and api.edited[-1][3] == "approved"
    assert "Ran the command." in api.sent[-1][1]


def test_format_approval_handles_plan():
    text = format_approval({"action_requests": [{"name": "exit_plan_mode", "args": {"plan": "1. Do X"}}]})
    assert "Plan:" in text and "1. Do X" in text


def test_lock_first_process_wins_and_a_leftover_file_never_blocks(tmp_path):
    import os

    import pytest

    from sophie_code import telegram
    from sophie_code.core.files import drop_lock, hold_lock

    home = tmp_path / "home"
    home.mkdir()
    lock = home / telegram.LOCK_FILE
    # A window that was closed or crashed left its file, and its PID now belongs to another live program.
    lock.write_text(str(os.getppid()), encoding="utf-8")
    assert telegram.acquire_lock(home) == telegram.acquire_lock(home) == lock   # twice is fine
    assert lock.read_text(encoding="utf-8") == str(os.getpid())
    assert hold_lock(lock) is None                                              # nobody else gets it now
    telegram.release_lock(home)
    assert not lock.exists()

    other = hold_lock(lock)   # another window has it
    lock.write_text("123456", encoding="utf-8")
    try:
        with pytest.raises(RuntimeError, match="already active.*123456"):
            telegram.acquire_lock(home)
        telegram.release_lock(home)
        assert lock.exists()   # not ours to remove
    finally:
        drop_lock(other)
    telegram.acquire_lock(home)
    telegram.release_lock(home)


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
    monkeypatch.setattr("sophie_code.ui.remote.TelegramAPI", lambda token: FakeAPI())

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


def test_sophie_attaches_telegram_herself_and_the_answer_reaches_the_phone(settings, workspace, monkeypatch):
    import asyncio
    import time

    from sophie_code import telegram
    from sophie_code.ui.app import SophieApp

    from .test_tui import _drive

    api = FakeAPI()

    class StubPoller:
        def __init__(self, *a, **k):
            self.alive = False

        def start(self):
            self.alive = True

        def stop(self, timeout=2.0):
            self.alive = False

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake-token")
    monkeypatch.setenv("SOPHIE_TELEGRAM_USER_ID", "42")
    monkeypatch.setattr("sophie_code.ui.remote.RemotePoller", StubPoller)
    monkeypatch.setattr("sophie_code.ui.remote.TelegramAPI", lambda token: api)
    run = AIMessage(content="", tool_calls=[{"name": "command_run", "id": "r1", "args": {"command": "/remote on"}}])
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(),
                        llm=scripted(run, AIMessage(content="Your phone is **connected**.")))
    app = SophieApp(agent, agent.graph.checkpointer)
    try:
        asyncio.run(_drive(app, "connect my phone", answers=["y"]))   # she asks first
        result = next(m.content for m in app.history(app.thread_id) if m.type == "tool")
        assert "remote: ON" in result and app.remote_active
        deadline = time.monotonic() + 5   # sends run in their own threads
        while len([1 for chat, _, kb in api.sent if not kb]) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        texts = {text for chat, text, _ in api.sent if chat == 42}
        assert any("connected to this chat" in t for t in texts) and "Your phone is **connected**." in texts
    finally:
        telegram.release_lock(settings.home)


def test_markdown_becomes_telegram_html():
    from sophie_code.telegram_format import render

    page = render("# Result & notes\n\n**Up _8%_**, `a<b`, $5 to $10, $\\sigma_t$ <script>\n\n- one\n  - two\n\n"
                  "[web](https://x.y/?a=1&b=2) [page](research/rules.md) ![pic](https://x.y/p.png)\n\n```python\nx < 1\n```")
    assert page == ["<b>Result &amp; notes</b>\n\n<b>Up <i>8%</i></b>, <code>a&lt;b</code>, $5 to $10, "
                    "<code>\\sigma_t</code> &lt;script&gt;\n\n• one\n    • two\n\n"
                    '<a href="https://x.y/?a=1&amp;b=2">web</a> page <a href="https://x.y/p.png">pic</a>\n\n'
                    '<pre><code class="language-python">x &lt; 1</code></pre>']


def test_tables_are_aligned_or_one_record_per_row():
    from sophie_code.telegram_format import render

    small = render("| Fund | Sharpe |\n|:--|--:|\n| SPY | 0.52 |\n| **AGG** | -1.1 |")[0]
    assert small == "<pre>Fund  Sharpe\n────  ──────\nSPY     0.52\nAGG     -1.1</pre>"
    wide = render("| Strategy | Annual return | Max drawdown |\n|---|---|---|\n| Put writing | 8.1% | -31% |")[0]
    assert wide == "<b>Put writing</b>\nAnnual return: 8.1%\nMax drawdown: -31%"


def test_long_answers_split_with_every_tag_closed():
    import re

    from sophie_code.telegram_format import LIMIT, plain, render

    text = ("**bold** word " * 100 + "\n\n") * 5 + "```\n" + "line <x>\n" * 1500 + "```\n" + "- item 😀\n" * 900 + "\n" + "w" * 9000
    pages = render(text)
    assert len(pages) > 5
    for page in pages:
        assert len(plain(page).encode("utf-16-le")) // 2 <= LIMIT
        tags = re.findall(r"<(/?)(\w+)", page)
        assert sum(1 for close, _ in tags if close) * 2 == len(tags)
    everything = "".join(plain(p) for p in pages)
    assert everything.count("line <x>") == 1500 and everything.count("item 😀") == 900 and "w" * 9000 in everything
    assert render("") == ["(empty response)"]


def test_refused_formatting_is_sent_again_as_plain_text_and_other_failures_are_not():
    import json

    import httpx
    import pytest

    from sophie_code.telegram import TelegramAPI, TelegramError

    calls = []

    def answer(status):
        def handler(req):
            calls.append(json.loads(req.content))
            bad = status != 200 and "parse_mode" in calls[-1]
            return httpx.Response(status if bad else 200, json={"ok": not bad, "result": {"message_id": 1}}, request=req)
        return TelegramAPI("t", client=httpx.Client(transport=httpx.MockTransport(handler)))

    answer(400).send_md(7, "**a** & b", reply_markup={"inline_keyboard": []})
    assert [c["text"] for c in calls] == ["<b>a</b> &amp; b", "a & b"]
    assert "parse_mode" not in calls[1] and "reply_markup" in calls[1]
    calls.clear()
    with pytest.raises(TelegramError):
        answer(502).send_md(7, "**a**")   # it may have arrived: never twice
    assert len(calls) == 1
    calls.clear()
    answer(200).mark_decided(7, 1, "**Approval needed**", "approved")
    assert calls[0]["text"] == "<b>Approval needed</b>\n\n<b>— approved</b>"


def test_approval_shows_the_diff_and_code_with_backticks():
    from sophie_code.telegram_format import render

    text = format_approval({"action_requests": [
        {"name": "edit_file", "args": {"file_path": "a.md", "old_string": "x", "new_string": "```\ny"}},
        {"name": "command_run", "args": {"command": "/remote on"}}]})
    page = render(text)[0]
    assert '<pre><code class="language-diff">-x\n+```\n+y</code></pre>' in page and "run <code>/remote on</code>" in page


def _attached_app(settings, workspace, monkeypatch, api):
    from sophie_code.ui.app import SophieApp

    class StubPoller:
        def __init__(self, *a, **k):
            self.alive = False

        def start(self):
            self.alive = True

        def stop(self, timeout=2.0):
            self.alive = False

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake-token")
    monkeypatch.setenv("SOPHIE_TELEGRAM_USER_ID", "42")
    monkeypatch.setattr("sophie_code.ui.remote.RemotePoller", StubPoller)
    monkeypatch.setattr("sophie_code.ui.remote.TelegramAPI", lambda token: api)
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="ok")))
    return SophieApp(agent, agent.graph.checkpointer)


def _texts(api, n, timeout=5):
    import time
    deadline = time.monotonic() + timeout   # sends run in their own threads
    while len(api.sent) < n and time.monotonic() < deadline:
        time.sleep(0.01)
    return [text for _, text, _ in api.sent]


def test_a_phone_message_mid_turn_gets_a_receipt_and_the_models_reply(settings, workspace, monkeypatch):
    """Mid-turn: the phone hears at once where SOPHIE is, and her next words (before a tool call) go to it
    once; the final answer is not sent a second time when it is that same message."""
    import asyncio
    import time

    from sophie_code import telegram

    api = FakeAPI()
    app = _attached_app(settings, workspace, monkeypatch, api)
    msg = {"message": {"from": {"id": 42}, "chat": {"id": 42, "type": "private"}, "text": "updates?"}}

    async def go():
        async with app.run_test() as pilot:
            app.toggle_remote("on")
            await pilot.pause(0.05)
            n0 = len(_texts(api, 1))
            app.running, app.started, app.turn_steps = True, time.time() - 125, 7
            app.active_tools["c1"] = "execute"
            app._remote_receive(msg)
            await pilot.pause(0.05)
            receipt = _texts(api, n0 + 1)[-1]
            queued = len(app.agent.inbox)
            app.agent.inbox.drain()
            app._delivered(1)                                      # the model got it
            app._remote_interim("a1", "Step 7: checking the data; about 5 more minutes.")
            app._remote_interim("a2", "Now reading the next file.")  # not a reply: stays in the window
            await pilot.pause(0.05)
            texts = _texts(api, n0 + 2)
            app.running = False
            app.history = lambda tid: [AIMessage(content="Step 7: checking the data; about 5 more minutes.", id="a1")]
            assert app._remote_answer_last() is True                 # already sent mid-turn: not again
            await pilot.pause(0.05)
            return receipt, queued, texts, len(api.sent)

    try:
        receipt, queued, texts, total = asyncio.run(go())
    finally:
        telegram.release_lock(settings.home)
    assert receipt.startswith("Got it.") and "2 min, 7 steps" in receipt and "running execute" in receipt
    assert queued == 1
    assert "Step 7: checking the data; about 5 more minutes." in texts and "Now reading the next file." not in texts
    assert total == len(texts)


def test_status_says_whether_sophie_works_and_failures_reach_the_phone(settings, workspace, monkeypatch):
    import asyncio

    from sophie_code import telegram

    api = FakeAPI()
    app = _attached_app(settings, workspace, monkeypatch, api)
    status = {"message": {"from": {"id": 42}, "chat": {"id": 42, "type": "private"}, "text": "/status"}}

    async def go():
        async with app.run_test() as pilot:
            app.toggle_remote("on")
            await pilot.pause(0.05)
            n0 = len(_texts(api, 1))
            app._remote_receive(status)
            app._remote_notice("SOPHIE was interrupted; nothing more comes from that task.")
            app.history = lambda tid: [AIMessage(content="")]
            ended = app._remote_answer_last()
            await pilot.pause(0.05)
            return _texts(api, n0 + 2)[n0:], ended

    try:
        texts, ended = asyncio.run(go())
    finally:
        telegram.release_lock(settings.home)
    assert texts[0].startswith("SOPHIE is idle.") and "interrupted" in texts[1]
    assert ended is False   # an empty last message is reported, not sent


def test_sophie_remote_auto_attaches_the_first_window_and_others_stay_off(settings, workspace, monkeypatch):
    import asyncio

    from sophie_code import telegram

    api = FakeAPI()
    app = _attached_app(settings, workspace, monkeypatch, api)
    monkeypatch.setenv("SOPHIE_REMOTE", "auto")

    async def first():
        async with app.run_test() as pilot:
            app._remote_autostart()
            await pilot.pause(0.05)
            return app.remote_active

    try:
        assert asyncio.run(first()) is True
    finally:
        telegram.release_lock(settings.home)

    def taken(home):
        raise RuntimeError("Telegram remote is already active in another SOPHIE process (PID 1).")

    monkeypatch.setattr("sophie_code.ui.remote.acquire_lock", taken)
    other = _attached_app(settings, workspace, monkeypatch, FakeAPI())
    notes = []

    async def second():
        async with other.run_test() as pilot:
            other.info = lambda text, style="": notes.append((text, style))
            other._remote_autostart()
            await pilot.pause(0.05)
            return other.remote_active

    assert asyncio.run(second()) is False
    assert notes and "another SOPHIE window" in notes[-1][0] and notes[-1][1] != "error"
    monkeypatch.setenv("SOPHIE_REMOTE", "")
    assert _attached_app(settings, workspace, monkeypatch, FakeAPI()).remote_active is False  # off unless asked


def test_a_second_poller_is_not_started_while_the_first_one_is_still_polling():
    """Telegram answers 409 to the second getUpdates and ends the first one's poll, so two pollers cancel each other
    forever. `stop` must finish the old one before a new one starts (abort cuts its open long poll at once)."""
    import threading
    import time

    from sophie_code.telegram import RemotePoller, TelegramError

    class SlowAPI:
        def __init__(self):
            self.aborted = threading.Event()
            self.calls = 0

        def get_updates(self, offset, timeout=15):
            self.calls += 1
            if not self.aborted.wait(30):  # a long poll that only ends when cut off
                raise TelegramError("409 Conflict")
            raise TelegramError("RemoteProtocolError: client closed")

        def abort(self):
            self.aborted.set()

    api = SlowAPI()
    got = []
    poller = RemotePoller(api, on_update=got.append)
    poller.start()
    time.sleep(0.2)  # it is inside get_updates now
    assert poller.alive and poller.busy
    t0 = time.monotonic()
    poller.stop()
    assert time.monotonic() - t0 < 5.0, "stop waited for the long poll instead of cutting it"
    assert not poller.alive and not poller.busy and api.calls == 1  # one call only: no retry after stop
    poller.stop()  # twice is fine


def test_a_409_is_reported_once_and_retried_slowly(monkeypatch):
    """Another program polling the bot must not make our loop hammer getUpdates every 3 s (which keeps the conflict
    going): one message to the user, then a long wait before trying again. A 409 inside the grace is quieter than
    that, see the test below."""
    import time

    from sophie_code import telegram

    monkeypatch.setattr(telegram, "GRACE_S", 0.0)  # no restart grace: the first 409 is already a real conflict

    class ConflictAPI:
        def __init__(self):
            self.calls = []

        def get_updates(self, offset, timeout=15):
            self.calls.append(time.monotonic())
            raise telegram.TelegramError("HTTPStatusError: 409 Conflict", status=409)

    api = ConflictAPI()
    errors = []
    poller = telegram.RemotePoller(api, on_update=lambda u: None, on_error=errors.append)
    poller.start()
    time.sleep(0.4)  # it has failed once and is now waiting 30 s
    poller.stop()
    assert len(api.calls) == 1 and len(errors) == 1
    assert getattr(errors[0], "status", None) == 409


def test_a_409_right_after_a_restart_is_silent_and_polling_carries_on(monkeypatch):
    """A restart (/upgrade, /restart) starts the new process while the old one's last getUpdates may still be open at
    Telegram, which answers 409 for a few seconds. That overlap must not show 'remote poll error: 409' in the window
    (it went into the conversation once, 2027-01-01): it is retried quietly, and the messages arrive as soon as the
    old poll ends."""
    import time

    from sophie_code import telegram

    monkeypatch.setattr(telegram, "GRACE_S", 1.0)

    class RestartAPI:
        def __init__(self):
            self.calls = 0

        def get_updates(self, offset, timeout=15):
            self.calls += 1
            if time.monotonic() < self.until:
                raise telegram.TelegramError("HTTPStatusError: 409 Conflict", status=409)
            return [{"update_id": 7, "message": {"text": "hi"}}] if self.calls == self.last else []

    api = RestartAPI()
    api.until = time.monotonic() + 0.8   # the old poll lingers a moment
    api.last = 2
    got, errors = [], []
    poller = telegram.RemotePoller(api, on_update=got.append, on_error=errors.append)
    poller.start()
    time.sleep(2.5)  # 409s retried quietly (2 s apart), then the update came back
    poller.stop()
    assert errors == []                     # the overlap was never reported
    assert api.calls >= 2 and [u["update_id"] for u in got] == [7]  # the message still arrived
