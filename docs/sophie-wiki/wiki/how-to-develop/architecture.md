---
path: how-to-develop/architecture
title: "Architecture: packages, dependency rules, modules"
field: how-to-develop
type: reference
date: 2026-12-24
summary: "The package tree, how a turn flows through the code, the dependency rules tests enforce, and every module's job and extension point."
topics: ["architecture", "packages", "modules", "dependency rules", "public API"]
related: [how-it-works/overview, how-to-develop/changing-sophie, how-to-develop/core-internals, how-to-develop/lessons-learned, how-to-develop/plugins, how-to-develop/projects-internals, how-to-develop/quant-internals, how-to-develop/recipes, how-to-develop/research-plugins, how-to-develop/safety, how-to-develop/sophie-data-plugin, how-to-develop/testing]
---

## Overview
SOPHIE is one Python package, `sophie_code`, on LangChain deepagents; the high-level picture is `docs/DESIGN.md` §3. This page is the detail: the tree, the turn's data flow, the rules and each module.

## Packages
| Package | Job |
|---|---|
| `core/` | the agent: `agent.py:build_agent` (model + tools + plugins + middleware + approvals), prompts, threads, titles, mid-turn messages, errors |
| `models/` | providers (`providers.py`), the registry and context windows (`registry.py`), the helper model (`helper.py`), the model list (`catalog.py`), local-server autostart |
| `tools/` | web search and fetch, documents, images, read-only SQL, SOPHIE's own settings (`config.py`) |
| `extensions/` | plugins (`plugins.py`), skills, MCP, the user's wiki, SOPHIE's own wiki (`selfwiki.py`), NotebookLM, the viewer |
| `projects/` | named pieces of work: store, progress, auto-save, the NotebookLM bundle, views |
| `quant/` | datasets, backtest engines, runs, sweeps, tearsheets |
| `ui/` | the terminal UI; the only package that imports Textual |

## Rules that shape the code
- `ui/` is a leaf: nothing else imports it (checked by `tests/test_structure.py`).
- Registries instead of if/else chains: providers, search backends, commands, engines, document readers.
- Plugins add tools, prompt sections, commands and subagents without editing the core.

## Tree and data flow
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

## Modules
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

## The developer pages
| Page | What it holds |
|---|---|
| [[how-to-develop/changing-sophie|Changing SOPHIE: the rules]] | DESIGN.md §0 in short: what every change must do |
| [[how-to-develop/core-internals|Core internals]] | a turn in the code, error layers, mid-turn messages, SQLite, MCP, modes, models and windows, settings |
| [[how-to-develop/projects-internals|Projects internals]] | the store, switching, auto-save, numbered lists, runs per project |
| [[how-to-develop/quant-internals|Quant internals]] | the run pipeline, datasets, engines, sweeps, tearsheets, the viewer's quant side |
| [[how-to-develop/plugins|Plugins and extension points]] | the plugin API, built-ins, entry point groups, registries |
| [[how-to-develop/research-plugins|Research plugins]] | the three plugin repos, what the core gives them, the skeleton, the kit plan |
| [[how-to-develop/sophie-data-plugin|The Sophie data plugin]] | sophie-pipeline's plugin in its own environment |
| [[how-to-develop/pipeline-plugin|The pipeline plugin]] | the pipeline's jobs from any window: registry, subprocess runs, approvals |
| [[how-to-develop/recipes|Recipes]] | how to add each kind of thing |
| [[how-to-develop/testing|Testing]] | the offline suite, live checks, definition of done |
| [[how-to-develop/lessons-learned|Lessons learned]] | every gotcha already hit and its rule |
| [[how-to-develop/safety|Safety controls]] | each risk and what controls it |

## Related
- [[how-to-develop/plugins|Plugins and extension points]]
- [[how-to-develop/core-internals|Core internals]]
- [[how-to-develop/recipes|Recipes]]
- [[how-to-develop/changing-sophie|Changing SOPHIE: the rules]]
- [[how-it-works/overview|How SOPHIE works]]
