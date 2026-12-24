"""The slash-command menu: type "/" and the commands appear above the prompt, as in Claude Code.

    /            every command, plugin command and skill, with its arguments and what it does
    /pl          filtered: names starting with "pl" first, then names containing it, then help text
    ↑ ↓          move · Tab completes · Enter runs (or completes, if the command needs arguments)
    Esc          closes · a space, or text not starting with "/", closes it too

`MenuMixin` is mixed into SophieApp (ui/app.py); PromptBox (ui/prompt.py) forwards ↑ ↓ Tab Enter to
it while the menu is open. Entries come from the command registry (ui/commands.py), plugin commands
and skills, gathered when the menu opens.
"""

from __future__ import annotations

from dataclasses import dataclass

from rich.text import Text
from textual.widgets import OptionList
from textual.widgets.option_list import Option

MAX_SHOWN = 60  # the list scrolls (at most 14 lines tall); every entry stays reachable


@dataclass(frozen=True)
class Entry:
    name: str    # "/plan"
    usage: str   # "[task]", "<question>", or ""
    help: str
    kind: str = "command"  # or "skill"

    @property
    def needs_args(self) -> bool:
        return self.usage.startswith("<")


def match_commands(text: str, entries: list[Entry]) -> list[Entry]:
    """Entries for what is typed so far ("/", "/pl", …): prefix matches on the name first, then names
    containing it, then help text containing it; each group alphabetical."""
    q = text.lstrip("/").lower()
    if not q:
        return sorted(entries, key=lambda e: (e.kind != "command", e.name))
    prefix = [e for e in entries if e.name[1:].lower().startswith(q)]
    inside = [e for e in entries if q in e.name.lower() and e not in prefix]
    helped = [e for e in entries if q in e.help.lower() and e not in prefix and e not in inside]
    return [e for group in (prefix, inside, helped) for e in sorted(group, key=lambda e: e.name)]


def _label(e: Entry, width: int = 96) -> Text:
    """One line: `/name [args] (skill)` padded, then the help cut to fit, so rows never wrap."""
    t = Text()
    t.append(e.name, style="bold")
    if e.usage:
        t.append(f" {e.usage}", style="cyan")
    if e.kind == "skill":
        t.append(" skill", style="italic #b4a7d6")
    t.append(" " * max(1, 28 - len(t.plain)))
    room = max(10, width - len(t.plain))
    t.append(e.help if len(e.help) <= room else e.help[: room - 1] + "…", style="dim")
    return t


class CommandMenu(OptionList):
    """The list itself: shown above the prompt while the prompt holds a bare "/name"."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.entries: list[Entry] = []

    def show(self, entries: list[Entry]) -> None:
        self.entries = entries[:MAX_SHOWN]
        self.set_options([Option(_label(e), id=e.name) for e in self.entries])
        self.highlighted = 0 if self.entries else None
        self.display = bool(self.entries)

    def hide(self) -> None:
        self.display = False
        self.entries = []

    @property
    def selected(self) -> Entry | None:
        i = self.highlighted
        return self.entries[i] if i is not None and 0 <= i < len(self.entries) else None


class MenuMixin:
    """App side of the menu: opens on "/", filters on every keystroke, completes and runs."""

    def _menu(self) -> CommandMenu | None:
        found = self.query("#cmdmenu")
        return found.first() if found else None

    def menu_entries(self) -> list[Entry]:
        seen: dict[str, Entry] = {}
        for cmd in self.commands.values():
            seen.setdefault(cmd.name, Entry(cmd.name, cmd.usage, cmd.help))
        if self.agent is not None:
            try:
                for s in self.agent.skills():
                    seen.setdefault(f"/{s.name}", Entry(f"/{s.name}", "[args]", s.description, "skill"))
            except Exception:  # noqa: BLE001 - a broken skill folder never breaks the menu
                pass
        return list(seen.values())

    def menu_open(self) -> bool:
        menu = self._menu()
        return bool(menu is not None and menu.display)

    def menu_update(self, text: str) -> None:
        menu = self._menu()
        if menu is None:
            return
        if self.agent is None or not text.startswith("/") or any(c.isspace() for c in text):
            menu.hide()
            return
        if not menu.display or not getattr(self, "_menu_cache", None):
            self._menu_cache = self.menu_entries()  # gathered once per opening (skills read disk)
        menu.show(match_commands(text, self._menu_cache))

    def menu_close(self) -> None:
        menu = self._menu()
        if menu is not None:
            menu.hide()
        self._menu_cache = None

    def menu_move(self, delta: int) -> None:
        menu = self._menu()
        if menu is not None and menu.entries:
            menu.action_cursor_down() if delta > 0 else menu.action_cursor_up()

    def menu_accept(self, run: bool) -> bool:
        """Tab (run=False): complete the name. Enter (run=True): run it, or complete it when the
        command needs arguments. Returns False when there was nothing to accept."""
        menu = self._menu()
        entry = menu.selected if menu is not None else None
        if entry is None:
            return False
        from sophie_code.ui.prompt import PromptBox

        prompt = self.query_one("#prompt", PromptBox)
        self.menu_close()
        if run and not entry.needs_args:
            prompt.value = entry.name
            prompt.post_message(PromptBox.Submitted(prompt, entry.name))
        else:
            prompt.value = entry.name + (" " if entry.usage else "")
        return True
