# SOPHIE — design: the entry point

Read this first, before working on SOPHIE or one of her plugins. It holds the rules every change follows
(§0), where things are (§2), the high-level design (§3) and the decisions behind it (§5). The detail (each
module, recipes, testing, gotchas, safety) is in the **how-to-develop** part of SOPHIE's own wiki
(`wiki/how-to-develop/` in its own repo, `F:\workspace\sophie-wiki`); §4 maps it. The skill `.agents/skills/sophie-code-dev/SKILL.md`
points here, so Claude Code, agy and SOPHIE herself find it.

> **Keep it current.** A change to the high-level design, a rule or a decision updates this file in the same
> commit. A change to a module's detail updates its how-to-develop page. A change users would notice updates
> `docs/MANUAL.md` and the how-it-works page. Every change gets an entry in `docs/PROGRESS.md` (newest first).
> Wiki pages are written through `WikiStore.write_page` (the wiki repo's `SCHEMA.md` says how).

---

## 0. Rules for changing SOPHIE (read first, follow every time)

Whoever changes SOPHIE (a person, Claude Code, agy, SOPHIE herself) follows these. Each came from a
real mistake or a decision the user made; the details are in the sections named.

**Before**
1. Read this file, then `docs/PROGRESS.md` for where work stopped. Make the change through the matching
   recipe (wiki `how-to-develop/recipes`); add to a registry, never branch existing code for one case.
2. Look at `git status` and `git log -5` first: other agents work in this repo at the same time. Never
   commit, revert or rewrite their uncommitted files unless the user asks (see "Committing" below).

**What SOPHIE must know (the model's side of every feature)**
3. **She knows what commands did, and commands are part of the conversation.** Every command typed runs
   through `app.run_command`: its line and output are saved with the conversation (`core/transcript.py`)
   and noted for her. A command that changes something also calls `tell(app, note)` (`ui/commands.py`,
   `app.tell_model`) with what happened and the obvious next step. Notes reach her with the next message.
3b. **She can run the commands herself** (`command_view` / `command_run`, `core/command_bridge.py`). A new
   command gets its access level in `command_bridge.access`: `read` (lists, status: at once, no approval),
   `run` (changes something: asks first; `/remote` too, the user's call, 2026-12-31), `after` (switches the model, conversation or project: asks, then
   runs when her turn ends, never under a running turn) or `never` (the user's own controls: quit,
   permission modes, deleting). Unknown and plugin commands default to `run`. A command with a
   dedicated tool says so in its `never` reason (`/project save` → `project_progress`).
4. **Every artifact says what it is for and what comes next.** A tool's docstring says when to use it;
   its reply states the next step (e.g. `projects/bundle.py:notebooklm_next`: the bundle is for
   NotebookLM; add it, then ask NotebookLM for a summary). Share that text between the command's note,
   the tool and the prompt instead of writing it three times.
5. **She can answer questions about herself.** A change that makes a page of SOPHIE's own wiki
   (its own repo: SOPHIE_SELF_WIKI_DIR, default `sophie-wiki/` beside this repo) wrong updates that page,
   through `WikiStore.write_page`, committed in the wiki repo; a new part gets a page in
   `how-it-works/` (what it does, how to use it) and in `how-to-develop/` (how it is built). Research has its own part, `research/`.
   The user's own wiki (SOPHIE_WIKI_DIR) is never used for SOPHIE's docs.
5b. **A research summary lives in the user's wiki, one copy** (the user's call, 2026-12-25): a paper's summary
   is its wiki page (sophie-paper-research); a project's findings, NotebookLM's explanation, a study's write-up
   are `synthesis/<project>-<topic>` pages marked `project: <slug>` (`project_research_save`,
   `projects/research.py`). No copy in a project folder or a plugin's store; every viewer tab that shows one
   renders the wiki page (the Projects tab, the Papers tab), and links open it in the Wiki tab (`/?page=`).
5c. **Every research project is connected** (the user's call, 2026-12-28): area → project → studies and runs. It has a `kind` (which
   gives it its viewer tab), a state, a result line, a conclusions and a methods page in the user's wiki (data, cleaning, models, costs,
   tests, code, limits), and its Monitor cards if it is followed forward. `/project check` must be empty before research is called done.
   **New research goes through ten steps** (question, how others did it, compare and choose, data check, simple test, detailed research,
   validation, a second opinion from another model, AI as a helper, freeze and follow; the second opinion may send the work back to an earlier step): `projects/steps.py` is the one table of what each step leaves in the wiki.
   `project_update(step=)` refuses a step until the earlier ones have left their pages, the study tools refuse a study before step 5
   (`study_gate`) and at step 5 until the stop-or-go rule is saved. That rule is recorded (`Project.bars`) and cannot change once the result is in;
   runs made before it are counted and shown, not blocked. **Every step from 1 to 8 writes down its result** (the user's call, 2026-12-29): a section with result,
   decision and where the detail is on the project's one `step-results` page, or the next step is refused; the project's page shows them.
   A new study (step 1 again) has its own page, `step-results-2` (`Project.study`), and an earlier study's page does not count for it.
   **Studies run side by side** (the user's call, 2027-01-01): one is in focus (`study`, `step`, `reached`), the others wait as they were in
   `Project.other_studies`, times included; `project_update(study=n)` (`sophie research update --study n`) brings one into focus, the gates are its own, and the
   check lists a waiting study's gaps by its number. The project's page opens with a Studies card (in focus, open or done, result, page: `steps.studies_section`). A research project
   created since that day at step 0 is a gap in the check (`HELD_FROM`). The prompt, `/project check` and the project's page read the same table. Older projects have step 0 and are not held to it.
   **A closed project says why its result differs from the papers** (the user's call, 2026-12-30): its conclusions page has a section
   `Why it differs from the papers` (`research.PAPERS_SECTION`), or `project_update(state="closed")` refuses and the check names the gap.
   The page templates and all the rules: wiki `research/rules`; SOPHIE's prompt leads every new project there. A tab for a new kind of research is a `ViewerTab(kind=...)`, never a new page style.
   **Other agents go through the same gates** (the user's call, 2026-12-31): `sophie research` (`projects/research_cli.py`) calls the project
   plugin's own tools without a model, and its `status` prints SOPHIE's own brief, so Claude Code or Antigravity cannot skip a step by
   writing pages directly. A new research tool or gate is added to the plugin, never only to the command line; AGENTS.md and the skill
   `.claude/skills/sophie-research` point every agent there.
   **Other agents can talk to a running SOPHIE** (the user's ask, 2026-12-31): `sophie send` leaves a file in the window's mailbox
   (`core/mailbox.py`), which goes through the same inbox as the user's mid-turn messages. It always says which agent wrote it, and it is
   never the user: it cannot answer `ask_user` or an approval, and is never run as a command. A new way in keeps those three.
5e. **Ideas for later research go in one register** (the user's call, 2026-12-30): one table on the page `synthesis/research-ideas` of the user's
   wiki (`projects/ideas.py`), written with `idea_save`, read with `ideas_list` (a built-in plugin, loaded with or without a project) and shown
   by the viewer's core Ideas tab. An idea becomes a project only when work starts; a parked question is a row, not a project at step 1.
5d. **She proposes her own improvements.** When her tools, engines, data or instructions hold her back (a
   workaround, a proxy for what a tool cannot do, a missing feature, a misleading reply), she finishes the task
   and calls `sophie_propose` (`core/improvements.py`): a text file in `SOPHIE_HOME/improvements/`, opened for the
   user like an error report; the same gap again is added to the open proposal. The user's call (2026-12-25):
   improvements are surfaced, never left in a log. Whoever builds one sets its `status:` to done.
5f. **She asks instead of guessing** (the user's call, 2026-12-31): one question at a time through `ask_user`, after looking for the answer, in
   auto mode too. No answer: her suggestion, recorded as an assumption, never as an approval. Every way in drives `core/ask.py:Pause`; a new one does too.
6. **She can set herself up.** A new setting goes in `Settings`, `ENV_TEMPLATE`, and, when it goes with
   others (a provider's key, provider and model), in `tools/config.py:RECIPES`, so a pasted key and a
   plain request are enough. Keys are saved with `config_set` and never repeated back.
7. **Prompt text stays small.** The system prompt is built from sections and stays cacheable: per-turn
   reminders ride on the user message (`PLAN_REMINDER`, `command_notes`). Rules needed only for rare work
   (how to write a wiki page) belong in that work's own file (a schema, a skill), not in every prompt.

**Cost, models and failures**
8. **Repeated side calls use the helper** (`agent.title_llm` / `agent.helper`; wiki `how-to-develop/core-internals`), never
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
12f. **Several SOPHIE windows run at once** on one `SOPHIE_HOME`: a read-modify-write of a shared file (a
    registry, `.env`, `project.json`, `PROGRESS.md`, the wiki's page + index + log, a proposal) holds
    `core/files.py:file_lock(path)` (an OS lock in the temp folder, released if the process dies, re-entrant)
    around the read and the `atomic_write`; a thread lock alone covers one process. SQLite files get a busy
    timeout; `run_spec` locks the run's folder. `tests/test_parallel.py` races real processes.
12h. **SOPHIE restarts on new code by exiting** (the user's ask, 2027-01-01: she runs all day): `launch.py` is the parent of every interactive SOPHIE. The child
    writes what to come back to, exits by itself, and the parent pulls, syncs, checks and starts the next one. The parent imports the standard
    library only, and `sophie_code/__init__.py` stays lazy, or Windows could not replace a package it holds. No process is ever killed.
    **She knows her own code** (the user's ask, 2027-01-01): `SOPHIE_CODE_DIR`, `sophie_code_status` (read-only, with the choices), and a blocked `/upgrade` gives
    her one turn to look and ask. Nothing of it discards a change; a new choice goes in `core/update.py:status`.
    A window state worth keeping over a restart goes in `ui/update.py:_update_state` and `_update_back`.
12b. **Shared small helpers live once**: cut text with `core/text.py` `clip`, never `s[:n] + "…"` by hand;
    lay items out across the screen with `columns`; a JS helper every viewer tab needs goes in `viewer.py`
    `COMMON_JS` (`__COMMON_JS__`), not a copy per page.
    **A page is a list of parts** (`drawParts`), a table a list of columns (`tableHtml`), headline numbers a list (`kpis`): a new
    metric, column or section is one more entry, never an edit inside a long template. What Python knows goes on a project's page as
    data, a section (`views.SECTIONS`, `ViewerTab.sections`: kpis, table, steps, text, chart), with no page code; the `steps` kind is
    a step list whose text is Markdown, clamped at 7 lines with Show all (`wireClamps`). Math is `wiki_viewer.MATH_JS`, in both the Wiki tab
    and `COMMON_JS`: a page that shows Markdown renders `$…$` through it (`mdRender` does).
    **A project's audio is one big button per file** (the user's ask, 2027-01-01, v0.48.7): anything under `notebooklm/audio/` gets a
    `Listen to the summary` card right under the headline, a click to play it in a new tab, labelled by the file's language
    suffix (`viewer_projects.py:audioPart`). A project without audio shows no such part. The audio itself is SOPHIE's own: a
    plain-language script of the conclusions, local Qwen3-TTS (free), re-transcribed to check what it says (wiki
    `how-it-works/audio-summary`).
12e. **Startup shows plugins as a grid**: a plugin sets `badge` (a few words beside its name) and `attention`
    (what only the user can fix, in yellow); `banner` is the one line `/plugins` shows.
12f. **What a folder brings is not trusted**: a program or permission named in a project's own files (`.mcp.json`) starts
    only after the user allowed exactly that entry; the choice is kept in SOPHIE_HOME, never in the folder, and only the user
    can make it (`command_bridge`: `never`).
12g. **A plugin for one research area says so** (`Plugin.kinds`; taken from its viewer tab's `kind` when empty): `plugins.fit` leaves
    its tools, prompt and subagents out of projects of other areas. Tool descriptions are the largest part of every request.
    A plugin every project needs has no kinds; one that does several jobs is several plugins.
12c. **A large feature that is a domain of its own is a separate package, in its own repo**, found by SOPHIE
    through entry points: `sophie_code.plugins` (tools, prompt, commands), `sophie_code.quant_engines` (an
    engine) and `sophie_code.viewer_tabs` (a viewer tab: `ViewerTab`, page via `tab_html`). It imports SOPHIE's
    modules but does not depend on the `sophie-code` package (no cycle; SOPHIE is in its dev group). It is
    installed as **a git-source extra in this lock** (`papers`: sophie-paper-research; `factor`:
    sophie-factor-research; `options`: sophie-option-research; `portfolio`: sophie-portfolio-research): change it there, test there, push, then
    `uv lock --upgrade-package <name>` here. While you develop one editable (`uv pip install -e <repo> --python
    .venv`), any `uv run` / `uv sync` puts the locked release back: test with `.venv`'s python, reinstall after.
    CI runs each plugin's suite against every core commit. **What two plugins need goes in the core** (the kit: `Study`,
    `IsolatedEngine`, `ViewerTab`, …), never a copy in each. The repos, the kit and the skeleton:
    wiki `how-to-develop/research-plugins`; what is still copied: `docs/plans/plugin-kit.md`.
12d. **Wiki pages keep frontmatter they don't manage**: `WikiStore.write_page` keeps every key outside
    `MANAGED_FIELDS` and takes `extra=`; `set_fields` changes a few keys. A plugin's state on a page is flat
    `<plugin>_*` keys (the parser reads no nested maps), written only by that plugin's tools: the plugin
    claims the prefix in `wiki.OWNED_PAGES`, and `wiki_write_page` refuses such pages, naming the plugin's
    tool (a regeneration once went around `paper_save`).
12g. **No strategy lives in this repo** (the user's call, 2026-12-28): the Monitor tab (`extensions/monitor.py`) shows cards
    made by the user's own file (`SOPHIE_MONITORS`). A new strategy is a function in that file, never a change here.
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
17. **Definition of done** (wiki `how-to-develop/testing`): offline suite green; a live check for anything the model or UI touches
    (a real question to SOPHIE for model-facing text); `docs/PROGRESS.md` entry; DESIGN, MANUAL and
    SOPHIE's wiki updated where they changed; version bumped in `pyproject.toml`, `sophie_code/__init__.py`
    and `uv.lock`; committed and pushed.

## 1. What SOPHIE is

A light terminal coding agent in the spirit of Deep Agents Code (`dcode`) and Claude Code. The package is about
16,000 lines of Python, 3,500 of them the quant layer. It is built on LangChain **deepagents**, which provides the
agent loop, file tools, shell, subagents, summarisation, memory and skills. SOPHIE adds:
- a to-do list with notes, and questions to the user;
- a Textual UI;
- model providers tuned for local models, and a helper model for side calls;
- web tools and document readers;
- three modes (ask, auto, plan);
- resumable conversations, and one home folder for settings and data;
- projects (named pieces of work picked up where they stopped);
- a quant research layer (named datasets, tested engines run from specs, one results store);
- a local read-only web viewer;
- two wikis (the user's, and her own);
- NotebookLM and Telegram;
- plugins for whole domains.

| Goals | Non-goals |
|---|---|
| Code in any repo: read, edit, run, test, search the web | Feature parity with dcode or Claude Code |
| Local first (llama.cpp Qwen4), hosted models too | A web UI; multi-user or server use |
| Approval before anything changes the machine | Sandboxing (the shell runs on the host, behind approvals) |
| Show the model's work: thinking, tools, subagents | Domain knowledge in the core (it goes in plugins; quant is generic: data access, engines, metrics, studies, not strategies) |
| Backtests the model cannot get subtly wrong: specs in, tested engines out | Writing strategies or research conclusions for the user |
| Extensible without editing core files | |

## 2. Start here (environment and state)

| What | Where |
|---|---|
| Repo | `F:\workspace\sophie-code` → github.com/haotianwudev/sophie-code (public) |
| Python env | the repo's own `.venv`, managed by **uv** from `uv.lock` (Python from `.python-version`) |
| `sophie` command | `~/.local/bin/sophie.cmd` → `uv sync` then `uv run --no-sync --project <repo> python -m sophie_code` (written by `scripts/install-windows.ps1` / `install.sh`); `.venv` re-syncs from the lock on every launch, and a sync blocked by another open window is skipped with a note |
| Desktop shortcut | `scripts/install-shortcut.ps1`: Windows Terminal → `sophie` in a chosen folder |
| User data | `~/sophie-code-cache/` (`SOPHIE_HOME`): `.env`, `threads.sqlite`, `plans/`, `AGENTS.md`, `skills/`, `quant/`, `projects/`, `papers/`, `options/`, `viewer.json`, `errors/` |
| Quant data | big files stay where they are (`D:\sophie-data\…`); built folders go to `SOPHIE_QUANT_DATA` = `D:\sophie-data\qlib\`; the qlib environment is `SOPHIE_HOME/quant/envs/qlib` |
| Local model | Qwen4-35B-A3B GGUF + `mmproj-F16.gguf` (vision) on llama.cpp :8080; `SOPHIE_SERVER_CMD` in `.env` starts it when it is down |
| Research plugins | `F:\workspace\sophie-paper-research`, `sophie-factor-research`, `sophie-option-research`, `sophie-portfolio-research`: the `papers`, `factor`, `options` and `portfolio` extras (git sources in `uv.lock`) |
| Data plugin | sophie-pipeline `sophie_agent/deep/plugin.py`, launched with `sophie-data` (the pipeline's own uv env, `sophie-pipeline/.venv`) |
| Pipeline plugin | sophie-pipeline `plugin/` (the `pipeline` extra): the pipeline's jobs from any window; checkout from `SOPHIE_PIPELINE_DIR` |
| Where work stopped | `docs/PROGRESS.md`; plans in `docs/plans/` |

```bash
uv sync --all-extras                 # create/refresh .venv from uv.lock (plugins included)
uv run pytest -q                     # offline suite, no model needed (210 tests, about a minute)
uv run sophie --check                # live: endpoint up and tool calling works
uv add <pkg> / uv lock --upgrade     # dependencies: always through uv, commit uv.lock
uv run python -m sophie_code.quant status   # quant: engines ready?, datasets, stored runs
```

## 3. High-level design

### 3.0 The whole in one picture

![How SOPHIE is built: ways in, the agent core, built-in parts and plugins, the quant core, what is kept, the viewer](img/design.svg)

How research runs through it (rule 5c):

![The ten research steps, from the question to following a strategy forward](img/research-steps.svg)

Both are plain SVG files in `docs/img/`: change them with the design.

### 3.1 Packages

```
sophie_code/
  cli.py  config.py   entry point (flags, one-shot -n, --check, resume) · Settings, SOPHIE_HOME, .env
  core/               the agent: build_agent (model + tools + plugins + middleware + approvals), prompts,
                      threads and titles, mid-turn messages, other agents' messages, questions to the user, to-do progress,
                      errors and recovery, transcripts, command bridge, file paths and backends
  launch.py           `python -m sophie_code`: the small parent process that restarts SOPHIE on new code (/upgrade)
  cli_send.py         `sophie send`: a message from another agent to a running SOPHIE
  models/             providers (registry), context windows, the helper model, the /model list, server autostart
  tools/              web, documents, images, read-only SQL, SOPHIE's own settings, commands, terminal windows
  extensions/         plugins API, skills, MCP, the user's wiki, SOPHIE's wiki, NotebookLM, the viewer
  jobs/               the job desk's client: tools, /jobs, `sophie jobs`; the desk itself is sophie-pipeline's jobdesk service
  projects/           named pieces of work: store, research steps, progress, auto-save, NotebookLM bundle, delete
  quant/              datasets, engines (optopsy, qlib, isolated), runner, store, sweeps, tearsheets, studies
  ui/                 the Textual app: the only package that imports Textual
  telegram.py         the phone bridge (one owner: an OS lock held while the process lives)
  telegram_format.py  Markdown to the HTML Telegram shows on every client; answers and approvals go through it
evals/                small tasks for a real model, run by hand (`python -m evals.run`); checks are plain Python
```

### 3.2 A turn

```
  ui/app.py ──graph.stream(updates|messages|custom)──►  core/agent.py: create_deep_agent(
  cli.py    ◄──Command(resume=decisions)──────────────     model      models.build_model(settings)
                                                          tools      deepagents built-ins + SOPHIE's tools + plugin tools
                                                          middleware InboxMiddleware + fault_tolerance(reporter)
                                                          backend    / workspace · /~sophie/ SOPHIE_HOME
                                                          subagents  general-purpose + plugin subagents
                                                          interrupt  APPROVAL_TOOLS + Plugin.ask_before
                                                                     + ask_user, answered with "respond" (core/ask.py))
                                                            ▲
                         extensions.load_plugins(PluginContext(settings, llm, cwd, as_of))
```

Input becomes a command, a skill, a shell line or a message. A worker thread streams the graph, approvals
interrupt it, and errors become reports and recovery turns, never a crash. Detail:
wiki `how-to-develop/core-internals`.

### 3.3 Extending SOPHIE: registries and plugins

Everything that comes in kinds is a **registry**: providers, search backends, commands, document readers,
engines, dataset roles, viewer settings. A new kind is an entry, never a branch. A **plugin** is
`load(ctx) -> Plugin | None` (tools, prompt section, commands, subagents, approvals). A domain is a plugin in its
own package, found through entry points:

```
SOPHIE core (sophie-code)                         one environment: sophie-code/.venv
 ├─ built-in plugins: mcp · wiki · selfwiki · viewer · notebooklm · quant · project
 ├─ the kit (PLUGIN_API 5): Plugin/SlashCommand/list_command/needs/require_api · ViewerTab(shared_header)/
 │    COMMON_JS mdRender/stageStrip/kpis/tableHtml/stepsHtml/wireClamps/drawParts, .sections · datasets · run_spec/RunStore/sweep/walk_forward · Engine/IsolatedEngine
 │    · filter_dates/check_filter · Study · atomic_write · WikiStore OWNED_PAGES · notebooklm create/add_file/ask
 ├─ sophie-paper-research   sophie_code.plugins + viewer_tabs (Papers, Books) (papers extra)
 ├─ sophie-factor-research  sophie_code.plugins + quant_engines         (factor extra)
 ├─ sophie-option-research  sophie_code.plugins + quant_engines + viewer_tabs (options extra)
 ├─ sophie-portfolio-research  sophie_code.plugins + quant_engines + viewer_tabs (portfolio extra)
 └─ sophie-pipeline plugin/  sophie_code.plugins + viewer_tabs (pipeline extra): jobs.toml, runs through the
                             pipeline's python in a subprocess, real runs only after approval

sophie-pipeline (its own uv env: numpy 1.x, polygon's certifi cap)
 └─ sophie_agent/deep/plugin.py via sophie-data: core Sophie agents as task subagents, chain archive tools
    shares with SOPHIE only files: the SPX archive, sync_status.json (Dataset.status), the dataset registry
```

Generic pieces (study records, marking, cost models, walk-forward, the viewer's shared page parts) belong in
the core; domain pieces in the plugin; data in sophie-pipeline. The `pipeline` plugin lets any window see and,
with the user's approval, run the pipeline's jobs through the pipeline's own env (wiki `how-to-develop/pipeline-plugin`).
The review of 2026-12-24
(`docs/plans/plugin-kit.md`) lists what the plugins still copy and the order to move it. Detail:
wiki `how-to-develop/plugins` and wiki `how-to-develop/research-plugins`.

### 3.4 The main designs, in one paragraph each

- **A thin shell on deepagents.** The loop, summarisation, HITL, skills and memory are deepagents'. SOPHIE
  adds the UI, providers, tools, approvals policy and plugins. The file backends are deepagents' too, with
  one difference (`core/backends.py`): the virtual-path check runs on the path without Windows' `\\?\`
  prefix, which `Path.resolve()` can return while another process is making the folder, so an ordinary file
  is never refused as outside its root.
- **Errors never end SOPHIE.** Tool errors become results the model reacts to. Transient failures are
  retried. A failed turn writes a report and gets at most two recovery turns. A refusal only the user can fix
  stops with a hint.
- **Small, cacheable prompt.** The system prompt is built from sections; per-turn reminders and command notes
  ride on the user message. Side calls go to the helper model.
- **Projects are files plus a prompt section.** `project.json` and `PROGRESS.md` are readable by people, the
  viewer and the model. Opening a project rebuilds the agent from them. Progress is auto-saved after every turn.
  Detail: wiki `how-to-develop/projects-internals`.
- **Backtests by spec, not by code.** The model fills a spec; tested engines run it; the runner adds the same
  metrics and red flags to every result. Runs are content-addressed (engine version, data fingerprint, dates,
  `oos_start`, params) and stored once. `oos_start` splits in-sample from out-of-sample. Sweeps tune before it
  and never judge. A study writes its hypothesis and kill criteria first and runs its holdout once.
  Detail: wiki `how-to-develop/quant-internals`.
- **Heavy libraries out of process.** qlib and anything whose dependencies clash with SOPHIE's run as a worker
  under another interpreter (`IsolatedEngine`: job.json in, files out), so a crash there is a tool error.
- **The viewer is the visual side, read-only.** It is one loopback web app: Wiki, Data, Runs and Projects
  tabs, plus plugin tabs. The Projects page is `extensions/viewer_projects.py` (`COLUMNS`, `PARTS`). Settings are saved on the server, and the only destructive route is guarded.
- **Two wikis.** The user's wiki (SOPHIE_WIKI_DIR) holds their subject. SOPHIE's own wiki holds herself, in two
  parts: **how it works** (`how-it-works/`, what each part does, which she answers users from) and **how to
  develop** (`how-to-develop/`, how each part is built). The viewer's Wiki tab browses either one (a switch,
  `?wiki=sophie`); the two never mix in her tools or answers.

### 3.5 Dependency rules (enforced by `tests/test_structure.py`)

- `ui/` is a leaf: only `cli.py` imports it, to start the app.
- Imports inside the package are absolute.
- Every subpackage's `__init__.py` says what it is for.
- Plugins declare commands with `SlashCommand`, so they never import the UI at module level.
- Worker scripts import nothing from `sophie_code`.
- `quant/` imports pandas, duckdb and engine libraries inside functions, so SOPHIE starts without the quant
  extra.
- The public API (`from sophie_code import Agent, Plugin, PluginContext, Settings, build_agent`) stays stable:
  sophie-pipeline's data plugin uses it.

## 4. Where the detail lives

| To know | Read |
|---|---|
| where work stopped, what is next | `docs/PROGRESS.md`; `docs/plans/*.md` |
| research: the rules and checklist; what was tried, what failed, each project's plan and log | wiki `research/rules`, `research/overview` |
| how to use SOPHIE (every command, key, setting) | `docs/MANUAL.md`; wiki `how-it-works/` (start at `how-it-works/overview`) |
| every module's job and extension point, the package tree | wiki `how-to-develop/architecture` |
| a turn in the code, error layers, mid-turn, SQLite, MCP, modes, models and windows, settings | `how-to-develop/core-internals` |
| projects: store, switching, auto-save, numbered lists | `how-to-develop/projects-internals` |
| quant: run pipeline, datasets, engines, sweeps, tearsheets, optopsy and qlib notes | `how-to-develop/quant-internals` |
| plugins and registries; the research plugin repos and the kit; the pipeline's data and pipeline plugins | `how-to-develop/plugins`, `how-to-develop/research-plugins`, `how-to-develop/sophie-data-plugin`, `how-to-develop/pipeline-plugin` |
| how to add each kind of thing | `how-to-develop/recipes` |
| offline and live testing, definition of done | `how-to-develop/testing` |
| every gotcha already hit | `how-to-develop/lessons-learned` |
| risks and their controls | `how-to-develop/safety` |
| the rules below, in short | `how-to-develop/changing-sophie` |

Wiki pages are at `<SOPHIE_SELF_WIKI_DIR>/wiki/<path>.md` (here `F:\workspace\sophie-wiki`); SOPHIE reads them
with `sophie_wiki_read`.

## 5. Decisions

- **deepagents over a hand-rolled loop.** Its middleware does the hard parts: summarisation, patching
  dangling tool calls after an interrupt, HITL, skills, memory. SOPHIE stays a thin shell.
- **Domain agents behind `task`.** About 35 data tools would crowd a 32k local context; behind
  `task` they cost one line per subagent, and the domain agent keeps its guarantees.
- **DeepSeek V4.1 Flash through Vercel AI Gateway is the default model** (2027-01-01, the user's call: the Token Pass pays for it;
  OpenCode Zen was the default from 2026-12-29, for cost, and stays a provider). DeepSeek's own API stays a
  provider of its own. It thinks at `high` effort (`max` for a day, then back), unless the user tunes it (`/think <level>`, `SOPHIE_THINK_EFFORT`; 2027-01-01, the user's call; `providers.THINKING`, one entry per model family).
- **Vercel Token Pass through a provider of its own, `vercel`** (2027-01-01, the user's ask); its key is `VERCEL_AI_GATEWAY_API_KEY`, a name that says whose it is (`AI_GATEWAY_API_KEY` is read too). Vercel picks what pays; SOPHIE sends no routing.
  A hard cap is the key's own "Restrict to Token Pass only", not a SOPHIE setting.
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
- **SOPHIE's own wiki is its own local repo**, like the user's quant wiki (2026-12-25): docs grow faster than
  code and are written by several agents, so they get their own history and commits; the public code repo
  keeps DESIGN, MANUAL and PROGRESS only. `selfwiki.find_root` finds it (SOPHIE_SELF_WIKI_DIR, else
  `sophie-wiki/` next to the repo); without it the plugin and the viewer's switch stay off and its tests skip.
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
- **A plugin kit in the core, not a template repo** (2026-12-24 review): a template copies the shared pieces
  into every plugin, so a fix needs one commit per repo; the core owns them once (`docs/plans/plugin-kit.md`).
- **The job desk is its own service in sophie-pipeline** (`jobdesk`, 2027-01-01, the user's call): started at logon, independent of SOPHIE, it
  restarts itself on new code; SOPHIE is its client (its local API, `jobs/client.py`). It first ran on APScheduler inside SOPHIE (v0.39 to v0.47).
- **Scheduled jobs run on APScheduler** (2027-01-01, the user's call), not through Windows Task
  Scheduler, and work like a fund's batch desk. APScheduler 3 only keeps the time; the state is in our own SQLite record, because its job store
  knows neither as-of days nor order nor deadlines. Each run is a process of its own, so an update or a closed window never ends one, and a
  day is never run twice. Jobs are the user's (`SOPHIE_HOME/jobs/jobs.json`); none lives in this repo. Exchange days come from
  `exchange_calendars`, which has to be updated each year for China's holidays: the desk says so when a calendar ends.
- **Evals are our own Python, not promptfoo** (2026-12-28): the checks need SOPHIE's real agent, files and project state in a
  sandbox, and no Node. They are run by hand (a model's answers vary and hosted ones cost money); CI tests only the runner and
  that no check passes when nothing was done.
- **Research summaries in the user's wiki, not in projects** (2026-12-25, the user's call): two copies drift
  (spx-write-rules had its findings only as project files the wiki never saw). The wiki is what the user reads,
  links and searches; projects and viewer tabs point at its pages.
- **NotebookLM is one-time use** (2026-12-25, the user's call): a temporary notebook per question, left in
  the account (at the 80-notebook cap `create()` deletes SOPHIE's oldest first, never the user's); no notebook ids,
  saved answers or NotebookLM pages are kept. What holds goes into SOPHIE's own
  write-up (a paper page, a project's findings) in her words. The kit's create/add_file/ask serve it.
- **Books give research angles, not summaries, for any quant strategy research** (2026-12-25, the user's call; SPX
  options were only the starting point): a book page in the user's wiki
  holds what can help the research and the strategy (angles and when they apply, parameters, evidence,
  references), with several research labels, in the paper plugin (`book_*`, the Books tab), not a plugin of its
  own: it shares the rubric, NotebookLM use and the backlog. Every number and chapter is checked in the book's
  own text (`book_find`): NotebookLM's citation marks are not chapters. Claude Code runs it without SOPHIE through
  `sophie-papers book-*`.
- **DESIGN.md is the entry point; the detail is in the wiki** (2026-12-24, the user's call): DESIGN holds the
  rules, the high-level design and the decisions; SOPHIE's wiki has three parts, `how-it-works/`, `how-to-develop/` and
  `research/`, so SOPHIE answers users and developers from the same pages, section by section.

