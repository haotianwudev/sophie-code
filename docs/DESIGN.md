# SOPHIE — design and developer guide

This is the one document to read before working on SOPHIE. It is written as a working skill: read
it top to bottom and you can carry on development without other context. The skill file
`.agents/skills/sophie-code-dev/SKILL.md` points here, so Claude Code, agy and SOPHIE itself find it.

> **Keep it current.** Any change to the architecture, a module's job, an extension point, a
> workflow, or a lesson learned updates this file in the same commit. Changes users would notice go
> in `docs/MANUAL.md`; every change gets an entry in `docs/PROGRESS.md` (newest first). SOPHIE's own
> wiki (`docs/sophie-wiki/`, how SOPHIE answers questions about herself) gets the page that a change
> makes wrong updated too, through `WikiStore.write_page` (its `SCHEMA.md` says how).

---

## 0. Rules for changing SOPHIE (read first, follow every time)

Whoever changes SOPHIE (a person, Claude Code, agy, SOPHIE herself) follows these. Each came from a
real mistake or a decision the user made; the details are in the sections named.

**Before**
1. Read this file, then `docs/PROGRESS.md` for where work stopped. Make the change through the matching
   recipe (§5); add to a registry, never branch existing code for one case.
2. Look at `git status` and `git log -5` first: other agents work in this repo at the same time. Never
   commit, revert or rewrite their uncommitted files unless the user asks (see "Committing" below).

**What SOPHIE must know (the model's side of every feature)**
3. **She knows what commands did, and commands are part of the conversation.** Every command typed runs
   through `app.run_command`: its line and output are saved with the conversation (`core/transcript.py`)
   and noted for her. A command that changes something also calls `tell(app, note)` (`ui/commands.py`,
   `app.tell_model`) with what happened and the obvious next step. Notes reach her with the next message.
3b. **She can run the commands herself** (`command_view` / `command_run`, `core/command_bridge.py`). A new
   command gets its access level in `command_bridge.access`: `read` (lists, status: at once, no approval),
   `run` (changes something: asks first), `after` (switches the model, conversation or project: asks, then
   runs when her turn ends, never under a running turn) or `never` (the user's own controls: quit,
   permission modes, Telegram, deleting). Unknown and plugin commands default to `run`. A command with a
   dedicated tool says so in its `never` reason (`/project save` → `project_progress`).
4. **Every artifact says what it is for and what comes next.** A tool's docstring says when to use it;
   its reply states the next step (e.g. `projects/bundle.py:notebooklm_next`: the bundle is for
   NotebookLM; add it, then ask NotebookLM for a summary). Share that text between the command's note,
   the tool and the prompt instead of writing it three times.
5. **She can answer questions about herself.** A change that makes a page of SOPHIE's own wiki
   (`docs/sophie-wiki/`) wrong updates that page, through `WikiStore.write_page`; a new part gets a page.
   The user's own wiki (SOPHIE_WIKI_DIR) is never used for SOPHIE's docs.
6. **She can set herself up.** A new setting goes in `Settings`, `ENV_TEMPLATE`, and, when it goes with
   others (a provider's key, provider and model), in `tools/config.py:RECIPES`, so a pasted key and a
   plain request are enough. Keys are saved with `config_set` and never repeated back.
7. **Prompt text stays small.** The system prompt is built from sections and stays cacheable: per-turn
   reminders ride on the user message (`PLAN_REMINDER`, `command_notes`). Rules needed only for rare work
   (how to write a wiki page) belong in that work's own file (a schema, a skill), not in every prompt.

**Cost, models and failures**
8. **Repeated side calls use the helper** (`agent.title_llm` / `agent.helper`, §4 Context windows), never
   the main model directly, and send at most `agent.helper_chars(cap)` characters: a paid main model is
   billed only for the work, and a small local helper is never overfilled.
9. **Every model has a known window**: from its provider, `KNOWN_WINDOWS` (conservative) or
   `SOPHIE_CONTEXT_WINDOW`. A new provider sets `profile["max_input_tokens"]`.
10. **A refusal only the user can fix is not retried** (`core/errors.py:needs_user`): add its wording there.
11. Never send a parameter a model rejects or warns about (a warning prints over the TUI).

**Interface**
11b. **Interactive commands go to a window, not SOPHIE's shell**: sign-ins and anything that asks the user
    something run through `open_terminal` (`tools/terminal.py`); a tool that hits "not signed in" says so and
    names the command (like `notebooklm.py:LOGIN_HINT`).
12. **Lists the user picks from are short and numbered**: set `app.<name>_listing` and
    `app.pick_command`, so a bare number picks from what was shown (read it back with `listed_item`); keep
    the default view to a few lines and put the rest behind `all`. Build the list with `core/text.py`
    `numbered` (one plain line per item, no table, no blank lines) and show it with `show_list`.
12b. **Shared small helpers live once**: cut text with `core/text.py` `clip`, never `s[:n] + "…"` by hand;
    a JS helper every viewer tab needs goes in `viewer.py` `COMMON_JS` (`__COMMON_JS__`), not a copy per page.
12c. **A large feature that is a domain of its own is a separate package** in `plugins/<name>/` (its
    own `pyproject.toml`, tests and README), installed as an extra through `[tool.uv.sources]`, found by
    SOPHIE through entry points: `sophie_code.plugins` (tools, prompt, commands) and
    `sophie_code.viewer_tabs` (a viewer tab: `ViewerTab`, page via `tab_html`). It imports SOPHIE's
    modules but does not depend on the `sophie-code` package (no cycle; SOPHIE is in its dev group). A
    package that stands on its own lives in **its own repo**, in one of two ways:
    - **a git source in this lock** (the `papers` extra: `sophie-paper-research`,
      github.com/haotianwudev/sophie-paper-research, local `F:\workspace\sophie-paper-research`; the `factor`
      extra: `sophie-factor-research`, github.com/haotianwudev/sophie-factor-research, local
      `F:\workspace\sophie-factor-research`): installed by every `uv sync --all-extras`; change it there, test
      with its own `uv run pytest`, push, then `uv lock --upgrade-package <name>` here. `sophie-factor-research`
      also adds a backtest engine, `qlib_ls`, through `sophie_code.quant_engines`: an `IsolatedEngine` whose
      worker lives in the plugin, so `backtest`, `sweep`, `runs` and the Runs tab work on it unchanged;
    - **installed into SOPHIE's venv by hand**: `uv pip install -e <repo> --python .venv`, not in this lock
      (`uv run` keeps it; **a full `uv sync` removes it**, so reinstall after one, and anyone running `uv sync`
      reinstalls the hand-installed plugins they found). So far **`sophie-option-research`** (github.com/haotianwudev/sophie-option-research, local
      `F:\workspace\sophie-option-research`; a standalone platform until 2026-12-24, now in `legacy/` there):
      the `option_*` tools and `/options`, the `options_roll` engine (short-put roll campaigns marked to market
      daily) through `sophie_code.quant_engines`, and the viewer's Options tab through `sophie_code.viewer_tabs`.
      Its studies use the factor plan's strategy record shape (`<project>/strategies/<name>/`).
    SOPHIE's wiki documents each.
12d. **Wiki pages keep frontmatter they don't manage**: `WikiStore.write_page` keeps every key outside
    `MANAGED_FIELDS` and takes `extra=`; `set_fields` changes a few keys. A plugin's state on a page is flat
    `<plugin>_*` keys (the parser reads no nested maps), written only by that plugin's tools: the plugin
    claims the prefix in `wiki.OWNED_PAGES`, and `wiki_write_page` refuses such pages, naming the plugin's
    tool (a regeneration once went around `paper_save`).
13. **The viewer remembers settings on the server** (`PREFS` in `viewer.json` via `/api/prefs`), never in
    localStorage (the port changes every launch). A new tab page gets the light-theme variables, the
    theme button and `THEME_SCRIPT` through `server.page()`.

**Tests and committing**
14. **Tests are independent of this machine**: no real home, browser, terminal window, network, model or
    installed CLI (`tests/conftest.py`: `isolated_environ`, `no_browser`, `no_terminal_windows`, `no_local_clis`). A built-in plugin that turns on
    when something is installed gets a fixture that turns it off.
15. **Commit only on a green suite**, in one chain: `uv run pytest -q && git add <paths> && git commit
    && git push`. Never `;` between the tests and the commit (that pushed a red build once).
16. **Commit your own files by name**, not `git add -A`, unless the user asks to commit everything (that
    once swept another session's unfinished file into a commit).
17. **Definition of done** (§6): offline suite green; a live check for anything the model or UI touches
    (a real question to SOPHIE for model-facing text); `docs/PROGRESS.md` entry; DESIGN, MANUAL and
    SOPHIE's wiki updated where they changed; version bumped in `pyproject.toml`, `sophie_code/__init__.py`
    and `uv.lock`; committed and pushed.

## 1. What SOPHIE is

A light terminal coding agent in the spirit of Deep Agents Code (`dcode`) and Claude Code. It is
about 9,600 lines of Python (1,900 of them the quant layer) on top of LangChain **deepagents**,
which provides the agent loop, file
tools, shell, todos, subagents, summarisation, memory and skills. SOPHIE adds:

- a Textual UI (thinking, tool rows, approvals, todos, spinner)
- model providers tuned for local models
- web tools
- three modes: ask, auto and plan
- conversations you can resume
- one home folder for settings and data
- a plugin seam for domain subagents
- projects: named pieces of work with their own skills, progress log, conversations and runs,
  picked up where they stopped (§4 Projects)
- a quant research layer: named datasets, backtest engines run from specs (options via optopsy,
  stock selection via qlib in its own environment), one results store (§4 Quant research)

| Goals | Non-goals |
|---|---|
| Code in any repo: read, edit, run, test, search the web | Feature parity with dcode or Claude Code |
| Local first (llama.cpp Qwen4), hosted models too | A web UI; multi-user or server use |
| Approval before anything changes the machine | Sandboxing (the shell runs on the host, behind approvals) |
| Show the model's work: thinking, tools, subagents | Domain knowledge in the core (it goes in plugins; quant is generic: data access, engines, metrics, not strategies) |
| Backtests the model cannot get subtly wrong: specs in, tested engines out | Writing strategies or research conclusions for the user |
| Extensible without editing core files | |

## 2. Start here (environment and state)

| What | Where |
|---|---|
| Repo | `F:\workspace\sophie-code` → github.com/haotianwudev/sophie-code (public) |
| Python env | the repo's own `.venv`, managed by **uv** from `uv.lock` (Python from `.python-version`) |
| `sophie` command | `~/.local/bin/sophie.cmd` → `uv run --project <repo> python -m sophie_code` (written by `scripts/install-windows.ps1` / `install.sh`). uv re-syncs `.venv` from the lock on every launch, so a new dependency never breaks the command. |
| Desktop shortcut | `scripts/install-shortcut.ps1`: Windows Terminal → `sophie` in a chosen folder |
| User data | `~/sophie-code-cache/` (`SOPHIE_HOME`): `.env`, `threads.sqlite`, `plans/`, `AGENTS.md`, `skills/`, `sophie.ico`, `quant/`, `projects/` |
| Projects | `SOPHIE_HOME/projects/<slug>/`: `project.json` (name, folder, description, default skills, threads), `PROGRESS.md` (the model's progress log), `skills/` |
| Quant state | `SOPHIE_HOME/quant/`: `datasets.json` (registry), `runs.sqlite` + `runs/<id>/` (results), `envs/qlib/` (qlib's own Python 3.12 venv, several GB with its dependencies, made by `python -m sophie_code.quant install-qlib`) |
| Quant data | big files stay where they are (`D:\sophie-data\spx_options_2021.sqlite`, `D:\sophie-data\bars\`); built qlib folders go to `SOPHIE_QUANT_DATA` = `D:\sophie-data\qlib\`. Registered here: `spx_2021`, `us_largecap`, `us_largecap_qlib` |
| Local model | Qwen4-35B-A3B UD-IQ3_S GGUF plus `mmproj-F16.gguf` (vision) via llama.cpp on :8080. The start command lives in `.env` as `SOPHIE_SERVER_CMD`, and SOPHIE starts it when it is down. |
| Data plugin | sophie-pipeline `sophie_agent/deep/plugin.py`, launched with `sophie-data` (poetry env of the pipeline) |
| Status, next steps | `docs/PROGRESS.md` |

```bash
uv sync --all-extras                 # create/refresh .venv from uv.lock
uv run pytest -q                     # offline suite, no model needed (~3 s)
uv run sophie --check                # live: endpoint up and tool calling works
uv add <pkg> / uv lock --upgrade     # dependencies: always through uv, commit uv.lock
uv run python -m sophie_code.quant status   # quant: engines ready?, datasets, stored runs
```

## 3. Architecture

```
sophie_code/
  cli.py  config.py            entry point (flags, one-shot, --check, -c/--resume) · Settings, home, .env
  telegram.py                  optional phone bridge (httpx long-polling, inline approvals, allowlist)
  core/                        the agent itself
    agent.py                   build_agent: model + backend + tools + plugins + middleware + approvals
    prompts.py                 system prompt from sections; PLAN_REMINDER
    messages.py                text, thinking and transcripts out of any provider's messages
    threads.py  titles.py      sqlite checkpointer, thread ids · conversation titles
    midturn.py                 Inbox + InboxMiddleware (mid-turn messages) · /btw side answers
    errors.py                  reports, transient(), fault_tolerance middleware, recovery_prompt
  models/                      chat models
    registry.py                Provider, @register, resolve, build_model, check_model
    providers.py               llamacpp (default), ollama, deepseek; SAMPLING; reasoning-keeping ChatOpenAI
    server.py                  ensure_server (SOPHIE_SERVER_CMD autostart)
    helper.py                  the helper model for side calls (SOPHIE_HELPER), its window, summarizer
    catalog.py                 models usable now, for /model's numbered list
  tools/                       tools on top of deepagents' built-ins
    web.py  plan.py            web_search (+ backend registry), web_fetch · exit_plan_mode
    files.py  sql.py           read_document, view_image · sql_query (per session: workspace + model)
    documents.py               the reader registry behind read_document (PDF … Parquet, SQLite)
  extensions/                  ways to extend SOPHIE without editing it
    plugins.py                 Plugin, PluginContext, SlashCommand, discovery (BUILTIN, entry points, specs)
    skills.py  mcp.py  wiki.py SKILL.md discovery · MCP servers · LLM Wiki toolkit (built-in plugins)
    viewer.py                  `/viewer`: one local read-only web app (127.0.0.1): Wiki, SQLite, Runs tabs;
                               `viewer_sql` tool pushes queries to the open tab (built-in plugin)
    wiki_viewer.py             the Wiki tab: its HTML and page / search / raw / lint payloads
  projects/                    named pieces of work SOPHIE leaves and picks up again (built-in plugin)
    store.py                   ProjectStore: project.json, PROGRESS.md (entries), threads, skills/
    plugin.py                  active when Settings.project is set: prompt section + three tools
    views.py                   /project cards and numbered list; the viewer's Projects payloads
    autosave.py                after every project turn: progress entry unless the model saved one
    bundle.py                  /project bundle: one bundle.md (skills, progress, runs) for NotebookLM
  quant/                       quant research: datasets, backtest engines, one results store (built-in plugin)
    home.py  spec.py           QuantHome (paths) · Spec (engine + data + dates + params), run ids
    datasets.py                named datasets: SQLite / Parquet / CSV / qlib folder; roles; column mapping; load
    engines/                   Engine + @register registry · isolated.py (IsolatedEngine: worker protocol)
                               · options.py (optopsy) · qlib.py (an IsolatedEngine)
    runner.py  metrics.py      run_spec (the one way to run) · shared metrics, PSR, red flags
    store.py                   RunStore: runs.sqlite + runs/<id>/ equity and trades parquet
    qlib_data.py  setup.py     bars -> qlib binary folder · install_qlib, build_qlib_data, status
    workers/qlib_worker.py     runs inside the qlib environment; never imports sophie_code
    sweep.py  tearsheet.py     Optuna sweeps (in-sample scoring, DSR, winner run with oos_start) ·
                               QuantStats risk summary and HTML report
    tools.py  plugin.py        the seven agent tools · Plugin + /quant; __main__.py is the CLI
  ui/                          the terminal UI (the only place Textual is imported)
    app.py                     SophieApp: layout, input, the run, streaming, approvals flow, modes
    boot.py  talk.py           mixins: startup splash · mid-turn queue and /btw
    recovery.py  guard.py      mixin: error reports and recovery turns · @guarded
    remote.py                  mixin: /remote (attaches Telegram to the live session via telegram.lock)
    approvals.py  widgets.py   the approval box · ToolCall, Thinking, spinner, doodle, tips, splash, ctx meter
    prompt.py                  PromptBox: multi-line prompt (Enter sends, Shift+Enter/Ctrl+J/\ newline)
    command_menu.py            the "/" menu: CommandMenu, match_commands, MenuMixin
    clipboard.py               copy on mouse select (OSC 52 + clip.exe), right-click paste (Win32 / pbpaste)
    commands.py                slash-command registry
```

```
  ui/app.py ──graph.stream(updates|messages|custom)──►  core/agent.py: create_deep_agent(
  cli.py    ◄──Command(resume=decisions)──────────────     model      models.build_model(settings)
                                                          tools      deepagents built-ins + tools.DEFAULT_TOOLS
                                                                     + make_workspace_tools(cwd, llm) + plugin tools
                                                          middleware InboxMiddleware + fault_tolerance(reporter)
                                                          backend    / workspace · /~sophie/ SOPHIE_HOME
                                                          subagents  general-purpose + plugin subagents
                                                          interrupt  APPROVAL_TOOLS + Plugin.ask_before)
                                                            ▲
                         extensions.load_plugins(PluginContext(settings, llm, cwd, as_of))
                         BUILTIN (mcp, wiki, quant) · entry points "sophie_code.plugins" · --plugin · SOPHIE_PLUGINS
```

**Dependency rules** (enforced by `tests/test_structure.py`):
- `ui/` is a leaf. Nothing else imports Textual or `sophie_code.ui`, except `cli.py`, which starts the app.
- Imports inside the package are absolute (`from sophie_code.core.agent import …`).
- Every subpackage's `__init__.py` says what the subpackage is for.
- Plugins declare commands with `extensions.plugins.SlashCommand`, so they never import the UI.
- `quant/workers/` scripts run in other Python environments and import nothing from `sophie_code`
  (checked by `test_quant.py`); they talk to SOPHIE only through files.
- `quant/` imports pandas, duckdb and engine libraries inside functions, so SOPHIE starts without the
  `quant` extra and the plugin simply stays off.

The public API (`from sophie_code import Agent, Plugin, PluginContext, Settings, build_agent`) is what
plugins such as sophie-pipeline's data plugin use. Keep it stable.

### Modules

| Module | Job | Extension point |
|---|---|---|
| `config.py` | `Settings` (env defaults, `with_` for CLI overrides); `SOPHIE_HOME`; `.env` template, `init_home`, `ensure_home_dirs`, legacy `~/.sophie` move | a field + an `ENV_TEMPLATE` line |
| `core/agent.py` | assembles the deep agent; `approve`/`reject`; plan-mode policy (`PLAN_BLOCKED`) | `APPROVAL_TOOLS`, `MEMORY_FILES`, `SKILL_DIRS` |
| `core/prompts.py` | system prompt from sections; `PLAN_REMINDER` | add a section |
| `core/messages.py` | `text_of`, `reasoning_of` (any provider), `transcript` (for titles and /btw) | new provider formats |
| `core/threads.py` | sqlite checkpointer, thread ids, recent threads | |
| `core/titles.py` | conversation titles in a `sophie_titles` table; due at turn `FIRST`, then every `EVERY` turns; manual titles stick | `FIRST`, `EVERY`, `PROMPT` |
| `core/midturn.py` | `Inbox` and `InboxMiddleware`: mid-turn messages reach the model before its next step; `btw()` | `MIDTURN_TEMPLATE`, `BTW_SYSTEM` |
| `core/errors.py` | `Reporter`, `open_report`, `transient`, `fault_tolerance`, `recovery_prompt`, `MAX_RECOVERY` | `TRANSIENT` names; the middleware list |
| `models/registry.py` | `Provider`, `register`, `resolve`, `build_model`, `check_model` | `@register("name", local=True)` |
| `models/providers.py` | llamacpp, ollama, deepseek, gemini (AI Studio via langchain-google-genai, `google` extra; key SOPHIE_API_KEY / GEMINI_API_KEY / GOOGLE_API_KEY; window from LangChain's profile or Google's model list; no temperature), opencode (Zen: key from SOPHIE_API_KEY / OPENCODE_API_KEY / the OpenCode CLI's auth.json; window from Zen's public catalog); `ChatOpenAICompatible` keeps `reasoning_content`; `SAMPLING` | a provider; `SAMPLING["family"]` |
| `models/server.py` | `ensure_server`: start `SOPHIE_SERVER_CMD` when the local server is down | |
| `models/catalog.py` | `available(settings, everything)` -> `Choice`s. Default (short): local server (if it answers), the AI Studio key's three newest Gemini chat models, DeepSeek's own API models (its live list, when its key is set), `FEATURED` Zen ids (`SOPHIE_MODELS` replaces them). `everything` adds all Gemini and Zen chat models with tools and Zen's free ones (`limited`, last). Groups in that order; the sort is stable, so each source's own order (Gemini newest first) is kept. The model in use is always included | a source function added to `available` |
| `models/helper.py` | `resolve_helper` (auto / main / provider:model; probes the local server's `/models` for a hosted main model), `Helper` (llm with fallback to the main model, window, label), `char_budget`, `make_summarizer`, `short_model_name` | a choice in `resolve_helper` |
| `tools/web.py` | `web_search` (backend registry), `web_fetch`; `download(url, dest, magic=b"%PDF")` (streamed, size cap, checks the first bytes, never overwrites, temp file then rename) | `@search_backend("name", env=…)` |
| `tools/plan.py` | `exit_plan_mode` | |
| `tools/files.py` | `read_document`, `view_image`, `resolve_path` | a session tool in `make_file_tools` |
| `tools/config.py` | `config_get`, `config_set` (edits `.env` in place), `mcp_add_server` / `mcp_remove_server`; locked, atomic writes; `/reload` applies | a setting in `config.ENV_TEMPLATE` |
| `tools/commands.py` | `command_view` (read-level commands, no approval) and `command_run` (asks first; `after` commands go to `app.run_after_turn`); `app.command_from_model` runs the line on the UI thread from the agent's thread, waits for a command's `background` part, and returns what it printed | |
| `tools/terminal.py` | `open_window(command, cwd)` (a new console on Windows via `cmd /k` + `CREATE_NEW_CONSOLE`, Terminal on macOS, the desktop terminal on Linux) and the `open_terminal` tool (asks first) for commands the user must take part in; `/terminal` and `/nlm login` use it | a platform branch in `open_window` |
| `tools/sql.py` | `sql_query` (read-only SQLite), `describe` (schema summary) | |
| `tools/documents.py` | readers: PDF, docx, pptx, xlsx/xls, csv/tsv, parquet, json, ipynb, SQLite | `@reader(".ext")` |
| `extensions/plugins.py` | `Plugin`, `PluginContext`, `SlashCommand`, `BUILTIN`, discovery and loading | entry point `sophie_code.plugins`; `BUILTIN` |
| `extensions/skills.py` | `SKILL.md` (or `skill.md`) discovery: open project > personal > `SOPHIE_SKILL_DIRS` (`label=folder;…`, default `DEFAULT_SKILL_DIRS` = Claude Code's `~/.claude/skills` and Antigravity's `~/.gemini/config/skills`; each mounted for the file tools at `/~skills/<label>/`; a folder named twice counts once) > `.agents/skills` > `.claude/skills` > `.agent/skills` (Antigravity's workspace skills) | a source in `core.agent.skill_sources`; an entry in the `.env` |
| `extensions/mcp.py` | MCP servers from `mcp.json`/`.mcp.json` (Claude Code format); persistent sessions on a background loop; `/mcp` | transports in `connection()` |
| `extensions/wiki.py` | LLM Wiki built-in plugin (`raw/`, `wiki/`, `index.md`, `log.md`); read/section search/outline/links/lint + gated write tools; `/wiki` (browsing moved to `/viewer`) | `resolve_wiki_root`, `WikiStore` |
| `sophie-paper-research` (own repo, `papers` extra from GitHub) | `sophie_paper_research`: `library.py` (`Paper` from a wiki `source` page's `paper_*` keys; `PaperIndex` = `SOPHIE_HOME/papers/papers.sqlite`: papers index, events, scores, tests, candidates; `Library.sync`), `pages.py` (page template, code-written Score / Tests sections, review table), `score.py` (`RUBRIC`), `search.py` (Semantic Scholar + arXiv), `tools.py` (13 `paper_*` tools), `migrate.py` (one-off import of the hand-made library), `plugin.py` (`/papers`, prompt), `viewer.py` (Papers tab) | `RUBRIC` weights; `STAGES`; `PDF_FOLDERS` / `REVIEW_PAGES` per wiki field |
| `extensions/selfwiki.py` | SOPHIE's own LLM Wiki in `docs/sophie-wiki/` (fields: architecture, interface, models, projects, viewer, quant, extensions): read-only `sophie_wiki_*` tools (`wiki.make_wiki_tools(prefix=, about=, read_only=True)`) and a prompt section sending questions about SOPHIE there; off when the docs folder is absent | a page: `WikiStore.write_page` under `docs/sophie-wiki/` |
| `extensions/viewer.py` | plugin tabs: `ViewerTab`, `viewer_tabs()` (entry point group `sophie_code.viewer_tabs`), `tab_html`, `nav_with_tabs` (every page's nav gets the plugin tabs); `UnifiedViewerServer` (one per workspace, reused): Wiki tab (wiki_viewer payloads), Data tab (allowlisted ids for every source: registered datasets of any format, workspace SQLite files and Parquet folders listed once, SOPHIE's own SQLite; schema, paged rows, read-only SQL: SQLite via `tools.sql`, Parquet/CSV via a per-call DuckDB view locked to that source's files), Runs tab (`runs_payload`, `run_payload`: equity downsampled, IS/OOS table, trades, tearsheet); `push_sql` + `/api/sqlite/state` polling for the agent's live pushes; `viewer_sql` tool; `/viewer` in `ui/commands.py` | a tab: an HTML constant + `/api/...` routes in `_make_handler` + a nav link in each page; a viewer setting: a key in `PREFS` (allowed values) |
| `quant/datasets.py` | the dataset registry (`SOPHIE_HOME/quant/datasets.json`); `ROLES` (option_chain, bars, series, fundamentals, membership, qlib, table) with standard column names and a per-dataset mapping; `load` with date / DTE / option-type / `roots` pushdown and a 2-slice cache keyed by the file's fingerprint; an option chain keeps its own `underlying_price` and takes missing ones from its `spot` (a bars close or a series column) by date; rows still without a price are dropped; whole quote dates lost (no spot, no live quotes, root filter) go in `df.attrs["dropped_days"]`; `status` (a JSON file a sync job writes: `ok`, `summary`, `synced_at`) read by `read_status` and shown by `describe`; `year=` folders pruned by the requested dates; `to_parquet` (any table -> ZSTD Parquet by year, verified, atomic, marker-guarded) | a role in `ROLES`; a source kind in `Dataset.kind` + `load` |
| `quant/spec.py` | `Spec.parse` (dict, JSON or YAML), `run_id` = hash of engine version, data fingerprint, dates, `oos_start` (when set), params (not name) | |
| `quant/engines/` | `Engine` (`version`, `available`, `guide`, `check`, `run`; `equity_basis` daily \| closed_trades; `native_split`), `EngineResult` (daily equity, trades, metrics, notes, warnings), `@register`, built-ins in `BUILTIN`, entry point group `sophie_code.quant_engines`, `LOAD_ERRORS` | `@register` a class; or an entry point from another package |
| `quant/engines/isolated.py` | `IsolatedEngine`: job.json → `<python> -I worker.py` → worker.log + outputs, `WORKER_DONE`, timeout, cleaned env, `package_version` from dist-info | subclass with `python`, `worker`, `setup_hint` |
| `quant/engines/options.py` | optopsy in process; parameter coercion (delta shorthand, int params), loud checks (stop_loss sign, unknown params, narrow bands), entries limited to [start, end] with exits allowed after, `entry_filter` (a pandas expression over a `series` dataset named in `features`), `root` (exact option classes, pushed into the load), warnings for dropped quote dates and for a dataset whose status is not ok or that ends before `end` (`dropped_warnings`, `freshness_warnings`), closed-trade daily equity | `GUIDE` text; `option_types_for` |
| `quant/engines/qlib.py` + `workers/qlib_worker.py` | qlib's Alpha158/360 + LightGBM/ridge + TopkDropout backtest, run by the qlib environment's Python on `job.json`; `region` us/cn with its price-limit default; LightGBM preset by universe size; checks for segment order (look-ahead), benchmark, market, topk, region; survivorship, noise-IC, constant-score-day and after-cost warnings | `KNOWN` params, `MODELS`, `HANDLERS`, `REGIONS` (both files) |
| `quant/runner.py` | `run_spec`: parse, engine, dataset role, check, cache by run id, run, metrics + flags, store; `format_run`, `format_compare` | `KEY_METRICS` |
| `quant/metrics.py` | `standard(equity, trades)`, `psr`, `flags`, `fmt` | a metric or a red flag |
| `quant/qlib_data.py` | `build(bars, out, markets=, fundamentals=, lenient=)`: qlib's calendar / instruments / `<field>.day.bin` format, written with numpy only; extra markets as symbol lists or point-in-time membership periods (a `lenient` market skips members without prices and counts them); point-in-time fundamentals as daily fields placed on the first trading day on or after `available`, carried at most `MAX_AGE` trading days; bars' `sector` as a numeric `$sector` | a field in `FIELDS` |
| `quant/sweep.py` | `run_sweep`: study per experiment (hash of spec, grid, oos_start, objective, engine version, data), GridSampler for lists / seeded TPE for ranges, trials scored before `oos_start` on trades closed by then, failures caught, DSR with the trials' Sharpe dispersion, final run with `oos_start`; summary in `quant/sweeps/<study>.json` | `OBJECTIVES` |
| `quant/study.py` | the shared study record of the research plugins: `Study` (create with hypothesis, kill criteria, base spec, variants, holdout start; `run_in_sample`, `run_walk_forward`, `run_holdout` scored once, verdict from the kill criteria on the holdout's out-of-sample metrics) in `<project>/strategies/<name>/strategy.json`; `root(settings, fallback)`, `study_dirs(home, fallback, kind)`. Each plugin subclasses it with its `KIND` (`options`, `factor`) and renders its own STRATEGY.md | a plugin's study: subclass, set `KIND`, pick a fallback folder |
| `quant/tearsheet.py` | `summary` (only what the run lacks: Sortino, Calmar, Omega, tail, skew, kurtosis, months, up/flat days), `html_report` (Agg backend, lock), `equity_basis(run)` (old runs fall back to their engine's) | |
| `quant/tools.py`, `quant/plugin.py` | `datasets`, `dataset_add`*, `backtest_guide`, `backtest`, `sweep`, `runs` (list/show/compare/tearsheet/delete), `quant_setup`* (* asks first); prompt section; `/quant` | a tool in `make_tools` |
| `projects/store.py` | `ProjectStore`: `create` (slug, folder), `find`, `update`, `delete` (to `projects/.trash/`), `touch_thread` (newest last, 200 kept), `add_progress` / `progress` (`## <when> — <summary>` entries with Done / Next / Notes; `-`, `–` and date-only headings parse too); every path goes through `dir()`, which accepts only a valid slug; locked, atomic writes (a progress append and its `updated` stamp under one lock); `archived` hides a project | fields on `Project` |
| `projects/plugin.py` | when `Settings.project` is set: prompt section (description, default skills with their paths, latest progress in full + earlier headlines, how to save progress), tools `project_progress` (thread id from the run config), `project_update`, `project_skill_save`*; status segment, banner | `build_prompt` |
| `projects/autosave.py` | `due` (the last turn answered and had no `project_progress` call), `autosave` (session `title_llm` -> JSON summary / done / next / notes -> `add_progress(auto=True)`), `parse` (prose fallback); called from `ui/app.py:_finish` (worker group `autosave`), `cli._final` and `telegram.TelegramBridge._run` (after the answer is sent; `--project` on the bridge); `SOPHIE_PROJECT_AUTOSAVE` | `PROMPT` |
| `projects/bundle.py` | `build_bundle` (metadata, skills, PROGRESS, tagged runs without sweep trials: comparison, specs, flags, sample trades; atomic write), `bundle_status` (compiled time, stale when a progress entry or run is newer) | `MAX_DETAILED`, `MAX_COMPARED` |
| `projects/purge.py` | `plan` (what deleting a project removes) and `purge` (project folder and trash copies, its conversations in threads.sqlite, runs only it used; shared runs untagged; NotebookLM notebooks only with `notebooklm=True`), `summary` | |
| `core/text.py` | `clip` (cut to n characters with …) and `numbered` (the one numbered-list format); no UI imports, any layer may use them | |
| `core/command_bridge.py` | the live window SOPHIE's command tools reach (`attach` on mount, `detach` on unmount; none in `-n` / Telegram) and `access(name, arg)` → read / run / after / never | a command's level in `access` |
| `core/transcript.py` | a conversation as the user saw it: messages rebuilt from the checkpointer's `writes` (the messages channel is stored as deltas), plus `sophie_commands` (command, output, `pos`) | |
| `projects/views.py` | `/project` list (numbered, `listed()` gives its order) and card (Markdown), `next_steps`, `project_runs`; `projects_payload` / `project_payload` for the viewer (titles read-only from threads.sqlite) | |
| `ui/app.py` | `SophieApp`: layout, input, the run and streaming, approval flow, modes; public methods for commands (`open_project` / `leave_project` rebuild the agent; each new turn records the thread in the open project) | |
| `ui/boot.py` | `BootMixin`: the agent is built behind an animated splash (`builder(step)` from cli.py) | a startup step |
| `ui/talk.py` | `TalkMixin`: mid-turn queue, delivery marks, `/btw` | |
| `ui/recovery.py` | `RecoveryMixin`: reports, recovery turns, Textual's last-resort hook | |
| `ui/guard.py` | `@guarded(phase)` for every UI entry point | |
| `ui/approvals.py` | `approval_widget(req)`: diff, preview, command, plan or arguments | a tool's rendering |
| `ui/prompt.py` | `PromptBox(TextArea)`: Enter posts `Submitted`, Shift+Enter / Ctrl+J / `\`+Enter add a line; `.value`/`.placeholder`/`.disabled` like the old Input | `NEWLINE_KEYS` |
| `ui/command_menu.py` | the "/" menu: `match_commands` (prefix, then name, then help), `CommandMenu` (an `OptionList` above the prompt), `MenuMixin` (open on "/", filter per keystroke, Tab completes, Enter runs or completes when args are required); `PromptBox` forwards ↑ ↓ Tab Enter while it is open, Esc closes it first | entries come from the command registry, plugin commands and skills |
| `ui/clipboard.py` | `copy(app, text)` (OSC 52 plus `clip.exe` on Windows), `paste_text()` (Win32 API, `pbpaste`, `wl-paste`, `xclip`) | another platform's clipboard |
| `ui/widgets.py` | `ToolCall`, `Thinking`; the spinner (`ACTIVITY_VERBS`, `doodle`, `TIPS`, `spinner_text`); `splash_text`; `MODES`/`MODE_LABEL` | a tool's verbs; a tip; a mode label |
| `ui/commands.py` | slash commands as a registry; `run_skill`; `show_list` / `listed_item` for numbered lists; `/skills` lists its folders first (`skills_text`, `by_folder`) | `@command("/name", …)`, `Plugin.commands` |
| `cli.py` | `sophie` entry point | flags |

## 4. How things work

**A turn.**
1. Input. `/name` goes to a command, or else to a skill of that name. `!cmd` runs a shell command
   directly. `@path` attaches a file. Anything else becomes a HumanMessage, with `PLAN_REMINDER`
   appended in plan mode.
2. Run. A worker thread streams the graph (`SqliteSaver` is sync-only, so the UI loop must not
   block). Every UI change returns through `call_from_thread`.
3. Stream. `messages` from the top-level `model` node: thinking goes to a `Thinking` block (open by
   default), answer text to a Markdown widget. `updates`: tool rows and results, todos. `custom`:
   plugin subagent progress.
4. Interrupt. Its `action_requests` are handled in `_finish`:
   - plan mode with a blocked tool: auto-reject with `PLAN_BLOCKED_MESSAGE`
   - auto mode: approve
   - otherwise `_ask`, which shows a diff, a file preview, a command, or the plan
5. Finish. `retitle()` (a background worker in its own group) writes or refreshes the title when one
   is due, using `agent.title_llm`, which is the session model with thinking off. One-shot runs title
   synchronously. A final AI message with no text and no tool call is flagged; it is a thinking model that
   kept its answer in its reasoning.

**Errors never end SOPHIE.** Each one writes `SOPHIE_HOME/errors/<time>-<Type>.txt` (error, phase,
model, server status, versions, conversation, last message, recent tools, full traceback), opens it
(at most once per 30 s; `SOPHIE_OPEN_ERRORS=0` only saves), and SOPHIE carries on. Layers, innermost
first:

| Layer | Catches | Then |
|---|---|---|
| `ToolRetryMiddleware` | transient errors in `web_search`/`web_fetch` | retries twice, then raises to the next layer |
| `ToolErrorMiddleware` | any tool exception | report, and an error `ToolMessage` the model acts on; the turn goes on |
| `ModelRetryMiddleware` | transient model errors (timeouts, connection, 429/5xx) | retries twice with backoff; then raises to the turn (`on_failure="error"`). Not for `needs_user` refusals |
| turn (`tui._worker`, `cli.run_once`) | anything the graph raises | a `needs_user` refusal (402, used-up free tier, no credit, expired or invalid key; even as a 429): the hint (pick another model / give a new key), report saved but not opened, no recovery turn. Otherwise report. If the server is down, `ensure_server` restarts it. Then a recovery turn (`recovery_prompt`), at most `MAX_RECOVERY`=2 in a row, reset by a clean finish or a new user message. |
| `@guarded` UI entry points | errors in input, keys, commands, worker→UI callbacks | report; the app carries on |
| `SophieApp._handle_exception` | anything else in Textual | report, then exit cleanly (Textual has already stopped that widget's message loop) |
| `cli.main` | startup | report, exit code 1; falls back to a printed traceback if even the report fails |

All workers use `exit_on_error=False`. `/clear`, `/resume` and `/model` are refused while a turn
runs or waits for approval (`_busy`). `!cmd` runs in a worker, never on the UI thread.

**Talking while it works** (`core/midturn.py`, as in Claude Code):
- **A message typed during a turn** is queued (`Inbox`). `InboxMiddleware.before_model` delivers it
  before the model's next step, which always comes after tool results, so it never splits a tool call
  from its result. It is wrapped in `MIDTURN_TEMPLATE`, and the UI marks it "✓ delivered mid-turn".
- **A message that arrives after the model's last step** starts the next turn (`_finish` →
  `_run_queued`). After Esc, undelivered messages go back into the prompt instead.
- **`/btw <question>`** answers from `transcript()` of the conversation, with `title_llm`, in its own
  worker, in parallel with the turn. It has no tools and is never written to the thread.

**SQLite** (`tools/sql.py`):
- `sql_query` opens the file with `mode=ro` plus `PRAGMA query_only`, accepts one
  SELECT/WITH/PRAGMA/EXPLAIN/VALUES statement, caps rows (200, at most 2000), and interrupts after 60 s.
- `describe` (also `read_document` on a `.db`/`.sqlite` file) counts rows with `MAX(rowid)`, which is
  instant at any size, instead of `COUNT(*)`.
- Databases can live anywhere, e.g. a big one on another drive: read-only tools accept absolute paths.

**MCP** (`extensions/mcp.py`, a built-in plugin):
- Config comes from `SOPHIE_HOME/mcp.json` and `<project>/.mcp.json`, in Claude Code's format, with
  `${VAR}` expanded.
- Each server gets one session on a background asyncio loop, kept for the process and reused across
  `/model` rebuilds. Stdio servers are opened with the `mcp` client directly, with stderr going to
  `SOPHIE_HOME/logs/mcp-<server>.log`.
- Tools are named `mcp__<server>__<tool>` and wrapped so the synchronous graph can call them.
- They ask for approval (`Plugin.ask_before`) unless the server has `"trust": true`. A failing
  server is listed under `/mcp`, and the others still load.

**Modes** (`MODES` in ui/widgets.py; Shift+Tab cycles them, `/plan` toggles plan):

| Mode | write/edit | execute | how it ends |
|---|---|---|---|
| ask | approval | approval | — |
| auto | approved | approved | — |
| plan | refused automatically | approval | the model calls `exit_plan_mode(plan)` |

- On a plan approval, `y` switches to ask mode and `a` to auto mode. The plan is saved to
  `SOPHIE_HOME/plans/`.
- `a` on any other approval made in plan mode approves that one action only. Only an approved plan
  leaves plan mode.

**Models.**
- Default: Qwen4 on llama.cpp (`llamacpp`). `ChatOpenAI` drops `reasoning_content`, so
  `ChatOpenAICompatible` keeps it, for the UI to show.
- Thinking is switched per request with `chat_template_kwargs.enable_thinking`.
- Qwen sampling from the model card is sent with each request, so a bare llama-server needs no
  sampling flags.
- Local providers declare `num_ctx` as `max_input_tokens`, so deepagents summarises before the
  server truncates.
- `deepseek` uses langchain-deepseek. Any other name goes to `init_chat_model`.
- **Vision.** `view_image` sends the picture plus a question to the session model as an
  OpenAI-style `image_url` data-URL block and returns the text answer. Images never enter the
  conversation history, and any vision-capable provider works.
  - Locally, llama-server needs `--mmproj` (Qwen4's `mmproj-F16.gguf`); `/props` then shows
    `vision: true`.
- Plugins get the session model through `PluginContext.llm`, so a local server never loads a second
  model.

**Context windows and the helper model.**
- `build_model` sets `profile["max_input_tokens"]`: `SOPHIE_CONTEXT_WINDOW` > `num_ctx` (local) >
  the provider's own profile (LangChain, Zen's catalog) > `registry.KNOWN_WINDOWS` (conservative).
  deepagents summarises at 85% of it; with no window it assumes 170k, too big for many models.
- Side calls (titles, auto-save, `/btw`, summaries) use `Agent.helper` / `title_llm`, resolved on first
  use. For a hosted main model `build_agent` resolves it up front and, when it is separate, replaces
  deepagents' `SummarizationMiddleware` (same name, replaced in place) with one whose `model` is still
  the main model (it decides when, from the main window) and whose `summarizer` is the helper, with
  `trim_tokens_to_summarize` = 60% of the helper's window. Do not pass the helper as `model`: the
  middleware's fractions would then be taken of the helper's window.
- Inputs to the helper are sized by `Agent.helper_chars(cap)` (half its window at ~3 chars a token).

**Context meter.** `Agent.context_window` is the model profile's `max_input_tokens`: `num_ctx` for
local models, LangChain's profile for hosted ones, or None. The UI keeps `context_used` as the latest
AI message's input plus output tokens (`usage_metadata`), recomputed from history on resume. The
status bar renders `widgets.context_meter`, coloured at 60% and at `SUMMARISE_AT` = 85%, where
deepagents summarises.

**CI.** `.github/workflows/ci.yml` runs on every push and PR, on Ubuntu and Windows: `uv sync
--all-extras --locked`, `ruff --select F`, and the offline suite.

**Settings.**
- Precedence: CLI flag > process env > `SOPHIE_HOME/.env` > default.
- `init_home` runs before `Settings()` is built.
- The `.env` uses single quotes for values with spaces or backslashes, because python-dotenv reads
  single quotes literally.

**Projects** (`sophie_code/projects/`, `/project`, the built-in `project` plugin).

A project is a folder of plain files, so nothing depends on a conversation surviving:

```
/project <name> ─► ProjectStore.find / create (folder = current workspace)
                 └► app.open_project(slug): build_agent(settings.with_(project=slug), cwd=project folder)
                      ├─ skill_sources: projects/<slug>/skills/ first, then personal, then the workspace's
                      ├─ project plugin: prompt = description + default skills (paths) + latest progress
                      │                  tools  = project_progress, project_update, project_skill_save*
                      ├─ quant plugin: make_tools(home, project=slug) -> every run / sweep tagged
                      └─ a new conversation; each turn's thread recorded in project.json
next session: the same prompt is rebuilt from the files, so the model starts from the default skills and
the last "Next" list ("continue" is enough)
```

- **Auto-save after every turn** (`projects/autosave.py`): if the turn did not call
  `project_progress`, the session model with thinking off summarises the conversation into the same
  fields. An auto entry ends with `_thread <id> · auto-saved_`; the next auto save of that
  conversation replaces it if it is still the latest entry, so the log keeps the model's own saves
  plus one current auto entry per conversation.
- **Numbered lists** (`/project`, `/resume`, `/skills`, `/model` with `model_listing`): the command keeps what it showed on the app
  (`project_listing`, `resume_listing`, `skills_listing`), so `/project delete 3` means the third row
  shown even if the order changed since (an auto save restamps `updated`). All-digit project names
  are refused at create.
- **Progress is the model's job**, prompted three ways: the prompt says when to save (a piece of work
  done, before stopping, when asked), `/project save` asks explicitly, and the tool's arguments
  (summary, done, next_steps, notes) force the shape a next session needs. Entries point to run ids
  and files instead of copying numbers that would go stale.
- **Switching rebuilds the agent** (`open_project`, `leave_project`) rather than patching the live
  one: the prompt, tools and skills all derive from `Settings.project`, and `/reload` keeps it. A
  model passed in from outside (tests) is kept across the switch; SOPHIE's own is rebuilt.
- **Runs belong to projects many-to-many** (`run_projects` in runs.sqlite): runs are
  content-addressed, so the same spec opened in two projects is one run with two tags.
- `Settings.project` never comes from `.env`: a new window starts outside any project
  (`sophie --project <name>` opens one at launch, in its folder).
- **Opening a project opens its page in the viewer** (`app.show_project_viewer` →
  `viewer.open_project_viewer`, `/projects?slug=`), from `/project <name>` and from
  `sophie --project` once the UI is ready; `SOPHIE_PROJECT_VIEWER=0` turns it off. Tests can never
  open a real browser: `tests/conftest.py:no_browser` (autouse) records `webbrowser.open` calls.

**Quant research** (`sophie_code/quant/`, the built-in `quant` plugin).

The model never writes a backtest loop: a small local model gets those subtly wrong (look-ahead,
fills, sign errors) and the numbers look fine. It fills in a spec; tested engines run it; the runner
adds the same metrics and red flags to every result and stores it.

```
backtest(spec) ─► runner.run_spec ─► Spec.parse ─► engines.get(engine, home)
                                    ├─ datasets.get(data)          role must match the engine's
                                    ├─ engine.check(spec, ds)      errors stop, warnings travel
                                    ├─ run id = hash(engine version, data fingerprint, dates, oos_start, params)
                                    │    └─ in the store already? return it (force=True reruns)
                                    ├─ engine.run(spec, ds, runs/<id>/) -> EngineResult
                                    ├─ metrics.standard + metrics.flags + equity_basis
                                    ├─ oos_start? split_metrics -> in_sample / out_of_sample (+ OOS flags)
                                    │    (native_split engines: the engine's test period is the OOS)
                                    └─ RunStore.save               runs.sqlite + runs/<id>/*.parquet
```

- **Storage convention:** SQLite for SOPHIE's own state (threads, runs, sweeps: small, transactional,
  written row by row); ZSTD Parquet partitioned by year, read through DuckDB, for market data (big,
  append-by-day, read by column and date). `to_parquet` moves a dataset from the first to the second
  without touching the source; a year of SPX chains goes from 391 MB to 40 MB and loads 5x faster.
- **Datasets are named once** (`dataset_add`, or `python -m sophie_code.quant add`). A role fixes the
  standard column names an engine can rely on; a mapping covers sources that name them differently.
  SQLite is read through the stdlib so its date index is used; Parquet and CSV through DuckDB.
  Option chains get the DTE window and option type pushed into the query (DTE only falls, so a
  contract outside the window never re-enters it): a year of SPX puts loads in about 9 s instead of 18.
  Broken quotes (negative, or bid above a real ask) are dropped. Loads are cached (2 slices) and
  handed out as shallow copies, so with pandas' copy-on-write a caller that changes a column never
  changes the cache. A qlib folder's fingerprint reads only its calendar, instrument lists and build
  record (every rebuild rewrites them), not 40k feature files.
- **Out-of-sample is a spec field, not an engine param.** `oos_start` = the first date the params
  were not tuned on; the runner reports in-sample and out-of-sample metrics side by side (trades by
  entry date) and flags the out-of-sample column on its own. qlib (`native_split`) takes it as its
  test start; its whole result is out-of-sample. Without `oos_start`, the result says "in-sample only".
- **A chain's own spot wins, and lost days are said out loud.** An option chain that stores the price its
  greeks were computed with keeps it; a `spot` dataset only fills gaps. Whole quote dates the loader drops
  (no price, every bid and ask 0, no contracts of the chosen `root`) are listed and become result warnings:
  on 2026-12-24 a stale feature file made the newest day vanish from backtests without a word.
- **Option classes are a param, not a guess.** `root` is an exact list of the chain's `root` values. SPX
  (AM-settled monthlies) and SPXW (PM-settled) share strikes and dates on third Fridays; a source that cannot
  tell them apart uses its own label (`SPX_UNSPLIT`), which a spec names explicitly to keep those years. Over
  2024-2026 a 30-delta short put differed by one trade in 118 between SPXW-only and mixed.
- **Datasets can say how current they are.** `Dataset.status` names a JSON file (`ok`, `summary`, a time)
  written by whatever keeps the data current (sophie-pipeline's spx_chain_sync for `spx_chain`). The core
  only reads the convention; keeping data current stays outside SOPHIE.
- **Equity basis is explicit.** `Engine.equity_basis` is `daily` or `closed_trades` and is stored
  with every run; `runs compare` refuses to present closed-trade and daily-marked curves as like for
  like.
- **Engines are a registry** (`@register`), like providers and readers: built-ins in
  `engines.BUILTIN`, other packages through the `sophie_code.quant_engines` entry point group; a
  broken one lands in `LOAD_ERRORS` (shown by `quant_setup status`) instead of stopping the rest.
- **Isolated engines share one protocol** (`engines/isolated.py`), so the next heavy library
  (vectorbt, backtrader, a torch model) is a worker script plus a small `IsolatedEngine` subclass.
- **Sweeps tune; they do not judge.** `sweep(spec, grid, oos_start)` runs each trial through
  `run_spec` with `end` = the day before `oos_start`, and scores it only on equity before the cut
  and trades that closed before it (a trade still open at the cut has an outcome nobody could
  know). The study name carries a hash of everything that defines the experiment, so rerunning
  resumes it and changing the grid starts a new one: trials of different experiments never mix,
  and N in the Deflated Sharpe counts distinct parameter sets of this experiment only. Lists are
  swept exhaustively (GridSampler); ranges by seeded TPE. The winner then runs once over the whole
  period with `oos_start`, so its record holds the honest out-of-sample column. Engines with
  `native_split` (qlib) are refused: their test period lives in their params.
- **Tearsheets add, never repeat.** QuantStats supplies Sortino, Calmar, Omega, tail ratio,
  moments and monthly extremes; Sharpe and drawdown stay the run's. On closed-trade equity the
  summary leads with a warning and the HTML title says so (QuantStats' "win days" drops flat days
  and becomes the trade win rate; `up_days` / `flat_days` count every day).
- **The viewer is the visual side** (`extensions/viewer.py`, `/viewer`): Wiki, SQLite and Runs tabs
  in one loopback app. The Runs tab draws each run's equity (SVG, no libraries) with the
  out-of-sample period shaded, the whole / in-sample / out-of-sample metrics, warnings, trades and a
  link to its tearsheet; sweep trials (`<study>#<n>`) are hidden unless asked for.
- **One stylesheet for Data, Runs and Projects** (`_SQLITE_HTML`'s `<style>`, reused by `_RUNS_HTML` and
  `_PROJECTS_HTML`): colour tokens per theme and one button system, `.btn` + a variant (`primary`, `ghost`,
  `danger`, `danger solid`) + a size (`sm`, `icon`), `.busy` for a spinner; `.input`, `.check`, `.kpi`,
  `.bubble`, `.pill.warn|info`, `.card.danger`, `.head` / `.end` for a card's title row. New markup uses these
  classes, not inline colours. The Wiki tab keeps its own stylesheet (`wiki_viewer._HTML`).
- **options engine = optopsy 2.4.2**, pinned exactly. Equity is closed-trade only (optopsy marks
  nothing daily), which is stated in every result and is why a Sharpe above 3 is flagged.
- **qlib engine runs out of process.** pyqlib brings mlflow, redis, pymongo, gym, cvxpy and jupyter,
  has wheels only up to Python 3.12 and pins libraries differently. It lives in
  `SOPHIE_HOME/quant/envs/qlib` (or `SOPHIE_QLIB_PYTHON`); SOPHIE writes `job.json`, runs
  `workers/qlib_worker.py` with that Python (`-I`, `PYTHONPATH` removed), and reads `report.csv`,
  `ic.csv`, `result.json`. A qlib crash is a failed tool call with the log's last lines.
  LightGBM's defaults depend on the universe: qlib's CSI300 settings (L1 206, L2 581, 210 leaves)
  from 200 instruments, a lightly regularised set below, where those penalties stop trees splitting.
  Days with constant scores have no IC; they are counted (`flat_score_days`) and warned about.
- **qlib data without qlib**: `qlib_data.build` writes qlib's binary layout from any bars dataset
  (calendar = union of dates, per-symbol float32 arrays starting at their calendar index, Windows
  device names prefixed like `qlib.utils.code_to_fname`). Big output goes to `SOPHIE_QUANT_DATA`
  (D: here). `markets` adds instrument lists, either symbols or [symbol, start, end] membership
  periods (point-in-time index membership, the cure for survivorship); `benchmark` merges another
  bars dataset (e.g. SPY) into the folder.
- **Red flags travel with the numbers**: zero or few trades, PSR < 0.95, short samples, Sharpe > 3;
  for qlib also rank IC near zero, negative excess return after costs, and a survivors-only universe.
- **Verified against sophie-option-research** on the 2021 SQLite chain (`D:\sophie-data`): with
  `slippage: mid` and no early exits, SOPHIE (optopsy 2.4.2) and the research repo (optopsy 2.3.0)
  give identical trades (33, $52,941). They differ, rightly, in two places: 2.4.2's default fill is
  `spread` (half the spread), and 2.3.0 lets trades with take_profit / stop_loss run past `exit_dte`
  hunting for the profit target (17 of 30 trades in the test), which flatters its results.

## 5. Recipes

| To add | Do |
|---|---|
| a model provider | `@register("name", local=?)` in `models/providers.py` (or a new module imported by `models/__init__.py`) returning a `BaseChatModel`. Keep its thinking in `additional_kwargs["reasoning_content"]` or content blocks, which `core.messages.reasoning_of` reads. Add a test in `test_parts.py` and a MANUAL models row. |
| a tool | A session-independent `@tool` goes in a module under `tools/`, appended to `DEFAULT_TOOLS` in `tools/__init__.py`. One that needs the workspace or model goes in a `make_*_tools(cwd, …)` factory called from `make_workspace_tools`. If it changes the machine, add it to `APPROVAL_TOOLS` (and to `PLAN_BLOCKED` if plan mode must refuse it), and render it in `ui/approvals.py`. |
| a file format | `@reader(".ext")` in `tools/documents.py` returning text sized for a model: summarise tables, read big files in windows, cut long text with a hint. Its library goes in the `docs` extra, loaded with `_need(module, package)`. A test in `test_documents.py` builds a sample file. |
| a search backend | `@search_backend("name", env="KEY")` in `tools/web.py` returning `[(title, url, snippet)]` |
| an MCP transport | a branch in `extensions/mcp.py:connection()` mapping Claude Code's config to a langchain-mcp-adapters connection |
| a slash command | `@command("/name", "<args>", "help")` in `ui/commands.py`, using only the app's public methods: `info`, `markdown`, `code`, `submit`, `new_thread`, `resume`, `history`, `rebuild`, `rename`, `retitle`, `btw`, `set_mode`, `toggle_mode`, `report_error`. A plugin returns `SlashCommand`s instead. Add it to the help test and the MANUAL commands table. |
| spinner words or tips | `ACTIVITY_VERBS[tool]` (or a prefix ending in `__`) and `TIPS` in `ui/widgets.py` |
| a startup step | `step(label)` then `step(label, "ok"|"warn")` inside the builder in `cli.py` |
| a key | a `Binding` in `SophieApp.BINDINGS` plus an `@guarded("key")` `action_*`; list it in the help line in `ui/commands.py`, the `ui/app.py` docstring and the MANUAL keys table |
| a setting | a `Settings` field, an `ENV_TEMPLATE` entry, a CLI flag if needed, the MANUAL |
| a mode | `MODES`/`MODE_LABEL` in `ui/widgets.py`; its policy in `ui/app.py:_finish` and `action_decide` |
| a subpackage | a folder with an `__init__.py` docstring saying what it is for; absolute imports; keep `ui/` a leaf (`test_structure.py` checks all three) |
| domain agents | a plugin in the domain's own package (see the MANUAL), never in this repo |
| a backtest engine | an `Engine` subclass decorated with `@register` (`name`, `role`, `summary`, `equity_basis`, `native_split` if its params define the OOS period, `version()` ending in `/N` that you bump when results change, `guide()`, `check()`, `run()` returning daily equity and trades with `entry_date` + `pnl`). In this repo: a module in `quant/engines/` listed in `BUILTIN`; elsewhere: an entry point in `sophie_code.quant_engines`. Heavy or conflicting dependencies: subclass `IsolatedEngine` and write a worker script that imports nothing from `sophie_code` (see `qlib.py`). Test on synthetic data in `test_quant.py`. |
| a command SOPHIE should know about | call `tell(app, "<what happened>. Next: <step>")` once it succeeds (§0 rule 3); if the step is shared with a tool or the prompt, put its text in one function (like `bundle.notebooklm_next`) |
| a numbered list | store what was shown (`app.<name>_listing`) and set `app.pick_command = "/<command>"`; resolve `/<command> <n>` against the stored list, not the current order |
| a side model call | `agent.title_llm.invoke(...)` with input cut to `agent.helper_chars(cap)`; run it off the UI thread |
| a viewer setting | a key and its allowed values in `extensions/viewer.py:PREFS`; read it in the page through the `<html>` attribute or `/api/prefs` |
| a page of SOPHIE's wiki | `WikiStore(selfwiki.ROOT).write_page(path="<field>/<slug>", ...)` following `docs/sophie-wiki/SCHEMA.md`; link it from a related page; `lint()` must report no broken links, orphans or index drift (`test_wiki_viewer.py` checks) |
| a dataset role | an entry in `quant/datasets.py:ROLES` (date column, required and optional standard columns), normalisation in `load` if engines need typed columns |

## 6. Testing

**Offline** (`uv run pytest -q`; always run before committing):
- `tests/conftest.py::scripted(*AIMessages)` is a fake chat model that replays the given messages
  through the real deepagents graph.
  - It must be built with `disable_streaming=True`: the fake cannot stream tool-call messages, and
    the TUI streams.
- `test_agent.py` covers the graph and approvals through `run_once`.
- `test_parts.py` covers providers, reasoning, plugins, skills, help, `.env`.
- `test_documents.py` builds a sample of every format (a PDF is written by hand) and checks each
  reader. It also checks `view_image` with a model that records what it was sent.
- `test_titles.py`: when a title is due, cleanup, and the TUI titling a conversation after turn one.
- `test_errors.py`:
  - a raising tool becomes an error result
  - a failed turn gets a report and recovers
  - a raising command keeps the app alive
  - a startup failure writes a report
  - a transient error is retried in place
  - connection errors are recognised through the cause chain
- `test_midturn.py`: mid-turn delivery after a tool result, a late message starting the next turn,
  Esc returning queued messages, `/btw` leaving the thread untouched.
- `test_sql.py`: aggregates, writes impossible (even `WITH … DELETE`), row caps, schema summary.
- `test_mcp.py`: a real stdio server (`tests/fixtures/echo_mcp.py`), config merging and `${VAR}`,
  approvals, trust, a broken server, `/mcp`.
- `test_look.py`: activity verbs, doodle frames, spinner and splash text, startup through the
  splash, a startup failure staying on screen.
- `test_web.py`: a blip and a 503 retried, a 404 not, `web_fetch` refusing binaries unread.
- `test_prompt.py`: Enter sends a multi-line message intact; Shift+Enter, Ctrl+J and `\`+Enter add
  lines.
- `test_structure.py`: `ui/` is a leaf, imports are absolute, every subpackage documents its job.
- `test_tui.py` drives `SophieApp` headlessly with `app.run_test()`. It covers modes, plan flow,
  Ctrl+C/Ctrl+D and resume.
- `test_projects.py`: the store (slugs, threads order, progress parsing), the plugin (prompt, tools,
  thread id from the run config, project skills first), quant run tagging, `/project` through the
  real TUI (open in the project folder, card, thread tracked, off) and a fake app (create, list,
  save, reserved names), one-shot tracking, the viewer's Projects tab.
- `test_quant_research.py`: sweeps on a fake registered engine (in-sample-only scoring beats a
  trade that closes after the cut, study identity and resume, failed / empty trials, refusals),
  DSR, tearsheets (closed-trade warning, no duplicated metrics, threads, old runs' basis).
- `test_viewer.py` / `test_wiki_viewer.py`: Wiki and SQLite tabs, allowlisted ids, read-only SQL,
  DNS rebinding and cross-site POST refusals, non-finite values, the Runs tab and tearsheet route,
  live pushes, `viewer_sql` with dataset names and the configured wiki, `/viewer`.
- `test_quant.py` builds a synthetic option chain in SQLite (Black-Scholes prices, mapped column
  names) and synthetic bars: dataset registry and pushdown, qlib bin layout, spec ids, metrics, the
  options engine end to end (cache, compare, refusals), qlib's look-ahead checks without qlib, the
  worker's imports, tools and plugin. Tests needing optopsy skip where it cannot install.

**Live** (needs the model; do this for anything the model or UI touches):
- `uv run sophie --check`
- one-shot: `uv run sophie -n "<task>" --auto-approve` in a scratch folder with a planted bug, then
  check the file and its tests
- TUI: `scripts/dev/pilot.py <outdir> <workspace> "<prompt>" [--plan]` drives the real app on the
  real model and saves SVG screenshots. Turn them into PNG with headless Chrome
  (`chrome --headless=new --screenshot=out.png --window-size=1500,1150 file:///.../x.svg`) and
  look at them. The pilot uses its own SOPHIE_HOME: copy `quant/datasets.json` into
  `<outdir>/home/quant/` first for a backtest prompt.
- Quant engines against real data (CI cannot install qlib):
  `uv run python -m sophie_code.quant run <spec.json> --force` for the options engine on
  `spx_2021` and the qlib engine on `us_largecap_qlib` (examples in `backtest_guide`). Any change to
  an engine's logic bumps the `/N` in its `version()`, so old stored runs are not reused.

**Definition of done:** offline suite green; a live check for anything touching the model or UI;
PROGRESS entry; DESIGN/MANUAL updated where relevant; committed and pushed.

## 7. Lessons learned (gotchas)

| Symptom | Cause | Rule |
|---|---|---|
| A helper ran at startup with `self.agent` still None | Textual calls any `_on_<event>`/`on_<event>` method when that event fires (`_on_ready` ran on Ready) | never name helpers `on_*`/`_on_*`; `test_app_does_not_shadow_textual_names` checks every class in the app's MRO, mixins included |
| `web_search` / `web_fetch` retries never fired | the tools swallowed every error into a string, so `ToolRetryMiddleware` saw nothing to retry | transient failures (network, timeouts, 429/5xx as `TransientHTTPError`) raise; permanent ones return text |
| `SELECT 'a;b'` rejected, `'a--b'` mangled | regex comment stripping ignored quotes | `tools/sql.py:scan` honours quoted strings and identifiers |
| Selecting text and pressing Ctrl+C did nothing | SOPHIE's priority Ctrl+C (interrupt) shadowed Textual's screen copy binding | `action_ctrl_c` copies a selection first; `on_text_selected` copies on mouse release; right-click (`on_mouse_down`, button 3) pastes, since the app captures the mouse |
| `.env` lost every other setting after SOPHIE set two keys | the model made two `config_set` calls in one step; parallel tool calls run at the same time, and one read the file while the other was rewriting it | file-editing tools take `tools/config.py:_WRITE_LOCK` and write atomically (temp file + `os.replace`) |
| A tool argument is always missing (`missing 1 required positional argument`) | a tool parameter named `config`: LangChain reserves that name for the run config | never name a tool parameter `config` (or `callbacks`, `run_manager`) |
| Tests pass alone but fail in the full suite, finding real user data | a tool wrote `os.environ` (config_set does, so /reload sees it) and the value leaked into later tests | `tests/conftest.py:isolated_environ` snapshots and restores the environment around every test |
| Every stdio MCP server fails with `UnsupportedOperation: fileno` | the stdio client sends the server's stderr to `sys.stderr`, which has no file descriptor under Textual or pytest | open stdio sessions with `errlog=` a log file (`McpHub._open_stdio`) |
| MCP tool fails: "content_and_artifact … two-tuple" | `ainvoke` unwraps the adapter's `(content, artifact)` result to content only | call the adapter tool's `coroutine` directly in the sync wrapper |
| Schema summary hangs on a big SQLite table | `COUNT(*)` scans the whole table | `MAX(rowid)` (approximate only after deletes); exact counts on request through `sql_query` |
| The app never becomes ready, no error shown | a method named `_context` on the App replaced Textual's `MessagePump._context()`, so no message was ever processed | `test_app_does_not_shadow_textual_names` fails on any new name that clashes with `App`; rename it, or add it to the allowlist if the override is deliberate |
| The app hangs after an error was "handled" | overriding `_handle_exception` to swallow errors: Textual has already stopped the failing widget's message loop | catch at SOPHIE's own entry points (`@guarded`); `_handle_exception` only reports, then exits |
| `UnicodeEncodeError: 'gbk'` in a script run with `python -I` | isolated mode ignores `PYTHONIOENCODING` | call `sys.stdout.reconfigure(encoding="utf-8")` in the script |
| `AttributeError: 'tuple' object has no attribute 'items'` at import | a class attribute named `MODES` on the App: Textual uses `App.MODES` for screen modes | never name App attributes after Textual's (`MODES`, `SCREENS`, `BINDINGS`, `CSS`, `TITLE` …); module constants are safer |
| The terminal window title changed or went blank | an attribute named `title` on the App: that is Textual's window title | conversation title is `conv_title`; the window title is set on purpose in `_show_title` |
| `DuplicateIds` after `/clear` or resume | `remove_children()` is deferred; mounting into the log in the same tick races it | clear with `_reset_log(then)`, which remounts in `call_after_refresh` |
| Flaky `NoMatches '#spinner'` in tests | interval timers fire while the app shuts down | timers check `self.query(...)` before `query_one` |
| `No generations found in stream` in tests | `GenericFakeChatModel` cannot stream tool calls | `disable_streaming=True` on the fake |
| Thinking never shows with llama.cpp | `ChatOpenAI` drops `reasoning_content` | use `ChatOpenAICompatible` (models/providers.py) |
| Answer is empty, thinking has it | thinking models (qwen3.5) end with the answer in their reasoning | the UI flags it; `/think off` |
| Server truncates context silently | deepagents assumes 170k tokens | declare `num_ctx` as `max_input_tokens` |
| `ModuleNotFoundError` after adding a dependency | the `uv tool install` copy does not follow the lock | `sophie` runs through `uv run --project`, which syncs |
| `failed to remove … Scripts/sophie.exe … used by another process` on sync | an open SOPHIE window holds the `sophie.exe` wrapper while uv reinstalls the package | the launcher runs `python -m sophie_code`, never the exe |
| Windows paths broken in `.env` | python-dotenv expands backslash escapes in double quotes | single-quote such values |
| `UnicodeEncodeError: 'gbk'` printing | Windows console code page | `PYTHONIOENCODING=utf-8` for scripts; cli reconfigures stdout |
| `a` in plan mode let edits through | the auto key on a command approval switched to auto | in plan mode, only an approved plan leaves plan mode |
| Duplicate 30 GB model download | only the HF cache was checked | search drives for `*.gguf`/`llama-server.exe` first |
| optopsy wanted `rich<15`, Textual `rich>=14.2` | two dependencies' caps meet only at rich 14.x | the lock holds rich 14.3; check both before bumping either |
| `optopsy` cannot be locked for Python 3.11 / 3.14 | optopsy 2.4.2 supports 3.12–3.13 only | an environment marker in the `quant` extra; the options engine reports itself unavailable elsewhere |
| `Relations no longer have fetchone()` | DuckDB 2.0 removed result methods on relations | run SQL on a connection: `con.execute(sql).fetch*()`, never `duckdb.sql(...).fetchone()` |
| A converter failed offline | `INSTALL sqlite` downloads a DuckDB extension on first use | read SQLite through the stdlib (`sqlite3`), hand frames to DuckDB with `register` |
| `--overwrite` could have deleted any folder named by `--out` | `rmtree(dest)` with no check of what dest is | replace only folders carrying the tool's own marker file; refuse source/destination overlap |
| `ResourceInUseException: connection is busy with another call` in `dataset_add` / `backtest` | the model ran two tools in parallel and both used `duckdb.execute`, DuckDB's one module-wide connection, which refuses a second caller instead of waiting | every call opens its own in-memory connection (`datasets._duck()`); never call `duckdb.execute` / `duckdb.sql` directly (`test_parallel_dataset_calls_…`) |
| qlib worker: "filesystem tracking backend … maintenance mode" | recent mlflow refuses `./mlruns` | qlib's exp manager uses `sqlite:///<run>/mlflow.db` |
| Same optopsy config, different trades in two repos | optopsy 2.4 changed the default fill to `spread` and stopped 2.3's early-exit scan from running past `exit_dte` | pin optopsy exactly; the engine version is in every run id |
| qlib's LightGBM on 41 stocks: 3-split trees, scores barely vary | qlib's published params are tuned for CSI300; L1/L2 penalties of 206/581 dominate a small cross-section | preset by `universe_size` (`LGBM_SMALL` below 200) |
| IC looked fine while many days had no IC at all | `corr` is NaN on a day of constant scores and `mean` skips NaN | count `ic_days` / `flat_score_days` and warn |
| `entry_weekdays: []` gave zero trades, no error | validation checked each element, not that there was one | non-empty list of weekdays, else an error |
| Option-type pushdown guessed from names (`"put" in name`) | a future multi-type strategy with "put" in its name would silently lose its calls | exact allowlists `PUT_ONLY` / `CALL_ONLY`; anything else loads both |
| A rerun sweep returned the best params of a different grid | Optuna `load_if_exists` on a name that did not identify the experiment | the study name ends in a hash of spec, grid, oos_start, objective, engine version and data |
| 6 trials covered 4 combinations; DSR counted 6 | TPE re-proposes categorical values | lists use `GridSampler`; N = distinct parameter sets |
| A sweep picked the trial whose big trade closed after the split | in-sample scoring used the whole trial curve, which runs past `end` while trades close | score on equity before `oos_start` and trades closed before it |
| QuantStats "win days" 78.7% on a curve flat 81% of days | QuantStats drops zero-return days | report `up_days` and `flat_days` over all days; warn on closed-trade equity |
| A web page could make the browser run SQL on the viewer | a cross-site `text/plain` POST needs no CORS preflight; the Host check passes | the POST requires `application/json` and a same-origin `Origin` |
| The viewer page failed to load a table | a REAL holding infinity serialised as bare `Infinity`, invalid JSON | non-finite floats go out as strings |
| `/viewer` showed no Wiki tab | `viewer_sql` had started the shared server first without the configured wiki | the tool passes `SOPHIE_WIKI_DIR`; a reused server adopts a wiki store it lacks |
| A 900-point curve was not downsampled to 600 | floor division gave step 1 | ceiling division |
| (operations) a `taskkill /FI "WINDOWTITLE eq *"` to stop a test server | that filter matches every windowed process on the machine | stop test servers by PID (`netstat -ano` → `taskkill /PID`), never by a broad filter |
| A card printed right after `new_thread()` vanished or landed above the banner | `new_thread` clears the log after the next refresh (`_reset_log`), so a synchronous mount races the clear | pass what the new conversation should show as `then` (`new_thread(then)`, `open_project(slug, then)`, `leave_project(then)`) |
| `/project off` mid-turn said "left project" though nothing changed | `leave_project` returned None whether it left or was refused | it returns a bool, and the message runs in `then`, only on success |
| `/project viewer` showed no Wiki tab | it started the viewer with `store=None` | every project route goes through `viewer.open_project_viewer`, which resolves the configured wiki |
| `/project off` left the project set | `Settings.with_` ignores None (it is built for optional CLI flags) | unset with `dataclasses.replace(settings, project=None)` |
| A project's one-shot (`-n`) conversation was missing from project.json | thread tracking lived only in the TUI's turn start | `cli.run_once` records the thread too |
| The research repo's runner and SOPHIE differed on the last days of a backtest year | the lab loaded quotes only to `end`, so open trades were cut at the data end and re-entered as artifacts | SOPHIE loads quotes to end + max DTE + a week for exits only; compare runs away from the window edge |
| A chain dataset could not be backtested: no price column | the unified archive stores no per-row spot | `Dataset.spot` joins the SPX close by date from a bars or series dataset (since 2026-12-24 the archive has `underlying_price`; the join only fills gaps) |
| The newest chain day vanished from backtests, no warning | the spot came from a feature file one day older, and rows without a spot were dropped silently | the chain carries its own spot; lost quote dates are listed in `attrs["dropped_days"]` and warned about |
| `__version__` says 2.2.0, pip says 2.3.0 | optopsy's `__version__` string is stale | read versions with `importlib.metadata.version` |
| A RuntimeWarning printed over the TUI during a backtest | empyrical divides by zero on short samples; `catch_warnings` is not thread-safe and tools run in threads | a process-wide `filterwarnings` for empyrical in `engines/options.py` |
| `/project delete 3` could have hit a different project than the one shown as 3 | the list is ordered by `updated`, which every save (now every turn) restamps | numbers resolve against the listing the command last showed (`app.project_listing`) |
| DeepSeek showed no context meter and summarised only at 170k tokens | LangChain has no profile for DeepSeek, so `max_input_tokens` was None and deepagents fell back to 170k | `KNOWN_WINDOWS` in models/registry.py; `SOPHIE_CONTEXT_WINDOW` for anything else |
| The helper's label was a whole GGUF path and Qwen sampling did not apply | llama-server names its model by file path | `short_model_name` keeps the file name, lower case, without the shard suffix |
| "Free usage limit reached" was retried and then given two recovery turns, all on the same model | it comes as a 429 RateLimitError, which `transient` retried and the turn recovered | `errors.needs_user` recognises refusals only the user can fix; `transient` excludes them and the turn stops with a hint |
| Typing `1` after `/model` sent "1" to the model | numbers only worked as `/model 1` | `app.pick_command`: right after a numbered list, a bare number runs that command with it |
| A UserWarning printed over the screen on every Gemini 4 call | Gemini 4 models use fixed sampling and warn when a temperature is sent | the gemini provider sends none |
| The viewer forgot light mode every time | it kept the theme in localStorage, which is per origin, and each viewer gets a new port | `PREFS` in `SOPHIE_HOME/viewer.json` (`GET`/`POST /api/prefs`, the POST guarded like the SQL one), applied to `<html>` as the page is served; an older localStorage choice is adopted once (`data-prefs="new"`) |
| A refused viewer POST sometimes reached the client as `ConnectionAbortedError` instead of its 403 (a flaky test) | the server answered without reading the request body; on Windows, closing a socket with unread data sends a reset | `do_POST` reads the (capped) body before any answer |
| The checkpoint's `messages` came back empty when reading a conversation outside the agent | langgraph stores the messages channel as deltas in `writes` | `core/transcript.py` rebuilds messages from `writes` (top-level namespace, once per id) |
| deepagents pinned to 0.7.30 in sophie-pipeline | newer deepagents needs `certifi>=2026.10`, which polygon blocks | this repo allows `>=0.7.30`; the pipeline env keeps its pin |

## 8. Safety

| Risk | Control |
|---|---|
| Agent edits files | approval in ask mode; file tools are virtual-rooted at the workspace (`..`, `~` and absolute paths are blocked) |
| Agent runs a harmful command | approval in ask and plan modes; **not sandboxed**; auto mode is an explicit choice. `open_terminal` asks the same way: the window runs the command with the user at the keyboard |
| SOPHIE runs a slash command | `command_view` only for read-level commands; `command_run` asks first (ask mode) and is blocked in plan mode; switching commands wait for the turn to end; `/quit`, `/mode`, `/plan`, `/remote`, `/project delete` are refused (`command_bridge.NEVER`) |
| Non-interactive runs | `-n` rejects gated calls unless `--auto-approve` |
| Point-in-time research | `--as-of` or a plugin's `disable_shell` swaps the shell for a plain filesystem backend |
| Web content as instructions | search and fetch results come back as tool output, never as system prompt |
| Secrets | API keys live only in `SOPHIE_HOME/.env` (outside the repo); never commit them |
| Quant data | datasets are read-only (SQLite opened `mode=ro`; DuckDB only SELECTs); `dataset_add` and `quant_setup` (installs packages, writes big folders) ask first; `backtest` writes only under `SOPHIE_HOME/quant/runs/` |
| Viewer SQL on Parquet/CSV | each query gets a fresh DuckDB with one view over the source, then `enable_external_access=false` with only that folder/file allowed and the configuration locked: `read_text('.env')`, `COPY`, `ATTACH` all fail; plus the read-only statement check, row caps and timeout |
| Viewer project delete | the only destructive route: `POST /api/project/delete` needs JSON, a same-origin Origin and `confirm` equal to the slug; the plan is shown first; NotebookLM notebooks only when ticked. File and conversation routes take a slug and only serve that project's NotebookLM files / conversations |
| Local viewer | loopback only; `Host` must be 127.0.0.1/localhost:<port> (DNS rebinding); the only POST needs JSON and a same-origin `Origin` (no cross-site requests); databases by allowlisted id, never a path from the browser; SQLite read-only with the SQL guard and watchdog; tearsheet route takes a 12-char run id only |
| qlib code | runs in a separate interpreter with `-I` and `PYTHONPATH` removed, with a timeout; a crash or hang there is a tool error, never a SOPHIE crash |
| Misleading results | every result carries red flags (few trades, PSR, Sharpe > 3, survivors, near-zero IC, negative excess after cost); the prompt tells the model to report them and never compute its own numbers |

## 9. Decisions

- **deepagents over a hand-rolled loop.** Its middleware does the hard parts: summarisation, patching
  dangling tool calls after an interrupt, HITL, skills, memory. SOPHIE stays a thin shell.
- **Domain agents behind `task`.** About 35 data tools would crowd a 32k local context; behind
  `task` they cost one line per subagent, and the domain agent keeps its guarantees.
- **Registries, not if/else chains**, for providers, search backends and commands.
- **Plan mode as a tool plus a UI policy**, as in Claude Code, not a separate agent:
  `exit_plan_mode` reuses the approval flow, and the reminder rides on the user message so the
  system prompt stays cacheable.
- **LangChain's fault-tolerance middleware, not a custom wrapper.** The deepagents docs prescribe the
  order (ToolError outside ToolRetry with `on_failure="error"`). SOPHIE supplies only the report
  callback and a `transient` classifier, and model retries escalate to the turn-level recovery.
- **Big tables are read in windows.** Parquet takes its row count and schema from metadata and
  skips whole row groups before the offset. CSV counts lines and reads only the requested rows. A
  5M-row file reads a window in 0.3 s at about +76 MB.
- **Sampling in the client, per model family**, so existing server scripts work unchanged.
- **One home folder** (`~/sophie-code-cache`) for everything the user owns: settings, data, plans.
- **uv for Python packages**: a lock file, a standalone `.venv`, `uv run` at launch.
- **Projects as files plus a prompt section**, not a separate memory system: PROGRESS.md and
  project.json are readable by people, the viewer and the model's own file tools; picking up work
  needs nothing but rebuilding the prompt from them.
- **Backtests by spec, not by code.** The model chooses; tested engines compute. Every engine shares
  one result shape (daily equity, optional trades) so metrics, flags, storage and comparison are
  written once.
- **optopsy as the options engine, not our own**: 40 tested strategies, early exits and slippage
  models; SOPHIE adds the loading, the checks for its silent failures and the shared metrics.
- **qlib out of process, in its own environment**: its dependency tree would break SOPHIE's, and a
  separate interpreter turns any qlib failure into a tool error. Talking through files (job.json in,
  CSV/JSON out) keeps the worker free of `sophie_code` imports.
