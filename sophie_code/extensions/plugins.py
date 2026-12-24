"""Plugins: how a project adds its own subagents, tools, prompt and slash commands to SOPHIE
without SOPHIE knowing about it.

A plugin is a callable `load(ctx: PluginContext) -> Plugin | None`. Built-in plugins (BUILTIN: MCP
servers) load first; others are found two ways:

1. The `sophie_code.plugins` entry point group of any installed package, e.g. in pyproject.toml:
       [project.entry-points."sophie_code.plugins"]
       mydata = "my_package.sophie_plugin:load"
2. An explicit "module:attr" spec: `--plugin my_package.sophie_plugin:load` or SOPHIE_PLUGINS.

A plugin that fails to import or load is reported and skipped; it never stops SOPHIE starting.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, Callable

from sophie_code.config import Settings

ENTRY_POINT_GROUP = "sophie_code.plugins"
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
    # One line for the startup banner.
    banner: str = ""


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
