"""Widgets and look of the terminal UI: the transcript's tool rows and thinking blocks, the spinner
(activity verbs, the doodle, tips), the startup splash, the mode labels."""

from __future__ import annotations

import re
import time

from rich.text import Text
from textual.content import Content
from textual.geometry import Region
from textual.widget import Widget
from textual.widgets import Collapsible, Static

from sophie_code.core.text import clip

LOGO = r"""
 ███████  ██████  ██████  ██   ██ ██ ███████
 ██      ██    ██ ██   ██ ██   ██ ██ ██
 ███████ ██    ██ ██████  ███████ ██ █████
      ██ ██    ██ ██      ██   ██ ██ ██
 ███████  ██████  ██      ██   ██ ██ ███████"""

# ---------------------------------------------------------------------------- the spinner
# Claude Code style whimsy: a verb that fits what SOPHIE is doing, a pencil doodling a squiggle,
# the tool at work, and a rotating tip. Pure functions of time, so they are easy to test and tune.

VERBS = (
    "Doodling", "Pondering", "Noodling", "Tinkering", "Mulling", "Brewing", "Percolating",
    "Sketching", "Musing", "Untangling", "Wrangling", "Conjuring", "Simmering", "Whittling",
    "Ruminating", "Scheming", "Puzzling", "Spelunking", "Marinating", "Finagling",
)
# What SOPHIE is doing -> verbs that say so. Keys are tool names or prefixes; "thinking" while it
# reasons. Add a tool's verbs here.
ACTIVITY_VERBS: dict[str, tuple[str, ...]] = {
    "thinking": ("Pondering", "Mulling", "Ruminating", "Musing", "Daydreaming"),
    "execute": ("Running", "Crunching", "Executing", "Herding processes"),
    "open_terminal": ("Opening a terminal",),
    "command_view": ("Checking", "Looking it up"),
    "command_run": ("Running a command",),
    "web_search": ("Surfing", "Searching", "Scouting the web"),
    "web_fetch": ("Fetching", "Browsing", "Skimming the page"),
    "read_document": ("Reading", "Leafing through", "Skimming"),
    "view_image": ("Squinting", "Looking closely", "Admiring"),
    "sql_query": ("Querying", "Joining tables", "Crunching numbers"),
    "read_file": ("Reading", "Perusing"), "grep": ("Hunting", "Grepping"), "glob": ("Rummaging",),
    "ls": ("Looking around",), "edit_file": ("Editing", "Polishing"), "write_file": ("Writing", "Drafting"),
    "ask_user": ("Asking",), "write_todos": ("Planning", "Making a list"), "task": ("Delegating", "Briefing a helper"),
    "mcp__": ("Calling out", "Phoning a server"),
    "wiki_": ("Indexing", "Reading the wiki", "Cross-linking"),
}
TIPS = (
    "When I ask you something: type a number or your own answer; Esc takes my suggestion.",
    "Type while I work — your message reaches me at my next step.",
    "/btw asks me a side question without interrupting.",
    "Shift+Tab cycles ask → auto → plan.  /plan thinks before it edits.",
    "@file attaches a file: code, PDF, Excel, Parquet, SQLite, images.",
    "Esc or Ctrl+C interrupts; Ctrl+D quits.",
    "/resume picks up an earlier conversation; sophie -c continues the last one.",
    "!cmd runs a shell command yourself, no model involved.",
    "Ctrl+R shows or hides my thinking; Ctrl+O opens the last tool output.",
    "/skills lists skills; /<skill-name> runs one.",
    "/mcp shows connected MCP servers.",
    "Double-click a message or a code block to copy it.  /copy copies my last answer.",
)
SPIN = "·✢✳✶✻✽✻✶✳✢"
SHIMMER = ("#d97757", "#e08a6d", "#e89e84", "#f0b29b", "#e89e84", "#e08a6d")
BRAND_COLOR = SHIMMER[0]  # warm terracotta shared by the SOPHIE title and the animated doodle/spinner
DOODLE_INK = "∿~≈∿≋~∽"   # what the pencil draws
DOODLE_WIDTH = 14


def activity_verbs(tool: str | None, thinking: bool) -> tuple[str, ...]:
    if thinking:
        return ACTIVITY_VERBS["thinking"]
    if tool:
        for key, verbs in ACTIVITY_VERBS.items():
            if tool == key or (key.endswith("_") and tool.startswith(key)):
                return verbs
    return VERBS


def doodle(tick: int) -> Text:
    """A pencil drawing a squiggle that grows, then starts a fresh line."""
    n = tick % (DOODLE_WIDTH + 4)
    drawn = min(n, DOODLE_WIDTH)
    line = Text()
    for i in range(drawn):
        line.append(DOODLE_INK[(i + tick // 6) % len(DOODLE_INK)], style=SHIMMER[(i + tick) % len(SHIMMER)])
    if n <= DOODLE_WIDTH:
        line.append("✎", style="bold #f0b29b")
    line.append(" " * (DOODLE_WIDTH + 1 - len(line.plain)))
    return line


def shimmer(text: str, tick: int, bold: bool = True) -> Text:
    out = Text()
    for i, ch in enumerate(text):
        out.append(ch, style=f"{'bold ' if bold else ''}{SHIMMER[(i - tick) % len(SHIMMER)]}")
    return out


def spinner_text(*, elapsed: float, verb: str, tool: str | None, tokens: int, tip: str) -> Text:
    """Two lines: `✻ Running… ∿~≈∿✎   12s · ↓ 1.2k tokens · execute · esc to interrupt`, then a tip."""
    tick = int(elapsed / 0.12)
    line = Text(f"{SPIN[tick % len(SPIN)]} ", style=SHIMMER[0])
    line.append_text(shimmer(f"{verb}…", tick))
    line.append(" ")
    line.append_text(doodle(tick))
    bits = [f"{elapsed:.0f}s", f"↓ {tokens / 1000:.1f}k tokens" if tokens >= 1000 else f"↓ {tokens} tokens"]
    if tool:
        bits.append(tool)
    line.append("  " + " · ".join(bits) + " · esc to interrupt", style="dim")
    line.append(f"\n  ⎿ Tip: {tip}", style="dim italic")
    return line


def logo_text(tick: int = 0) -> Text:
    """The block-letter SOPHIE title in the warm SHIMMER palette (static at tick=0, animated on the splash)."""
    out = Text()
    for row in LOGO.strip("\n").splitlines():
        for i, ch in enumerate(row):
            out.append(ch, style=f"bold {SHIMMER[(i // 2 - tick) % len(SHIMMER)]}" if ch != " " else "")
        out.append("\n")
    return out


def splash_text(tick: int, steps: list[tuple[str, str]], title: str = "") -> Text:
    """The startup screen: the logo shimmering, a doodle, and each startup step with its state
    ("run" / "ok" / "warn")."""
    out = logo_text(tick)
    out.append("\n  ")
    out.append_text(doodle(tick))
    out.append(f"  {title}\n\n" if title else "\n\n", style="dim")
    mark = {"ok": ("✔", "green"), "warn": ("!", "yellow"), "run": (SPIN[tick % len(SPIN)], SHIMMER[0])}
    for state, label in steps:
        sym, color = mark.get(state, ("·", "dim"))
        out.append(f"  {sym} ", style=f"bold {color}")
        out.append(label + ("…" if state == "run" else "") + "\n", style="" if state != "run" else "bold")
    return out

# Not App.MODES: Textual uses that name for screen modes.
MODES = ("ask", "auto", "plan")
MODE_LABEL = {
    "ask": "[b yellow]⏵ ask[/] [dim]before edits/shell[/]",
    "auto": "[b green]⏵⏵ auto[/] [dim]approve all[/]",
    "plan": "[b cyan]⏸ plan[/] [dim]read-only[/]",
}

THINK_COLOR = "#b4a7d6"  # lavender: thinking is never mistaken for the answer
MENTION = re.compile(r"@([\w./\\:-]+)")
TODO_ROWS = 8   # items the panel shows before the finished ones above fold into one line
TODO_MARK = {"completed": "[green]✔[/]", "in_progress": "[yellow]◐[/]", "pending": "[dim]○[/]"}


def tokens_k(n: int) -> str:
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def window_k(n: int) -> str:
    """Context windows are powers-of-two sizes: 32768 reads as 32k, 131072 as 128k."""
    return f"{n // 1024}k" if n >= 1024 and n % 1024 == 0 else tokens_k(n)


SUMMARISE_AT = 0.85  # deepagents summarises older turns at this fill


def context_meter(used: int, window: int | None) -> str:
    """`ctx 12.3k/32k 38%` for the status bar: green, amber from 60%, red from 85% (where deepagents
    starts summarising older turns)."""
    if not used:
        return "[dim]ctx —[/]"
    if not window:
        return f"[dim]ctx[/] {tokens_k(used)}"
    pct = used / window
    color = "green" if pct < 0.6 else "yellow" if pct < SUMMARISE_AT else "red"
    bar_len = 8
    filled = min(bar_len, round(pct * bar_len))
    bar = f"[{color}]{'█' * filled}[/][dim]{'░' * (bar_len - filled)}[/]"
    return f"[dim]ctx[/] {bar} [{color}]{tokens_k(used)}/{window_k(window)} {pct:.0%}[/]"


def short_args(args: dict, limit: int = 90) -> str:
    if not args:
        return ""
    s = str(next(iter(args.values()))) if len(args) == 1 else ", ".join(f"{k}={v!r}" for k, v in args.items())
    return clip(s.replace("\n", " "), limit, squash=False)


def user_row(text: str, shown: str = "", classes: str = "user") -> Static:
    """A message the user typed. A double-click copies `text`, without the "> " or a queue note."""
    w = Static(Text(shown or f"> {text}"), classes=classes)
    w.copy_text = text
    return w


class ToolCall(Collapsible):
    """One tool call: a one-line header, the result folded underneath."""

    def __init__(self, name: str, args: dict) -> None:
        self.header = f"● {name}({short_args(args)})"
        self.body = Static("[dim]running…[/]")
        super().__init__(self.body, title=self.header, collapsed=True)

    def set_result(self, content: str, error: bool = False) -> None:
        first = content.strip().splitlines()[0] if content.strip() else "(empty)"
        self.title = f"{self.header}  {'✗' if error else '⎿'} {first[:70]}"
        self.body.update(Text(content[:20000]))
        self.body.copy_text = content  # a double-click copies all of it


class LiveText(Widget):
    """Plain text that grows at its end. Static.update redraws every row of the widget; while text streams in,
    that is most of the screen many times a second, and the terminal flashes. Here a word added to the last
    row redraws that row only; the widget is drawn whole when a new row starts (everything scrolls then)."""

    DEFAULT_CSS = "LiveText { height: auto; }"

    def __init__(self, classes: str | None = None) -> None:
        super().__init__(classes=classes)
        self.shown = Content("")

    def render(self) -> Content:
        return self.shown

    def update(self, text: str) -> None:
        old, self.shown = self.shown.plain, Content(text)
        width, height = self.size
        if old and width and text.startswith(old) and self.shown.get_height(self.styles, width) == height:
            self.refresh(Region(0, height - 1, width, 1))
        else:
            self.refresh(layout=True)


THINK_LIVE = 30_000  # characters a streaming thinking block shows before its start is cut, once, to half


class Thinking(Collapsible):
    """The model's reasoning in its own colour: one folded line, or the text streamed live when `expanded`.
    A click on the title folds or unfolds it, Ctrl+R all of them; it stays as the user left it."""

    def __init__(self, expanded: bool) -> None:
        self.started = time.time()
        self.flushed = 0.0
        self.buf = ""
        self.live_from = 0  # where the text shown while streaming starts
        self.complete = False
        self.body = LiveText(classes="thinking")
        super().__init__(self.body, title="✻ Thinking…", collapsed=not expanded, classes="thinkbox")

    def add(self, piece: str) -> None:
        """Re-rendered at most every 80 ms while streaming, as answers are; done() renders it all.

        The shown text keeps its start, so the lines already on screen stay as they are. A window of
        the last N characters would wrap every line anew at each update: the whole screen flashes."""
        self.buf += piece
        now = time.time()
        if now - self.flushed >= 0.08:
            self.flushed = now
            self._show()

    def done(self) -> None:
        self.title = f"∴ Thought for {max(1, round(time.time() - self.started))}s"
        self.complete = True
        self._show()

    def watch_collapsed(self, collapsed: bool) -> None:
        self._show()  # what came in while it was folded

    def _show(self) -> None:
        if self.collapsed:  # nothing to draw
            return
        if self.complete:
            self.live_from = 0
        elif len(self.buf) - self.live_from > THINK_LIVE:
            cut = len(self.buf) - THINK_LIVE // 2
            self.live_from = self.buf.find("\n", cut) + 1 or cut  # at a line's start, if there is one
        self.body.update(self.buf[self.live_from:])
