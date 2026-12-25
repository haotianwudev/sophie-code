---
path: how-to-develop/lessons-learned
title: "Lessons learned (gotchas)"
field: how-to-develop
type: reference
date: 2026-12-24
summary: "Every bug already hit, its cause and the rule that prevents it: Textual name clashes, DuckDB connections, optopsy versions, Windows encodings, the viewer."
topics: ["gotchas", "lessons", "bugs", "Textual", "DuckDB", "Windows"]
related: [how-to-develop/core-internals, how-to-develop/quant-internals]
---

## Overview
Read before changing the UI, the quant layer or the viewer. Add a row when a new one is hit.

## Lessons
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
| deepagents held below a release in sophie-pipeline | newer deepagents needs `certifi>=2026.10`, which polygon's cap blocks | this repo allows `>=0.7.30`; the pipeline (uv since 2026-12-24) lets the resolver pick the newest that fits, no hard pin |

## Related
- [[how-to-develop/core-internals|Core internals]]
- [[how-to-develop/quant-internals|Quant internals]]
| A plugin under development lost its editable install mid-check | `uv run` (not only `uv sync`) brings `.venv` back to `uv.lock`, which pins the plugin's last locked release | while someone develops a plugin editable, run tests with `.venv/Scripts/python.exe -m pytest`; after any `uv run`/`uv sync`, `uv pip install -e <repo> --python .venv` |
| `python -m sophie_code.extensions.viewer` served no plugin tab (404), with no error | run as `-m`, the file is loaded twice (`__main__` and the module); plugins build the module's `ViewerTab`, and `isinstance` against `__main__.ViewerTab` dropped them silently | `viewer_tabs` checks the module's class, `__main__` runs the imported module's `main`, and failures go to `TAB_ERRORS` (`test_plugin_tabs_load_when_the_viewer_runs_as_a_script…`) |
