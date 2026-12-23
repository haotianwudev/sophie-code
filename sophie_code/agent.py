"""Assembles the deep agent: model + backend + tools + plugins + approvals -> one compiled graph.

    Settings ──► models.build_model ──► llm ─┬──────────────► create_deep_agent(...)
    plugins.load_plugins(ctx with llm) ──────┤  subagents, tools, prompt sections
    backend: CompositeBackend                │
        /          workspace (shell or files only)
        /~sophie/  SOPHIE_HOME: memory + skills
    interrupt_on: APPROVAL_TOOLS ────────────┘

The UI (tui.py) and the one-shot runner (cli.py) only ever talk to `Agent.graph`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, FilesystemBackend, LocalShellBackend
from langgraph.types import Command

from .config import Settings
from .models import build_model
from .plugins import Plugin, PluginContext, load_plugins
from .prompts import build_prompt
from .skills import Skill, discover
from .tools import DEFAULT_TOOLS, make_workspace_tools

# Tools that pause for approval in "ask" mode. exit_plan_mode pauses so the user can approve a plan.
APPROVAL_TOOLS = ("write_file", "edit_file", "execute", "exit_plan_mode")
# Refused without asking while plan mode is on; `execute` still asks, for read-only commands.
PLAN_BLOCKED = ("write_file", "edit_file")
PLAN_BLOCKED_MESSAGE = ("Plan mode is on: no edits yet. Finish researching, then present your plan "
                        "with exit_plan_mode.")
HOME_ROUTE = "/~sophie/"
MEMORY_FILES = ("AGENTS.md", "CLAUDE.md")
SKILL_DIRS = (".agents/skills", ".claude/skills")


@dataclass
class Agent:
    """Everything the UI needs: the compiled graph plus what it was built from."""

    graph: Any
    settings: Settings
    cwd: Path
    as_of: str | None
    shell: bool
    plugins: list[Plugin] = field(default_factory=list)
    plugin_errors: list[str] = field(default_factory=list)
    plugin_specs: tuple[str, ...] = ()
    llm: Any = None
    injected_llm: bool = False
    _title_llm: Any = None

    @property
    def title_llm(self):
        """The same model with thinking off, for short side calls like conversation titles."""
        if self._title_llm is None:
            self._title_llm = self.llm if self.injected_llm else build_model(self.settings.with_(think=False))
        return self._title_llm

    @property
    def subagents(self) -> list[str]:
        return [s["name"] if isinstance(s, dict) else s.name for p in self.plugins for s in p.subagents]

    def skill_sources(self) -> list[tuple[str, Path, str]]:
        return skill_sources(self.settings, self.cwd)

    def skills(self) -> list[Skill]:
        return discover(self.skill_sources())

    def usage(self) -> dict:
        return {p.name: p.usage() for p in self.plugins if p.usage}


def approve(n: int) -> Command:
    return Command(resume={"decisions": [{"type": "approve"}] * n})


def reject(n: int, message: str = "The user declined this action.") -> Command:
    return Command(resume={"decisions": [{"type": "reject", "message": message}] * n})


def skill_sources(settings: Settings, cwd: Path) -> list[tuple[str, Path, str]]:
    """(label, folder on disk, virtual folder) for every skill folder, personal first."""
    return [("personal", settings.home / "skills", f"{HOME_ROUTE}skills/")] + [
        (d, cwd / d, f"/{d}/") for d in SKILL_DIRS
    ]


def _ensure_home(settings: Settings) -> None:
    settings.home.mkdir(parents=True, exist_ok=True)
    (settings.home / "skills").mkdir(exist_ok=True)
    settings.plans_dir.mkdir(exist_ok=True)
    if not settings.memory_file.exists():
        settings.memory_file.write_text("# SOPHIE memory\n\n", encoding="utf-8")


def build_agent(
    settings: Settings | None = None,
    *,
    cwd: Path | None = None,
    as_of: str | None = None,
    checkpointer=None,
    plugin_specs: tuple[str, ...] = (),
    llm=None,
) -> Agent:
    settings = settings or Settings()
    cwd = (cwd or Path.cwd()).resolve()
    _ensure_home(settings)
    injected = llm is not None
    llm = llm if injected else build_model(settings)

    plugins, errors = load_plugins(PluginContext(settings, llm, cwd, as_of), plugin_specs)
    # Point-in-time sessions drop the shell too: a shell could read raw data past the as_of date.
    shell = not as_of and not any(p.disable_shell for p in plugins)
    workspace = (
        LocalShellBackend(root_dir=cwd, virtual_mode=True, inherit_env=True, timeout=settings.execute_timeout)
        if shell
        else FilesystemBackend(root_dir=cwd, virtual_mode=True)
    )
    backend = CompositeBackend(
        default=workspace,
        routes={HOME_ROUTE: FilesystemBackend(root_dir=settings.home, virtual_mode=True)},
    )

    extra = [p.prompt for p in plugins if p.prompt]
    if as_of:
        extra.append(f"## Point-in-time mode\nas_of={as_of}. Use only data up to that date; the shell is off.")
    prompt = build_prompt(cwd=cwd, home_route=HOME_ROUTE, shell=shell, extra_sections=extra)

    graph = create_deep_agent(
        model=llm,
        tools=[*DEFAULT_TOOLS, *make_workspace_tools(cwd, llm), *(t for p in plugins for t in p.tools)],
        system_prompt=prompt,
        subagents=[s for p in plugins for s in p.subagents],
        backend=backend,
        memory=[f"{HOME_ROUTE}AGENTS.md"] + [f"/{f}" for f in MEMORY_FILES if (cwd / f).is_file()],
        # Only pass skill folders that exist: a missing one logs an error on every turn.
        skills=[virtual for _, folder, virtual in skill_sources(settings, cwd) if folder.is_dir()],
        interrupt_on={t: True for t in APPROVAL_TOOLS if shell or t != "execute"},
        checkpointer=checkpointer,
        name="sophie",
    )
    return Agent(
        graph=graph,
        settings=settings,
        cwd=cwd,
        as_of=as_of,
        shell=shell,
        plugins=plugins,
        plugin_errors=errors,
        plugin_specs=plugin_specs,
        llm=llm,
        injected_llm=injected,
    )
