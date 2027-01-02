"""The prompts you sent, recalled with ↑ ↓ in the prompt (ui/prompt.py), as in Claude Code.

One file for the whole SOPHIE_HOME (`prompt_history.json`, oldest first), so every window, conversation and
project shares one history and it outlasts a restart. Several windows write it at once: `add` holds
`file_lock` (core/files.py) around its read and write. A missing or broken file is simply an empty history.
"""

from __future__ import annotations

import json
from pathlib import Path

from sophie_code.core.files import atomic_write, file_lock
from sophie_code.core.text import clip

FILE = "prompt_history.json"
LIMIT = 200            # prompts kept; the oldest drop off
MAX_CHARS = 20_000     # of one prompt, so a long paste never bloats the file


def path(home: Path) -> Path:
    return Path(home) / FILE


def appended(items: list[str], text: str) -> list[str]:
    """`items` with `text` added at the end: once, when it repeats the last one sent, the whitespace around
    it and anything past MAX_CHARS dropped; the oldest fall off past LIMIT."""
    text = clip(str(text).strip(), MAX_CHARS, squash=False)
    if not text:
        return list(items)
    out = list(items)
    if not out or out[-1] != text:
        out.append(text)
    return out[-LIMIT:]


def _read(home: Path) -> list[str]:
    try:
        data = json.loads(path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [s for s in data if isinstance(s, str)] if isinstance(data, list) else []


def load(home: Path) -> list[str]:
    """The prompts sent in this SOPHIE_HOME, oldest first."""
    return _read(home)[-LIMIT:]


def add(home: Path, text: str) -> list[str]:
    """Remember a prompt just sent; returns the whole history, oldest first. Raises OSError when the file
    cannot be written: the caller decides whether that matters."""
    file = path(home)
    with file_lock(file):
        items = appended(_read(home), text)
        atomic_write(file, json.dumps(items, ensure_ascii=False, indent=1))
    return items
