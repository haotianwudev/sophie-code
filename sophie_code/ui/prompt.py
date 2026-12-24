"""The prompt: a multi-line box that sends on Enter, as in Claude Code.

    Enter            send (or, with the "/" menu open, run the highlighted command)
    ↑ ↓ Tab          with the "/" menu open: move, complete (ui/command_menu.py)
    Shift+Enter      new line (terminals that report it: Windows Terminal, kitty, WezTerm, …)
    Ctrl+J           new line (every terminal)
    \\ then Enter     new line (the backslash is removed), as in Claude Code
    paste            multi-line text keeps its lines

It keeps the small API the app used with the old one-line Input: `.value`, `.placeholder`,
`.disabled`, and a `Submitted` message (handled by SophieApp.on_prompt_box_submitted).
"""

from __future__ import annotations

from textual import events
from textual.message import Message
from textual.widgets import TextArea

NEWLINE_KEYS = ("shift+enter", "ctrl+j")


class PromptBox(TextArea):
    class Submitted(Message):
        def __init__(self, prompt: "PromptBox", value: str) -> None:
            super().__init__()
            self.prompt = prompt
            self.value = value

    def __init__(self, *, placeholder: str = "", id: str | None = None) -> None:
        super().__init__("", placeholder=placeholder, id=id, soft_wrap=True, show_line_numbers=False,
                         highlight_cursor_line=False, compact=True)
        # The slash-command menu (ui/command_menu.py: MenuMixin), set by the app: while it is open,
        # ↑ ↓ Tab Enter go to it.
        self.completer = None

    @property
    def value(self) -> str:
        return self.text

    @value.setter
    def value(self, text: str) -> None:
        self.load_text(text)
        self.move_cursor(self.document.end)

    async def _on_key(self, event: events.Key) -> None:  # deliberate: TextArea's own key handler
        menu = self.completer
        if menu is not None and menu.menu_open() and event.key in ("up", "down", "tab", "enter"):
            event.stop()
            event.prevent_default()
            if event.key in ("up", "down"):
                menu.menu_move(-1 if event.key == "up" else 1)
                return
            if menu.menu_accept(run=event.key == "enter"):
                return
            if event.key == "tab":
                return
        if event.key == "enter":
            event.stop()
            event.prevent_default()
            row, col = self.cursor_location
            line = self.document.get_line(row)
            if col > 0 and line[col - 1] == "\\":  # "\" + Enter: a new line, not a send
                self.replace("\n", (row, col - 1), (row, col))
                return
            self.post_message(self.Submitted(self, self.text))
            return
        if event.key in NEWLINE_KEYS:
            event.stop()
            event.prevent_default()
            self.insert("\n")
            return
        await super()._on_key(event)
