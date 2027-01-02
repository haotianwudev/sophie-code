"""Assembles the deep agent: model + backend + tools + plugins + approvals -> one compiled graph.

    Settings ──► models.build_model ──► llm ─┬──────────────► create_deep_agent(...)
    plugins.load_plugins(ctx with llm) ──────┤  subagents, tools, prompt sections
    backend: CompositeBackend                │
        /          workspace (shell or files only)
        /~sophie/  SOPHIE_HOME: memory + skills
    interrupt_on: APPROVAL_TOOLS, ask_user ──┘

`core/paths.py:HostPathMiddleware` turns a host path a model hands to a file tool back into its virtual path.

The UI (ui/app.py) and the one-shot runner (cli.py) only ever talk to `Agent.graph`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend
from langgraph.types import Command

from sophie_code.config import Settings, ensure_home_dirs
from sophie_code.core.ask import ASK, pauses
from sophie_code.core.backends import PlainFilesystemBackend, PlainShellBackend
from sophie_code.core.errors import Reporter, fault_tolerance
from sophie_code.core.midturn import Inbox, InboxMiddleware
from sophie_code.core.paths import HostPathMiddleware
from sophie_code.core.progress import TodoNotes
from sophie_code.models import build_model
from sophie_code.extensions.plugins import Plugin, PluginContext, left_out_prompt, load_plugins
from sophie_code.core.prompts import build_prompt
from sophie_code.extensions.skills import Skill, discover
from sophie_code.tools.code import code_prompt
from sophie_code.tools import DEFAULT_TOOLS, ask_user, make_workspace_tools

# Tools that pause for approval in "ask" mode. exit_plan_mode pauses so the user can approve a plan;
# the config writes (tools/config.py) change SOPHIE's own settings.
CONFIG_WRITES = ("config_set", "mcp_add_server", "mcp_remove_server")
APPROVAL_TOOLS = (
    "write_file", "edit_file", "execute", "open_terminal", "command_run",
    "exit_plan_mode", "handoff_to_new_session", *CONFIG_WRITES,
)
# Refused without asking while plan mode is on; `execute` still asks, for read-only commands.
PLAN_BLOCKED = ("write_file", "edit_file", "command_run", *CONFIG_WRITES)
PLAN_BLOCKED_MESSAGE = ("Plan mode is on: no edits yet. Finish researching, then present your plan "
                        "with exit_plan_mode.")
HOME_ROUTE = "/~sophie/"
# SOPHIE_SKILL_DIRS folders appear to the agent's file tools as /~skills/<label>/ (or /~skills/<n>/ unlabelled).
EXTRA_SKILLS_ROUTE = "/~skills/"
MEMORY_FILES = ("AGENTS.md", "CLAUDE.md")
SKILL_DIRS = (".agents/skills", ".claude/skills", ".agent/skills")   # .agent/skills: Antigravity's workspace skills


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
    reporter: Any = None
    inbox: Inbox = field(default_factory=Inbox)
    _helper: Any = None

    @property
    def helper(self):
        """The helper model for side calls (models/helper.py), resolved on first use."""
        if self._helper is None:
            from sophie_code.models.helper import resolve_helper

            self._helper = resolve_helper(self.settings, self.llm, self.injected_llm)
        return self._helper

    def helper_chars(self, cap: int) -> int:
        """How much conversation text (characters) to send the helper: half its window, at most cap."""
        from sophie_code.models.helper import char_budget

        return char_budget(self.helper.window, cap)

    @property
    def title_llm(self):
        """The model for short side calls (titles, auto-save, /btw): the helper, with its fallback."""
        return self.helper.llm

    @property
    def subagents(self) -> list[str]:
        return [s["name"] if isinstance(s, dict) else s.name for p in self.plugins for s in p.subagents]

    def skill_sources(self) -> list[tuple[str, Path, str]]:
        return skill_sources(self.settings, self.cwd)

    def skills(self) -> list[Skill]:
        return discover(self.skill_sources())

    @property
    def context_window(self) -> int | None:
        """The model's input window in tokens: num_ctx for local models (models/registry.py declares it
        as max_input_tokens), LangChain's model profile for hosted ones, None when unknown."""
        profile = getattr(self.llm, "profile", None) or {}
        window = profile.get("max_input_tokens") if isinstance(profile, dict) else None
        return int(window) if window else None

    def usage(self) -> dict:
        return {p.name: p.usage() for p in self.plugins if p.usage}


def approve(n: int) -> Command:
    return Command(resume={"decisions": [{"type": "approve"}] * n})


def reject(n: int, message: str = "The user declined this action.") -> Command:
    return Command(resume={"decisions": [{"type": "reject", "message": message}] * n})


def _same(folder: Path) -> str:
    try:
        return str(folder.resolve()).lower()
    except OSError:
        return str(folder).lower()


def skill_sources(settings: Settings, cwd: Path) -> list[tuple[str, Path, str]]:
    """(label, folder on disk, virtual folder) for every skill folder, in priority order: the open
    project's, personal, SOPHIE_SKILL_DIRS (Claude Code's and Antigravity's by default), then the workspace's."""
    project = getattr(settings, "project", None)
    first = ([("project", settings.home / "projects" / project / "skills", f"{HOME_ROUTE}projects/{project}/skills/")]
             if project else [])
    extra, seen = [], set()
    for i, entry in enumerate(getattr(settings, "skill_dirs", ()) or ()):
        label, sep, folder = entry.partition("=")
        if not sep:   # a bare folder
            label, folder = "extra", entry
        label, folder = label.strip() or "extra", Path(folder.strip()).expanduser()
        if _same(folder) in seen:   # the same folder named twice
            continue
        seen.add(_same(folder))
        extra.append((label, folder, f"{EXTRA_SKILLS_ROUTE}{label if sep else i}/"))
    return first + [("personal", settings.home / "skills", f"{HOME_ROUTE}skills/")] + extra + [
        (d, cwd / d, f"/{d}/") for d in SKILL_DIRS
    ]


def _with_host_paths(spec, host_paths) -> Any:
    """A declarative subagent spec with the host-path fix in its own middleware list (a subagent is a
    graph of its own and inherits none of the session's). A compiled subagent is left as it is."""
    if not isinstance(spec, dict):
        return spec
    return {**spec, "middleware": [host_paths, *(spec.get("middleware") or ())]}


def _is_local(settings: Settings) -> bool:
    """Whether the model runs on this machine (then config_get may show keys in full)."""
    from sophie_code.models import resolve

    provider = resolve(settings.provider)
    return bool(provider and provider.local)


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
    ensure_home_dirs(settings.home)
    injected = llm is not None
    llm = llm if injected else build_model(settings)

    plugins, errors = load_plugins(PluginContext(settings, llm, cwd, as_of), plugin_specs)
    # Point-in-time sessions drop the shell too: a shell could read raw data past the as_of date.
    shell = not as_of and not any(p.disable_shell for p in plugins)
    workspace = (
        PlainShellBackend(root_dir=cwd, virtual_mode=True, inherit_env=True, timeout=settings.execute_timeout)
        if shell
        else PlainFilesystemBackend(root_dir=cwd, virtual_mode=True)
    )
    backend = CompositeBackend(
        default=workspace,
        routes={HOME_ROUTE: PlainFilesystemBackend(root_dir=settings.home, virtual_mode=True),
                **{virtual: PlainFilesystemBackend(root_dir=folder, virtual_mode=True)
                   for label, folder, virtual in skill_sources(settings, cwd)
                   if virtual.startswith(EXTRA_SKILLS_ROUTE) and folder.is_dir()}},
    )
    # A host path handed to a file tool (the mapping the shell section spells out) is turned back into
    # its virtual path there, so deepagents' backend never refuses it as outside its root.
    host_roots = [(cwd, "/"), (settings.home, HOME_ROUTE),
                  *[(folder, virtual) for _, folder, virtual in skill_sources(settings, cwd)
                    if virtual.startswith(EXTRA_SKILLS_ROUTE) and folder.is_dir()]]

    extra = [x for x in (*(p.prompt for p in plugins), left_out_prompt(plugins)) if x]
    if own := code_prompt(cwd):
        extra.append(own)
    if as_of:
        extra.append(f"## Point-in-time mode\nas_of={as_of}. Use only data up to that date; the shell is off.")
    prompt = build_prompt(cwd=cwd, home_route=HOME_ROUTE, shell=shell, extra_sections=extra)

    reporter = Reporter(settings, cwd)
    inbox = Inbox()
    helper, summary = None, []
    if not injected and not _is_local(settings):  # a hosted main model: summaries go to the helper
        from sophie_code.models.helper import resolve_helper

        helper = resolve_helper(settings, llm)
        summary = helper_summarization(llm, helper, backend)
    asks = [ask_user] if checkpointer is not None else []   # a pause is kept in the checkpointer
    # A subagent is its own graph and gets none of this session's middleware: give it the path fix itself.
    host_paths = HostPathMiddleware(host_roots)
    subagents = [_with_host_paths(s, host_paths) for p in plugins for s in p.subagents]
    graph = create_deep_agent(
        model=llm,
        middleware=[TodoNotes(), InboxMiddleware(inbox), host_paths,
                    *fault_tolerance(reporter), *summary],
        tools=[*DEFAULT_TOOLS, *asks, *make_workspace_tools(cwd, llm, settings, _is_local(settings)),
               *(t for p in plugins for t in p.tools)],
        system_prompt=prompt,
        subagents=subagents,
        backend=backend,
        memory=[f"{HOME_ROUTE}AGENTS.md"] + [f"/{f}" for f in MEMORY_FILES if (cwd / f).is_file()],
        # Only pass skill folders that exist: a missing one logs an error on every turn.
        skills=[virtual for _, folder, virtual in skill_sources(settings, cwd) if folder.is_dir()],
        interrupt_on={**{t: True for t in (*APPROVAL_TOOLS, *(n for p in plugins for n in p.ask_before))
                         if shell or t != "execute"},
                      **({ASK: {"allowed_decisions": ["respond"], "when": pauses}} if asks else {})},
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
        reporter=reporter,
        inbox=inbox,
        _helper=helper,
    )


def helper_summarization(llm, helper, backend) -> list:
    """deepagents' SummarizationMiddleware with the summary written by a separate helper model. It
    replaces the default by name. The main model's window still decides when to summarise and how
    much recent history to keep; only the older part sent for summary is trimmed to fit the helper
    (the rest is offloaded to /conversation_history/ as usual and named in the summary)."""
    if not helper.separate:
        return []
    from deepagents.middleware.summarization import DEEPAGENTS_DEFAULT_SUMMARY_PROMPT, create_summarization_middleware

    from sophie_code.models.helper import make_summarizer

    trim = int(helper.window * 0.6) if helper.window else 20_000
    return [create_summarization_middleware(llm, backend, trim_tokens_to_summarize=trim,
                                            summarizer=make_summarizer(helper, DEEPAGENTS_DEFAULT_SUMMARY_PROMPT))]
