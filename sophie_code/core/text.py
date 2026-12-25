"""Small text helpers shared by commands, tools and the viewer (no UI imports, so any layer may use them)."""

from __future__ import annotations


def clip(text, limit: int, squash: bool = True) -> str:
    """`text` cut to at most `limit` characters, ending in … when cut; squash=True folds whitespace and
    newlines to single spaces first (for one-line listings)."""
    text = " ".join(str(text).split()) if squash else str(text)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def numbered(rows: list[str], footer: str = "") -> str:
    """Every numbered list a command shows (/model, /project, /resume, /skills): one plain line per item,
    the numbers right-aligned, no table and no blank lines; an optional footer line with the hint."""
    width = len(str(len(rows))) + 1
    return "\n".join([f"{i:>{width}}  {r}" for i, r in enumerate(rows, 1)] + ([footer] if footer else []))


def listed_item(app, attr: str, arg: str, current=None):
    """What a number meant in the last list a command showed (app.<attr>, e.g. resume_listing), so the
    numbers still mean what the user saw after things moved; `current()` gives the list when none was
    shown yet. None when `arg` is not a number in range."""
    if not arg.strip().isdigit():
        return None
    items = getattr(app, attr, None) or (current() if current else [])
    n = int(arg)
    return items[n - 1] if 0 < n <= len(items) else None


def show_list(app, text: str) -> None:
    """A numbered list, as plain text (test fakes without plain() get it through info)."""
    (app.plain if hasattr(app, "plain") else app.info)(text)
