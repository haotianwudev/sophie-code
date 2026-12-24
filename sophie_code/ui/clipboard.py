"""The system clipboard from a full-screen terminal app, driven by the mouse.

Copy: selecting text with the mouse copies it when the button is released (SophieApp.on_text_selected);
Ctrl+C on a selection copies too. Textual copies with the OSC 52 escape, which Windows Terminal,
iTerm2, kitty and WezTerm honour but some terminals ignore, so on Windows the text also goes to
clip.exe (UTF-16 with a byte-order mark, so non-ASCII text survives).

Paste: a full-screen app receives right-clicks itself, so the terminal's own right-click paste never
fires; SophieApp.on_mouse_down pastes `paste_text()` into the prompt instead. Ctrl+V still pastes
through the terminal.
"""

from __future__ import annotations

import os
import shutil
import subprocess


def copy(app, text: str) -> None:
    app.copy_to_clipboard(text)
    if os.name == "nt":
        try:
            subprocess.run(["clip.exe"], input="\ufeff".encode("utf-16-le") + text.encode("utf-16-le"),
                           timeout=5, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            pass  # OSC 52 above is the fallback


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
