---
path: how-to-develop/core-internals
title: "Core internals: turns, errors, models, MCP, settings"
field: how-to-develop
type: component
date: 2026-12-24
summary: "How the core is built: a turn in the code, the error layers, mid-turn messages, SQLite, MCP, modes, models, context windows and the helper, the context meter, CI, settings precedence."
topics: ["turn", "errors", "fault tolerance", "midturn", "MCP", "modes", "context window", "helper model", "settings"]
related: [how-to-develop/architecture, how-to-develop/lessons-learned, how-it-works/turn-lifecycle]
---

## Overview
The code side of [[how-it-works/turn-lifecycle|a turn]] and of the parts around it.

## A turn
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

## Errors never end SOPHIE
Each one writes `SOPHIE_HOME/errors/<time>-<Type>.txt` (error, phase,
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

## Talking while it works
(`core/midturn.py`, as in Claude Code):
- **A message typed during a turn** is queued (`Inbox`). `InboxMiddleware.before_model` delivers it
  before the model's next step, which always comes after tool results, so it never splits a tool call
  from its result. It is wrapped in `MIDTURN_TEMPLATE`, and the UI marks it "✓ delivered mid-turn".
- **A message that arrives after the model's last step** starts the next turn (`_finish` →
  `_run_queued`). After Esc, undelivered messages go back into the prompt instead.
- **`/btw <question>`** answers from `transcript()` of the conversation, with `title_llm`, in its own
  worker, in parallel with the turn. It has no tools and is never written to the thread.

## SQLite
(`tools/sql.py`):
- `sql_query` opens the file with `mode=ro` plus `PRAGMA query_only`, accepts one
  SELECT/WITH/PRAGMA/EXPLAIN/VALUES statement, caps rows (200, at most 2000), and interrupts after 60 s.
- `describe` (also `read_document` on a `.db`/`.sqlite` file) counts rows with `MAX(rowid)`, which is
  instant at any size, instead of `COUNT(*)`.
- Databases can live anywhere, e.g. a big one on another drive: read-only tools accept absolute paths.

## MCP
(`extensions/mcp.py`, a built-in plugin):
- Config comes from `SOPHIE_HOME/mcp.json` and `<project>/.mcp.json`, in Claude Code's format, with
  `${VAR}` expanded.
- Each server gets one session on a background asyncio loop, kept for the process and reused across
  `/model` rebuilds. Stdio servers are opened with the `mcp` client directly, with stderr going to
  `SOPHIE_HOME/logs/mcp-<server>.log`.
- Tools are named `mcp__<server>__<tool>` and wrapped so the synchronous graph can call them.
- They ask for approval (`Plugin.ask_before`) unless the server has `"trust": true`. A failing
  server is listed under `/mcp`, and the others still load.

## Modes
(`MODES` in ui/widgets.py; Shift+Tab cycles them, `/plan` toggles plan):

| Mode | write/edit | execute | how it ends |
|---|---|---|---|
| ask | approval | approval | — |
| auto | approved | approved | — |
| plan | refused automatically | approval | the model calls `exit_plan_mode(plan)` |

- On a plan approval, `y` switches to ask mode and `a` to auto mode. The plan is saved to
  `SOPHIE_HOME/plans/`.
- `a` on any other approval made in plan mode approves that one action only. Only an approved plan
  leaves plan mode.

## Models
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

## Context windows and the helper model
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

## Context meter
`Agent.context_window` is the model profile's `max_input_tokens`: `num_ctx` for
local models, LangChain's profile for hosted ones, or None. The UI keeps `context_used` as the latest
AI message's input plus output tokens (`usage_metadata`), recomputed from history on resume. The
status bar renders `widgets.context_meter`, coloured at 60% and at `SUMMARISE_AT` = 85%, where
deepagents summarises.

## CI
`.github/workflows/ci.yml` runs on every push and PR, on Ubuntu and Windows: `uv sync
--all-extras --locked`, `ruff --select F`, and the offline suite.

## Settings
- Precedence: CLI flag > process env > `SOPHIE_HOME/.env` > default.
- `init_home` runs before `Settings()` is built.
- The `.env` uses single quotes for values with spaces or backslashes, because python-dotenv reads
  single quotes literally.

## Related
- [[how-to-develop/architecture|Architecture]]
- [[how-to-develop/lessons-learned|Lessons learned]]
- [[how-it-works/turn-lifecycle|A turn (how it works)]]
