"""Plugins: how a project adds its own subagents, tools, prompt and slash commands to SOPHIE
without SOPHIE knowing about it.

A plugin is a callable `load(ctx: PluginContext) -> Plugin | None`. Built-in plugins (BUILTIN: MCP
servers) load first; others are found two ways:

1. The `sophie_code.plugins` entry point group of any installed package, e.g. in pyproject.toml:
       [project.entry-points."sophie_code.plugins"]
       mydata = "my_package.sophie_plugin:load"
2. An explicit "module:attr" spec: `--plugin my_package.sophie_plugin:load` or SOPHIE_PLUGINS.

A plugin that fails to import or load is reported and skipped; it never stops SOPHIE starting.

The plugin kit (what every plugin repo would otherwise copy): `PLUGIN_API` and `require_api` (a plugin states the
lowest kit it needs), `needs` (stay off when an optional module is missing), `list_command` (a numbered-list
slash command with a card per row). Others live where they belong: `core/files.py:atomic_write`,
`extensions/viewer.py` (`ViewerTab(shared_header=True)`, `mdRender` / `stageStrip` in `COMMON_JS`),
`quant/study.py`, `quant/walkforward.py`, `quant/engines/options.py:filter_dates` / `check_filter`.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, Callable

from sophie_code.config import Settings

ENTRY_POINT_GROUP = "sophie_code.plugins"
# The plugin kit's version: bump when a kit piece is added or changes. 1 = v0.28.0 (needs, list_command,
# require_api, atomic_write, shared viewer header + mdRender/stageStrip, walkforward, filter_dates/check_filter).
# 2 = v0.29.0 (ViewerTab.kind and .studies, the area's project bar, chartHtml, statusBadge, researchList, wikiPageHtml,
# study_rows, RunStore.open). 3 = v0.30.0 (page parts: ViewerTab.sections, kpis, tableHtml, drawParts, sectionHtml; projects/steps.py).
PLUGIN_API = 3


class PluginError(RuntimeError):
    """A plugin cannot load (an older SOPHIE, a missing piece); load_plugins reports the message."""


def require_api(version: int, plugin: str) -> None:
    """Refuse to load on a SOPHIE whose kit is older than `version`, with a message saying what to do."""
    if PLUGIN_API < version:
        raise PluginError(f"{plugin} needs SOPHIE's plugin kit {version} (this SOPHIE has {PLUGIN_API}): "
                          "update sophie-code")


def needs(*modules: str) -> bool:
    """True when every module imports (e.g. needs("duckdb") for the quant extra); a plugin returns None if not."""
    for m in modules:
        try:
            importlib.import_module(m)
        except ImportError:
            return False
    return True
# Shipped with SOPHIE and always loaded first; a loader may return None when it has nothing to add.
BUILTIN = (
    "sophie_code.extensions.mcp:load",
    "sophie_code.extensions.wiki:load",
    "sophie_code.extensions.selfwiki:load",
    "sophie_code.extensions.viewer:load",
    "sophie_code.extensions.notebooklm:load",
    "sophie_code.quant.plugin:load",
    "sophie_code.projects.plugin:load",
)


@dataclass(frozen=True)
class SlashCommand:
    """A slash command: `run(app, arg)` uses the UI app's public methods (ui/app.py). Defined here, not in
    the UI, so plugins can declare commands without importing the UI."""

    name: str
    usage: str
    help: str
    run: Callable  # (app, arg: str) -> None
    group: str = "Plugins"  # its section in /help (ui/commands.py GROUPS)
    aliases: tuple[str, ...] = ()


def list_command(name: str, usage: str, help: str, *, rows: Callable[[str], list[tuple[str, str]]],
                 card: Callable[[str], str], hint: str, empty: str = "nothing to list", default_rows: int = 15,
                 actions: dict[str, Callable] | None = None, group: str = "Project & knowledge") -> "SlashCommand":
    """A numbered-list command (DESIGN rule 12): `/name` lists `rows(arg)` (key, one-line label), the first
    `default_rows` unless an argument or `all` is given; a number (also a bare number right after the list) shows
    `card(key)` as Markdown; `actions[arg](app)` handles words like `status`. The listing is stored on the app
    under `<name>_listing`, so a number means the row that was shown."""
    attr = name.strip("/").replace("-", "_") + "_listing"

    def run(app, arg: str):
        from sophie_code.core.text import listed_item, numbered, show_list

        arg = arg.strip()
        if actions and arg in actions:
            actions[arg](app)
            return
        key = listed_item(app, attr, arg)
        if key:
            app.markdown(card(key))
            return
        found = rows("" if arg == "all" else arg)
        shown = found if arg else found[:default_rows]
        setattr(app, attr, [k for k, _ in shown])
        app.pick_command = name if shown else None
        if not shown:
            app.info(empty)
            return
        more = f" · {len(found) - len(shown)} more: {name} all" if len(found) > len(shown) else ""
        show_list(app, numbered([label for _, label in shown], hint + more))

    return SlashCommand(name, usage, help, run, group=group)


@dataclass
class PluginContext:
    settings: Settings
    llm: Any  # the session's chat model; share it so a local server never loads a second model
    cwd: Path
    as_of: str | None = None  # point-in-time date (YYYY-MM-DD) for data plugins that support it


@dataclass
class Plugin:
    name: str
    # deepagents SubAgent dicts or CompiledSubAgent objects, reached through the `task` tool.
    subagents: list = field(default_factory=list)
    tools: list = field(default_factory=list)
    # A Markdown section appended to the system prompt (when and how to use this plugin).
    prompt: str = ""
    # Tools that must ask for approval in ask and plan modes (e.g. MCP tools with side effects).
    ask_before: list = field(default_factory=list)
    # Ask SOPHIE to run without the shell, e.g. so point-in-time research cannot read raw files.
    disable_shell: bool = False
    # Extra slash commands (SlashCommand, above).
    commands: list = field(default_factory=list)
    # Token or cost counters shown by /tokens.
    usage: Callable[[], dict] | None = None
    # Short live status segment shown in the status bar (keep it fast / cached).
    status: Callable[[], str] | None = None
    # One line about the plugin: /plugins shows it (and the startup banner when there is no badge).
    banner: str = ""
    # A few words next to its name in the startup banner's plugin grid ("14 datasets", "ready").
    badge: str = ""
    # Something only the user can fix ("not signed in: /nlm login"), shown in yellow under the grid.
    attention: str = ""


def _load_spec(spec: str) -> Callable[[PluginContext], Plugin]:
    module, _, attr = spec.partition(":")
    obj = importlib.import_module(module)
    return getattr(obj, attr or "load")


def discover(settings: Settings, extra: tuple[str, ...] = ()) -> list[tuple[str, Callable]]:
    """(label, loader) pairs, entry points first, de-duplicated by target."""
    found: list[tuple[str, Callable]] = [(spec, lambda s=spec: _load_spec(s)) for spec in BUILTIN]
    seen: set[str] = set(BUILTIN)
    if settings.entry_point_plugins:
        for ep in entry_points(group=ENTRY_POINT_GROUP):
            if ep.value in seen:
                continue
            seen.add(ep.value)
            found.append((ep.name, ep.load))
    for spec in (*settings.plugins, *extra):
        if spec in seen:
            continue
        seen.add(spec)
        found.append((spec, lambda s=spec: _load_spec(s)))
    return found


def load_plugins(ctx: PluginContext, extra: tuple[str, ...] = ()) -> tuple[list[Plugin], list[str]]:
    plugins: list[Plugin] = []
    errors: list[str] = []
    for label, get_loader in discover(ctx.settings, extra):
        try:
            plugin = get_loader()(ctx)
        except Exception as exc:  # noqa: BLE001 - one bad plugin must not stop the agent
            errors.append(f"plugin {label}: {type(exc).__name__}: {exc}")
            continue
        if plugin is not None:
            plugins.append(plugin)
    return plugins, errors
