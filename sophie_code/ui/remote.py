"""/remote: attach Telegram to the live SOPHIE TUI session (single-owner via telegram.lock).

A mixin of SophieApp (ui/app.py): uses the app's live agent, thread, mode, approvals, and transcript
so desktop and phone share the exact same conversation.
"""

from __future__ import annotations

import atexit
import os
import threading
import time

from langchain_core.messages import AIMessage

from rich.markup import escape

from sophie_code.core.messages import text_of
from sophie_code.core.progress import now_at, phone_lines
from sophie_code.telegram import (
    ANSWER_FIRST,
    LOCKED_TEXT,
    SKIP,
    RemotePoller,
    TelegramAPI,
    acquire_lock,
    approval_keyboard,
    asked,
    check_sender,
    format_approval,
    format_question,
    is_command,
    question_keyboard,
    release_lock,
)
from sophie_code.ui.guard import guarded


class RemoteMixin:
    def _remote_init(self) -> None:
        self._remote_api: TelegramAPI | None = None
        self._remote_poller: RemotePoller | None = None
        self._remote_uid: int | None = None
        self._remote_chat_id: int | None = None
        self._remote_pending_msg: tuple[int, int, str] | None = None  # (chat_id, msg_id, text)
        self._remote_waiting = 0          # phone messages queued mid-turn, not yet given to the model
        self._remote_reply_due = False    # the model has them: its next words go to the phone
        self._remote_forwarded: str | None = None  # id of the AI message already sent mid-turn

    @property
    def remote_active(self) -> bool:
        return getattr(self, "_remote_poller", None) is not None and self._remote_poller.alive

    def remote_status(self) -> str:
        return "[b cyan]tg[/]" if self.remote_active else ""

    def toggle_remote(self, arg: str = "") -> None:
        sub = arg.strip().lower()
        if sub == "status":
            if self.remote_active:
                who = f"user {self._remote_uid}" if self._remote_uid else "unlocked (send /start)"
                self.info(f"remote: ON ({who}) · lock: {self.agent.settings.home / 'telegram.lock'}")
            else:
                self.info("remote: OFF  (/remote on to connect Telegram to this session)")
            return
        if sub == "off" or (not sub and self.remote_active):
            self.stop_remote()
            return
        self._start_remote()

    def _remote_autostart(self) -> None:
        """SOPHIE_REMOTE=auto: the first window to open takes Telegram; one that finds it taken stays off, quietly."""
        if os.environ.get("SOPHIE_REMOTE", "").strip().lower() == "auto" and os.environ.get("TELEGRAM_BOT_TOKEN", "").strip():
            self._start_remote(auto=True)

    def _start_remote(self, auto: bool = False) -> None:
        if self.remote_active:
            self.info("remote: already ON for this session")
            return
        # A poller from an earlier /remote on that has not finished its last long poll yet: two of them would cancel
        # each other (Telegram answers 409 to whichever asks second, and ends the first one's poll). Stop it, and let
        # go of its lock, before taking the bot again.
        old = getattr(self, "_remote_poller", None)
        if old is not None:
            self.stop_remote(quiet=True)
            if getattr(old, "busy", False):
                self.info("remote: the last Telegram poll is still closing; try again in a moment", "error")
                return
        self._remote_poller = None
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            self.info("remote: missing TELEGRAM_BOT_TOKEN in ~/sophie-code-cache/.env", "error")
            return
        raw_uid = os.environ.get("SOPHIE_TELEGRAM_USER_ID", "").strip()
        uid = int(raw_uid) if raw_uid.isdigit() else None
        try:
            acquire_lock(self.agent.settings.home)
        except RuntimeError as exc:
            if auto:  # SOPHIE_REMOTE=auto: another window has the bot, as intended
                self.info("remote: off here; Telegram is on in another SOPHIE window")
            else:
                self.info(f"remote: {escape(str(exc))}", "error")
            return
        atexit.register(release_lock, self.agent.settings.home)
        self._remote_uid = uid
        self._remote_chat_id = uid   # a private chat's id is the user's id: answers go there from the first one on
        self._remote_api = TelegramAPI(token)
        self._remote_poller = RemotePoller(
            self._remote_api,
            on_update=lambda upd: self.call_from_thread(self._remote_receive, upd),
            on_error=lambda exc: self.call_from_thread(
                self.info, f"remote poll error: {escape(type(exc).__name__)}: {escape(str(exc)[:180])}", "error"
            ),
        )
        self._remote_poller.start()
        self.info("remote: ON — Telegram is now attached to THIS session (only 1 agent owns the bot)")
        if uid is not None:
            self.info("  this session's answers and approvals now also go to the phone; /remote off ends it")
            self._remote_send_async(uid, "SOPHIE is connected to this chat. Send a message to continue the session.")
        else:
            self.info("  send /start to your bot to get your numeric SOPHIE_TELEGRAM_USER_ID", "error")
        self._status()

    def stop_remote(self, quiet: bool = False) -> None:
        poller = getattr(self, "_remote_poller", None)
        if poller is not None:
            poller.stop()          # waits for the open long poll: the lock is only given up once it has ended
        self._remote_poller = None
        self._remote_api = None
        self._remote_pending_msg = None
        if self.agent is not None:
            release_lock(self.agent.settings.home)
        if not quiet:
            self.info("remote: OFF — released telegram.lock")
            self._status()

    def _remote_authorized(self, user_id: int | None, chat: dict) -> bool:
        if self._remote_api is None:
            return False
        verdict = check_sender(user_id, chat, self._remote_uid)
        if verdict == "locked":
            self._remote_send_async(chat["id"], LOCKED_TEXT.format(user_id=user_id))
        return verdict == "ok"

    def _remote_send_async(self, chat_id: int, text: str, markdown: bool = False) -> None:
        api = self._remote_api
        if api is None:
            return

        def send():
            try:
                (api.send_md if markdown else api.send)(chat_id, text)
            except Exception as exc:  # noqa: BLE001 - network errors never break the TUI, but are shown
                try:
                    self.call_from_thread(self.info, f"remote: a Telegram message was not sent ({escape(type(exc).__name__)})", "error")
                except Exception:  # noqa: BLE001 - the app is closing
                    pass

        threading.Thread(target=send, daemon=True).start()

    def _remote_notify_answer(self, text: str) -> None:
        if self.remote_active and self._remote_chat_id is not None and text.strip():
            self._remote_send_async(self._remote_chat_id, text, markdown=True)

    def _remote_notice(self, text: str) -> None:
        """A short plain line to the phone: a turn stopped, failed or ended without an answer."""
        if self.remote_active and self._remote_chat_id is not None:
            self._remote_send_async(self._remote_chat_id, text)

    def _remote_answer_last(self) -> bool:
        """Send the turn's last answer to the phone, unless it already went mid-turn. False: the model ended
        without an answer."""
        self._remote_reply_due = False
        last = next((m for m in reversed(self.history(self.thread_id)) if isinstance(m, AIMessage)), None)
        if last is None:
            return True
        text = text_of(last)
        if not text.strip() and not last.tool_calls:
            return False
        if not (last.id and last.id == self._remote_forwarded):
            self._remote_notify_answer(text)
        return True

    def _remote_progress(self) -> str:
        """Where the turn is, from the app's own state: no model call, so it answers while SOPHIE works."""
        if not self.running and self.pending is None:
            return "SOPHIE is idle."
        if self.question is not None:
            return f"SOPHIE is waiting for your answer: {self.question.text}"
        if self.pending is not None:
            return "SOPHIE is waiting for your approval (tap Approve / Reject / Auto)."
        mins = max(0, int(time.time() - self.started)) // 60
        tools = sorted(set(self.active_tools.values()))
        now = f"running {', '.join(tools)}" if tools else "thinking"
        return f"SOPHIE is working: {mins} min, {self.turn_steps} steps so far, now {now}." + (f" To-do: {at}." if (at := now_at(self.todos)) else "")

    def _remote_todos(self, old: list, new: list) -> None:
        """Live progress on the phone: the list when it is new, then a line for each finished item."""
        if news := phone_lines(old, new):
            self._remote_notice(news)

    def _remote_delivered(self) -> None:
        """Queued phone messages reached the model: what it writes next goes to the phone too."""
        if self._remote_waiting:
            self._remote_waiting = 0
            self._remote_reply_due = True

    def _remote_interim(self, msg_id: str | None, text: str) -> None:
        """The model wrote words before its next tool call, after a phone message reached it: send them once."""
        if self._remote_reply_due and text.strip():
            self._remote_reply_due = False
            self._remote_forwarded = msg_id
            self._remote_notify_answer(text)

    def _remote_notify_approval(self, req: dict) -> None:
        self._remote_buttons(format_approval(req), approval_keyboard(req))

    def _remote_notify_question(self, q) -> None:
        self._remote_buttons(format_question(q), question_keyboard(q))

    def _remote_buttons(self, body: str, kb: dict) -> None:
        """Something the user decides on the phone or in the window, whichever comes first."""
        api = self._remote_api
        chat_id = self._remote_chat_id
        if not self.remote_active or api is None or chat_id is None:
            return

        def send():
            try:
                sent = api.send_md(chat_id, body, reply_markup=kb)
                if sent:
                    self._remote_pending_msg = (chat_id, sent[-1]["message_id"], body)
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=send, daemon=True).start()

    def _remote_resolve_approval(self, label: str) -> None:
        api = self._remote_api
        info = self._remote_pending_msg
        self._remote_pending_msg = None
        if api is None or info is None:
            return
        chat_id, msg_id, body = info

        def edit():
            try:
                api.mark_decided(chat_id, msg_id, body, label)
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=edit, daemon=True).start()

    @guarded("remote")
    def _remote_receive(self, upd: dict) -> None:
        if "callback_query" in upd:
            cb = upd["callback_query"]
            user_id = (cb.get("from") or {}).get("id")
            msg = cb.get("message") or {}
            chat = msg.get("chat") or {}
            chat_id = chat.get("id")
            if chat_id is None or not self._remote_authorized(user_id, chat):
                return
            self._remote_chat_id = chat_id
            cb_id = cb.get("id", "")
            kind = cb.get("data", "")
            if self._remote_api is not None:
                threading.Thread(
                    target=lambda: self._remote_api and self._remote_api.answer_callback(cb_id, kind),
                    daemon=True,
                ).start()
            if self.question is not None and (taken := asked(kind, self.question)) is not None:
                self.answer_question(None if taken == SKIP else taken)
            elif self.pending is not None and self.question is None and kind in ("approve", "reject", "auto"):
                self.action_decide(kind)
            return

        if "message" not in upd:
            return
        msg = upd["message"]
        user_id = (msg.get("from") or {}).get("id")
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None or not self._remote_authorized(user_id, chat):
            return
        self._remote_chat_id = chat_id
        text = (msg.get("text") or "").strip()
        if not text:
            return
        if self.question is not None and not (self.reopened and is_command(text)):  # as in the window
            if is_command(text):
                self._remote_send_async(chat_id, ANSWER_FIRST)
            else:
                self.answer_question(text)
            return
        if text.startswith("/"):
            name, _, arg = text.partition(" ")
            name = name.split("@")[0].lower()
            arg = arg.strip()
            if name in ("/start", "/help", "/status"):
                s = self.agent.settings
                self._remote_send_async(
                    chat_id,
                    f"{self._remote_progress()}\n"
                    f"SOPHIE live session ({s.provider}/{s.model})\n"
                    f"cwd: {self.agent.cwd}\nmode: {self.mode}\nthread: {self.thread_id}",
                )
            elif name == "/mode" and arg in ("ask", "auto", "plan"):
                self.set_mode(arg)
                self._remote_send_async(chat_id, f"mode → {self.mode}")
            elif name == "/new":
                self.new_thread()
                self._remote_send_async(chat_id, f"thread → {self.thread_id}")
            elif name == "/upgrade":
                self.update_now(arg, phone=True)
            elif name == "/wiki":
                cmd = self.commands.get("/wiki")
                if cmd is not None:
                    from sophie_code.extensions.wiki import WikiStore, resolve_wiki_root

                    root = resolve_wiki_root(self.agent.settings.wiki_dir, self.agent.cwd)
                    if root is not None:
                        store = WikiStore(root)
                        if arg == "lint":
                            self._remote_send_async(chat_id, store.format_lint(max_items=15), markdown=True)
                        else:
                            self._remote_send_async(chat_id, store.banner_line())
                    else:
                        self._remote_send_async(chat_id, "No LLM Wiki active.")
            else:
                self._remote_send_async(chat_id, "Use /status, /mode ask|auto|plan, /new, /upgrade, /wiki [lint], or send a message.")
            return
        if self.pending is not None:
            self._remote_send_async(chat_id, "Tap Approve / Reject / Auto on the pending action first.")
            return
        if self.running:  # mid-turn: say it arrived and where she is, without waiting for the model
            self._remote_waiting += 1
            self._remote_send_async(chat_id, f"Got it. {self._remote_progress()} She reads it at her next step and answers here.")
        self.submit(text, shown=f"[tg] {text}")
