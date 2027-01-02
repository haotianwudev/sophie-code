"""Slash commands, as a registry. Each command is a function `(app, arg) -> None` that uses the
app's small public API (info, markdown, submit, new_thread, resume, rebuild, toggle_mode).

Add one with:

    @command("/name", "<args>", "what it does")
    def _name(app, arg): ...

Plugins add theirs through Plugin.commands (a list of SlashCommand).
"""

from __future__ import annotations


from sophie_code.core import titles
from sophie_code.core.text import clip, listed_item, numbered, show_list  # noqa: F401 - listed_item/show_list: plugins import them from here
from sophie_code.extensions.plugins import SlashCommand
from sophie_code.core.messages import copy_of, transcript
from sophie_code.extensions.skills import body, run_prompt
from sophie_code.core.threads import recent_threads


COMMANDS: dict[str, SlashCommand] = {}


def command(name: str, usage: str = "", help: str = "", aliases: tuple[str, ...] = (), group: str = "Plugins"):
    def deco(fn):
        cmd = SlashCommand(name, usage, help, fn, group, aliases)
        for n in (name, *aliases):
            COMMANDS[n] = cmd
        return fn

    return deco


# /help's sections, in order. A command names its group in @command(group=…) or SlashCommand(group=…);
# anything else (e.g. a plugin's) lands under "Plugins".
GROUPS = ("Conversation", "Modes & planning", "Model & settings", "Project & knowledge", "Extensions",
          "Session", "Plugins")

TYPING = (
    ("`/`", "open the command menu: ↑ ↓ move · Tab completes · Enter runs · Esc closes"),
    ("`/<skill-name> [args]`", "run a skill (see `/skills`)"),
    ("`@path`", "attach a file: code, PDF, Excel, Parquet, SQLite, images"),
    ("`!<cmd>`", "run a shell command yourself, no model involved"),
    ("Enter while I work", "queue a message: it reaches me at my next step"),
)

KEYS = (
    ("Send", "Enter sends · Shift+Enter, Ctrl+J or `\\` then Enter for a new line · ↑ ↓ the prompts you sent before"),
    ("Stop", "Esc or Ctrl+C interrupts · Esc on an approval says no · Ctrl+D quits"),
    ("Approve", "y yes · n no · a yes, and auto-approve from now on"),
    ("Modes", "Shift+Tab cycles ask → auto → plan"),
    ("View", "Ctrl+R fold/unfold thinking · Ctrl+O last tool output · Ctrl+T subagent steps"),
    ("Copy & paste", "select with the mouse to copy, also in the prompt · double-click copies a whole message or code block · "
                     "right-click or Ctrl+V pastes · Ctrl+A selects the whole prompt · `/copy` copies my last answer"),
)


def _line(cmd: SlashCommand) -> str:
    return f"- `{cmd.name}{(' ' + cmd.usage) if cmd.usage else ''}` — {cmd.help}"


def help_markdown(commands: dict[str, SlashCommand]) -> str:
    """Commands grouped by what they are for, then typing shortcuts, then keys."""
    unique = {cmd.name: cmd for cmd in commands.values()}  # aliases point at the same command
    by_group: dict[str, list[SlashCommand]] = {}
    for cmd in sorted(unique.values(), key=lambda c: c.name):
        by_group.setdefault(cmd.group if cmd.group in GROUPS else "Plugins", []).append(cmd)
    lines = []
    for group in GROUPS:
        if by_group.get(group):
            lines += [f"**{group}**", *(_line(c) for c in by_group[group]), ""]
    lines += ["**Typing**", *(f"- {k} — {v}" for k, v in TYPING), ""]
    lines += ["**Keys**", *(f"- {k}: {v}" for k, v in KEYS), ""]
    lines.append("`/help <command>` shows one command in detail.")
    return "\n".join(lines)


def help_detail(commands: dict[str, SlashCommand], name: str) -> str:
    """`/help plan`: one command's usage, group and aliases; near matches when the name is unknown."""
    key = name if name.startswith("/") else f"/{name}"
    cmd = commands.get(key)
    if cmd is None:
        from sophie_code.ui.command_menu import Entry, match_commands

        entries = [Entry(c.name, c.usage, c.help) for c in {c.name: c for c in commands.values()}.values()]
        near = [e.name for e in match_commands(key, entries)][:5]
        return f"no command `{key}`" + (f" — did you mean {', '.join(f'`{n}`' for n in near)}?" if near else "")
    lines = [f"**`{cmd.name}{(' ' + cmd.usage) if cmd.usage else ''}`** · {cmd.group}", "", cmd.help]
    if cmd.usage:
        lines += ["", "`[x]` is optional, `<x>` is required, `a|b` is one of them."]
    if cmd.aliases:
        lines += ["", "also: " + ", ".join(f"`{a}`" for a in cmd.aliases)]
    return "\n".join(lines)


INIT_PROMPT = """Explore this project and write (or improve) an `AGENTS.md` at its root for future coding agents: what the project is, how it is laid out, how to install, build, test and run it (exact commands), and conventions you can see in the code. Keep it short and factual; verify commands exist before listing them."""


@command("/help", "[command]", "this list, or one command in detail", group="Session")
def _help(app, arg):
    app.markdown(help_detail(app.commands, arg) if arg else help_markdown(app.commands))


@command("/clear", "", "start a new thread", group="Conversation")
def _clear(app, arg):
    app.new_thread()


@command("/resume", "[n|id]", "list recent conversations (numbered), or resume one", aliases=("/threads",), group="Conversation")
def _resume(app, arg):
    if arg:  # a number means what the last /resume list showed, even if a new conversation came first since
        app.resume(listed_item(app, "resume_listing", arg, lambda: recent_threads(app.checkpointer)) or arg)
        return
    ids = recent_threads(app.checkpointer)
    app.resume_listing = ids

    def listing() -> str:  # reads up to 15 histories: off the UI thread
        rows = []
        for tid in ids:
            msgs = app.history(tid)
            named = titles.get(app.checkpointer, tid)
            first_msg = next((m for m in msgs if m.type == "human"), None)
            first = transcript([first_msg], 200) if first_msg is not None else ""
            label = clip(named[0] if named else (first.removeprefix("User: ") or "(empty)"), 60)
            mark = "  ◀ open" if tid == getattr(app, "thread_id", None) else ""
            rows.append(f"{label}{mark} · {titles.user_turns(msgs)} turns · {tid}")
        return numbered(rows, "type a number (or /resume <n>) to resume one") if ids else ""

    def show(text: str) -> None:
        if not ids:
            app.info("no conversations yet")
            return
        app.pick_command = "/resume"
        show_list(app, text)

    app.background(listing, show)


@command("/btw", "<question>", "side question answered from the conversation, without interrupting", group="Conversation")
def _btw(app, arg):
    if not arg:
        app.info("/btw <question> — e.g. /btw which file are you editing?")
        return
    app.btw(arg)


COPY = {"": "answer yet", "code": "code block in the last answer", "me": "message of yours yet", "all": "conversation yet"}


@command("/copy", "[code|me|all]", "copy my last answer as Markdown; or its code, your last message, the whole conversation",
         group="Conversation")
def _copy(app, arg):
    what = arg.strip().lower()
    if what not in COPY:
        app.info("/copy · /copy code · /copy me · /copy all", "error")
        return
    text = copy_of(app.history(app.thread_id), what)
    if not text:
        app.info(f"nothing to copy: no {COPY[what]}")
        return
    app.copy(text)
    app.info(f"copied to the clipboard: {len(text):,} characters")


@command("/rename", "[title]", "name this conversation; with no title, summarise it now", group="Conversation")
def _rename(app, arg):
    if arg:
        app.rename(arg.strip()[:80])
    else:
        app.info("summarising the conversation…")
        app.retitle(force=True)


@command("/reload", "", "rebuild SOPHIE from her settings (.env, mcp.json, wiki) without restarting", group="Model & settings")
def _reload(app, arg):
    app.reload()


@command("/upgrade", "[branch]", "get SOPHIE's newest code (main, or the branch you name) and restart on it, back in this conversation",
         group="Session")
def _update(app, arg):
    app.update_now(arg)


@command("/restart", "", "restart SOPHIE on the code on disk, back in this conversation", group="Session")
def _restart(app, arg):
    app.restart_now()


def tell(app, note: str) -> None:
    """Leave the model a note about what a command did (ui/app.py tell_model); test fakes may lack it."""
    if hasattr(app, "tell_model"):
        app.tell_model(note)


def _tokens_short(n: int | None) -> str:
    if not n:
        return "?"
    return f"{n / 1_000_000:.1f}".removesuffix(".0") + "M" if n >= 1_000_000 else f"{round(n / 1000)}k"


@command("/terminal", "[command]", "open a new terminal window here, optionally running a command (e.g. a sign-in)",
         aliases=("/term",), group="Project & knowledge")
def _terminal(app, arg):
    from sophie_code.tools.terminal import open_window

    cwd = app.agent.cwd
    try:
        where = open_window(arg.strip(), cwd)
    except OSError as exc:
        app.info(f"could not open a terminal: {exc}", "error")
        return
    app.info(f"opened {where} in {cwd}" + (f" running `{arg.strip()}`" if arg.strip() else ""))
    tell(app, f"/terminal: the user opened {where} in {cwd}"
              + (f" running `{arg.strip()}` (interactive; they complete it there). When they say it is done, "
                 "check the result (e.g. nlm_status after `notebooklm login`)." if arg.strip() else "."))


@command("/model", "[n | all | name [provider]]",
         "numbered list of models: local, free and a few major paid ones; switch by number or name",
         group="Model & settings")
def _model(app, arg):
    s = app.agent.settings
    arg = arg.strip()
    if arg.isdigit():
        listed = getattr(app, "model_listing", None)
        if not listed:
            app.info("list the models first: /model", "error")
            return
        picked = listed_item(app, "model_listing", arg)
        if picked is None:
            app.info(f"no model {arg}: /model lists 1–{len(listed)}", "error")
            return
        provider, model = picked
        app.rebuild(model=model, provider=provider)
        return
    if arg and arg.lower() != "all":
        name, _, provider = arg.partition(" ")
        app.rebuild(model=name, provider=provider.strip() or None)
        return

    def listing():  # probes the local server and reads catalogs: off the UI thread
        from sophie_code.models import catalog
        from sophie_code.models.registry import resolve

        a = app.agent
        choices = catalog.available(s, everything=arg.lower() == "all")
        h = a.helper
        current = (resolve(s.provider).name if resolve(s.provider) else s.provider, s.model)
        return choices, current, a.context_window, h, catalog.credits_line(s)

    def show(result) -> None:
        choices, current, window, h, credits = result
        app.model_listing = [(c.provider, c.model) for c in choices]
        app.pick_command = "/model"
        rows = []
        for c in choices:
            price = "free*" if c.limited else {"local": "local, free", "": "?"}.get(c.price, c.price)
            mark = "  ◀ in use" if (c.provider, c.model) == current else ""
            rows.append(f"{c.model} · {c.provider} · {_tokens_short(c.window)} · {price}{mark}")
        show_list(app, numbered(rows, (f"{credits}\n" if credits else "") + f"helper: {h.label} · type a number to switch · "
                                + ("* = refused outside the OpenCode app" if any(c.limited for c in choices)
                                   else "/model all for more")))

    app.background(listing, show)


@command("/think", "[on|off|low|high|max]", "show or switch the model's thinking, and how hard DeepSeek thinks", group="Model & settings")
def _think(app, arg):
    from sophie_code.models.providers import efforts_of, thinking_label

    s = app.agent.settings
    arg, levels = arg.strip().lower(), efforts_of(s)
    if arg in levels:
        app.rebuild(think=True, effort=arg)
    elif arg in ("on", "off"):
        app.rebuild(think=arg == "on")
    else:
        app.info(f"thinking: {thinking_label(s)}  (/think {'|'.join(('on', 'off', *levels))})"
                 + ("" if levels else f" · {s.model} has no levels SOPHIE can set"))


@command("/mode", "", "cycle modes: ask / auto / plan (same as Shift+Tab)", group="Modes & planning")
def _mode(app, arg):
    app.toggle_mode()


@command("/plan", "[task]", "plan mode: research read-only, then approve a plan before any edit", group="Modes & planning")
def _plan(app, arg):
    if not arg:
        app.set_mode("ask" if app.mode == "plan" else "plan")
        app.info("plan mode on — read-only until you approve a plan" if app.mode == "plan" else "plan mode off")
        return
    app.set_mode("plan")
    app.submit(arg)


@command("/handoff", "[task]",
         "plan a new task (or wrap up the current one) and start a fresh session to keep context light",
         aliases=("/fresh",), group="Modes & planning")
def _handoff(app, arg):
    from sophie_code.tools.plan import HANDOFF_CURRENT_TASK, HANDOFF_NEW_TASK

    task = arg.strip()
    if task:
        app.submit(HANDOFF_NEW_TASK.format(task=task), shown=f"/handoff {task}")
    else:
        app.submit(HANDOFF_CURRENT_TASK, shown="/handoff")


@command("/init", "", "write an AGENTS.md for this project", group="Project & knowledge")
def _init(app, arg):
    app.submit(INIT_PROMPT, shown="/init")


@command("/remember", "[text]", "add to long-term memory", group="Project & knowledge")
def _remember(app, arg):
    mem = app.agent.settings.memory_file
    if arg:
        with open(mem, "a", encoding="utf-8") as f:
            f.write(f"- {arg}\n")
        app.info(f"remembered → {mem}")
    else:
        app.submit("Save what you learned in this conversation that will matter in future sessions to your memory file.", shown="/remember")


@command("/skills", "[n|name]", "list skills (numbered), or show one; run one with `/<skill-name> [args]`", group="Project & knowledge")
def _skills(app, arg):
    skills = app.agent.skills()
    if arg:
        name = listed_item(app, "skills_listing", arg, lambda: [s.name for s in by_folder(app.agent, skills)]) or arg.lstrip("/")
        skill = next((s for s in skills if s.name == name), None)
        if skill is None:
            app.info(f"no skill named {arg} — /skills to list", "error")
        else:
            app.info(f"{skill.name} · {skill.source} · {skill.path}\n{skill.description}")
            app.code(body(skill), "markdown")
        return
    if not skills:
        app.markdown("_no skills yet_ — add a folder with a `SKILL.md` to `~/sophie-code-cache/skills/`, "
                     "to `~/.claude/skills/` (Claude Code) or `~/.gemini/config/skills/` (Antigravity), "
                     "or to the project's `.agents/skills/`, `.claude/skills/` or `.agent/skills/`")
        return
    skills = by_folder(app.agent, skills)   # numbered folder by folder, as listed
    app.skills_listing = [s.name for s in skills]
    app.pick_command = "/skills"
    show_list(app, skills_text(app.agent, skills))


SOURCE_NAMES = {"project": "open project", "personal": "SOPHIE (personal)", "extra": "SOPHIE_SKILL_DIRS",
                "claude": "Claude Code", "antigravity": "Antigravity", ".agents/skills": "this folder",
                ".claude/skills": "this folder (Claude)", ".agent/skills": "this folder (Antigravity)"}


def _short_path(folder, cwd=None) -> str:
    """A skill folder as the user knows it: ./… inside the workspace, ~/… under the home folder."""
    from pathlib import Path

    folder = Path(folder)
    for base, prefix in ((cwd, "./"), (Path.home(), "~/")):
        try:
            return prefix + folder.resolve().relative_to(Path(base).resolve()).as_posix()
        except (TypeError, ValueError, OSError):
            continue
    return folder.as_posix()


def _sources(agent) -> list:
    return agent.skill_sources() if hasattr(agent, "skill_sources") else []


def by_folder(agent, skills) -> list:
    """Skills in folder priority order (core/agent.py skill_sources), then by name."""
    order = {lbl: i for i, (lbl, _, _) in enumerate(_sources(agent))}
    return sorted(skills, key=lambda sk: (order.get(sk.source, len(order)), sk.name))


def skills_text(agent, skills) -> str:
    """/skills: the skill folders (where each skill comes from), then `skills` (already by_folder) numbered."""
    sources = _sources(agent)
    counts = {}
    for sk in skills:
        counts[sk.source] = counts.get(sk.source, 0) + 1
    cwd = getattr(agent, "cwd", None)
    folders = [(SOURCE_NAMES.get(lbl, lbl), _short_path(folder, cwd),
                (f"{counts.get(lbl, 0)} skill" + ("" if counts.get(lbl, 0) == 1 else "s")) if folder.is_dir() else "none")
               for lbl, folder, _ in sources]
    w1, w2 = (max((len(f[i]) for f in folders), default=0) for i in (0, 1))
    head = ["Skill folders (an earlier one wins a name):"] + [f"  {a:<{w1}}  {b:<{w2}}  {c}" for a, b, c in folders]
    rows = [f"/{sk.name} · {SOURCE_NAMES.get(sk.source, sk.source)} — {clip(sk.description, 70)}" for sk in skills]
    return "\n".join(head) + "\n" + numbered(rows, "type a number (or /skills <n|name>) to read one · /<name> [args] runs it")


def run_skill(app, name: str, arg: str) -> bool:
    """`/<skill-name> [args]`: True if `name` was a skill and the agent was asked to follow it."""
    skill = next((s for s in app.agent.skills() if s.name == name), None)
    if skill is None:
        return False
    app.submit(run_prompt(skill, arg), shown=f"/{name} {arg}".rstrip())
    return True


@command("/agents", "", "list subagents", group="Extensions")
def _agents(app, arg):
    names = ["general-purpose (built in)", *app.agent.subagents]
    app.markdown("\n".join(f"- `{n}`" for n in names))


@command("/plugins", "", "list loaded plugins and load errors", group="Extensions")
def _plugins(app, arg):
    a = app.agent
    cell = lambda s: str(s).replace("|", "/").replace("\n", " ")  # noqa: E731
    rows = [f"| **{p.name}** | {cell(p.attention and '⚠ ' + p.attention or p.banner or p.badge or '')} | "
            f"{len(p.tools)} | {len(p.commands)} | {len(p.subagents)} |" for p in a.plugins]
    table = ("| plugin | status | tools | commands | subagents |\n|---|---|--:|--:|--:|\n" + "\n".join(rows)) if rows else ""
    errors = "\n".join(f"- ✗ {e}" for e in a.plugin_errors)
    app.markdown("\n\n".join(x for x in (table, errors) if x) or "_no plugins_")


@command("/mcp", "[tools|server]", "MCP servers, their tools and errors", group="Extensions")
def _mcp(app, arg):
    # Replaced by the MCP plugin's own /mcp when servers are configured (see mcp.py).
    app.markdown("_no MCP servers configured_ — add them to `~/sophie-code-cache/mcp.json` or the "
                 "project's `.mcp.json`, in Claude Code's format (see the manual)")


@command("/wiki", "[lint|index|log|search <q>|links <path>]", "LLM Wiki status, lint, index, search and links", group="Project & knowledge")
def _wiki(app, arg):
    # Replaced by the wiki plugin's own /wiki when a wiki root is detected (see wiki.py).
    app.markdown("_no LLM Wiki active_ — open a folder with `wiki/` plus `index.md`, `raw/`, or `log.md`, "
                 "or set `SOPHIE_WIKI_DIR` in `~/sophie-code-cache/.env`")


@command("/remote", "[on|off|status]", "attach Telegram to this live session (the first window to ask gets it)", group="Extensions")
def _remote(app, arg):
    app.toggle_remote(arg)


@command("/viewer", "[wiki|sql [path]|runs [id]|<plugin tab>|port|off]", "local web viewer: Wiki, SQLite, backtest runs, plugin tabs (read-only)", aliases=("/view",), group="Project & knowledge")
def _viewer(app, arg):
    from pathlib import Path

    from sophie_code.extensions import viewer
    from sophie_code.extensions.wiki import WikiStore, resolve_wiki_root

    a = app.agent
    parts = arg.split(None, 1)
    sub = parts[0].lower() if parts else ""
    rest = parts[1].strip() if len(parts) > 1 else ""

    if sub in ("off", "stop", "close"):
        app.info("viewer stopped" if viewer.stop_viewer(a.cwd) else "viewer is not running")
        return

    route = ""
    port = 0
    db_path: Path | None = None
    if sub == "wiki":
        route = "/"
    elif sub == "runs":
        route = "/runs" + (f"?id={rest}" if rest.isalnum() else "")
    elif sub in ("sql", "sqlite"):
        route = "/sqlite"
        if rest:
            p = Path(rest).expanduser()
            db_path = p if p.is_absolute() else (a.cwd / p)
    elif sub.isdigit() and 1 <= int(sub) <= 65535:
        port = int(sub)
    elif sub and (tab := next((t for t in viewer.viewer_tabs(a.settings.home)
                               if sub in (t.name.lower(), t.path.strip("/").lower())), None)):
        route = tab.path + (f"?{rest}" if rest else "")  # a plugin tab: /viewer factors, /viewer options id=...
    elif sub:
        # Allow passing a .sqlite/.db file path directly: /viewer path/to/file.sqlite
        p = Path(arg.strip().strip("\"'")).expanduser()
        cand = p if p.is_absolute() else (a.cwd / p)
        if cand.is_file():
            route = "/sqlite"
            db_path = cand
        else:
            tabs = " | ".join(t.name.lower() for t in viewer.viewer_tabs(a.settings.home))
            app.info("usage: /viewer [wiki | sql [path] | runs [id]" + (f" | {tabs}" if tabs else "") + " | port | off]")
            return

    wiki_root = resolve_wiki_root(a.settings.wiki_dir, a.cwd)
    store = WikiStore(wiki_root) if wiki_root is not None else None
    try:
        server, reused, url = viewer.start_viewer(
            home=a.settings.home, cwd=a.cwd, store=store, port=port,
            open_browser=True, route=route, db_path=db_path,
        )
    except OSError as exc:
        app.info(f"could not start viewer: {exc}")
        return
    label = "reusing" if reused else "started"
    tabs = ", ".join(["Wiki", "Data", "Runs", "Projects"] + [t.name for t in server.tabs])
    tell(app, f"/viewer: the user opened SOPHIE's local viewer at {url} ({tabs} tabs); viewer_sql shows a query there."
              + (f" Plugin tabs that failed to load: {'; '.join(viewer.TAB_ERRORS)}." if viewer.TAB_ERRORS else ""))
    if viewer.TAB_ERRORS:
        app.info("viewer tabs that failed to load: " + "; ".join(viewer.TAB_ERRORS))
    app.markdown(
        f"**SOPHIE Viewer {label}:** [{url}]({url})\n"
        f"- Wiki: [{server.url}/]({server.url}/) · SQLite: [{server.url}/sqlite]({server.url}/sqlite)"
        + (f" · Runs: [{server.url}/runs]({server.url}/runs)" if server.has_runs else "") + "\n"
        "- `/viewer off` to close it"
    )


SAVE_PROGRESS = ("Save this project's progress now with project_progress: a one-line summary of where the work "
                 "stands, what was done in this conversation, decisions and gotchas in notes, and concrete next "
                 "steps for the next session.")


def _pick_project(app, store, arg: str):
    """A project by its number in the last /project list (or the current order), else by name."""
    slug = listed_item(app, "project_listing", arg, lambda: [p.slug for p in views_listed(store)])
    return store.get(slug) if slug else store.find(arg)


def views_listed(store):
    from sophie_code.projects import views

    return views.listed(store)[0]


@command("/project", "[n | name | list [all] | status | check | off | resume | save | bundle | viewer | tools [name…|all|auto] | archive [n|name] | delete <n|name> [yes]]",
         "projects: list them (numbered), open or create one, delete one, leave, save progress",
         group="Project & knowledge")
def _project(app, arg):
    from sophie_code.projects import views
    from sophie_code.projects.store import ProjectError, ProjectStore

    a = app.agent
    store = ProjectStore(a.settings.home)
    active = getattr(a.settings, "project", None)
    sub = arg.strip()
    first, _, rest = sub.partition(" ")
    key, rest = first.lower(), rest.strip()
    if key in ("", "list"):
        projects, hidden = views.listed(store, archived=rest.lower() == "all")
        app.project_listing = [p.slug for p in projects]  # what the numbers mean in the next command
        app.pick_command = "/project" if projects else None
        text = views.list_text(store, active, projects=projects, hidden=hidden)
        show_list(app, text) if projects else app.markdown(text)
    elif key == "status" and not rest:
        p = store.get(active) if active else None
        if p is None:
            app.info("no project is open: /project lists them")
            return
        app.markdown(views.card_markdown(store, p, app.checkpointer).replace(" opened ·", " ·", 1))
    elif key == "check" and not rest:
        from sophie_code.projects import check

        app.markdown(check.text(check.check_home(a.settings, a.cwd)))
    elif key == "tools":
        _project_tools(app, store, store.get(active) if active else None, rest.lower().replace(",", " ").split())
    elif key in ("off", "close", "leave") and not rest:
        if not active:
            app.info("no project is open")
            return
        app.leave_project(then=lambda: app.info(f"left project {active}"))
    elif key == "save" and not rest:
        if not active:
            app.info("open a project first: /project <name>")
            return
        app.submit(SAVE_PROGRESS, shown="/project save")
    elif key == "bundle" and not rest:
        if not active:
            app.info("open a project first: /project <name>")
            return
        from sophie_code.projects.bundle import build_bundle, notebooklm_next

        def done(result) -> None:
            path, stats = result
            has_nlm = any(p.name == "notebooklm" for p in getattr(a, "plugins", []))
            tell(app, f"/project bundle compiled the research bundle `{path}` ({stats['runs']} runs, "
                      f"{stats['skills']} skills, {stats['progress_entries']} progress entries, {stats['bytes']:,} "
                      f"bytes). {notebooklm_next(str(path), has_nlm)}")
            app.markdown(
                f"**Research bundle built:** `{path}` "
                f"({stats['runs']} runs, {stats['skills']} skills, {stats['progress_entries']} progress entries, "
                f"{stats['bytes']:,} bytes)\n"
                "- Made for NotebookLM: say \"put it in NotebookLM and summarize it\" and SOPHIE adds it as a "
                "source and brings back NotebookLM's summary."
            )

        app.info("compiling the research bundle…")
        app.background(lambda: build_bundle(a.settings.home, active), done)  # reads run files: off the UI thread
    elif key == "resume" and not rest:
        p = store.get(active) if active else None
        if not p or not p.threads:
            app.info("no earlier conversation in this project" if p else "open a project first: /project <name>")
            return
        app.resume(p.threads[-1]["id"])
    elif key in ("viewer", "view") and not rest:
        from sophie_code.extensions import viewer

        try:  # an explicit request: opens even with SOPHIE_PROJECT_VIEWER=0, and keeps the Wiki tab
            url = viewer.open_project_viewer(a.settings, a.cwd, active, force=True)
        except OSError as exc:
            app.info(f"could not start the viewer: {exc}", "error")
            return
        app.markdown(f"**Projects in the viewer:** [{url}]({url})")
    elif key in ("archive", "unarchive", "delete"):
        confirmed = key == "delete" and rest.lower().endswith(" yes")
        if confirmed:
            rest = rest[:-4].strip()
        target = _pick_project(app, store, rest) if rest else (store.get(active) if active and key != "delete" else None)
        if target is None:
            app.info((f"no project {rest!r}; " if rest else "") + f"usage: /project {key} <n|name>"
                     + ("" if key == "delete" else " (default: the open project)"))
            return
        if key == "delete":
            from sophie_code.projects import purge

            if not confirmed:  # say exactly what goes, then ask for the same command with "yes"
                pl = purge.plan(a.settings.home, target.slug)
                lines = [f"**Delete {target.name} for good?** This removes:",
                         f"- the project folder: {pl['files']} files, {pl['bytes']:,} bytes (progress, skills, bundle, "
                         "NotebookLM files)",
                         *([f"- {len(pl['runs_deleted'])} backtest runs only this project uses"] if pl["runs_deleted"] else []),
                         *([f"- {len(pl['runs_untagged'])} shared runs are kept, untagged"] if pl["runs_untagged"] else []),
                         *([f"- {len(pl['threads'])} conversations"] if pl["threads"] else []),
                         *(["- NotebookLM notebooks are **not** deleted here: "
                            + ", ".join(n['title'] or n['id'] for n in pl['notebooks']) + " (SOPHIE asks you next)"]
                           if pl["notebooks"] else []),
                         "", f"Type `/project delete {rest or target.slug} yes` to delete it."]
                app.markdown("\n".join(lines))
                return

            def delete() -> None:
                report = purge.purge(a.settings.home, target.slug, notebooklm=False)
                app.project_listing = None  # the numbers moved
                nbs = report["notebooks_kept"]
                tell(app, f"/project delete: the user {purge.summary(report)}."
                          + (" Its NotebookLM notebooks still exist in their Google account: "
                             + ", ".join(f"{n['title'] or '?'} (id {n['id']})" for n in nbs)
                             + ". Ask the user whether to delete them too; if yes, nlm_delete each id." if nbs else ""))
                app.info(purge.summary(report) + (" · SOPHIE will ask about the NotebookLM notebooks" if nbs else ""))

            if target.slug == active:  # leave it first, then delete (only if leaving worked)
                app.leave_project(then=delete)
            else:
                delete()
            return
        store.update(target.slug, archived=key == "archive")
        tell(app, f"/project {key}: the user {key}d project {target.name}.")
        app.info(f"{key}d project {target.name}" + (" (hidden from /project list; /project list all shows it, "
                                                    "opening it unarchives it)" if key == "archive" else ""))
    else:
        p = _pick_project(app, store, sub)
        created = False
        if p is None:
            try:
                p = store.create(sub, folder=a.cwd)
            except ProjectError as exc:
                app.info(str(exc), "error")
                return
            created = True
        elif p.archived:
            store.update(p.slug, archived=False)
        slug = p.slug

        def shown() -> None:  # in the new conversation, after its log is cleared
            app.markdown(views.card_markdown(store, store.get(slug), app.checkpointer, created=created))
            app.show_project_viewer()

        app.open_project(slug, then=shown)


def _project_tools(app, store, p, names: list[str]) -> None:
    """/project tools: which plugins' tools this project loads (extensions/plugins.py:fit)."""
    if p is None:
        app.info("no project is open: every plugin's tools are loaded")
        return
    plugins = app.agent.plugins
    if not names:
        size = {x.name: len(x.tools) for x in plugins if x.tools}
        out = [x for x in plugins if x.left_out]
        app.markdown(f"**Tools loaded in {p.name}** ({sum(size.values())} from plugins): "
                     + ", ".join(f"{n} {k}" for n, k in size.items())
                     + "\n\n" + ("**Left out** (for other areas): " + ", ".join(x.name for x in out)
                               + "\n\n`/project tools <name>` adds one, `all` loads everything, `auto` goes back to the area's own."
                               if out else "Nothing is left out. `/project tools auto` loads only what the area needs."))
        return
    if names not in (["all"], ["auto"]):
        areas = [x.name for x in plugins if x.kinds]
        if wrong := [n for n in names if n not in areas]:
            app.info(f"no plugin {wrong[0]!r} to add; choose from: {', '.join(areas) or 'none'} (or all, auto)", "error")
            return
        names = list(dict.fromkeys([*p.tools, *names]))
    store.update(p.slug, tools=[] if names == ["auto"] else names)
    said = {"all": "every plugin's tools are loaded", "auto": "only the area's own tools are loaded"}.get(names[0], f"also loading: {', '.join(names)}")
    app.rebuild(said=f"project {p.name}: {said}", told=f"/project tools: {said} in this project from now on.")


@command("/tokens", "", "token usage", group="Model & settings")
def _tokens(app, arg):
    extra = app.agent.usage()
    app.info(f"this thread: {app.tokens:,} tokens" + (f" · plugins: {extra}" if extra else ""))


@command("/quit", "", "exit", aliases=("/exit",), group="Session")
def _quit(app, arg):
    app.exit()
