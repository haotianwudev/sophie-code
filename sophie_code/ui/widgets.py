"""Widgets and look of the terminal UI: the transcript's tool rows and thinking blocks, the spinner's
words and colours, the mode labels."""

from __future__ import annotations

import re
import time

from rich.text import Text
from textual.widgets import Collapsible, Static

LOGO = r"""
 ███████  ██████  ██████  ██   ██ ██ ███████
 ██      ██    ██ ██   ██ ██   ██ ██ ██
 ███████ ██    ██ ██████  ███████ ██ █████
      ██ ██    ██ ██      ██   ██ ██ ██
 ███████  ██████  ██      ██   ██ ██ ███████"""

# The spinner's whimsy, Claude Code style: a verb is picked per turn and changes every few seconds.
VERBS = (
    "Doodling", "Pondering", "Noodling", "Tinkering", "Mulling", "Brewing", "Percolating",
    "Sketching", "Musing", "Untangling", "Wrangling", "Conjuring", "Simmering", "Whittling",
    "Ruminating", "Scheming", "Puzzling", "Spelunking", "Marinating", "Finagling",
)
SPIN = "·✢✳✶✻✽✻✶✳✢"
SHIMMER = ("#d97757", "#e08a6d", "#e89e84", "#f0b29b", "#e89e84", "#e08a6d")

# Not App.MODES: Textual uses that name for screen modes.
MODES = ("ask", "auto", "plan")
MODE_LABEL = {
    "ask": "[yellow]ask before edits/shell[/]",
    "auto": "[green]auto-approve[/]",
    "plan": "[cyan]⏸ plan mode (read-only)[/]",
}

THINK_COLOR = "#b4a7d6"  # lavender: thinking is never mistaken for the answer
MENTION = re.compile(r"@([\w./\\:-]+)")
TODO_MARK = {"completed": "[green]✔[/]", "in_progress": "[yellow]◐[/]", "pending": "[dim]○[/]"}


def short_args(args: dict, limit: int = 90) -> str:
    if not args:
        return ""
    s = str(next(iter(args.values()))) if len(args) == 1 else ", ".join(f"{k}={v!r}" for k, v in args.items())
    s = s.replace("\n", " ")
    return s if len(s) <= limit else s[: limit - 1] + "…"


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


class Thinking(Collapsible):
    """The model's reasoning, streamed live in its own colour. It stays open after the model moves
    on unless the user folds it (click its title, or Ctrl+R for all)."""

    def __init__(self, expanded: bool) -> None:
        self.started = time.time()
        self.buf = ""
        self.body = Static("", classes="thinking")
        super().__init__(self.body, title="✻ Thinking…", collapsed=False, classes="thinkbox")
        self.keep_open = expanded

    def add(self, piece: str) -> None:
        self.buf += piece
        self.body.update(Text(self.buf[-6000:] if not self.collapsed else self.buf, style=f"italic {THINK_COLOR}"))

    def done(self) -> None:
        self.title = f"∴ Thought for {max(1, round(time.time() - self.started))}s"
        self.body.update(Text(self.buf, style=f"italic {THINK_COLOR}"))
        self.collapsed = not self.keep_open
