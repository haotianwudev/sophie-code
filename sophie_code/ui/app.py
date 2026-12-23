"""SOPHIE terminal UI: a light Textual app in the style of Deep Agents Code and Claude Code.

Layout:  banner · transcript (thinking, answers, tool rows, approvals) · todo panel ·
         spinner ("✻ Doodling… 12s") · prompt · status bar
Modes:   ask (approve each edit/command) · auto (approve all) · plan (read-only until a plan is
         approved through exit_plan_mode); Shift+Tab cycles them, /plan toggles plan
Keys:    Enter send · Esc / Ctrl+C interrupt · Shift+Tab mode · Ctrl+O last tool output ·
         Ctrl+R fold/unfold thinking · Ctrl+T subagent steps · Ctrl+C interrupt or clear input ·
         Ctrl+D quit
         While an approval is pending: y approve · n reject · a approve and switch to auto
Input:   /command (see commands.py) · !shell command · @path attaches that file
         Typing while SOPHIE works queues the message; it reaches the model before its next step
         (midturn.py). /btw asks a side question without interrupting.

The graph runs in a worker thread (the sqlite checkpointer is sync-only); every UI change goes back
through call_from_thread. The app's public methods (info, markdown, code, submit, new_thread,
resume, history, rebuild, rename, retitle, set_mode, toggle_mode, report_error) are what slash
commands use. Every entry point is @guarded: errors are reported (errors.py) and the app carries on.
Never name an attribute like one of Textual's App/MessagePump names (MODES, title, _context, …);
test_app_does_not_shadow_textual_names enforces it.
"""

from __future__ import annotations

import functools
import json
import random
import re
import subprocess
import sys
import time

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from rich.console import Group
from rich.markdown import Markdown as RichMarkdown
from rich.markup import escape
from rich.syntax import Syntax
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Input, Markdown, Static

from sophie_code.ui.widgets import (
    LOGO, MENTION, MODE_LABEL, MODES, SHIMMER, SPIN, THINK_COLOR, TODO_MARK, VERBS, Thinking, ToolCall,
    short_args,
)

from sophie_code.core.agent import PLAN_BLOCKED, PLAN_BLOCKED_MESSAGE, Agent, approve, build_agent, reject
from sophie_code.ui.commands import COMMANDS, run_skill
from sophie_code.core.messages import reasoning_of, text_of
from sophie_code.tools import documents
from sophie_code.core import titles
from sophie_code.core import midturn
from sophie_code.core.errors import MAX_RECOVERY, is_connection_error, open_report, recovery_prompt
from sophie_code.models import ensure_server
from sophie_code.core.prompts import PLAN_REMINDER
from sophie_code.tools import IMAGE_TYPES, resolve_path
from sophie_code.core.threads import new_thread_id

def guarded(phase: str):
    """Errors in a UI handler are reported (errors.py) and the app carries on. Every entry point
    SOPHIE owns is guarded: input, key actions, and the callbacks workers send to the UI thread.
    (Textual's own last-resort hook stops the failing widget's message loop, so it cannot be the
    safety net; see SophieApp._handle_exception.)"""

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(self, *args, **kwargs):
            try:
                return fn(self, *args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - report, never crash
                self.report_error(exc, phase)
                if phase == "ui" and getattr(self, "running", False) is False:
                    self._status()
        return wrapper

    return deco


class SophieApp(App):
    TITLE = "SOPHIE"
    CSS = f"""
    Screen {{ background: $surface; }}
    #log {{ height: 1fr; padding: 0 1; scrollbar-size-vertical: 1; }}
    .banner {{ color: $accent; padding: 0 1; }}
    .user {{ margin: 1 0 0 0; color: $text; background: $boost; padding: 0 1; }}
    .info {{ color: $text-muted; }}
    .error {{ color: $error; }}
    .sub {{ color: $text-muted; padding-left: 4; }}
    .thinking {{ color: {THINK_COLOR}; text-style: italic; }}
    .thinkbox > CollapsibleTitle {{ color: {THINK_COLOR}; }}
    .queued {{ margin: 1 0 0 0; color: $text-muted; background: $boost; padding: 0 1; text-style: italic; }}
    .btw {{ border: dashed $secondary; padding: 0 1; margin: 1 0; }}
    .approval {{ border: round $warning; padding: 0 1; margin: 1 0; }}
    Collapsible {{ border: none; padding: 0; margin: 0; background: transparent; }}
    Collapsible > Contents {{ padding: 0 0 0 4; }}
    #todos {{ display: none; border: round $primary; padding: 0 1; margin: 0 1; max-height: 12; }}
    #spinner {{ display: none; height: 1; padding: 0 2; }}
    #prompt {{ margin: 0 1; border: round $accent; }}
    #status {{ height: 1; padding: 0 1; color: $text-muted; background: $panel; }}
    """
    BINDINGS = [
        Binding("escape", "interrupt", "Interrupt", priority=True),
        Binding("shift+tab", "cycle_mode", "Mode", priority=True),
        Binding("ctrl+o", "toggle_output", "Tool output", priority=True),
        Binding("ctrl+r", "toggle_thinking", "Thinking", priority=True),
        Binding("ctrl+t", "toggle_sub", "Subagent steps", priority=True),
        Binding("ctrl+c", "ctrl_c", "Interrupt", priority=True),  # never quits: Ctrl+D does
        Binding("ctrl+d", "quit", "Quit", priority=True),
        Binding("y", "decide('approve')", show=False),
        Binding("n", "decide('reject')", show=False),
        Binding("a", "decide('auto')", show=False),
    ]

    def __init__(self, agent: Agent, checkpointer, auto_approve: bool = False, resume: str | None = None) -> None:
        super().__init__()
        self.agent = agent
        self.checkpointer = checkpointer
        self.thread_id = new_thread_id()
        self.mode = "auto" if auto_approve else "ask"
        self.running = False
        self.cancel = False
        self.pending: dict | None = None
        self.approval_widget: Static | None = None
        self.tokens = 0
        self.live_chars = 0
        self.show_sub = True
        self.show_thinking = True  # thinking stays open; click a block or Ctrl+R to fold
        self.started = 0.0
        self.verb = VERBS[0]
        self.tool_widgets: dict[str, ToolCall] = {}
        self.seen_ids: set[str] = set()
        self.answer: Markdown | None = None
        self.answer_buf = ""
        self.answer_flush = 0.0
        self.thinking: Thinking | None = None
        self.thought_this_message = False
        self.resume_on_start = resume
        self.recover_tries = 0
        self.failed: tuple | None = None  # (exception, report path) of the turn that just failed
        self.queued: list[tuple[str, Static]] = []  # mid-turn messages waiting for the model
        self.conv_title = ""  # not `title`: that is Textual's App.title (the window title)

    @property
    def commands(self) -> dict:
        extra = {c.name: c for p in self.agent.plugins for c in p.commands}
        return {**COMMANDS, **extra}

    # ------------------------------------------------------------------ layout

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="log"):
            yield Static(self._banner(), classes="banner")
        yield Static(id="todos")
        yield Static(id="spinner")
        yield Input(placeholder="Ask SOPHIE…  (/help for commands)", id="prompt")
        yield Static(id="status")

    def on_mount(self) -> None:
        self.query_one("#prompt", Input).focus()
        self.set_interval(1, self._status)
        self.set_interval(0.12, self._spin)
        self._status()
        for err in self.agent.plugin_errors:
            self.info(escape(err), "error")
        if self.resume_on_start:
            self.resume(self.resume_on_start)

    def _banner(self) -> str:
        a, s = self.agent, self.agent.settings
        lines = [
            f"[bold]{LOGO}[/]",
            "",
            f"  [b]cwd[/]     {escape(str(a.cwd))}",
            f"  [b]model[/]   {s.provider}/{s.model}  [dim](thinking {'on' if s.think else 'off'})[/]",
            f"  [b]home[/]    {escape(str(s.home))}  [dim](settings: .env)[/]",
        ]
        for p in a.plugins:
            lines.append(f"  [b]plugin[/]  {escape(p.banner or p.name)}")
        if a.as_of:
            lines.append(f"  [b yellow]as_of   {a.as_of}  (point-in-time, shell off)[/]")
        elif not a.shell:
            lines.append("  [b yellow]shell off[/]")
        lines.append("\n  [dim]/help for commands · Shift+Tab mode (ask/auto/plan) · Esc or Ctrl+C interrupt · Ctrl+D quit[/]")
        return "\n".join(lines)

    def _status(self) -> None:
        if not self.query("#status"):  # timers can fire while the app shuts down
            return
        mode = MODE_LABEL[self.mode]
        name = escape(self.conv_title) if self.conv_title else self.thread_id
        self.query_one("#status", Static).update(
            f"{mode}  ·  {self.agent.settings.model}  ·  {name}  ·  {self.tokens:,} tok"
        )

    def _spin(self) -> None:
        if not self.query("#spinner"):  # timers can fire while the app shuts down
            return
        w = self.query_one("#spinner", Static)
        w.display = self.running and self.pending is None
        if not w.display:
            return
        elapsed = time.time() - self.started
        if int(elapsed) % 6 == 0 and int(elapsed) and random.random() < 0.15:
            self.verb = random.choice(VERBS)
        verb = "Thinking" if self.thinking is not None else self.verb
        tick = int(elapsed / 0.12)
        line = Text(f"{SPIN[tick % len(SPIN)]} ", style=SHIMMER[0])
        for i, ch in enumerate(f"{verb}…"):
            line.append(ch, style=f"bold {SHIMMER[(i - tick) % len(SHIMMER)]}")
        line.append(f"  ({elapsed:.0f}s · ↓ {self.live_chars // 4:,} tokens · esc to interrupt)", style="dim")
        w.update(line)

    def _mount(self, widget) -> None:
        log = self.query_one("#log", VerticalScroll)
        log.mount(widget)
        log.scroll_end(animate=False)

    # ------------------------------------------------------------------ public API (for commands)

    def info(self, text: str, cls: str = "info") -> None:
        self._mount(Static(text, classes=cls))

    def markdown(self, text: str) -> None:
        self._mount(Markdown(text))

    def code(self, text: str, lexer: str = "text") -> None:
        self._mount(Static(Syntax(text, lexer, theme="ansi_dark", word_wrap=True)))

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self._status()

    def submit(self, text: str, shown: str | None = None) -> None:
        if self.running:
            self._queue(text)
            return
        self._mount(Static(Text(f"> {shown or text}"), classes="user"))
        self.recover_tries = 0
        content = self._expand_mentions(text) + (PLAN_REMINDER if self.mode == "plan" else "")
        self._run({"messages": [HumanMessage(content=content)]})

    def _queue(self, text: str) -> None:
        """A message typed mid-turn: it reaches the model before its next step (midturn.py)."""
        content = self._expand_mentions(text) + (PLAN_REMINDER if self.mode == "plan" else "")
        w = Static(Text(f"> {text}   ⧗ queued · reaches SOPHIE at its next step"), classes="queued")
        self._mount(w)
        self.queued.append((text, w))
        self.agent.inbox.put(content)

    @guarded("ui")
    def _delivered(self, n: int) -> None:
        for text, w in self.queued[:n]:
            w.update(Text(f"> {text}   ✓ delivered mid-turn"))
            w.set_classes("user")
        self.queued = self.queued[n:]

    def btw(self, question: str) -> None:
        """/btw: a side question answered from the conversation so far, in parallel, not saved."""
        self._mount(Static(Text(f"> /btw {question}"), classes="user"))
        self._btw_worker(question, self.thread_id)

    @work(thread=True, group="btw", exit_on_error=False)
    def _btw_worker(self, question: str, tid: str) -> None:
        try:
            answer = midturn.btw(self.agent.title_llm, self.history(tid), question)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self.report_error, exc, "btw")
            return
        self.call_from_thread(self._show_btw, answer)

    @guarded("ui")
    def _show_btw(self, answer: str) -> None:
        w = Static(Group(Text("btw", style="bold"), RichMarkdown(answer)), classes="btw")
        w.border_subtitle = "side answer · not added to the conversation"
        self._mount(w)

    def _reset_log(self, then) -> None:
        """Clear the transcript, then call `then` once Textual has finished removing the old
        widgets (remove_children is deferred; mounting into the log in the same tick races it)."""
        self.tool_widgets.clear()
        self.query_one("#log", VerticalScroll).remove_children()
        self.call_after_refresh(then)

    def _busy(self, what: str) -> bool:
        """True (and says so) while a turn runs or waits for approval: switching the conversation or
        model then would point the running stream at the wrong thread."""
        if self.running or self.pending is not None:
            self.info(f"finish or interrupt the current turn (Esc) before {what}", "error")
            return True
        return False

    def new_thread(self) -> None:
        if self._busy("starting a new conversation"):
            return
        self.thread_id = new_thread_id()
        self._show_title("")
        self.tokens = 0
        self._todos([])
        self._reset_log(lambda: self._mount(Static(self._banner(), classes="banner")))

    def history(self, tid: str) -> list:
        state = self.agent.graph.get_state({"configurable": {"thread_id": tid}})
        return list(state.values.get("messages", []))

    def resume(self, tid: str) -> None:
        if self._busy("resuming another conversation"):
            return
        self.thread_id = tid
        current = titles.get(self.checkpointer, tid)
        self._show_title(current[0] if current else "")
        self._reset_log(lambda: self._replay(tid))

    @guarded("ui")
    def _replay(self, tid: str) -> None:
        self._mount(Static(self._banner(), classes="banner"))
        for m in self.history(tid):
            if isinstance(m, HumanMessage):
                self._mount(Static(Text(f"> {text_of(m)[:2000]}"), classes="user"))
            elif isinstance(m, AIMessage):
                self._replay_thinking(m)
                if text_of(m).strip():
                    self._mount(Markdown(text_of(m)))
                for tc in m.tool_calls or []:
                    self.info(f"  ● {tc['name']}({escape(short_args(tc['args']))})")
        state = self.agent.graph.get_state({"configurable": {"thread_id": tid}})
        self._todos(state.values.get("todos", []))
        self.info(f"resumed {escape(self.conv_title) + ' · ' if self.conv_title else ''}{tid}")
        self._status()

    def rebuild(self, **changes) -> None:
        if self._busy("switching the model"):
            return
        try:
            self.agent = build_agent(
                self.agent.settings.with_(**changes),
                cwd=self.agent.cwd,
                as_of=self.agent.as_of,
                checkpointer=self.checkpointer,
                plugin_specs=self.agent.plugin_specs,
            )
        except Exception as exc:  # noqa: BLE001 - show any build failure to the user
            self.info(f"could not rebuild: {escape(str(exc))}", "error")
            return
        s = self.agent.settings
        self.info(f"model → {s.provider}/{s.model} · thinking {'on' if s.think else 'off'}")
        self._status()

    @work(thread=True, group="titles", exclusive=True, exit_on_error=False)
    def retitle(self, force: bool = False) -> None:
        """Summarise the conversation into its title when one is due (titles.py), off the UI thread."""
        tid = self.thread_id
        try:
            title = titles.update(self.checkpointer, self.agent.title_llm, tid, self.history(tid), force=force)
        except Exception as exc:  # noqa: BLE001 - a title is never worth an error mid-conversation
            if force:
                self.call_from_thread(self.info, f"could not write a title: {escape(str(exc))}", "error")
            return
        if title and tid == self.thread_id:
            self.call_from_thread(self._show_title, title)

    @guarded("ui")
    def _show_title(self, title: str) -> None:
        self.conv_title = title
        self.title = f"SOPHIE · {title}" if title else "SOPHIE"  # the terminal window title
        self._status()

    def rename(self, title: str) -> None:
        titles.set_title(self.checkpointer, self.thread_id, title,
                         titles.user_turns(self.history(self.thread_id)), manual=True)
        self._show_title(title)
        self.info(f"renamed → {escape(title)}")

    def toggle_mode(self) -> None:
        self.action_cycle_mode()
        self.info(f"mode: {self.mode}")

    # ------------------------------------------------------------------ input

    @guarded("input")
    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if not text:
            return
        if self.pending is not None:
            self.info("Answer the approval first: y / n / a", "error")
        elif text.startswith("/"):
            name, _, arg = text.partition(" ")
            cmd = self.commands.get(name)
            if cmd is None:
                if not run_skill(self, name[1:], arg.strip()):
                    self.info(f"unknown command {name} — /help, or /skills", "error")
            else:
                try:
                    cmd.run(self, arg.strip())
                except Exception as exc:  # noqa: BLE001 - a broken command never ends the session
                    self.report_error(exc, f"command {name}")
        elif text.startswith("!"):
            self._shell(text[1:].strip())
        else:
            self.submit(text)

    def _expand_mentions(self, text: str) -> str:
        attached = []
        for m in MENTION.finditer(text):
            p = resolve_path(m.group(1), self.agent.cwd)
            if not p.is_file():
                continue
            if p.suffix.lower() in IMAGE_TYPES:
                attached.append(f'<image path="{m.group(1)}">use view_image to look at it</image>')
            elif documents.supported(p):
                attached.append(f'<file path="{m.group(1)}">\n{documents.read(p)}\n</file>')
            elif p.stat().st_size < 200_000:
                body = p.read_text(encoding="utf-8", errors="replace")
                attached.append(f'<file path="{m.group(1)}">\n{body}\n</file>')
            else:
                continue
            self.info(f"  attached {m.group(1)}")
        return text + ("\n\n" + "\n\n".join(attached) if attached else "")

    def _shell(self, cmd: str) -> None:
        self._mount(Static(Text(f"! {cmd}"), classes="user"))
        self._shell_worker(cmd)

    @work(thread=True, group="shell", exit_on_error=False)
    def _shell_worker(self, cmd: str) -> None:
        """`!cmd` runs off the UI thread, so a slow command never freezes the screen."""
        try:
            r = subprocess.run(cmd, shell=True, cwd=self.agent.cwd, capture_output=True, text=True,
                               timeout=120, encoding="utf-8", errors="replace")
            out = (r.stdout + r.stderr).strip() or f"(exit {r.returncode})"
        except subprocess.TimeoutExpired:
            out = "(timed out after 120s)"
        except OSError as exc:
            out = f"(could not run: {exc})"
        self.call_from_thread(self._mount, Static(Text(out[:20000]), classes="info"))

    # ------------------------------------------------------------------ actions

    @guarded("key")
    def action_interrupt(self) -> None:
        if self.pending is not None:  # as in Claude Code, Esc on an approval says no
            self.action_decide("reject")
            return
        if self.running:
            self.cancel = True
            self.info("interrupting…", "error")

    def _save_plan(self, req: dict) -> None:
        plan = next((r.get("args", {}).get("plan", "") for r in req.get("action_requests", [])
                     if r["name"] == "exit_plan_mode"), "")
        first = next((ln.strip("# ").strip() for ln in plan.splitlines() if ln.strip()), "plan")
        slug = re.sub(r"[^a-z0-9]+", "-", first.lower()).strip("-")[:50] or "plan"
        path = self.agent.settings.plans_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"<!-- thread {self.thread_id} · cwd {self.agent.cwd} -->\n\n{plan}\n", encoding="utf-8")
        self.info(f"  plan saved → {path}")

    @guarded("key")
    def action_ctrl_c(self) -> None:
        """Interrupt a running turn; when idle, clear the prompt. Quitting is Ctrl+D or /quit."""
        if self.running:
            self.action_interrupt()
            return
        prompt = self.query_one("#prompt", Input)
        if prompt.value:
            prompt.value = ""
        else:
            self.notify("Ctrl+D or /quit to exit", timeout=2)

    @guarded("key")
    def action_cycle_mode(self) -> None:
        self.set_mode(MODES[(MODES.index(self.mode) + 1) % len(MODES)])

    @guarded("key")
    def action_toggle_output(self) -> None:
        if self.tool_widgets:
            w = list(self.tool_widgets.values())[-1]
            w.collapsed = not w.collapsed

    @guarded("key")
    def action_toggle_thinking(self) -> None:
        self.show_thinking = not self.show_thinking
        for w in self.query(Thinking):
            w.keep_open = self.show_thinking
            if w is not self.thinking:
                w.collapsed = not self.show_thinking

    @guarded("key")
    def action_toggle_sub(self) -> None:
        self.show_sub = not self.show_sub
        for w in self.query(".sub"):
            w.display = self.show_sub

    @guarded("key")
    def action_decide(self, kind: str) -> None:
        # Only reachable while the prompt is unfocused (see _ask); typing y/n/a goes to the Input.
        if self.pending is None:
            return
        n = len(self.pending.get("action_requests", []))
        approving_plan = any(r["name"] == "exit_plan_mode" for r in self.pending.get("action_requests", []))
        if kind == "auto" and self.mode == "plan" and not approving_plan:
            kind = "approve"  # in plan mode only an approved plan may leave plan mode
        elif kind == "auto":
            self.mode, kind = "auto", "approve"
        elif kind == "approve" and approving_plan:
            self.mode = "ask"  # the plan is approved: leave plan mode, keep asking before edits
        if kind == "approve" and approving_plan:
            self._save_plan(self.pending)
        self._status()
        if self.approval_widget is not None:
            self.approval_widget.border_subtitle = "approved" if kind == "approve" else "rejected"
        self.pending = None
        self.approval_widget = None
        self.query_one("#prompt", Input).focus()
        if kind == "approve":
            self._run(approve(n))
        elif approving_plan:
            self._run(reject(n, "The user wants to keep planning. Ask what to change, or refine the plan."))
        else:
            self._run(reject(n))

    # ------------------------------------------------------------------ the run

    def _run(self, payload) -> None:
        self.running, self.cancel, self.started = True, False, time.time()
        self.live_chars = 0
        self.verb = random.choice(VERBS)
        self._worker(payload)

    @work(thread=True, exclusive=True, exit_on_error=False)
    def _worker(self, payload) -> None:
        cfg = {"configurable": {"thread_id": self.thread_id}, "recursion_limit": 300}
        interrupt = None
        try:
            for ns, mode, data in self.agent.graph.stream(
                payload, cfg, stream_mode=["updates", "messages", "custom"], subgraphs=True
            ):
                if self.cancel:
                    break
                if mode == "messages":
                    chunk, meta = data
                    if not ns and isinstance(chunk, AIMessageChunk) and meta.get("langgraph_node") == "model":
                        thought, piece = reasoning_of(chunk), text_of(chunk)
                        if thought or piece:
                            self.call_from_thread(self._stream, thought, piece)
                elif mode == "custom":
                    if isinstance(data, dict) and "tool" in data:
                        self.call_from_thread(self._sub_step, data)
                    elif isinstance(data, dict) and "midturn_delivered" in data:
                        self.call_from_thread(self._delivered, data["midturn_delivered"])
                elif mode == "updates":
                    for node, upd in (data or {}).items():
                        if node == "__interrupt__":
                            interrupt = upd[0].value if upd else None
                        elif not ns and isinstance(upd, dict):
                            self.call_from_thread(self._apply_update, upd)
        except Exception as exc:  # noqa: BLE001 - never crash: report it, then let the model recover
            self.call_from_thread(self._run_failed, exc)
        finally:
            self.call_from_thread(self._finish, interrupt)

    @guarded("ui")
    def _stream(self, thought: str, piece: str) -> None:
        self.live_chars += len(thought) + len(piece)
        if thought:
            if self.thinking is None:
                self.thinking = Thinking(self.show_thinking)
                self.thought_this_message = True
                self._mount(self.thinking)
            self.thinking.add(thought)
            self.query_one("#log", VerticalScroll).scroll_end(animate=False)
        if piece:
            self._end_thinking()
            if self.answer is None:
                self.answer_buf = ""
                self.answer = Markdown("")
                self._mount(self.answer)
            self.answer_buf += piece
            if time.time() - self.answer_flush > 0.08:
                self.answer_flush = time.time()
                self.answer.update(self.answer_buf)
                self.query_one("#log", VerticalScroll).scroll_end(animate=False)

    def _end_thinking(self) -> None:
        if self.thinking is not None:
            self.thinking.done()
            self.thinking = None

    def _replay_thinking(self, m: AIMessage) -> None:
        thought = reasoning_of(m)
        if thought:
            w = Thinking(self.show_thinking)
            self._mount(w)
            w.add(thought)
            w.done()
            w.title = "∴ Thought"

    @guarded("ui")
    def _apply_update(self, upd: dict) -> None:
        msgs = upd.get("messages", []) or []
        msgs = getattr(msgs, "value", msgs)
        for m in msgs if isinstance(msgs, list) else [msgs]:
            # Resuming from an approval re-emits the paused AIMessage; draw each message once.
            if isinstance(m, AIMessage) and m.id and m.id in self.seen_ids:
                continue
            if isinstance(m, AIMessage):
                if m.id:
                    self.seen_ids.add(m.id)
                self._end_thinking()
                if not self.thought_this_message:  # a non-streaming model: show its thinking now
                    self._replay_thinking(m)
                self.thought_this_message = False
                text = text_of(m)
                if self.answer is not None:
                    self.answer.update(text or self.answer_buf)
                elif text.strip():
                    self._mount(Markdown(text))
                self.answer = None
                usage = getattr(m, "usage_metadata", None) or {}
                self.tokens += usage.get("total_tokens", 0)
                for tc in m.tool_calls or []:
                    if tc["name"] == "write_todos":
                        continue
                    w = ToolCall(tc["name"], tc["args"])
                    self.tool_widgets[tc["id"]] = w
                    self._mount(w)
            elif isinstance(m, ToolMessage):
                w = self.tool_widgets.get(m.tool_call_id)
                if w is not None:
                    w.set_result(text_of(m), error=getattr(m, "status", "") == "error")
        if "todos" in upd:
            self._todos(upd["todos"] or [])
        self._status()

    @guarded("ui")
    def _sub_step(self, data: dict) -> None:
        w = Static(Text(f"⎿ {data.get('subagent', 'subagent')} · {data['tool']}  {str(data.get('args', ''))[:100]}"), classes="sub")
        w.display = self.show_sub
        self._mount(w)

    def _todos(self, todos: list) -> None:
        panel = self.query_one("#todos", Static)
        if not todos:
            panel.display = False
            return
        done = sum(t.get("status") == "completed" for t in todos)
        lines = [f"[b]Todos[/] [dim]{done}/{len(todos)}[/]"]
        lines += [f"{TODO_MARK.get(t.get('status'), '○')} {escape(t.get('content', ''))}" for t in todos]
        panel.update("\n".join(lines))
        panel.display = True

    # ------------------------------------------------------------------ errors

    def _error_context(self) -> dict:
        """Conversation metadata for an error report."""
        ctx = {"thread": self.thread_id, "title": self.conv_title or "-", "mode": self.mode}
        try:
            msgs = self.history(self.thread_id)
            last_user = next((text_of(m) for m in reversed(msgs) if isinstance(m, HumanMessage)), "")
            calls = [f"{tc['name']}({short_args(tc['args'], 120)})" for m in msgs[-12:]
                     if isinstance(m, AIMessage) for tc in (m.tool_calls or [])]
            ctx["last_user"] = last_user[:1500]
            ctx["recent_tools"] = "\n".join(calls[-8:]) or "-"
        except Exception as exc:  # noqa: BLE001 - the report must not fail for want of context
            ctx["context_error"] = repr(exc)
        return ctx

    def report_error(self, exc: BaseException, phase: str):
        """Write and open a debug report, tell the user where it is; never raises."""
        try:
            path = self.agent.reporter.report(exc, phase, **self._error_context())
        except Exception:  # noqa: BLE001
            path = None
        try:
            self.info(f"error ({phase}): {escape(type(exc).__name__)}: {escape(str(exc)[:300])}"
                      + (f"\n  report → {escape(str(path))}" if path else ""), "error")
        except Exception:  # noqa: BLE001 - the screen itself may be what failed
            self.notify(f"error ({phase}): {exc}" + (f" — report: {path}" if path else ""), severity="error")
        if path:
            open_report(path)
        return path

    def _run_failed(self, exc: BaseException) -> None:
        self.failed = (exc, self.report_error(exc, "run"))

    @work(thread=True, group="recover", exclusive=True, exit_on_error=False)
    def _recover(self, exc: BaseException, path) -> None:
        if is_connection_error(exc):
            self.call_from_thread(self.info, "  the model server is unreachable — trying to (re)start it…")
            if not ensure_server(self.agent.settings, say=lambda m: self.call_from_thread(self.info, f"  {escape(m)}")):
                self.call_from_thread(self.info, "  could not reach the model; fix the server and ask again", "error")
                return
        self.call_from_thread(self.info, f"  ↻ asking the model to find a way to continue ({self.recover_tries}/{MAX_RECOVERY})")
        self.call_from_thread(self._run, {"messages": [HumanMessage(content=recovery_prompt(exc, path))]})

    def _handle_exception(self, error: Exception) -> None:
        """Textual's last-resort hook, for an exception outside SOPHIE's guarded entry points. Textual
        has already stopped the failing widget's message loop, so carrying on would hang: write the
        report, then let Textual exit. (Everything SOPHIE owns is @guarded and never gets here.)"""
        try:
            path = self.agent.reporter.report(error, "fatal ui", **self._error_context())
            open_report(path)
            print(f"SOPHIE stopped on an unexpected UI error; report → {path}", file=sys.stderr)
        except Exception:  # noqa: BLE001
            pass
        super()._handle_exception(error)

    @guarded("ui")
    def _finish(self, interrupt) -> None:
        self.running = False
        self._end_thinking()
        self.answer = None
        if self.failed is not None:
            exc, path = self.failed
            self.failed = None
            if not self.cancel and self.recover_tries < MAX_RECOVERY:
                self.recover_tries += 1
                self._recover(exc, path)
            else:
                self.info("  stopped retrying; tell SOPHIE how to proceed", "error")
            self._status()
            return
        if self.cancel:
            self.info("interrupted")
            self._unqueue_to_prompt()
        elif interrupt:
            n = len(interrupt.get("action_requests", []))
            names = [r["name"] for r in interrupt.get("action_requests", [])]
            if self.mode == "plan" and any(name in PLAN_BLOCKED for name in names):
                self.info(f"  plan mode: refused {', '.join(names)}")
                self._run(reject(n, PLAN_BLOCKED_MESSAGE))
                return
            if self.mode == "auto":
                for r in interrupt.get("action_requests", []):
                    self.info(f"  auto-approved {r['name']}")
                self._run(approve(n))
                return
            self._ask(interrupt)
        else:
            self.recover_tries = 0  # a turn that finished cleanly ends any recovery streak
            if len(self.agent.inbox):  # typed after the model's last step: they start the next turn
                self._run_queued()
                return
            self.retitle()
            last = next((m for m in reversed(self.history(self.thread_id)) if isinstance(m, AIMessage)), None)
            if last is not None and not text_of(last).strip() and not last.tool_calls:
                self.info("the model ended without an answer (its thinking is above) — ask again, or /think off", "error")
        self._status()

    def _run_queued(self) -> None:
        items = self.agent.inbox.drain()
        for text, w in self.queued:
            w.update(Text(f"> {text}"))
            w.set_classes("user")
        self.queued = []
        self.recover_tries = 0
        self._run({"messages": [HumanMessage(content=c) for c in items]})

    def _unqueue_to_prompt(self) -> None:
        """After Esc, undelivered messages go back into the prompt to edit, not into a new turn."""
        self.agent.inbox.drain()
        if not self.queued:
            return
        prompt = self.query_one("#prompt", Input)
        prompt.value = "\n".join([t for t, _ in self.queued] + ([prompt.value] if prompt.value else []))
        for _, w in self.queued:
            w.remove()
        self.queued = []
        self.info("  queued messages moved back to the prompt")

    def _ask(self, req: dict) -> None:
        self.pending = req
        parts = []
        for r in req.get("action_requests", []):
            name, args = r["name"], r.get("args", {})
            if name == "edit_file":
                diff = "\n".join(
                    [f"--- {args.get('file_path')}"]
                    + [f"-{line}" for line in str(args.get("old_string", "")).splitlines()]
                    + [f"+{line}" for line in str(args.get("new_string", "")).splitlines()]
                )
                parts.append(Syntax(diff, "diff", theme="ansi_dark", word_wrap=True))
            elif name == "write_file":
                body = str(args.get("content", ""))
                parts.append(Text(f"write {args.get('file_path')} ({len(body.splitlines())} lines)", style="bold"))
                parts.append(Syntax("\n".join(body.splitlines()[:40]), "text", theme="ansi_dark", word_wrap=True))
            elif name == "execute":
                parts.append(Text(f"$ {args.get('command')}", style="bold"))
            elif name == "exit_plan_mode":
                parts.append(Text("Plan", style="bold cyan"))
                parts.append(RichMarkdown(str(args.get("plan", ""))))
            else:
                parts.append(Text(f"{name} {json.dumps(args)[:400]}"))
        w = Static(Group(*parts), classes="approval")
        if any(r["name"] == "exit_plan_mode" for r in req.get("action_requests", [])):
            w.border_title = r"Approve this plan?  \[y] yes, ask before edits  \[a] yes, auto-approve  \[n] keep planning"
        else:
            w.border_title = r"Approve?  \[y] yes  \[n] no  \[a] yes + auto-approve from now on"
        self.approval_widget = w
        self._mount(w)
        self.set_focus(None)


def run_tui(agent: Agent, checkpointer, auto_approve: bool = False, resume: str | None = None) -> None:
    SophieApp(agent, checkpointer, auto_approve=auto_approve, resume=resume).run()
