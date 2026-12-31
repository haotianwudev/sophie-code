"""The system clipboard from a full-screen terminal app, and what the mouse and keys do with it.

Copy (CopyMixin): selecting text with the mouse copies it when the button is released, in the transcript
and in the prompt; a double-click copies one whole message, as it was written, or one code block; Ctrl+C on
a selection copies too. A widget whose screen text is not what should be copied (a Rich renderable, a
message with a "> " in front) sets `copy_text`. Textual copies with the OSC 52 escape, which Windows
Terminal, iTerm2, kitty and WezTerm honour but some terminals ignore, so the text also goes to the system's
own program: on Windows clip.exe (UTF-16 with a byte-order mark, so non-ASCII text survives).

Paste: a full-screen app receives right-clicks itself, so the terminal's own right-click paste never
fires; on_mouse_down pastes `paste_text()` into the prompt instead. Ctrl+V arrives as a paste from most
terminals and as a key from others; both land in the prompt, wherever the focus is.
"""

from __future__ import annotations

import os
import shutil
import subprocess

from textual.containers import VerticalScroll
from textual.widgets import Markdown
from textual.widgets.markdown import MarkdownFence

from sophie_code.ui.guard import guarded
from sophie_code.ui.prompt import PromptBox


def copy(app, text: str) -> None:
    app.copy_to_clipboard(text)
    if os.name == "nt":
        try:
            subprocess.run(["clip.exe"], input="\ufeff".encode("utf-16-le") + text.encode("utf-16-le"),
                           timeout=5, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            pass  # OSC 52 above is the fallback
        return
    for cmd in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"]):
        if shutil.which(cmd[0]):
            try:  # no pipes back: wl-copy and xclip stay behind to serve the clipboard
                subprocess.run(cmd, input=text.encode("utf-8"), timeout=3, check=False,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired):
                pass
            return


def paste_text() -> str:
    """The clipboard's text, or "" if there is none or it cannot be read."""
    if os.name == "nt":
        return _windows_clipboard()
    for cmd in (["pbpaste"], ["wl-paste", "--no-newline"], ["xclip", "-selection", "clipboard", "-o"]):
        if shutil.which(cmd[0]):
            try:
                return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
            except (OSError, subprocess.TimeoutExpired):
                return ""
    return ""


def _windows_clipboard() -> str:
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


class CopyMixin:
    """The clipboard side of SophieApp (ui/app.py): it uses the app's state and methods directly."""

    def copy(self, text: str) -> None:
        """Put text on the system clipboard."""
        copy(self, text)
        self.notify(f"copied {len(text):,} characters", timeout=2)

    def paste(self, text: str) -> None:
        """Put text in the prompt, over its selection. While an approval waits the prompt stays
        unfocused, so y / n / a still answer it."""
        prompt = self.query_one("#prompt", PromptBox)
        if prompt.disabled:
            return
        prompt.paste(text)
        if self.pending is None or self.question is not None:
            prompt.focus()

    @guarded("input")
    def on_text_selected(self, event) -> None:
        """Copy on select: a mouse selection in the transcript is copied when the button is released, and
        the prompt takes the focus back, so typing or pasting goes on there."""
        text = self.screen.get_selected_text()
        if text and text.strip():
            self.copy(text)
            if self.pending is None or self.question is not None:
                self.query_one("#prompt", PromptBox).focus()

    @guarded("input")
    def on_prompt_box_selected(self, event: PromptBox.Selected) -> None:
        """The same for a mouse selection in the prompt."""
        self.copy(event.text)

    @guarded("input")
    def on_click(self, event) -> None:
        """A double-click copies the whole message under the mouse (a code block: its code)."""
        if event.chain != 2 or event.button != 1 or event.widget is None:
            return
        for w in event.widget.ancestors_with_self:
            if isinstance(w, PromptBox):
                w.select_all()
                text = w.text
            elif isinstance(w, MarkdownFence):
                text = w.code.rstrip("\n")
            elif (text := getattr(w, "copy_text", None)) is None:
                if isinstance(w, Markdown):
                    text = w.source
                elif isinstance(w.parent, VerticalScroll) and w.parent.id == "log":  # a plain row: as shown
                    text = self.screen.get_selected_text()
                else:
                    continue
            if text and text.strip():
                if not isinstance(w, PromptBox):
                    w.text_select_all()  # show what was copied
                self.copy(text)
            return

    @guarded("input")
    def on_mouse_down(self, event) -> None:
        """Right-click pastes into the prompt."""
        if event.button == 3 and self.agent is not None:
            self.action_paste_prompt()

    @guarded("input")
    def on_paste(self, event) -> None:
        """The terminal pasted while something else had the focus (the prompt takes its own pastes)."""
        if self.focused is not self.query_one("#prompt", PromptBox):
            self.paste(event.text)

    @guarded("key")
    def action_paste_prompt(self) -> None:
        text = paste_text()
        if text:
            self.paste(text)
        else:
            self.notify("the clipboard has no text", timeout=2)
