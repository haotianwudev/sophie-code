"""SOPHIE terminal UI: a light Textual app in the style of Deep Agents Code and Claude Code.

Layout:  banner · transcript (thinking, answers, tool rows, approvals) · todo panel ·
         spinner ("✻ Doodling… 12s") · prompt · status bar
Modes:   ask (approve each edit/command) · auto (approve all) · plan (read-only until a plan is
         approved through exit_plan_mode); Shift+Tab cycles them, /plan toggles plan
Keys:    Enter send · Esc / Ctrl+C interrupt · Shift+Tab mode · Ctrl+O last tool output ·
         Ctrl+R fold/unfold thinking · Ctrl+T subagent steps · Ctrl+C interrupt or clear input ·
         Ctrl+D quit
         While an approval is pending: y approve · n reject · a approve and switch to auto
         While SOPHIE asks something (ui/asking.py): Enter answers · Esc takes her suggestion
Input:   the prompt is multi-line (ui/prompt.py): Enter sends, Shift+Enter / Ctrl+J / "\" + Enter
         add a line · ↑ ↓ recall the prompts sent before (core/prompt_history.py, this file's
         _remember_prompt / _load_prompt_history) · /command (see commands.py) · !shell command ·
         @path attaches that file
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

import dataclasses
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from rich.markup import escape
from rich.syntax import Syntax
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Markdown, Static

from sophie_code.ui.approvals import approval_widget
from sophie_code.ui.asking import AskMixin
from sophie_code.ui.boot import BootMixin
from sophie_code.ui.clipboard import CopyMixin
from sophie_code.ui.command_menu import CommandMenu, MenuMixin
from sophie_code.ui.guard import guarded
from sophie_code.ui.prompt import PromptBox
from sophie_code.ui.jobs import JobsMixin
from sophie_code.ui.mail import MailMixin
from sophie_code.ui.recovery import RecoveryMixin
from sophie_code.ui.remote import RemoteMixin
from sophie_code.ui.talk import TalkMixin
from sophie_code.ui.update import UpdateMixin
from sophie_code.ui.widgets import (
    BRAND_COLOR, MENTION, MODE_LABEL, MODES, THINK_COLOR, TIPS, TODO_MARK, VERBS, Thinking, ToolCall,
    TODO_ROWS, activity_verbs, context_meter, logo_text, short_args, spinner_text, splash_text,
    user_row,
)

from sophie_code.config import Settings
from sophie_code.core import progress
from sophie_code.core.agent import PLAN_BLOCKED, PLAN_BLOCKED_MESSAGE, Agent, approve, build_agent, reject
from sophie_code.ui.commands import COMMANDS, run_skill
from sophie_code.core.messages import REMINDER, reasoning_of, text_of
from sophie_code.models.providers import thinking_label
from sophie_code.core.text import columns
from sophie_code.tools import documents
from sophie_code.core import command_bridge, prompt_history, titles, transcript
from sophie_code.core.errors import MAX_RECOVERY, needs_user
from sophie_code.core.ask import ASK
from sophie_code.core.prompts import PLAN_REMINDER, command_notes
from sophie_code.tools import IMAGE_TYPES, resolve_path
from sophie_code.core.threads import new_thread_id
from sophie_code.core.text import clip



class SophieApp(AskMixin, BootMixin, CopyMixin, TalkMixin, RecoveryMixin, RemoteMixin, MailMixin, UpdateMixin, JobsMixin, MenuMixin, App):
    TITLE = "SOPHIE"
    CSS = f"""
    Screen {{ background: $surface; }}
    #log {{ height: 1fr; padding: 0 1; scrollbar-size-vertical: 1; }}
    .banner {{ color: {BRAND_COLOR}; padding: 0 1; }}
    .user {{ margin: 1 0 0 0; color: $text; background: $boost; padding: 0 1; border-left: outer $accent; }}
    .splash {{ padding: 1 2; }}
    .info {{ color: $text-muted; }}
    .list {{ color: $text; }}
    .error {{ color: $error; }}
    .sub {{ color: $text-muted; padding-left: 4; }}
    .thinking {{ color: {THINK_COLOR}; text-style: italic; }}
    .thinkbox > CollapsibleTitle {{ color: {THINK_COLOR}; }}
    .queued {{ margin: 1 0 0 0; color: $text-muted; background: $boost; padding: 0 1; text-style: italic; }}
    .btw {{ height: auto; border: dashed $secondary; padding: 0 1; margin: 1 0; }}
    .approval {{ border: round $warning; padding: 0 1; margin: 1 0; }}
    .question {{ border: round $accent; padding: 0 1; margin: 1 0; }}
    Collapsible {{ border: none; padding: 0; margin: 0; background: transparent; }}
    Collapsible > Contents {{ padding: 0 0 0 4; }}
    #todos {{ display: none; border: round $primary; padding: 0 1; margin: 0 1; max-height: 12; }}
    #spinner {{ display: none; height: 2; padding: 0 1; }}
    #cmdmenu {{ display: none; margin: 0 1; max-height: 14; border: round $panel-lighten-2; padding: 0 1; }}
    #prompt {{ margin: 0 1; border: round $warning; height: auto; min-height: 3; max-height: 12; padding: 0 1; }}
    #prompt.mode-auto {{ border: round $success; }}
    #prompt.mode-plan {{ border: round $secondary; }}
    #prompt:disabled {{ border: round $panel-lighten-2; }}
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
        Binding("ctrl+v", "paste_prompt", show=False),  # when the prompt is not focused
        Binding("y", "decide('approve')", show=False),
        Binding("n", "decide('reject')", show=False),
        Binding("a", "decide('auto')", show=False),
        Binding("Y", "decide('approve')", show=False),
        Binding("N", "decide('reject')", show=False),
        Binding("A", "decide('auto')", show=False),
    ]

    def __init__(self, agent: Agent | None, checkpointer, auto_approve: bool = False,
                 resume: str | None = None, builder=None, cwd: Path | None = None, back: dict | None = None) -> None:
        """Pass a built `agent`, or `builder(step) -> Agent` to build it behind the startup splash;
        `step(label, state)` reports progress ("run", "ok", "warn")."""
        super().__init__()
        self.agent = agent
        self.builder = builder
        self.boot_cwd = (cwd or Path.cwd()).resolve()  # the --cwd, for reports before the agent exists
        self.steps: list[tuple[str, str]] = []
        self.boot_started = time.time()
        self.active_tools: dict[str, str] = {}
        self.context_used = 0  # tokens the latest model call saw plus wrote: what the next call sends  # tool_call_id -> name, for calls still running
        self.tip = random.randrange(len(TIPS))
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
        self.show_thinking = False  # SOPHIE_SHOW_THINKING (_after_ready); Ctrl+R switches it, a click one block
        self.started = 0.0
        self.turn_steps = 0  # model steps in this turn (for progress on the phone)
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
        self.pick_command: str | None = None  # a numbered list was just shown: a bare number picks from it
        self.model_notes: list[str] = []  # what slash commands did, for the model's next turn (tell_model)
        self.after_turn: list[str] = []   # commands SOPHIE asked to run when her turn ends (command_run)
        self.pending_handoff: tuple[str, str, Path] | None = None  # (plan, title, path) for a fresh session after this turn
        self._model_pending: list | None = None   # background work of a command SOPHIE is running now
        self._cmd_out: list[str] | None = None  # what the running command prints (core/transcript.py)
        self._cmd_row: tuple | None = None       # (row id, command) of that command, for its later output
        self.todos: list[dict] = []
        self.failed: tuple | None = None  # (exception, report path) of the turn that just failed
        self.queued: list[tuple] = []  # mid-turn messages waiting for the model: (text, row, another agent's Mail or None)
        self.conv_title = ""  # not `title`: that is Textual's App.title (the window title)
        self._ask_init()
        self._remote_init()
        self._mail_init()
        self._jobs_init()
        self._update_init(back)

    @property
    def current_tool(self) -> str | None:
        """The most recently started tool that is still running (parallel calls each count)."""
        return next(reversed(self.active_tools.values()), None)

    @property
    def ready(self) -> bool:
        return self.agent is not None

    @property
    def commands(self) -> dict:
        extra = {c.name: c for p in (self.agent.plugins if self.agent else []) for c in p.commands}
        return {**COMMANDS, **extra}

    # ------------------------------------------------------------------ layout

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="log"):
            if self.agent is not None:
                yield Static(self._banner(), classes="banner")
            else:
                yield Static(id="splash", classes="splash")
        yield Static(id="todos")
        yield Static(id="spinner")
        yield CommandMenu(id="cmdmenu")
        yield PromptBox(placeholder="Ask SOPHIE…  (/help · Shift+Enter or Ctrl+J for a new line)", id="prompt")
        yield Static(id="status")

    def on_unmount(self) -> None:
        self._mail_stop()
        self._jobs_stop()
        command_bridge.detach(self)

    def on_mount(self) -> None:
        self._ask_for_sync()
        command_bridge.attach(self)   # SOPHIE's command_view / command_run reach this window
        prompt = self.query_one("#prompt", PromptBox)
        prompt.completer = self  # the "/" menu (MenuMixin)
        prompt.focus()
        self.set_interval(1, self._status)
        self.set_interval(0.12, self._spin)
        self.set_mode(self.mode)
        if self.agent is None:
            prompt.disabled = True
            prompt.placeholder = "starting SOPHIE…"
            self._boot()
        else:
            self._after_ready()

    # ------------------------------------------------------------------ startup

    def _ask_for_sync(self) -> None:
        """Ask the terminal if it can show each screen update in one go (mode 2026, Windows Terminal 1.24 on).
        Textual uses it when the terminal says yes, but its Windows driver (8.2) never asks."""
        if sys.platform == "win32" and self._driver is not None and not self.is_headless:
            self._driver.write("\x1b[?2026$p")
            self._driver.flush()

    def _banner(self) -> Text:
        a, s = self.agent, self.agent.settings
        lines = [
            f"  [b]cwd[/]     {escape(str(a.cwd))}",
            f"  [b]model[/]   {s.provider}/{s.model}  [dim](thinking {thinking_label(s)})[/]",
            f"  [b]home[/]    {escape(str(s.home))}  [dim](settings: .env)[/]",
        ]
        lines += self._plugin_lines(a.plugins)
        if a.as_of:
            lines.append(f"  [b yellow]as_of   {a.as_of}  (point-in-time, shell off)[/]")
        elif not a.shell:
            lines.append("  [b yellow]shell off[/]")
        lines.append("\n  [dim]/help for commands · Shift+Tab mode (ask/auto/plan) · Esc or Ctrl+C interrupt · Ctrl+D quit[/]")
        out = Text("\n")
        out.append_text(logo_text())
        out.append("\n")
        out.append_text(Text.from_markup("\n".join(lines)))
        return out

    def _plugin_lines(self, plugins) -> list[str]:
        """The plugins as a grid of names with their badges (not one line each), then what needs the user."""
        if not plugins:
            return []
        width = max(40, (self.size.width or shutil.get_terminal_size((100, 24)).columns) - 11)
        cells = [(f"{p.name} {p.badge}".strip(),
                  f"[b]{escape(p.name)}[/]" + (f" [dim]{escape(p.badge)}[/]" if p.badge else "")) for p in plugins]
        grid = columns(cells, width)
        lines = [("  [b]plugins[/] " if i == 0 else "          ") + row for i, row in enumerate(grid)]
        lines += [f"          [yellow]! {escape(p.name)}: {escape(p.attention)}[/]" for p in plugins if p.attention]
        return lines

    def _status(self) -> None:
        if not self.query("#status"):  # timers can fire while the app shuts down
            return
        if self.agent is None:
            self.query_one("#status", Static).update("[dim]starting…[/]")
            return
        mode = MODE_LABEL[self.mode]
        name = escape(self.conv_title) if self.conv_title else self.thread_id
        extras = []
        if seg := self.remote_status():
            extras.append(seg)
        if seg := self.update_status():
            extras.append(seg)
        if seg := self.jobs_status():
            extras.append(seg)
        for p in self.agent.plugins:
            if p.status is not None:
                try:
                    if seg := p.status():
                        extras.append(escape(seg))
                except Exception:  # noqa: BLE001 - never break the status bar
                    pass
        tail = "".join(f"  [dim]│[/]  {e}" for e in extras)
        self.query_one("#status", Static).update(
            f"{mode}  [dim]│[/]  {self.agent.settings.model}  [dim]│[/]  "
            f"{context_meter(self.context_used, self.agent.context_window)}  [dim]│[/]  {name}  [dim]│[/]  "
            f"{self.tokens:,} tok{tail}"
        )

    def _spin(self) -> None:
        if not self.query("#spinner"):  # timers can fire while the app shuts down
            return
        if self.agent is None:  # the startup splash
            if self.query("#splash"):
                tick = int((time.time() - self.boot_started) / 0.12)
                self.query_one("#splash", Static).update(splash_text(tick, self.steps, "waking up"))
            return
        w = self.query_one("#spinner", Static)
        w.display = self.running and self.pending is None
        if not w.display:
            return
        elapsed = time.time() - self.started
        pool = activity_verbs(self.current_tool, self.thinking is not None)
        if self.verb not in pool or (int(elapsed) % 5 == 0 and int(elapsed) and random.random() < 0.12):
            self.verb = random.choice(pool)
        tip = TIPS[(self.tip + int(elapsed / 9)) % len(TIPS)]
        w.update(spinner_text(elapsed=elapsed, verb=self.verb, tool=self.current_tool,
                              tokens=self.live_chars // 4, tip=tip))

    def _mount(self, widget) -> None:
        log = self.query_one("#log", VerticalScroll)
        log.mount(widget)
        log.scroll_end(animate=False)

    # ------------------------------------------------------------------ public API (for commands)

    def info(self, text: str, cls: str = "info") -> None:
        self._capture(text)
        self._mount(Static(text, classes=cls))

    def plain(self, text: str, cls: str = "list") -> None:
        """Text shown as it is: no markup, no markdown (the numbered lists, ui/commands.py show_list)."""
        self._capture(text)
        self._mount(Static(text, classes=cls, markup=False))

    def markdown(self, text: str) -> None:
        self._capture(text)
        self._mount(Markdown(text))

    def code(self, text: str, lexer: str = "text") -> None:
        self._capture(text)
        w = Static(Syntax(text, lexer, theme="ansi_dark", word_wrap=True))
        w.copy_text = text
        self._mount(w)

    def _capture(self, text) -> None:
        if self._cmd_out is not None:
            self._cmd_out.append(str(text))

    def run_command(self, line: str, run, by: str = "user") -> str:
        """Run a slash command as part of the conversation: what it printed is saved with the conversation
        (core/transcript.py, shown in the viewer) and SOPHIE gets a note of it with the next message.
        by="model": SOPHIE ran it with a tool (the output is her tool result, no note); by="after": she
        asked for it to run after her turn. Returns what it printed."""
        tid, start = self.thread_id, len(self.model_notes)
        try:
            pos = len(self.history(tid)) if self.agent is not None else 0
        except Exception:  # noqa: BLE001 - a conversation with no state yet
            pos = 0
        row = transcript.record_command(self.checkpointer, tid, pos, line if by == "user" else f"{line}  (run by SOPHIE)")
        self._cmd_out, self._cmd_row = [], (row, line)
        out = ""
        try:
            run()
        finally:
            out, self._cmd_out = "\n".join(self._cmd_out or []), None
            self._cmd_row = None
            transcript.add_output(self.checkpointer, row, out)
            if by != "model":
                note = f"`{line}`" + (f" showed:\n{clip(out, 800, squash=False)}" if out else " (no output)")
                who = "the user ran " if by == "user" else "you asked for this after your last turn, and it ran: "
                self.model_notes.insert(min(start, len(self.model_notes)), who + note)
        return out

    def command_from_model(self, line: str) -> str:
        """For SOPHIE's command tools (tools/commands.py), from the agent's thread: run `line` in the window,
        wait for it (and for any background part it starts), and return what it showed."""
        pending: list = []
        name, _, arg = line.partition(" ")

        def go() -> str:
            cmd = self.commands.get(name)

            def run() -> None:
                try:
                    cmd.run(self, arg.strip())
                except Exception as exc:  # noqa: BLE001 - a broken command is an answer for the model, not a crash
                    self.info(f"{name} failed: {type(exc).__name__}: {exc}", "error")

            self._model_pending = pending
            try:
                return self.run_command(line, run, by="model")
            finally:
                self._model_pending = None

        outs = [self.call_from_thread(go)]
        for fn, then in pending:   # a command's slow part (probing models, reading histories): here, off the UI
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001 - reported to the model, not raised into the turn
                outs.append(f"error: {type(exc).__name__}: {exc}")
                continue
            outs.append(self.call_from_thread(then, result))
        return "\n".join(o for o in outs if o)

    def run_after_turn(self, line: str) -> None:
        """For command_run: a command that switches the model, conversation or project waits for the turn."""
        self.after_turn.append(line)

    def queue_handoff(self, plan: str, title: str = "") -> Path:
        """For handoff_to_new_session: save the plan now and start a fresh session when this turn ends."""
        from sophie_code.tools.plan import save_plan_file

        path = save_plan_file(
            self.agent.settings.plans_dir,
            plan,
            thread_id=self.thread_id,
            cwd=self.agent.cwd,
            title=title,
        )
        self.pending_handoff = (plan, title, path)
        return path

    def _start_handoff(self, plan: str, title: str, path: Path) -> None:
        """Start a fresh session and immediately submit the saved plan to it."""
        from sophie_code.tools.plan import handoff_prompt

        clean_title = title.strip()[:80]
        label = clean_title or next((ln.strip("# ").strip() for ln in plan.splitlines() if ln.strip()), "plan")
        prompt = handoff_prompt(plan, path)
        self.model_notes = []  # old-session notes do not belong in the fresh session

        def go() -> None:
            if clean_title:
                titles.set_title(self.checkpointer, self.thread_id, clean_title, 0, manual=True)
                self._show_title(clean_title)
            self.info(f"  new session from plan → {path}")
            self.submit(prompt, shown=f"[plan handoff] {label}")

        self.new_thread(go)

    def _run_after_turn(self) -> None:
        lines, self.after_turn = self.after_turn, []
        for line in lines:
            self.info(f"  running {line} (SOPHIE asked for it)")
            self._by_model = True
            try:
                self.slash(line, by="after")
            finally:
                self._by_model = False

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        if self.query("#prompt"):
            prompt = self.query_one("#prompt", PromptBox)
            for m in MODES:
                prompt.set_class(m == mode, f"mode-{m}")
        self._status()

    def submit(self, text: str, shown: str | None = None) -> None:
        if self.running:
            self._queue(text)
            return
        self._mount(user_row(shown or text))
        self.recover_tries = 0
        notes, self.model_notes = self.model_notes, []
        content = (command_notes(notes) + self._expand_mentions(text)
                   + (PLAN_REMINDER if self.mode == "plan" else ""))
        self._run({"messages": [HumanMessage(content=content)]})


    def tell_model(self, note: str) -> None:
        """For commands: a line the model reads with the user's next message (what the command did, and
        the obvious next step). It stays in the conversation, so the model remembers it later."""
        self.model_notes.append(note)

    def _reset_log(self, then) -> None:
        """Clear the transcript, then call `then` once Textual has finished removing the old
        widgets (remove_children is deferred; mounting into the log in the same tick races it)."""
        self.tool_widgets.clear()
        self.query_one("#log", VerticalScroll).remove_children()
        self.call_after_refresh(then)

    def _busy(self, what: str) -> bool:
        """True (and says so) while a turn runs or waits for approval: switching the conversation or
        model then would point the running stream at the wrong thread."""
        if self.reopened and not self.running:  # a question found on /resume: it stays with its conversation
            self._put_down()
        if self.running or self.pending is not None:
            self.info(f"finish or interrupt the current turn (Esc) before {what}", "error")
            return True
        return False

    def new_thread(self, then=None) -> None:
        """A new conversation. The log is cleared after the next refresh, so anything to show in the
        new conversation goes in `then`, which runs once the banner is mounted (mounting it right
        away would race the clear)."""
        if self._busy("starting a new conversation"):
            return
        self.thread_id = new_thread_id()
        self._show_title("")
        self.tokens = 0
        self.context_used = 0
        self._todos([])
        self._reset_log(lambda: (self._mount(Static(self._banner(), classes="banner")), then and then()))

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
                shown = REMINDER.sub("", text_of(m)).strip()  # SOPHIE's notes and reminders stay off screen
                self._mount(user_row(shown, f"> {shown[:2000]}"))
            elif isinstance(m, AIMessage):
                self._replay_thinking(m)
                if text_of(m).strip():
                    self._mount(Markdown(text_of(m)))
                for tc in m.tool_calls or []:
                    if tc["name"] == ASK:
                        continue
                    self.info(f"  ● {tc['name']}({escape(short_args(tc['args']))})")
            elif isinstance(m, ToolMessage) and m.name == ASK:
                self.info("  ? " + escape(" · ".join(text_of(m).splitlines()[:2])))
        state = self.agent.graph.get_state({"configurable": {"thread_id": tid}})
        self._todos(state.values.get("todos", []))
        self._put_away_todos()
        last = next((m for m in reversed(state.values.get("messages", []))
                     if isinstance(m, AIMessage) and (getattr(m, "usage_metadata", None) or {}).get("input_tokens")), None)
        if last is not None:
            u = last.usage_metadata
            self.context_used = u["input_tokens"] + u.get("output_tokens", 0)
        self.info(f"resumed {escape(self.conv_title) + ' · ' if self.conv_title else ''}{tid}")
        self._update_report()  # after a restart on new code
        self._reopen_question(tid)
        self._status()

    def open_project(self, slug: str, then=None) -> bool:
        """Rebuild the agent for project `slug` (its prompt, tools, skills) in its folder, and start
        a new conversation in it; `then` runs in the new conversation's log (new_thread). True when
        it worked."""
        from sophie_code.projects.store import ProjectStore

        if self._busy("switching project"):
            return False
        p = ProjectStore(self.agent.settings.home).get(slug)
        if p is None:
            self.info(f"no project {escape(slug)}", "error")
            return False
        folder = Path(p.folder) if p.folder and Path(p.folder).is_dir() else self.agent.cwd
        try:
            self.agent = build_agent(self.agent.settings.with_(project=slug), cwd=folder, as_of=self.agent.as_of,
                                     checkpointer=self.checkpointer, plugin_specs=self.agent.plugin_specs,
                                     llm=self._keep_llm())
        except Exception as exc:  # noqa: BLE001 - the old agent stays usable
            self.report_error(exc, "project")
            return False
        errors = list(self.agent.plugin_errors)

        def shown() -> None:
            for err in errors:
                self.info(escape(err), "error")
            if then:
                then()

        self.new_thread(shown)
        return True

    def show_viewer(self) -> None:
        """Open the local viewer in the browser at startup (unless SOPHIE_VIEWER_ON_START=0). It is a convenience:
        whatever goes wrong is shown in the log and SOPHIE starts anyway."""
        if not getattr(self.agent.settings, "viewer_on_start", True):
            return
        try:
            from sophie_code.extensions import viewer

            url = viewer.open_viewer(self.agent.settings, self.agent.cwd)
        except Exception as exc:  # noqa: BLE001 - never stops the startup
            self.info(f"could not start the viewer: {escape(f'{type(exc).__name__}: {exc}')}", "error")
            return
        self.info(f"viewer: {url}  (/viewer off closes it; SOPHIE_VIEWER_ON_START=0 keeps it closed at startup)")

    def show_project_viewer(self) -> None:
        """Open the open project's page in the local viewer (unless SOPHIE_PROJECT_VIEWER=0)."""
        slug = getattr(self.agent.settings, "project", None)
        if not slug:
            return
        from sophie_code.extensions import viewer

        try:
            url = viewer.open_project_viewer(self.agent.settings, self.agent.cwd, slug)
        except OSError as exc:
            self.info(f"could not start the viewer: {escape(str(exc))}", "error")
            return
        if url:
            self.info(f"project viewer: {url}  (/viewer off closes it)")

    def leave_project(self, then=None) -> bool:
        """Back to no project; True when it worked (False when busy or the rebuild failed)."""
        if self._busy("leaving the project"):
            return False
        try:
            self.agent = build_agent(dataclasses.replace(self.agent.settings, project=None), cwd=self.agent.cwd,
                                     as_of=self.agent.as_of, checkpointer=self.checkpointer,
                                     plugin_specs=self.agent.plugin_specs, llm=self._keep_llm())
        except Exception as exc:  # noqa: BLE001
            self.report_error(exc, "project")
            return False
        self.new_thread(then)
        return True

    def _keep_llm(self):
        """A model given to the agent from outside (tests, embedding) survives a project switch; a
        model SOPHIE built itself is rebuilt from the same settings."""
        return self.agent.llm if self.agent.injected_llm else None

    def _track_project_thread(self) -> None:
        """A turn in a project's conversation: record the thread in project.json."""
        slug = getattr(self.agent.settings, "project", None)
        if not slug:
            return
        from sophie_code.projects.store import ProjectStore

        try:
            ProjectStore(self.agent.settings.home).touch_thread(slug, self.thread_id)
        except OSError as exc:
            self.info(f"could not record the thread in the project: {escape(str(exc))}", "error")

    def reload(self) -> None:
        """/reload: a fresh agent from the current settings (.env, environment, mcp.json, wiki), e.g.
        after config_set. Launch-time CLI flags (--model, --provider, …) are not reapplied."""
        if self._busy("reloading"):
            return
        try:
            self.agent = build_agent(
                dataclasses.replace(Settings(), project=self.agent.settings.project),  # stay in the project
                cwd=self.agent.cwd,
                as_of=self.agent.as_of,
                checkpointer=self.checkpointer,
                plugin_specs=self.agent.plugin_specs,
            )
        except Exception as exc:  # noqa: BLE001 - show it; the old agent stays usable
            self.report_error(exc, "reload")
            return
        s = self.agent.settings
        self.show_thinking = s.show_thinking  # for the blocks to come
        names = ", ".join(p.name for p in self.agent.plugins) or "none"
        self.info(f"reloaded · {s.provider}/{s.model} · thinking {thinking_label(s)} · plugins: {names}")
        self.tell_model(f"/reload: settings re-read from .env; you now run as {s.provider}/{s.model} "
                        f"with plugins {names}. Settings you changed with config_set are in effect now.")
        for err in self.agent.plugin_errors:
            self.info(escape(err), "error")
        self._status()

    def rebuild(self, said: str = "", told: str = "", **changes) -> None:
        """The agent again with `changes` to its settings (/model, /think), or with none and `said` (shown) and `told`
        (for the model) when something else it is built from changed (/project tools, /mcp allow)."""
        if self._busy("rebuilding" if said else "switching the model"):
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
        for err in self.agent.plugin_errors if said else ():
            self.info(escape(err), "error")
        if said:
            self.info(escape(said))
            self.tell_model(told or said)
            self._status()
            return
        s = self.agent.settings
        self.info(f"model → {s.provider}/{s.model} · thinking {thinking_label(s)}")
        self.tell_model(f"/model or /think: you now run as {s.provider}/{s.model}, thinking {thinking_label(s)} "
                        "(for this session; .env is unchanged unless the user asks you to make it the default).")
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

    def autosave_project(self) -> None:
        """After a finished turn in a project: save its progress unless the model just did."""
        a = self.agent
        slug = getattr(a.settings, "project", None)
        if slug and getattr(a.settings, "project_autosave", True):
            self._autosave_worker(a, slug, self.thread_id)

    @work(thread=True, group="autosave", exit_on_error=False)
    def _autosave_worker(self, agent, slug: str, tid: str) -> None:
        from sophie_code.projects import autosave
        from sophie_code.projects.store import ProjectStore

        try:
            msgs = list(agent.graph.get_state({"configurable": {"thread_id": tid}}).values.get("messages", []))
            entry = autosave.autosave(ProjectStore(agent.settings.home), slug, agent.title_llm, msgs, tid,
                                     max_chars=agent.helper_chars(autosave.MAX_CHARS))
        except Exception as exc:  # noqa: BLE001 - a missed save is reported, never an error mid-conversation
            self.call_from_thread(self.info, f"  could not auto-save project progress: {escape(str(exc))}", "error")
            return
        if entry is not None:
            self.call_from_thread(self.info, f"  ✓ progress saved to project {escape(slug)}: {escape(entry.summary)}")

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

    def background(self, fn, then) -> None:
        """For commands: run `fn()` off the UI thread, then `then(result)` back on it. What `then` prints
        still belongs to the command that started it (saved with it, and noted for the model)."""
        cmd = self._cmd_row
        if self._model_pending is not None:   # SOPHIE is running this command: she waits for the result
            def then_out(result):
                self._cmd_out = []
                try:
                    then(result)
                finally:
                    out, self._cmd_out = "\n".join(self._cmd_out or []), None
                    if cmd is not None:
                        transcript.add_output(self.checkpointer, cmd[0], out)
                return out

            self._model_pending.append((fn, then_out))
            return

        def then_logged(result):
            if cmd is None:
                return then(result)
            self._cmd_out = []
            try:
                then(result)
            finally:
                out, self._cmd_out = "\n".join(self._cmd_out or []), None
                transcript.add_output(self.checkpointer, cmd[0], out)
                if out:
                    self.tell_model(f"output of `{cmd[1]}`:\n{clip(out, 800, squash=False)}")

        self._background_worker(fn, then_logged)

    @work(thread=True, group="background", exit_on_error=False)
    def _background_worker(self, fn, then) -> None:
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self.report_error, exc, "background")
            return
        self.call_from_thread(self._background_done, then, result)

    @guarded("ui")
    def _background_done(self, then, result) -> None:
        then(result)

    def toggle_mode(self) -> None:
        self.action_cycle_mode()
        self.info(f"mode: {self.mode}")

    # ------------------------------------------------------------------ input

    @guarded("input")
    def on_text_area_changed(self, event) -> None:
        """Every edit of the prompt: open, filter or close the "/" menu."""
        if getattr(event.text_area, "id", None) == "prompt":
            self._ask_clock()  # someone is typing an answer: the wait starts again
            self.menu_update(event.text_area.text)

    @guarded("input")
    def on_prompt_box_submitted(self, event: PromptBox.Submitted) -> None:
        text = event.value.strip()
        if self.question is not None:
            self.question_typed(event.prompt, text)
            return
        event.prompt.value = ""
        if not text:
            return
        if self.agent is None:
            self.notify("still starting — one moment", timeout=2)
            event.input.value = text
            return
        if self.pending is None:  # an approval's y / n / a is an answer, not something to recall with ↑
            self._remember_prompt(event.prompt, text)
        pick, self.pick_command = self.pick_command, None  # only right after the list
        if self.pending is not None:
            choice = {"y": "approve", "yes": "approve", "n": "reject", "no": "reject", "a": "auto", "auto": "auto"}.get(text.lower())
            if choice is not None:
                self.action_decide(choice)
            else:
                self.info("Answer the approval first: y / n / a", "error")
                self.set_focus(None)
        elif pick and text.isdigit() and self.commands.get(pick):  # "3" after /model: /model 3
            def go(pick=pick) -> None:
                try:
                    self.commands.get(pick).run(self, text)
                except Exception as exc:  # noqa: BLE001
                    self.report_error(exc, f"command {pick}")

            self.run_command(f"{pick} {text}", go)
        elif text.startswith("/"):
            self.slash(text)
        elif text.startswith("!"):
            self._shell(text[1:].strip())
        else:
            self.submit(text)

    def _remember_prompt(self, prompt: PromptBox, text: str) -> None:
        """A prompt sent from the box: ↑ ↓ recalls it from now on, and it is kept in SOPHIE_HOME
        (core/prompt_history.py) for the next window. A history that cannot be written is not worth
        stopping the prompt for: the box still recalls it for as long as this window runs."""
        prompt.remember(text)
        if self.agent is None:
            return
        try:
            prompt.past = prompt_history.add(self.agent.settings.home, text)
        except OSError as exc:
            self.info(f"could not save the prompt history: {escape(str(exc))}", "error")

    def _load_prompt_history(self) -> None:
        """The prompts sent in this SOPHIE_HOME, for ↑ ↓ in the box."""
        if self.agent is None:
            return
        prompt = self.query_one("#prompt", PromptBox)
        prompt.past = prompt_history.load(self.agent.settings.home)

    def slash(self, text: str, by: str = "user") -> None:
        """A typed `/name arg` line (or one SOPHIE asked for after her turn): a command, else a skill."""
        name, _, arg = text.partition(" ")
        cmd = self.commands.get(name)
        if cmd is None:
            if not run_skill(self, name[1:], arg.strip()):
                self.info(f"unknown command {name} — /help, or /skills", "error")
            return

        def go(cmd=cmd, name=name, arg=arg) -> None:
            try:
                cmd.run(self, arg.strip())
            except Exception as exc:  # noqa: BLE001 - a broken command never ends the session
                self.report_error(exc, f"command {name}")

        self.run_command(text, go, by=by)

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
        if self.menu_open():  # Esc first closes the "/" menu
            self.menu_close()
            return
        if self.question is not None:
            self.answer_question(None)
            return
        if self.pending is not None:  # as in Claude Code, Esc on an approval says no
            self.action_decide("reject")
            return
        if self.running:
            self.cancel = True
            self.info("interrupting…", "error")

    def _save_plan(self, req: dict) -> None:
        from sophie_code.tools.plan import save_plan_file

        plan = next((r.get("args", {}).get("plan", "") for r in req.get("action_requests", [])
                     if r["name"] == "exit_plan_mode"), "")
        path = save_plan_file(self.agent.settings.plans_dir, plan, thread_id=self.thread_id, cwd=self.agent.cwd)
        self.info(f"  plan saved → {path}")

    @guarded("key")
    def action_ctrl_c(self) -> None:
        """Copy the selection if there is one (mouse-selected text anywhere, or text selected in the
        prompt); otherwise interrupt a running turn, or clear the prompt when idle. Never quits:
        that is Ctrl+D or /quit. (SOPHIE's binding has priority over Textual's own copy binding,
        so copying has to happen here.)"""
        prompt = self.query_one("#prompt", PromptBox)
        selected = self.screen.get_selected_text() or (prompt.selected_text if self.focused is prompt else "")
        if selected:
            self.copy(selected)
            self.screen.clear_selection()
            return
        if self.running:
            self.action_interrupt()
            return
        if prompt.value:
            prompt.value = ""
        else:
            self.notify("Ctrl+D or /quit to exit · select text and Ctrl+C to copy", timeout=2)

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
            w.collapsed = not self.show_thinking

    @guarded("key")
    def action_toggle_sub(self) -> None:
        self.show_sub = not self.show_sub
        for w in self.query(".sub"):
            w.display = self.show_sub

    @guarded("key")
    def action_decide(self, kind: str) -> None:
        # Only reachable while the prompt is unfocused (see _ask); typing y/n/a goes to the prompt.
        if self.pending is None or self.question is not None:
            return
        n = len(self.pending.get("action_requests", []))
        names = {r["name"] for r in self.pending.get("action_requests", [])}
        approving_plan = bool(names & {"exit_plan_mode", "handoff_to_new_session"})
        if kind == "auto" and self.mode == "plan" and not approving_plan:
            kind = "approve"  # in plan mode only an approved plan may leave plan mode
        elif kind == "auto":
            self.mode, kind = "auto", "approve"
        elif kind == "approve" and approving_plan:
            self.mode = "ask"  # the plan is approved: leave plan mode, keep asking before edits
        if kind == "approve" and "exit_plan_mode" in names:
            self._save_plan(self.pending)
        self._status()
        if self.approval_widget is not None:
            self.approval_widget.border_subtitle = "approved" if kind == "approve" else "rejected"
        self._remote_resolve_approval("approved" if kind == "approve" else "rejected")
        self.pending = None
        self.approval_widget = None
        prompt = self.query_one("#prompt", PromptBox)
        prompt.can_focus = True
        prompt.focus()
        if kind == "approve":
            self._go_on(approve(n))
        elif approving_plan:
            self._go_on(reject(n, "The user wants to keep planning. Ask what to change, or refine the plan."))
        else:
            self._go_on(reject(n))

    # ------------------------------------------------------------------ the run

    def _run(self, payload) -> None:
        self.running, self.cancel = True, False
        if isinstance(payload, dict):  # a new message: a new turn. Resuming after an approval keeps
            self.started = time.time()  # the turn's clock, its token count and the tool at work.
            self.turn_steps = 0
            self.live_chars = 0
            self.active_tools.clear()
            self._track_project_thread()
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
            self._follow()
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
                self._follow()

    def _follow(self) -> None:
        """Keep the transcript at its end while text streams in, as part of the same paint. A `scroll_end`
        after each update paints twice, first with the new line out of view: that flickers. Scrolling up
        stops it until the next block; scrolling back to the end resumes it."""
        log = self.query_one("#log", VerticalScroll)
        if log.max_scroll_y <= 0:  # Textual scrolls an anchored view that is not full to a negative place
            log.anchor(False)
        elif not log.is_anchored:
            log.anchor()

    def _unfollow(self) -> None:
        """The block is complete: show its last lines if the user is at the end, and leave the scrolling to them."""
        log = self.query_one("#log", VerticalScroll)
        at_end = log.is_vertical_scroll_end
        log.anchor(False)
        if at_end:
            log.scroll_end(animate=False)

    def _end_thinking(self) -> None:
        if self.thinking is not None:
            self._unfollow()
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
                self.turn_steps += 1
                text = text_of(m)
                if text.strip() and m.tool_calls:
                    self._remote_interim(m.id, text)  # a reply to a mid-turn message from the phone
                    self._mail_said(text)             # ... or from another agent
                if self.answer is not None:
                    self._unfollow()
                    self.answer.update(text or self.answer_buf)
                elif text.strip():
                    self._mount(Markdown(text))
                self.answer = None
                usage = getattr(m, "usage_metadata", None) or {}
                self.tokens += usage.get("total_tokens", 0)
                if usage.get("input_tokens"):
                    self.context_used = usage["input_tokens"] + usage.get("output_tokens", 0)
                for tc in m.tool_calls or []:
                    self.active_tools[tc["id"]] = tc["name"]
                for tc in m.tool_calls or []:
                    if tc["name"] in ("write_todos", ASK):  # shown in the panel; in the question's box
                        continue
                    w = ToolCall(tc["name"], tc["args"])
                    self.tool_widgets[tc["id"]] = w
                    self._mount(w)
            elif isinstance(m, ToolMessage):
                self.active_tools.pop(m.tool_call_id, None)
                w = self.tool_widgets.get(m.tool_call_id)
                if w is not None:
                    w.set_result(text_of(m), error=getattr(m, "status", "") == "error")
        if "todos" in upd:
            self._todos_moved(upd["todos"] or [])
        self._status()

    @guarded("ui")
    def _sub_step(self, data: dict) -> None:
        w = Static(Text(f"⎿ {data.get('subagent', 'subagent')} · {data['tool']}  {str(data.get('args', ''))[:100]}"), classes="sub")
        w.display = self.show_sub
        self._mount(w)

    def _todos(self, todos: list) -> None:
        self.todos = todos
        panel = self.query_one("#todos", Static)
        if not todos:
            panel.display = False
            return
        done = sum(t.get("status") == "completed" for t in todos)
        lines = [f"[b]Todos[/] [dim]{done}/{len(todos)}[/]"]
        early = max(0, min(done, len(todos) - TODO_ROWS)) if done and all(map(progress.is_done, todos[:done])) else 0
        if early:  # a long list: the finished items above fold away, so the current one stays in view
            lines.append(f"[dim]✔ {early} earlier done[/]")
        lines += [f"{TODO_MARK.get(t.get('status'), '○')} {escape(t.get('content', ''))}"
                  + (f" [dim]· {escape(t['note'])}[/]" if t.get("note") else "") for t in todos[early:]]
        panel.update("\n".join(lines))
        panel.display = True

    def _put_away_todos(self) -> None:
        """Between turns the panel shows only work that is left: not a finished list, nor any list of a closed project."""
        if all(map(progress.is_done, self.todos)) or self._project_closed():
            self.query_one("#todos", Static).display = False

    def _project_closed(self) -> bool:
        from sophie_code.projects.store import ProjectError, ProjectStore

        slug = getattr(self.agent.settings, "project", None) if self.agent is not None else None
        try:
            return bool(slug) and ProjectStore(self.agent.settings.home).get(slug).state == "closed"
        except (ProjectError, OSError):
            return False

    def _todos_moved(self, todos: list) -> None:
        """A to-do update while SOPHIE works: the panel, and a line in the transcript for each item it finished."""
        old = self.todos
        self._todos(todos)
        for text in progress.tick_lines(old, todos):
            self.info(f"  [green]✔[/] {escape(text)}")
        self._remote_todos(old, todos)

    # ------------------------------------------------------------------ errors


    @guarded("ui")
    def _finish(self, interrupt) -> None:
        self.running = False
        self._end_thinking()
        if self.answer is not None:  # interrupted or failed in the middle of an answer
            self._unfollow()
        self.answer = None
        if self.failed is not None:
            exc, path = self.failed
            self.failed = None
            if (hint := needs_user(exc)) is not None:  # a recovery turn would hit the same refusal
                self.info(f"  {escape(hint)}", "error")
                self._remote_notice(f"SOPHIE stopped: {hint}")
                self._mail_end("failed")
            elif not self.cancel and self.recover_tries < MAX_RECOVERY:
                self.recover_tries += 1
                self._recover(exc, path)
            else:
                self.info("  stopped retrying; tell SOPHIE how to proceed", "error")
                self._remote_notice(f"SOPHIE stopped after an error ({type(exc).__name__}); tell her how to go on.")
                self._mail_end("failed")
            self._status()
            return
        if self.cancel:
            self.after_turn = []
            self.pending_handoff = None
            self.info("interrupted")
            self._remote_notice("SOPHIE was interrupted; nothing more comes from that task.")
            self._mail_end("interrupted")
            self._unqueue_to_prompt()
        elif interrupt:
            self._pause(interrupt)
        else:
            self.recover_tries = 0  # a turn that finished cleanly ends any recovery streak
            self._put_away_todos()
            self._mail_end("done")
            if self.pending_handoff is not None:
                self._remote_answer_last()
                self.retitle()
                self.autosave_project()
                plan, title, path = self.pending_handoff
                self.pending_handoff = None
                self._start_handoff(plan, title, path)
                self._status()
                return
            if self.after_turn:  # commands SOPHIE asked for (switch model, conversation, project)
                self._remote_answer_last()
                self.retitle()
                self.autosave_project()
                self._run_after_turn()
                if self.agent is not None and len(self.agent.inbox):
                    self._run_queued()
                    return
                self._status()
                return
            if len(self.agent.inbox):  # typed after the model's last step: they start the next turn
                self._remote_answer_last()
                self._run_queued()
                return
            self.retitle()
            self.autosave_project()
            if not self._remote_answer_last():
                self.info("the model ended without an answer (Ctrl+R shows its thinking) — ask again, or /think off", "error")
                self._remote_notice("SOPHIE ended without an answer; ask again.")
        self._status()


    def _gate(self, req: dict) -> None:
        """The tools of an interrupt that need approval: refused in plan mode, approved in auto, else asked."""
        n = len(req.get("action_requests", []))
        names = [r["name"] for r in req.get("action_requests", [])]
        if self.mode == "plan" and any(name in PLAN_BLOCKED for name in names):
            self.info(f"  plan mode: refused {', '.join(names)}")
            self._go_on(reject(n, PLAN_BLOCKED_MESSAGE))
        elif self.mode == "auto":
            for name in names:
                self.info(f"  auto-approved {name}")
            self._go_on(approve(n))
        else:
            self._ask(req)

    def _ask(self, req: dict) -> None:
        self.pending = req
        w = approval_widget(req)
        self.approval_widget = w
        self._mount(w)
        self._remote_notify_approval(req)
        self.query_one("#prompt", PromptBox).can_focus = False  # a click cannot take y / n / a; a paste still lands there
        self.set_focus(None)



def run_tui(agent: Agent | None, checkpointer, auto_approve: bool = False, resume: str | None = None,
            builder=None, cwd: Path | None = None, back: dict | None = None) -> None:
    SophieApp(agent, checkpointer, auto_approve=auto_approve, resume=resume, builder=builder, cwd=cwd, back=back).run()
