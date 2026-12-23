# SOPHIE — design and developer guide

This is the one document to read before working on SOPHIE. It is written as a working skill: read
it top to bottom and you can carry on development without other context. The skill file
`.agents/skills/sophie-code-dev/SKILL.md` points here, so Claude Code, agy and SOPHIE itself find it.

> **Keep it current.** Any change to the architecture, a module's job, an extension point, a
> workflow, or a lesson learned updates this file in the same commit. Changes users would notice go
> in `docs/MANUAL.md`; every change gets an entry in `docs/PROGRESS.md` (newest first).

---

## 1. What SOPHIE is

A light terminal coding agent in the spirit of Deep Agents Code (`dcode`) and Claude Code. It is
about 1,600 lines of Python on top of LangChain **deepagents**, which provides the agent loop, file
tools, shell, todos, subagents, summarisation, memory and skills. SOPHIE adds:

- a Textual UI (thinking, tool rows, approvals, todos, spinner)
- model providers tuned for local models
- web tools
- three modes: ask, auto and plan
- conversations you can resume
- one home folder for settings and data
- a plugin seam for domain subagents

| Goals | Non-goals |
|---|---|
| Code in any repo: read, edit, run, test, search the web | Feature parity with dcode or Claude Code |
| Local first (llama.cpp Qwen4), hosted models too | A web UI; multi-user or server use |
| Approval before anything changes the machine | Sandboxing (the shell runs on the host, behind approvals) |
| Show the model's work: thinking, tools, subagents | Domain knowledge in the core (it goes in plugins) |
| Extensible without editing core files | |

## 2. Start here (environment and state)

| What | Where |
|---|---|
| Repo | `F:\workspace\sophie-code` → github.com/haotianwudev/sophie-code (public) |
| Python env | the repo's own `.venv`, managed by **uv** from `uv.lock` (Python from `.python-version`) |
| `sophie` command | `~/.local/bin/sophie.cmd` → `uv run --project <repo> python -m sophie_code` (written by `scripts/install-windows.ps1` / `install.sh`). uv re-syncs `.venv` from the lock on every launch, so a new dependency never breaks the command. |
| Desktop shortcut | `scripts/install-shortcut.ps1`: Windows Terminal → `sophie` in a chosen folder |
| User data | `~/sophie-code-cache/` (`SOPHIE_HOME`): `.env`, `threads.sqlite`, `plans/`, `AGENTS.md`, `skills/`, `sophie.ico` |
| Local model | Qwen4-35B-A3B UD-IQ3_S GGUF plus `mmproj-F16.gguf` (vision) via llama.cpp on :8080. The start command lives in `.env` as `SOPHIE_SERVER_CMD`, and SOPHIE starts it when it is down. |
| Data plugin | sophie-pipeline `sophie_agent/deep/plugin.py`, launched with `sophie-data` (poetry env of the pipeline) |
| Status, next steps | `docs/PROGRESS.md` |

```bash
uv sync --all-extras                 # create/refresh .venv from uv.lock
uv run pytest -q                     # offline suite, no model needed (~3 s)
uv run sophie --check                # live: endpoint up and tool calling works
uv add <pkg> / uv lock --upgrade     # dependencies: always through uv, commit uv.lock
```

## 3. Architecture

```
┌─ TERMINAL ────────────────────────────────────────────────────────────────────┐
│  cli.py      flags · one-shot (-n, piped) · --check · -c/--resume · home init │
│  tui.py      SophieApp (Textual): transcript · thinking · tool rows ·         │
│              approvals · todos · spinner · status · modes (ask/auto/plan)     │
│  commands.py slash-command registry; /<skill> dispatch                        │
└───────────────┬───────────────────────────────────────────────────────────────┘
                │ graph.stream(updates | messages | custom, subgraphs=True)
                │ Command(resume={"decisions": [...]}) after an approval
┌─ AGENT ───────┴─ agent.py · build_agent(settings, cwd, as_of, checkpointer) ──┐
│  model ....... models.build_model: provider registry                         │
│  tools ....... deepagents built-ins + tools.DEFAULT_TOOLS + plugin tools     │
│  prompt ...... prompts.build_prompt: sections + plugin sections              │
│  backend ..... CompositeBackend:  /  workspace (shell or files only)         │
│                                   /~sophie/  SOPHIE_HOME (memory, skills)    │
│  subagents ... general-purpose (deepagents) + plugin subagents               │
│  approvals ... interrupt_on: write_file, edit_file, execute, exit_plan_mode  │
└───────────────┬───────────────────────────────────────────────────────────────┘
                │ plugins.load_plugins(PluginContext(settings, llm, cwd, as_of))
┌─ PLUGINS ─────┴─ entry point "sophie_code.plugins" · --plugin · SOPHIE_PLUGINS
│  Plugin(subagents, tools, prompt, commands, disable_shell, usage, banner)    │
└───────────────────────────────────────────────────────────────────────────────┘
```

Dependencies point one way: `cli`/`tui` → `commands` → `agent` → `models`/`tools`/`plugins`/
`prompts`/`skills` → `config`. Nothing below the UI imports Textual. The one-shot runner and the
TUI share `agent.py`.

### Modules

| Module | Job | Extension point |
|---|---|---|
| `config.py` | `Settings` (env defaults, `with_` for CLI overrides); `SOPHIE_HOME`; `.env` template, `init_home`, legacy `~/.sophie` move | add a field + an `ENV_TEMPLATE` line |
| `models.py` | provider registry; `ChatOpenAICompatible` (keeps `reasoning_content`); `SAMPLING` presets; `check_model`; `ensure_server` | `@register("name", local=True)`; `SAMPLING["family"]` |
| `tools.py` | `web_search` (backend registry), `web_fetch`, `exit_plan_mode`; per-session `read_document` and `view_image` (`make_workspace_tools(cwd, llm)`); `resolve_path` | append to `DEFAULT_TOOLS`, or to `make_workspace_tools` if a tool needs the workspace or model; `@search_backend` |
| `documents.py` | readers for PDF, docx, pptx, xlsx/xls, csv/tsv, parquet, json, ipynb; tables summarised, text cut at `max_chars` | `@reader(".ext")` |
| `prompts.py` | system prompt from sections; `PLAN_REMINDER` | add a section |
| `skills.py` | discover `SKILL.md` folders (personal > `.agents/skills` > `.claude/skills`) | a new source in `agent.skill_sources` |
| `plugins.py` | `Plugin`, `PluginContext`, discovery and loading | entry point `sophie_code.plugins` |
| `agent.py` | assembles the deep agent; `approve`/`reject`; plan-mode policy (`PLAN_BLOCKED`) | `APPROVAL_TOOLS`, `MEMORY_FILES`, `SKILL_DIRS` |
| `errors.py` | debug reports (`Reporter`), `open_report`, `transient`, `fault_tolerance` (LangChain's ModelRetry/ToolError/ToolRetry middleware wired to reports), `recovery_prompt`, `MAX_RECOVERY` | `TRANSIENT` names; the middleware list |
| `messages.py` | text and thinking out of any provider's messages | new provider formats |
| `threads.py` | sqlite checkpointer, thread ids, recent threads | |
| `titles.py` | conversation titles: a `sophie_titles` table in threads.sqlite; due after turn `FIRST`, then every `EVERY` turns; manual titles stick | `FIRST`, `EVERY`, `PROMPT` |
| `commands.py` | slash commands as a registry; `run_skill` | `@command("/name", ...)`, `Plugin.commands` |
| `tui.py` | the Textual app; public methods for commands | |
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
| `ModelRetryMiddleware` | transient model errors (timeouts, connection, 429/5xx) | retries twice with backoff; then raises to the turn (`on_failure="error"`) |
| turn (`tui._worker`, `cli.run_once`) | anything the graph raises | report. If the server is down, `ensure_server` restarts it. Then a recovery turn (`recovery_prompt`), at most `MAX_RECOVERY`=2 in a row, reset by a clean finish or a new user message. |
| `@guarded` UI entry points | errors in input, keys, commands, worker→UI callbacks | report; the app carries on |
| `SophieApp._handle_exception` | anything else in Textual | report, then exit cleanly (Textual has already stopped that widget's message loop) |
| `cli.main` | startup | report, exit code 1; falls back to a printed traceback if even the report fails |

All workers use `exit_on_error=False`. `/clear`, `/resume` and `/model` are refused while a turn
runs or waits for approval (`_busy`). `!cmd` runs in a worker, never on the UI thread.

**Modes** (`MODES` in tui.py; Shift+Tab cycles them, `/plan` toggles plan):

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

**Settings.**
- Precedence: CLI flag > process env > `SOPHIE_HOME/.env` > default.
- `init_home` runs before `Settings()` is built.
- The `.env` uses single quotes for values with spaces or backslashes, because python-dotenv reads
  single quotes literally.

## 5. Recipes

| To add | Do |
|---|---|
| a model provider | `@register("name", local=?)` in models.py returning a `BaseChatModel`; keep its thinking in `additional_kwargs["reasoning_content"]` or content blocks (`messages.reasoning_of` reads both); add a test in `test_parts.py`; a MANUAL §6 row |
| a tool | a `@tool` in tools.py, appended to `DEFAULT_TOOLS`. If it changes the machine, add it to `APPROVAL_TOOLS` (and to `PLAN_BLOCKED` if plan mode must refuse it), and render it in `tui._ask`. |
| a file format | `@reader(".ext")` in documents.py returning text sized for a model (summarise tables, cut long text with a hint); its library goes in the `docs` extra and is loaded with `_need(module, package)`; a test in `test_documents.py` that builds a sample file |
| a search backend | `@search_backend("name", env="KEY")` returning `[(title, url, snippet)]` |
| a slash command | `@command("/name", "<args>", "help")` in commands.py, using only the app's public methods (`info`, `markdown`, `code`, `submit`, `new_thread`, `resume`, `history`, `rebuild`, `set_mode`, `toggle_mode`). Add it to the help test and MANUAL §5. |
| a key | a `Binding` in `SophieApp.BINDINGS` plus `action_*`; list it in the help line in commands.py, the tui.py docstring, and MANUAL §5 |
| a setting | a `Settings` field, an `ENV_TEMPLATE` entry, a CLI flag if needed, MANUAL §9 |
| a mode | `MODES`/`MODE_LABEL` in tui.py; its policy in `_finish` and `action_decide` |
| domain agents | a plugin in the domain's own package (see MANUAL §10), never in this repo |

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
- `test_tui.py` drives `SophieApp` headlessly with `app.run_test()`. It covers modes, plan flow,
  Ctrl+C/Ctrl+D and resume.

**Live** (needs the model; do this for anything the model or UI touches):
- `uv run sophie --check`
- one-shot: `uv run sophie -n "<task>" --auto-approve` in a scratch folder with a planted bug, then
  check the file and its tests
- TUI: `scripts/dev/pilot.py <outdir> <workspace> "<prompt>" [--plan]` drives the real app on the
  real model and saves SVG screenshots. Turn them into PNG with headless Chrome
  (`chrome --headless=new --screenshot=out.png --window-size=1500,1150 file:///.../x.svg`) and
  look at them.

**Definition of done:** offline suite green; a live check for anything touching the model or UI;
PROGRESS entry; DESIGN/MANUAL updated where relevant; committed and pushed.

## 7. Lessons learned (gotchas)

| Symptom | Cause | Rule |
|---|---|---|
| The app never becomes ready, no error shown | a method named `_context` on the App replaced Textual's `MessagePump._context()`, so no message was ever processed | `test_app_does_not_shadow_textual_names` fails on any new name that clashes with `App`; rename it, or add it to the allowlist if the override is deliberate |
| The app hangs after an error was "handled" | overriding `_handle_exception` to swallow errors: Textual has already stopped the failing widget's message loop | catch at SOPHIE's own entry points (`@guarded`); `_handle_exception` only reports, then exits |
| `UnicodeEncodeError: 'gbk'` in a script run with `python -I` | isolated mode ignores `PYTHONIOENCODING` | call `sys.stdout.reconfigure(encoding="utf-8")` in the script |
| `AttributeError: 'tuple' object has no attribute 'items'` at import | a class attribute named `MODES` on the App: Textual uses `App.MODES` for screen modes | never name App attributes after Textual's (`MODES`, `SCREENS`, `BINDINGS`, `CSS`, `TITLE` …); module constants are safer |
| The terminal window title changed or went blank | an attribute named `title` on the App: that is Textual's window title | conversation title is `conv_title`; the window title is set on purpose in `_show_title` |
| `DuplicateIds` after `/clear` or resume | `remove_children()` is deferred; mounting into the log in the same tick races it | clear with `_reset_log(then)`, which remounts in `call_after_refresh` |
| Flaky `NoMatches '#spinner'` in tests | interval timers fire while the app shuts down | timers check `self.query(...)` before `query_one` |
| `No generations found in stream` in tests | `GenericFakeChatModel` cannot stream tool calls | `disable_streaming=True` on the fake |
| Thinking never shows with llama.cpp | `ChatOpenAI` drops `reasoning_content` | use `ChatOpenAICompatible` (models.py) |
| Answer is empty, thinking has it | thinking models (qwen3.5) end with the answer in their reasoning | the UI flags it; `/think off` |
| Server truncates context silently | deepagents assumes 170k tokens | declare `num_ctx` as `max_input_tokens` |
| `ModuleNotFoundError` after adding a dependency | the `uv tool install` copy does not follow the lock | `sophie` runs through `uv run --project`, which syncs |
| `failed to remove … Scripts/sophie.exe … used by another process` on sync | an open SOPHIE window holds the `sophie.exe` wrapper while uv reinstalls the package | the launcher runs `python -m sophie_code`, never the exe |
| Windows paths broken in `.env` | python-dotenv expands backslash escapes in double quotes | single-quote such values |
| `UnicodeEncodeError: 'gbk'` printing | Windows console code page | `PYTHONIOENCODING=utf-8` for scripts; cli reconfigures stdout |
| `a` in plan mode let edits through | the auto key on a command approval switched to auto | in plan mode, only an approved plan leaves plan mode |
| Duplicate 30 GB model download | only the HF cache was checked | search drives for `*.gguf`/`llama-server.exe` first |
| deepagents pinned to 0.7.30 in sophie-pipeline | newer deepagents needs `certifi>=2026.10`, which polygon blocks | this repo allows `>=0.7.30`; the pipeline env keeps its pin |

## 8. Safety

| Risk | Control |
|---|---|
| Agent edits files | approval in ask mode; file tools are virtual-rooted at the workspace (`..`, `~` and absolute paths are blocked) |
| Agent runs a harmful command | approval in ask and plan modes; **not sandboxed**; auto mode is an explicit choice |
| Non-interactive runs | `-n` rejects gated calls unless `--auto-approve` |
| Point-in-time research | `--as-of` or a plugin's `disable_shell` swaps the shell for a plain filesystem backend |
| Web content as instructions | search and fetch results come back as tool output, never as system prompt |
| Secrets | API keys live only in `SOPHIE_HOME/.env` (outside the repo); never commit them |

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
