"""Telegram bridge for SOPHIE: talk to your local SOPHIE agent from your phone with zero open ports.

Uses plain `httpx` long-polling against the Telegram Bot API (no extra dependencies), shares the
exact same `threads.sqlite` checkpointer as the desktop TUI, and renders approvals as inline
buttons (`Approve` / `Reject` / `Auto`).

Setup in ~/sophie-code-cache/.env:
    TELEGRAM_BOT_TOKEN=<from @BotFather>
    SOPHIE_TELEGRAM_USER_ID=<your numeric Telegram user ID>

Run:
    uv run --project F:\\workspace\\sophie-code python -m sophie_code.telegram --cwd F:\\workspace\\quant-wiki

Security:
    - Outbound HTTPS polling only (no inbound port or port-forwarding).
    - Fail-closed allowlist: if SOPHIE_TELEGRAM_USER_ID is unset, the bot only replies with the
      sender's numeric user ID and never runs the agent. If set, all other users are ignored.
"""

from __future__ import annotations

import argparse
import atexit
import html
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import httpx
from langchain_core.messages import AIMessage, HumanMessage

from sophie_code.config import Settings, init_home, resolve_home
from sophie_code.core import titles
from sophie_code.core.agent import (
    PLAN_BLOCKED,
    PLAN_BLOCKED_MESSAGE,
    Agent,
    approve,
    build_agent,
    reject,
)
from sophie_code.core.ask import Pause, Question, waiting
from sophie_code.core.files import drop_lock, hold_lock
from sophie_code.core.messages import text_of
from sophie_code.core.progress import phone_lines
from sophie_code.core.prompts import PLAN_REMINDER
from sophie_code.core.text import clip
from sophie_code.core.threads import checkpointer_for, new_thread_id, recent_threads
from sophie_code.models import ensure_server
from sophie_code.telegram_format import fenced, plain, render

MAX_MSG_LEN = 3900  # safely under Telegram's 4096-char limit
LOCK_FILE = "telegram.lock"
GRACE_S = 30.0  # a 409 in the first seconds of polling is a restart's overlap (the old process's last long poll), not
                # another poller: retried quietly and never shown to the user


_held: dict[str, Any] = {}   # home -> the open OS lock, while this process owns Telegram


def lock_owner(home: Path) -> int | None:
    """The PID written in telegram.lock (only for the message: the OS lock decides who owns the bot)."""
    try:
        return int((home / LOCK_FILE).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def acquire_lock(home: Path) -> Path:
    """Only one SOPHIE process polls Telegram at a time: the first to ask. The OS releases the lock when that
    process ends, however it ends, so a closed or crashed window never blocks the next one."""
    path = home / LOCK_FILE
    if str(path) in _held:
        return path
    home.mkdir(parents=True, exist_ok=True)
    handle = hold_lock(path)
    if handle is None:
        raise RuntimeError(
            f"Telegram remote is already active in another SOPHIE process (PID {lock_owner(home) or 'unknown'}). "
            "Stop it first (or turn /remote off there) so only 1 agent talks on Telegram."
        )
    _held[str(path)] = handle
    path.write_text(str(os.getpid()), encoding="utf-8")
    return path


def release_lock(home: Path) -> None:
    """Give up Telegram if this process owns it."""
    path = home / LOCK_FILE
    handle = _held.pop(str(path), None)
    if handle is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
    drop_lock(handle)


class RemotePoller:
    """Background polling loop attached to a live SOPHIE session (/remote)."""

    def __init__(
        self,
        api: "TelegramAPI",
        on_update: Callable[[dict], None],
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        self.api = api
        self.on_update = on_update
        self.on_error = on_error
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started = 0.0   # when the loop began: 409s in its first GRACE_S seconds are a restart's overlap, quiet
        self._said_conflict = False

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="sophie-telegram-remote", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 20.0) -> None:
        """Stop polling and wait for the open long poll to come back. Telegram ends a poller's long poll (409) the
        moment a second getUpdates arrives, so a new poller must not start while this one's request is still open:
        the two would cancel each other for as long as they both run. The API's `abort` cuts the request at once,
        so the wait is normally a few milliseconds, not the 15 s a long poll would take."""
        self._stop.set()
        abort = getattr(self.api, "abort", None)
        if callable(abort):
            abort()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            if not self._thread.is_alive():
                self._thread = None

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    @property
    def busy(self) -> bool:
        """A poll thread is still running (even after stop was asked: the last getUpdates has not come back yet)."""
        return self._thread is not None and self._thread.is_alive()

    def _loop(self) -> None:
        offset: int | None = None
        self._started = time.monotonic()
        while not self._stop.is_set():
            try:
                for upd in self.api.get_updates(offset, timeout=15):
                    offset = upd["update_id"] + 1
                    if self._stop.is_set():
                        return
                    self.on_update(upd)
                self._said_conflict = False
            except Exception as exc:  # noqa: BLE001 - retry on transient polling blips
                if self._stop.is_set():
                    return
                if getattr(exc, "status", None) == 409:
                    # Telegram answers 409 while another getUpdates is still open on this bot. In the first seconds
                    # after a restart (/upgrade, /restart) that is the previous process's last long poll, which ends
                    # by itself: retry quietly, say nothing, and no message is lost (Telegram keeps the updates).
                    # A conflict that outlasts the grace is another poller holding the bot: say it once, then wait,
                    # so the two do not cancel each other in a loop.
                    if time.monotonic() - self._started < GRACE_S:
                        self._stop.wait(2.0)
                        continue
                    if not self._said_conflict and self.on_error is not None:
                        self._said_conflict = True
                        self.on_error(exc)
                    self._stop.wait(30.0)
                    continue
                if self.on_error is not None:
                    self.on_error(exc)
                self._stop.wait(3.0)


def check_sender(user_id: int | None, chat: dict, allowed_user_id: int | None) -> str:
    """"ok", "locked" (no allowlist set yet: tell the sender their id) or "deny". Only private chats
    count: in a group the allowed user's messages would get answers everyone there can read."""
    if user_id is None or (chat.get("type") or "private") != "private":
        return "deny"
    if allowed_user_id is None:
        return "locked"
    return "ok" if user_id == allowed_user_id else "deny"


LOCKED_TEXT = ("Bot is locked until you set SOPHIE_TELEGRAM_USER_ID in ~/sophie-code-cache/.env.\n"
               "Your numeric Telegram user ID is: {user_id}")


def chunk_text(text: str, limit: int = MAX_MSG_LEN) -> list[str]:
    text = (text or "").strip()
    if not text:
        return ["(empty response)"]
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n\n", 0, limit)
        if cut < limit // 2:
            cut = rest.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        chunks.append(rest)
    return chunks


def format_approval(req: dict) -> str:
    """What waits for approval, as Markdown: the command, the diff, the plan, or the arguments."""
    parts = ["**Approval needed**"]
    for r in req.get("action_requests", []):
        name, args = r.get("name", "?"), r.get("args", {})
        if name in ("execute", "open_terminal"):
            if name == "open_terminal":
                parts.append("open a terminal window")
            parts.append(fenced(str(args.get("command") or "(a shell)"), "bash"))
        elif name == "edit_file":
            diff = [f"-{line}" for line in str(args.get("old_string", "")).splitlines()]
            diff += [f"+{line}" for line in str(args.get("new_string", "")).splitlines()]
            parts += [f"edit `{args.get('file_path', '')}`", fenced(_cut_note("\n".join(diff)), "diff")]
        elif name == "write_file":
            body = str(args.get("content", ""))
            parts.append(f"write `{args.get('file_path', '')}` ({len(body.splitlines())} lines)")
        elif name == "command_run":
            parts.append(f"run `{args.get('command', '')}`")
        elif name == "exit_plan_mode":
            parts += ["**Plan:**", _cut_note(str(args.get("plan", "")), 12000)]
        elif name == "handoff_to_new_session":
            heading = f"**Plan → New Session ({args['title']}):**" if args.get("title") else "**Plan → New Session:**"
            parts += [heading, _cut_note(str(args.get("plan", "")), 12000)]
        else:
            parts += [f"`{name}`", fenced(_cut_note(json.dumps(args, indent=1, ensure_ascii=False)), "json")]
    return "\n\n".join(parts)


def _cut_note(text: str, limit: int = 2500) -> str:
    return text if len(text) <= limit else text[:limit] + "\n… (cut here; the rest is in the SOPHIE window)"


SKIP = "skip"
COMMANDS = ("/start", "/help", "/status", "/new", "/resume", "/mode", "/wiki")
ANSWER_FIRST = "Answer the question first, or tap Skip to take SOPHIE's suggestion."


def is_command(text: str) -> bool:
    """A command of the phone's, not an answer that starts with a slash (a path)."""
    return bool(text.split()) and text.split()[0].split("@")[0].lower() in COMMANDS


def format_question(q: Question) -> str:
    lines = [f"**SOPHIE asks:** {q.text}", "\n".join(f"{i}. {o}{' (suggested)' if i - 1 == q.default else ''}" for i, o in enumerate(q.options, 1))]
    return "\n\n".join([*lines, *([f"Checked first: {q.checked}"] if q.checked else []), "Tap one, or type your own answer."])


def question_keyboard(q: Question) -> dict:
    rows = [[{"text": clip(f"{i}. {o}", 60), "callback_data": f"ask:{q.token}:{i}"}] for i, o in enumerate(q.options, 1)]
    return {"inline_keyboard": [*rows, [{"text": "Skip: use the suggestion", "callback_data": f"ask:{q.token}:{SKIP}"}]]}


def asked(data: str, q: Question) -> str | None:
    """What a tapped button answers (an option's number, or SKIP); None for a button of another question."""
    kind, _, rest = data.partition(":")
    token, _, answer = rest.partition(":")
    return answer if kind == "ask" and token == q.token and answer else None


def approval_keyboard(req: dict) -> dict:
    is_plan = any(r.get("name") in ("exit_plan_mode", "handoff_to_new_session") for r in req.get("action_requests", []))
    if is_plan:
        row = [
            {"text": "Approve (ask)", "callback_data": "approve"},
            {"text": "Approve (auto)", "callback_data": "auto"},
            {"text": "Keep planning", "callback_data": "reject"},
        ]
    else:
        row = [
            {"text": "Approve", "callback_data": "approve"},
            {"text": "Reject", "callback_data": "reject"},
            {"text": "Auto", "callback_data": "auto"},
        ]
    return {"inline_keyboard": [row]}


class TelegramError(RuntimeError):
    """A Bot API failure, with the bot token redacted. `status`: the HTTP status, when there was an answer."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class TelegramAPI:
    def __init__(self, token: str, client: httpx.Client | None = None) -> None:
        self._token = token
        self.base = f"https://api.telegram.org/bot{token}"
        self.client = client or httpx.Client(timeout=45)

    def call(self, method: str, **params: Any) -> Any:
        """One Bot API call. The bot token is part of the URL, and httpx errors quote the URL, so
        errors are re-raised with the token replaced and without the original exception attached:
        the token never reaches the console, the TUI or an error report."""
        client = self.client
        if client is None:  # aborted: the object is on its way out
            raise TelegramError("Telegram client was closed")
        try:
            r = client.post(f"{self.base}/{method}", json=params, timeout=45)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            raise TelegramError(self._redact(f"{type(exc).__name__}: {exc}"), status) from None
        data = r.json()
        if not data.get("ok"):
            raise TelegramError(self._redact(f"Telegram API {method} failed: {data.get('description', data)}"))
        return data.get("result")

    def _redact(self, text: str) -> str:
        return text.replace(self._token, "<token>") if self._token else text

    def abort(self) -> None:
        """Cut an open long poll now (closing the client makes the pending request fail at once). Used when
        Telegram is turned off so no getUpdates is still in flight when another poller starts; harmless otherwise."""
        client, self.client = self.client, None
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001 - closing must never raise into the UI
                pass

    def get_updates(self, offset: int | None, timeout: int = 25) -> list[dict]:
        params: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            params["offset"] = offset
        return self.call("getUpdates", **params) or []

    def send(self, chat_id: int, text: str, reply_markup: dict | None = None) -> list[dict]:
        parts = chunk_text(text)
        sent = []
        for i, part in enumerate(parts):
            params: dict[str, Any] = {"chat_id": chat_id, "text": part}
            if reply_markup and i == len(parts) - 1:
                params["reply_markup"] = reply_markup
            sent.append(self.call("sendMessage", **params))
        return sent

    def _formatted(self, method: str, text: str, **params: Any) -> Any:
        """Send Telegram HTML; when Telegram refuses the formatting (400), the same text without it, so an answer
        is never lost to a tag. Any other failure is raised: the message may have arrived."""
        try:
            return self.call(method, text=text, parse_mode="HTML", link_preview_options={"is_disabled": True}, **params)
        except TelegramError as exc:
            if exc.status != 400:
                raise
            return self.call(method, text=plain(text), **params)

    def send_md(self, chat_id: int, text: str, reply_markup: dict | None = None) -> list[dict]:
        """Send Markdown (an answer, an approval) as formatted messages; the buttons go under the last one."""
        parts = render(text)
        sent = []
        for i, part in enumerate(parts):
            params: dict[str, Any] = {"reply_markup": reply_markup} if reply_markup and i == len(parts) - 1 else {}
            sent.append(self._formatted("sendMessage", part, chat_id=chat_id, **params))
        return sent

    def mark_decided(self, chat_id: int, message_id: int, body: str, label: str) -> None:
        """Replace an approval's buttons with what was decided. `body` is the Markdown that was sent."""
        self._formatted("editMessageText", f"{render(body)[-1]}\n\n<b>— {html.escape(label, quote=False)}</b>", chat_id=chat_id, message_id=message_id)

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        self.call("answerCallbackQuery", callback_query_id=callback_id, text=text)

    def typing(self, chat_id: int) -> None:
        try:
            self.call("sendChatAction", chat_id=chat_id, action="typing")
        except Exception:  # noqa: BLE001 - best-effort typing indicator
            pass


class TelegramBridge:
    def __init__(
        self,
        agent: Agent,
        checkpointer,
        api: TelegramAPI,
        *,
        allowed_user_id: int | None,
        mode: str = "ask",
    ) -> None:
        self.agent = agent
        self.checkpointer = checkpointer
        self.api = api
        self.allowed_user_id = allowed_user_id
        self.mode = mode if mode in ("ask", "auto", "plan") else "ask"
        self.thread_id = new_thread_id()
        self.pending: dict | None = None
        self.asking: Pause | None = None        # the interrupt being answered; a question of it may be on screen
        self._asked: tuple | None = None        # (chat id, message id, text) of the question on screen
        self.reopened = False                   # that question was found by /resume: commands may leave it
        self._ask_until: float | None = None    # when its suggestion is taken

    def _authorized(self, user_id: int | None, chat: dict) -> bool:
        verdict = check_sender(user_id, chat, self.allowed_user_id)
        if verdict == "locked":
            self.api.send(chat["id"], LOCKED_TEXT.format(user_id=user_id))
        return verdict == "ok"

    def _status_text(self) -> str:
        s = self.agent.settings
        lines = [
            f"SOPHIE ready ({s.provider}/{s.model})",
            f"cwd: {self.agent.cwd}",
            f"mode: {self.mode}",
            f"thread: {self.thread_id}",
        ]
        for p in self.agent.plugins:
            if p.status:
                try:
                    if seg := p.status():
                        lines.append(seg)
                except Exception:  # noqa: BLE001
                    pass
        return "\n".join(lines)

    def handle_update(self, upd: dict) -> None:
        if "callback_query" in upd:
            self._handle_callback(upd["callback_query"])
        elif "message" in upd:
            self._handle_message(upd["message"])

    def _handle_callback(self, cb: dict) -> None:
        user_id = (cb.get("from") or {}).get("id")
        msg = cb.get("message") or {}
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None or not self._authorized(user_id, chat):
            return
        cb_id = cb.get("id", "")
        kind = cb.get("data", "")
        if kind.startswith("ask:"):
            taken = asked(kind, self.asking.question) if self.asking is not None and self.asking.question is not None else None
            self.api.answer_callback(cb_id, "That question is closed" if taken is None else "")
            if taken is not None:
                self._answer(chat_id, None if taken == SKIP else taken)
            return
        if self.pending is None:
            self.api.answer_callback(cb_id, "No pending approval")
            return
        req = self.pending
        n = len(req.get("action_requests", []))
        approving_plan = any(r.get("name") in ("exit_plan_mode", "handoff_to_new_session") for r in req.get("action_requests", []))
        if kind == "auto" and self.mode == "plan" and not approving_plan:
            kind = "approve"
        elif kind == "auto":
            self.mode, kind = "auto", "approve"
        elif kind == "approve" and approving_plan:
            self.mode = "ask"
        body, self.pending = format_approval(req), None
        label = "approved" if kind == "approve" else "rejected"
        self.api.answer_callback(cb_id, label)
        if msg.get("message_id"):
            try:
                self.api.mark_decided(chat_id, msg["message_id"], body, label)
            except Exception:  # noqa: BLE001
                pass
        if kind == "approve":
            self._run(chat_id, self._resume(approve(n)))
        elif approving_plan:
            self._run(chat_id, self._resume(reject(n, "The user wants to keep planning. Ask what to change, or refine the plan.")))
        else:
            self._run(chat_id, self._resume(reject(n)))

    def _handle_message(self, msg: dict) -> None:
        user_id = (msg.get("from") or {}).get("id")
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None or not self._authorized(user_id, chat):
            return
        text = (msg.get("text") or "").strip()
        if not text:
            return
        if self.asking is not None and self.asking.question is not None and not (self.reopened and is_command(text)):  # as in the window
            if is_command(text):
                self.api.send(chat_id, ANSWER_FIRST)
            else:
                self._answer(chat_id, text)
            return
        if text.startswith("/"):
            self._handle_command(chat_id, text)
            return
        if self.pending is not None:
            self.api.send(chat_id, "Please tap Approve / Reject / Auto on the pending action first.")
            return
        content = text + (PLAN_REMINDER if self.mode == "plan" else "")
        self._run(chat_id, {"messages": [HumanMessage(content=content)]})

    def _handle_command(self, chat_id: int, text: str) -> None:
        name, _, arg = text.partition(" ")
        name = name.split("@")[0].lower()
        arg = arg.strip()
        if name in ("/start", "/help"):
            self.api.send(
                chat_id,
                self._status_text()
                + "\n\nCommands:\n"
                "/new — start a new thread\n"
                "/resume [n|id] — list or switch recent threads\n"
                "/mode [ask|auto|plan] — show or switch approval mode\n"
                "/status — show current status\n"
                "/wiki [lint|search <q>] — wiki status, lint or search",
            )
        elif name == "/status":
            self.api.send(chat_id, self._status_text())
        elif name == "/new":
            self._drop_pause()
            self.thread_id = new_thread_id()
            self.api.send(chat_id, f"Started new thread: {self.thread_id}")
        elif name == "/mode":
            if arg in ("ask", "auto", "plan"):
                self.mode = arg
                self.api.send(chat_id, f"mode → {self.mode}")
            else:
                self.api.send(chat_id, f"mode: {self.mode}  (/mode ask|auto|plan)")
        elif name == "/resume":
            ids = recent_threads(self.checkpointer, 10)
            if arg:
                tid = ids[int(arg) - 1] if arg.isdigit() and 0 < int(arg) <= len(ids) else arg
                self._drop_pause()
                self.thread_id = tid
                named = titles.get(self.checkpointer, tid)
                self.api.send(chat_id, f"Resumed: {named[0] + ' · ' if named else ''}{tid}")
                if (interrupt := waiting(self.agent.graph, tid)) is not None:  # it was left at a question
                    self.asking = Pause(interrupt)
                    self._show_question(chat_id, clock=False)
                return
            lines = []
            for i, tid in enumerate(ids, 1):
                named = titles.get(self.checkpointer, tid)
                lines.append(f"{i}. {named[0] if named else tid} ({tid})")
            self.api.send(chat_id, "\n".join(lines) or "No conversations yet.")
        elif name == "/wiki":
            from sophie_code.extensions.wiki import WikiStore, resolve_wiki_root

            root = resolve_wiki_root(self.agent.settings.wiki_dir, self.agent.cwd)
            if root is None:
                self.api.send(chat_id, "No LLM Wiki active in this cwd.")
                return
            store = WikiStore(root)
            sub, _, rest = arg.partition(" ")
            sub = sub.lower().strip()
            if sub == "lint":
                self.api.send_md(chat_id, store.format_lint(max_items=15))
            elif sub == "search" and rest.strip():
                hits = store.search(rest.strip(), limit=6)
                out = "\n".join(f"- **{h['title']}** `{h['path']}`\n  {h['summary']}" for h in hits)
                self.api.send_md(chat_id, out or "No wiki pages matched.")
            else:
                self.api.send(chat_id, store.banner_line())
        else:
            self.api.send(chat_id, f"Unknown command {name}. Try /help.")

    def _run(self, chat_id: int, payload: Any) -> None:
        """One turn, as a loop: auto-approvals and plan-mode refusals resume in place (recursing once
        per approval would hit Python's recursion limit on a long auto task). A failure gets a
        report and up to MAX_RECOVERY recovery turns, as in the TUI."""
        from sophie_code.core.errors import MAX_RECOVERY, needs_user, recovery_prompt

        cfg = {"configurable": {"thread_id": self.thread_id}, "recursion_limit": 300}
        todos = self.agent.graph.get_state(cfg).values.get("todos") or []
        self._track_project_thread()
        tries = 0
        while True:
            self.api.typing(chat_id)
            interrupt = None
            try:
                for ns, mode, data in self.agent.graph.stream(payload, cfg, stream_mode=["updates"], subgraphs=True):
                    for node, upd in (data or {}).items():
                        if node == "__interrupt__":
                            interrupt = upd[0].value if upd else None
                        elif not ns and isinstance(upd, dict) and "todos" in upd:
                            if news := phone_lines(todos, upd["todos"] or []):
                                self.api.send(chat_id, news)
                            todos = upd["todos"] or []
            except Exception as exc:  # noqa: BLE001 - report, then let the model find a way on
                path = self.agent.reporter.report(exc, "telegram", thread=self.thread_id)
                self.api.send(chat_id, f"Error: {type(exc).__name__}: {str(exc)[:500]}\nreport: {path}")
                if (hint := needs_user(exc)) is not None:  # a recovery turn would hit the same refusal
                    self.api.send(chat_id, hint)
                    return
                if tries >= MAX_RECOVERY:
                    return
                tries += 1
                self.api.send(chat_id, f"↻ asking the model to find a way to continue ({tries}/{MAX_RECOVERY})")
                payload = {"messages": [HumanMessage(content=recovery_prompt(exc, path))]}
                continue
            if not interrupt:
                break
            self.asking = Pause(interrupt)
            if (payload := self._pause_next(chat_id)) is None:
                return

        msgs = self.agent.graph.get_state(cfg).values.get("messages", [])
        final = next((m for m in reversed(msgs) if isinstance(m, AIMessage) and text_of(m).strip()), None)
        self.api.send_md(chat_id, text_of(final) if final else "(done — no text response)")
        try:
            titles.update(self.checkpointer, self.agent.title_llm, self.thread_id, msgs)
        except Exception:  # noqa: BLE001 - a title is never worth failing a turn
            pass
        self._autosave_project(msgs)

    def _pause_next(self, chat_id: int) -> Any:
        """The interrupt's next question, then its approvals. The command that resumes the run, or None: the user is asked."""
        if self.asking.question is not None:
            self._show_question(chat_id)
            return None
        gated = self.asking.gated
        if gated is None:
            return self._resume()
        names = [r.get("name", "") for r in gated["action_requests"]]
        if self.mode == "plan" and any(x in PLAN_BLOCKED for x in names):
            return self._resume(reject(len(names), PLAN_BLOCKED_MESSAGE))
        if self.mode == "auto":
            return self._resume(approve(len(names)))
        self.pending = gated
        self.api.send_md(chat_id, format_approval(gated), reply_markup=approval_keyboard(gated))
        return None

    def _resume(self, gate: Any = None) -> Any:
        pause, self.asking = self.asking, None
        return pause.resume(gate) if pause is not None else gate

    def _drop_pause(self) -> None:
        self.pending = self.asking = self._asked = self._ask_until = None

    def _show_question(self, chat_id: int, clock: bool = True) -> None:
        q = self.asking.question
        body = format_question(q)
        sent = self.api.send_md(chat_id, body, reply_markup=question_keyboard(q))
        self.reopened = not clock
        self._asked = (chat_id, sent[-1]["message_id"] if sent else None, body)
        minutes = getattr(self.agent.settings, "ask_timeout", 10)
        self._ask_until = time.monotonic() + minutes * 60 if minutes and clock else None

    def _answer(self, chat_id: int, typed: str | None) -> None:
        """The answer to the question on screen; None takes SOPHIE's suggestion, kept as an assumption."""
        taken = self.asking.answer(typed)
        (_, msg_id, body), self._asked, self._ask_until = self._asked, None, None
        if msg_id:
            try:
                self.api.mark_decided(chat_id, msg_id, body, f"assumed: {taken}" if typed is None else f"answered: {taken}")
            except Exception:  # noqa: BLE001 - the buttons stay; tapping one says the question is closed
                pass
        if (payload := self._pause_next(chat_id)) is not None:
            self._run(chat_id, payload)

    def check_clock(self) -> None:
        """Called between polls: a question nobody answered in time takes SOPHIE's suggestion."""
        if self._ask_until is not None and time.monotonic() >= self._ask_until:
            self._answer(self._asked[0], None)

    def _track_project_thread(self) -> None:
        """A turn in a project: record the conversation in project.json, as the TUI does."""
        slug = getattr(self.agent.settings, "project", None)
        if slug:
            from sophie_code.projects.store import ProjectStore

            try:
                ProjectStore(self.agent.settings.home).touch_thread(slug, self.thread_id)
            except OSError as exc:
                print(f"could not record the thread in project {slug}: {exc}", file=sys.stderr, flush=True)

    def _autosave_project(self, msgs: list) -> None:
        """After a finished turn in a project: save its progress unless the model just did
        (projects/autosave.py). Runs after the answer is sent, so the phone never waits on it."""
        s = self.agent.settings
        if not getattr(s, "project", None) or not getattr(s, "project_autosave", True):
            return
        from sophie_code.projects import autosave
        from sophie_code.projects.store import ProjectStore

        try:
            entry = autosave.autosave(ProjectStore(s.home), s.project, self.agent.title_llm, msgs, self.thread_id,
                                         max_chars=self.agent.helper_chars(autosave.MAX_CHARS))
        except Exception as exc:  # noqa: BLE001 - a missed save never fails a turn
            print(f"could not auto-save project progress: {exc}", file=sys.stderr, flush=True)
            return
        if entry is not None:
            print(f"progress saved to project {s.project}: {entry.summary}", flush=True)

    def serve_forever(self) -> None:
        offset: int | None = None
        print(f"SOPHIE Telegram bridge running — cwd={self.agent.cwd}, mode={self.mode}", flush=True)
        if self.allowed_user_id is None:
            print("WARNING: SOPHIE_TELEGRAM_USER_ID is not set; send /start to your bot to get your ID.", flush=True)
        while True:
            try:
                for upd in self.api.get_updates(offset, timeout=25):
                    offset = upd["update_id"] + 1
                    self.handle_update(upd)
                self.check_clock()
            except KeyboardInterrupt:
                print("\nStopped.", flush=True)
                return
            except Exception as exc:  # noqa: BLE001 - transient polling errors retry cleanly
                print(f"poll error: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
                time.sleep(3)


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="sophie-telegram", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cwd", default=None, help="workspace root (default: current directory)")
    p.add_argument("--mode", choices=("ask", "auto", "plan"), default="ask", help="initial approval mode")
    p.add_argument("--model", default=None, help="override SOPHIE_MODEL")
    p.add_argument("--provider", default=None, help="override SOPHIE_PROVIDER")
    p.add_argument("--plugin", action="append", default=[], metavar="MODULE:ATTR", help="load a plugin")
    p.add_argument("--project", default=None, metavar="NAME", help="work in a project (see /project): its folder, "
                   "skills and progress; progress is auto-saved after every turn")
    return p.parse_args(argv)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    init_home(resolve_home())
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Missing TELEGRAM_BOT_TOKEN in environment or ~/sophie-code-cache/.env", file=sys.stderr)
        return 1
    raw_uid = os.environ.get("SOPHIE_TELEGRAM_USER_ID", "").strip()
    allowed_uid = int(raw_uid) if raw_uid.isdigit() else None
    settings = Settings().with_(model=args.model, provider=args.provider)
    project_folder = None
    if args.project:
        from sophie_code.projects.store import ProjectStore

        proj = ProjectStore(settings.home).find(args.project)
        if proj is None:
            print(f"no project {args.project!r}; create it inside SOPHIE with /project {args.project}", file=sys.stderr)
            return 2
        settings = settings.with_(project=proj.slug)
        project_folder = Path(proj.folder) if proj.folder and Path(proj.folder).is_dir() else None
    cwd = Path(args.cwd) if args.cwd else (project_folder or Path.cwd())
    ensure_server(settings, say=lambda m: print(m, file=sys.stderr, flush=True))
    acquire_lock(settings.home)
    atexit.register(release_lock, settings.home)
    checkpointer = checkpointer_for(settings.threads_db)
    agent = build_agent(settings, cwd=cwd, checkpointer=checkpointer, plugin_specs=tuple(args.plugin))
    bridge = TelegramBridge(agent, checkpointer, TelegramAPI(token), allowed_user_id=allowed_uid, mode=args.mode)
    try:
        bridge.serve_forever()
    finally:
        release_lock(settings.home)
    return 0


if __name__ == "__main__":
    sys.exit(main())
