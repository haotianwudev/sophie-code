# SOPHIE — progress log

Newest first. Each entry says what changed, how it was verified, and what is next. Keep it current:
every change that ships adds an entry here in the same commit (see AGENTS.md).


## 2027-01-01 — v0.48.12: `/handoff` and `handoff_to_new_session`: plan a new task and start a fresh session to keep context light

- **Why:** the user's ask: when a new task arrives, SOPHIE should know how to make a plan and start a fresh session to work on it so context stays light, via both a `/` command and her own tool.
- `tools/plan.py`: added `save_plan_file`, `handoff_prompt`, `HANDOFF_NEW_TASK` / `HANDOFF_CURRENT_TASK`, and the `handoff_to_new_session(plan, title="")` tool (registered in `tools/__init__.py:DEFAULT_TOOLS` and `core/agent.py:APPROVAL_TOOLS`, not `PLAN_BLOCKED`).
- `ui/commands.py` & `core/command_bridge.py`: added `/handoff [task]` (alias `/fresh`) under `Modes & planning`; marked `never` in `command_bridge.py` (`use handoff_to_new_session`).
- `ui/app.py`, `ui/approvals.py`, `telegram.py`: added `queue_handoff` / `_start_handoff` (runs at `_finish` after the current turn ends, clears old context via `new_thread`, names the new thread when a title is given, and automatically submits the saved plan), plan approval rendering for TUI and Telegram, and shared `save_plan_file` in `_save_plan`.
- `core/prompts.py`: added guidance in `CODING` (and `PLAN_REMINDER`) so SOPHIE proactively plans and calls `handoff_to_new_session` when a new distinct task arrives in a conversation with earlier work.
- **Verified:** `tests/test_handoff.py` (5 tests covering registration/bridge/prompt, helpers & no-window fallback, LLM-initiated handoff in `ask` mode, `/handoff` in `auto` mode, `/fresh` in `plan` mode, and TUI/Telegram approval formatting); `uv run pytest tests/test_handoff.py tests/test_tui.py tests/test_command_tools.py tests/test_telegram.py tests/test_structure.py tests/test_wiki_viewer.py -q`; `uvx ruff check --select F` clean on all touched files.
- **Docs:** `docs/MANUAL.md` §6 & §7, wiki `how-it-works/commands-and-notes`.
- **Next:** nothing.


## 2027-01-01 — v0.48.11: a project's studies run side by side, and its page opens with a Studies card

- **Why:** the user's asks. First: "I cannot see study 1" (starting a second study folded the first away and wiped its step times).
  Then: "we can have multiple study for this project, update viewer and research steps to handle that". They chose side by side over one at a time.
- `projects/store.py`: `Project.other_studies` keeps every study but the one in focus as it was left (`{n: {step, reached, outcome, left}}`).
  `update(study=n)` parks the focus and picks n up; a new number starts fresh times. `reached` no longer starts over on a switch.
- `projects/plugin.py`: `project_update(study=n)`:
  - it refuses a study that is not there, and `study=` together with `step=1`;
  - it gates `step=` on that study's own step and step-results page;
  - `step_text` names the studies that wait ("Other studies wait, side by side: study 1 at step 3; project_update(study=n) ...").
- `projects/steps.py`:
  - `studies_section`: a `table` section at the top of the project's page, one line per study: in focus, open or done; reached; when; result; step-results link. A finished study's result is its kept result line, else its Step 8 or 7 result; an open one's is its newest step.
  - `earlier_sections`: an open study's step list shows unfolded; a finished one's folds.
  - `section`: a study's own page's results win over another's.
  - `next_study` never reuses a number that is parked.
- `projects/check.py`: a waiting study's unmet steps are gaps named `study n: ...`. `research_cli.py`: `--study` on `step` and `update`; replies name `sophie research update <slug> --study n`.
- **Verified:** `tests/test_research_projects.py::test_studies_run_side_by_side` (new: park, focus back, per-study gates, the other untouched, check by number, numbering, the shell flag). `test_a_second_study_needs_its_own_step_results` was extended with the card, the open-study section and each study's own results. Whole suite below.
  Live: china-indicator-alpha's Study 1 record was rebuilt from its saved times through `ProjectStore.update(other_studies=...)`. Its payload now has `studies` (Study 1 done, step 10, result line; Study 2 in focus), `steps` and the folded `steps-study-1`.
- **Docs:** DESIGN §0 5c, MANUAL (research steps), wiki `how-it-works/projects-and-progress`, `how-to-develop/projects-internals`, `research/rules`.
- **Next:** a viewer already open keeps the old page until its SOPHIE restarts (`/upgrade`).


## 2027-01-01 — v0.48.10: a Telegram 409 in the first seconds after a restart is retried quietly, never shown

- **Why:** the user pasted the window's error after `/upgrade` to v0.48.8 and asked to fix it:
  `remote poll error: TelegramError: HTTPStatusError: Client error '409 Conflict' for url
  'https://api.telegram.org/bot<token>/getUpdates'`. Cause found in the data: a restart starts the new process while the
  old process's last long poll (15 s) may still be open at Telegram, and Telegram answers 409 to the first getUpdates
  that arrives beside it (`threads.sqlite`: the note lands at the start of the conversation after each `/upgrade`, 16:01
  and 19:11 on 2027-01-01, and stayed in the conversation across the restart). No second SOPHIE was polling: the OS lock
  was held by the window that owns the bot, and `getUpdates(timeout=0)` answered 200. The same note also came in the
  morning after the 07:35 `/upgrade` (the other thread).
- `telegram.py`: `RemotePoller._loop` counts a 409 within `GRACE_S` (30 s from the loop's start) as that overlap —
  retried after 2 s, never reported, no message lost (Telegram keeps undelivered updates). A 409 after the grace is
  another poller holding the bot and is reported **once**, then retried after 30 s, as before (`_said_conflict`).
- **What was tried and reverted:** stopping the poller on the window's unmount (`on_unmount` -> `stop_remote`). It cut
  the overlap but broke `test_sophie_attaches_telegram_herself_and_the_answer_reaches_the_phone`, which asserts the
  poller is still alive after the TUI closes (a closed app in a test is not a dead process), and a window that closes
  for good should not hand the bot to whatever else is running. The grace alone fixes what the user saw.
- **Verified:** `tests/test_telegram.py` 23 passed; `test_a_409_is_reported_once_and_retried_slowly` (grace 0: one call,
  one message) and new `test_a_409_right_after_a_restart_is_silent_and_polling_carries_on` (grace 1 s: silent retries
  while the old poll lingers, then the update arrives). `uvx ruff check --select F` clean on the changed files.
- **Docs:** MANUAL section 15, the "After /upgrade" bullet; wiki `how-it-works/telegram`.
- **Next:** the 409 the user saw needs no action; the next `/upgrade` should show no `remote poll error` line.

## 2027-01-01 — Wiki viewer: sortable page list, defaulting to file change time

- **Why:** the user's ask: "for wiki viewer, we should be able to sort and default sort is file change time".
- `extensions/wiki_viewer.py`: added `PAGE_SORTS` registry (`mtime` — Changed newest, default;
  `mtime_asc` — Changed oldest; `title` — Title A–Z; `category` — Field & title; `words` — Longest),
  included each page's file `mtime` in `/api/pages`, and wired `sort=` query handling (browsing defaults
  to `mtime`; search keeps relevance order unless a sort is explicitly chosen). Added a `#pageSort`
  selector in the sidebar `Pages` header and compact change-time display (`fmtMtime`, with full local
  timestamp on hover) on each sidebar item.
- `extensions/viewer.py`: forwarded `sort=` on `/api/pages` and added `wiki_sort` to `PREFS` (persisted
  in `SOPHIE_HOME/viewer.json` via `/api/prefs` and injected via `data-wiki-sort` in `with_prefs`).
- **Verified:** `tests/test_wiki_viewer.py::test_wiki_pages_default_sort_is_mtime_and_other_sorts_work`
  and `tests/test_viewer.py::test_light_mode_is_saved_across_viewers_and_ports` (`uv run pytest
  tests/test_wiki_viewer.py tests/test_viewer.py tests/test_structure.py -q`: 26 passed);
  `uvx ruff check --select F` clean on all touched files.
- **Docs:** `docs/MANUAL.md` §14, wiki `how-it-works/viewer`.
- **Next:** nothing.


## 2027-01-01 — v0.48.9: ↑ ↓ in the prompt recall the prompts you sent before, as in Claude Code

- **Why:** the user's ask: "implement last message using up and down button like claude code".
- `core/prompt_history.py` (new): the prompts of this SOPHIE_HOME in `prompt_history.json`, oldest first,
  `LIMIT` 200, one prompt capped at `MAX_CHARS`; `appended` (a repeat of the last one is kept once, blank
  dropped, the oldest fall off) is pure so a test can check it; `load` / `add` — `add` holds `file_lock`
  around its read and write (several windows write the same file) and writes with `atomic_write`. A
  missing or broken file is an empty history.
- `ui/prompt.py`: `PromptBox.past` (the prompts ↑ recalls; not `history`, which is Textual's own undo
  history of the box — the first try shadowed it and `TextArea._watch_has_focus` raised `'list' object has
  no attribute 'checkpoint'`), `remember(text)` and `_recall(up)`. ↑ outside the "/" menu recalls only on
  the **first** line of the box, ↓ only on the **last**, so a multi-line prompt keeps ↑ ↓ for moving in
  its text; from the prompt ↓ past the newest gives back what was being typed (`_draft`), and any other
  key (or setting `.value`, or a paste) stops browsing. Nothing before the first prompt: the key is still
  used, so the cursor does not move either. While the "/" menu is open ↑ ↓ still move in it.
- `ui/app.py`: `_remember_prompt` in `on_prompt_box_submitted` (every prompt sent from the box, including
  `/command` and `!shell`, but not an approval's y / n / a and not a question's answer) adds it to the box
  and to the file (an `OSError` there is shown as a row, never stops the prompt: the box still recalls it);
  `_load_prompt_history`, called once from `ui/boot.py:_after_ready` (the box is not rebuilt by `/reload`,
  `/project`, `/resume` or `/clear`, so its list stays what it is).
- **Verified:** `tests/test_prompt.py`: `test_prompt_history_keeps_texts_once_and_caps_them` (dedupe, trim,
  cap at 200, a blank adds nothing, a broken file reads as `[]`);
  `test_up_and_down_recall_the_prompts_sent` (two prompts sent through the real app, ↑ ↑ ↑ ↓ ↓, a draft
  restored, ↑ inside a two-line prompt moves the cursor at (0,3), the "/" menu keeps ↑, the file holds
  both) and `test_the_prompts_of_the_last_window_can_be_recalled_at_start`. `pytest tests/test_prompt.py
  -q` 9 passed (the two newest guard the crash: `test_prompt_box_does_not_shadow_a_textual_attribute`
  compares PromptBox's own names with `vars(TextArea())` — the instance's, which
  `test_app_does_not_shadow_textual_names` cannot see, since it reads class attributes and
  `TextArea.history` is set in `__init__`; `test_the_prompt_keeps_textuals_own_undo_history` checks
  that after a focus `prompt.history` is still an `EditHistory` and `past` its own list. The guard
  bites: a copy of `prompt.py` with the recall list named `history` again fails it, `clashes ==
  ['history']`); `pytest tests/test_prompt.py tests/test_tui.py tests/test_command_menu.py
  tests/test_copy_paste.py -q` 30 passed; whole suite `pytest -q`: **501 passed, 6 failed, 1 skipped** —
  the 6 are the environmental ones that also fail on a clean HEAD (config_get sources, model catalog,
  kit plugin tabs, mcp, parts, wiki gates).
- **Docs:** MANUAL §2 (`prompt_history.json` in the SOPHIE folder), §7 (the ↑ ↓ row); `ui/prompt.py`,
  `ui/app.py` and `ui/commands.py` (the `/help` keys line); wiki `how-to-develop/architecture` (ui row) and
  `how-it-works/turn-lifecycle` (the prompt's keys); wiki `how-to-develop/lessons-learned` (a row for the
  shadowed `history`: the instance-level name clash, and the two tests) and `how-to-develop/testing`
  (`test_prompt.py`'s new checks).
- **Next:** nothing; `/upgrade` picks it up.

## 2027-01-01 — v0.48.8: the host-path tests read the same on Linux

- **Why:** CI was red on `ubuntu-latest` at v0.48.6 and v0.48.7: `tests/test_paths.py` (v0.48.3) fed a POSIX `tmp_path`
  into `to_virtual()` / `HostPathMiddleware._fixed()`, and a host path is only one written the Windows way (a drive,
  a UNC share, or `~`) — on POSIX an absolute path starts with `/` and cannot be told from a virtual one, so
  `host_path()` returned None. The failure was hidden until now: the `Lint (pyflakes rules)` step stopped CI before
  the tests ran, and I had only just fixed the unused import that broke it (v0.48.6).
- `tests/test_paths.py`: the two failing tests use drive-shaped literals (`C:/Users/runner/...`) with the same
  assertions, so they read the same on both platforms; the two end-to-end tests that build `/C:/…` from a real
  `tmp_path` are marked Windows-only, because on Linux they would pass without exercising the fix at all.
  (Checked on Linux by replaying `to_virtual` with posix semantics, since no Linux machine is reachable here.)
- **Verified:** `pytest tests/test_paths.py -q` 8 passed; `uvx ruff check --select F sophie_code tests` clean.
  Not the product code: `core/paths.py` is right — a POSIX absolute path must stay a virtual path.
- **Next:** nothing; watch CI go green on both platforms.


## 2027-01-01 — v0.48.7: a project's audio is two big buttons right under its headline

- **Why:** the user's ask: the two narration files of `china-lottery-veto` (English and Chinese summaries read aloud)
  were two plain rows in a table inside a closed fold, and the user asked for "two buttons to open them".
- `extensions/viewer_projects.py`: a new part `audio` in `PARTS`, placed **second** (right after the headline card, before
  the long research-steps sections) and drawn only when the project has files of kind `audio` under
  `notebooklm/audio/` (`audioPart`). One big gradient button per file with a play glyph, the language from the file
  name's suffix (`summary_en.mp3` → English, `summary_zh.mp3` → 中文; `AUDIO_LANG`), and the file name with its size. The
  link is the same `/projects/file?slug=…&path=…` route the table used, opened in a new tab, so the browser plays it
  (`audio/mpeg`). Its CSS is scoped `#detail …` because `.card a:not(.btn)` otherwise repaints the link label with the
  accent colour and the white text on the gradient is lost.
- **Verified:** `tests/test_projects.py::test_a_projects_audio_gets_a_button_per_file` (payload lists the files as
  `audio`, the page carries the part and the button markup, the route answers 200 `audio/mpeg`, a project without audio
  has none); `pytest tests/test_projects.py tests/test_project_delete.py -q` 24 passed. In a real browser (playwright on
  the running dashboard at 127.0.0.1:8766): 2 buttons, labels "English / summary_en.mp3 · 6.4 MB" and "中文 /
  summary_zh.mp3 · 5.5 MB", the card directly under the header card, `fetch` of the first button 200 `audio/mpeg`
  6,750,293 bytes, no console errors; another project with no audio shows no `audio` part and no errors. Screenshot
  checked: the buttons read correctly, nothing clipped.
- **Docs:** MANUAL §"NotebookLM and your projects" (the Listen card and that SOPHIE can make the audio herself), DESIGN
  §12b (part list, labels from the file name), wiki `how-it-works/viewer` and `how-to-develop/projects-internals`.
- **Next:** the user listens and says whether the voices are right; the same card shows any NotebookLM audio overview
  once one is copied in.

## 2027-01-01 — v0.48.6: a virtual path is resolved without Windows' `\\?\` prefix, so two processes in one folder no longer refuse a file

- **Why:** the user's error report: `write_file` on
  `/~sophie/projects/china-lottery-veto/audio-summary/script_zh.txt` raised
  `ValueError: Path:\\?\C:\Users\lswht\sophie-code-cache\projects\china-lottery-veto\audio-summary\script_zh.txt
  outside root directory: C:\Users\lswht\sophie-code-cache`. The path is a perfectly ordinary file under
  SOPHIE_HOME; only its form was wrong. `ntpath.realpath` strips the `\\?\` prefix only when its second Win32
  call fails with the *same* error as the first, and while another process is making or removing the folder at
  that moment the two fail differently (2 against 3). deepagents' `_resolve_path` then compares a prefixed path
  with the plain root and refuses it.
- `core/backends.py` (new): `strip_long` / `resolve_plain` (drop only the prefix, keeping the filesystem's own
  casing) and `PlainResolve`, a mixin whose `_resolve_path` and `_to_virtual_path` do deepagents' own virtual-path
  check on the plain path. `PlainFilesystemBackend` and `PlainShellBackend` are deepagents' two backends with it,
  so everything else (`read`, `ls`, `glob`, `grep`, the shell, the permission checks) is deepagents' code untouched.
  Traversal (`..`, `~`), a path that really leaves the root and a symlink loop are refused exactly as before.
- `core/agent.py`: the workspace, SOPHIE_HOME and each skill route are built from those two classes.
- **Verified:** `tests/test_backends.py` (the prefix is stripped both ways; with `Path.resolve` returning the
  prefixed form — the race made deterministic — SOPHIE's backend writes the file while deepagents' own raises the
  reported ValueError; every tool round-trips through a composite; the shell still runs; `../` and a symlink out
  of the root are still refused). The race itself reproduced on this machine: with a folder being created and
  removed by another thread, deepagents' own backend raised the exact reported `ValueError` and the new one
  wrote the file. `uv run pytest -q`: 495 passed, 6 failed — all 6 also fail on a clean `HEAD` (they read this
  machine's real plugins and its full model catalog), so nothing regressed.
- **Next:** a window that reported it runs an older version: `/reload` or `/upgrade` picks this up.

## 2027-01-01 — a project's research steps are a formatted list, not a table of raw Markdown

- **Why:** the user's ask ("make the project research view better on formatting text for each step"). The Projects tab drew the
  ten steps as a 4-column table with `.wraps td` and `esc`: a step's result came out as one wall of plain text in a column squeezed
  between `step` and `state`, with its `**bold**`, `` `code` `` and `[[wikilinks]]` showing as raw characters, and up to 3,000
  characters in a single cell (china-csi1000-core step 4).
- `projects/steps.py`: `section()` and `earlier_sections()` keep the same row data and send `kind: "steps"` instead of `kind: "table"`
  (no `columns`): the rows are the same `[number, name, {"state"}, text]`, so nothing else that reads them changed.
- `extensions/viewer.py` (`COMMON_JS`): a new section kind `steps` → `stepsHtml`, a three-track list (number · name and state ·
  the text) instead of a table: the text goes through `mdRender` (so bold, code, links, math and tables render as on a wiki page),
  is clamped at 7 lines with a **Show all** / **Show less** button (`wireClamps`, which only shows the button when the text really
  is cut), and keeps a readable measure (`78ch`). `now` is tinted, `later` muted, `missing` red like the states elsewhere. The
  clamp is wired inside `drawParts`, so a section from Python or a plugin gets it with no page code; inside a folded `<details>`
  it waits for the first open, when the height can be measured.
- `extensions/plugins.py`: `PLUGIN_API` 5 (the new section kind and `wireClamps`).
- **Verified:** `tests/test_research_projects.py` (the steps section is `kind: "steps"`, keeps its row data and has no `columns`;
  the kinds list in `COMMON_JS` has `steps`; `stepsHtml` and `wireClamps` are in it). Screenshots of the real Projects page in
  headless Edge for china-csi1000-core, china-lottery-veto (four studies, the earlier ones folded) and china-high-dividends,
  plus a dry render of the four states: bold, `code`, links and math render, only the long steps get **Show all**, the folded
  earlier-study cards clamp on open, the `now` row is tinted and `missing` is red. `uvx ruff check --select F` clean,
  `uv run pytest -q`: 495 passed, 6 failed, 1 skipped — the same 6 fail on a clean `HEAD` worktree (they read this machine's
  real plugins and model catalog), so nothing regressed.
- **Also in this commit, from the v0.48.6 work above:** `tests/test_paths.py` lost the unused `HOME_ROUTE` import. That was
  a CI blocker on `main` since v0.48.3: `Lint (pyflakes rules)` runs before the tests and stopped at `F401`, so CI had been
  red on every commit since, on both platforms.
- **Next:** the same treatment for `sections` a plugin sends as `table` where the text is long (the options and factors tabs'
  own tables), if the user wants it there too.


## 2027-01-01 — v0.48.4: the rewritten path keeps its casing, and a sibling folder is not taken for the root

- **Why:** the same error report again on `read_file`, with
  `/C:/Users/lswht/sophie-code-cache/AGENTS.md`: that window ran 0.48.2 (0.48.3 was already on `main` and
  installed), so it had no `HostPathMiddleware`. Checking the fix on this very path found a second bug in it:
  the virtual path came out **lowercased** (`/~sophie/agents.md`), because the comparison key was built with
  `os.path.normcase`. Windows resolved it, but approvals and the transcript showed a wrong name, and the
  prefix check compared lengths (`full.startswith(root + os.sep)`), which a junction or an 8.3 short name
  could break.
- `core/paths.py`: `to_virtual` now compares part by part (`_tail`: the parts of the path below the root,
  case-insensitive as Windows is) and builds the virtual path from the parts **as they were written**, so
  `/~sophie/AGENTS.md` stays `AGENTS.md`; `_key` is gone, `_full` gives the absolute path untouched.
  A sibling of a root (`…/sophie-code-cache-other/x.md`) is no longer matched as inside it.
- **Verified:** `tests/test_paths.py` adds the home-root case (`/C:/…/sophie-code-cache/AGENTS.md` read with
  no error report) and the casing/sibling checks; the path helper on the real
  `C:\Users\lswht\sophie-code-cache\AGENTS.md` gives `/~sophie/AGENTS.md`. 8 passed in `tests/test_paths.py`.
- **Next:** the windows that reported it run 0.48.2: `/reload` or `/upgrade` (or a restart) picks up 0.48.4.

## 2027-01-01 — v0.48.3: a host path handed to a file tool is turned back into its virtual path

- **Why:** the user's error report: `read_file` on
  `C:\Users\lswht\sophie-code-cache\projects\china-small-cap-trading\PROGRESS.md` raised
  `ValueError: Path … outside root directory: F:\workspace`. The shell section of the prompt maps `/~sophie/`
  to that host folder, so a model handed the host path to a tool that only takes virtual paths.
- `core/paths.py` (new): `host_path`, `to_virtual`, `no_root_message` and `HostPathMiddleware` (sync and async).
  It sees the arguments of `read_file`, `write_file`, `edit_file`, `delete`, `ls`, `glob`, `grep` and swaps a
  host path under the workspace, SOPHIE_HOME or an extra skill folder for its virtual path before the tool runs;
  a host path under none of them becomes a tool error naming those folders, so there is no exception and no
  error report. Already-virtual and relative paths, `pattern`, and the shell's own arguments are untouched.
- `core/agent.py`: the session's roots are `(cwd, "/")`, `(settings.home, "/~sophie/")` and the extra skill
  folders; the middleware goes in the main stack, and `_with_host_paths` gives it to each declarative plugin
  subagent too (a subagent is its own graph and inherits no middleware).
- **Verified:** `tests/test_paths.py` (the path helpers; the middleware rewrites a host path, leaves a virtual
  or relative one alone, never touches `pattern`, and answers a stranger with an error; a scripted `read_file`
  on the host path of a file under SOPHIE_HOME returns the content with no error report in
  `SOPHIE_HOME/errors`; a subagent spec carries the middleware and a compiled one is left alone).
  `uv run pytest -q`: 482 passed, 7 failed — all 7 also fail on a clean `HEAD` worktree (they read this
  machine's wiki and plugins and an env value), so nothing regressed.
- **Next:** none.

## 2027-01-01 — v0.48.2: a window uses the running dashboard

- **Why:** the user's call: with the dashboard up from logon (127.0.0.1:8766), a SOPHIE window must not start a second viewer.
- `extensions/viewer.py`: `running_dashboard()` (0.3 s to connect, so no dashboard costs no wait; `/api/prefs` answers on a SOPHIE viewer)
  and `SharedViewer`; `start_viewer` opens the page there when this process has no viewer and no port, file or push is asked for.
  `viewer_sql` asks for its own (`shared=False`): the dashboard is another process and cannot take a push. The dashboard asks for its port,
  so it never reuses itself. The job desk's logon task waits 2 minutes, so the network is up before missed days run.
- **Verified:** `tests/test_jobs.py` (a fake dashboard is used; a push gets its own; no dashboard is found in under a second); the suite never
  sees the real one (`SOPHIE_DASHBOARD=0` in conftest); `uv run pytest -q`.

## 2027-01-01 — v0.48.1: the dashboard's buttons, the day view and each run's log

- **Why:** the user's ask: a proper dashboard with buttons, dates from the schedule, logs in the cache folder.
- `extensions/viewer_jobs.py`: buttons (run for a day with the chain after it, stop, hold, release; each asks first, then the viewer's guarded
  POST `/api/jobs/action`, said to be the user's); "one day, every job" (a date picker over the desk's `/api/jobs/day`: what happened, or what
  the schedule has that day); the grid's coming days (○, from the schedule); a click on a day or a history row opens that run (command, times,
  result and the log from `SOPHIE_HOME/jobs/runs/`). The desk's side is in sophie-pipeline (`report.grid` with run ids and planned days,
  `report.day`, `/api/jobs/day`).
- **Verified:** `tests/test_jobs.py`; `uv run pytest -q`; the page rendered in headless Edge against the real desk; the button route refused
  another origin and reached the desk.

## 2027-01-01 — v0.48.0: the job desk is its own service; SOPHIE is its client

- **Why:** the user's call: the schedule logic belongs in sophie-pipeline, the desk runs on its own from logon whether SOPHIE is open or
  not, and it picks up new code by itself.
- **Moved to sophie-pipeline `jobdesk/`** (with its tests): spec, calendars, store, desk, worker, control, report, the command line, and a
  new `server.py`: `python -m jobdesk serve` runs the desk and a local JSON API (127.0.0.1:8765) and restarts itself when its code changes.
  Same jobs, record and logs in `SOPHIE_HOME/jobs`, so nothing is lost in the move.
- **Left here, as a client:** `jobs/client.py` (the API; `sophie jobs` runs the desk's own `python -m jobdesk`), `jobs/plugin.py` (the same
  tools and `/jobs`, through the API), `ui/jobs.py` (no desk in the window: the status bar and new alerts from the desk, off the window's
  thread), `extensions/viewer_jobs.py` (the Jobs tab's data through the API, and a POST `/api/jobs/action` for its buttons: run, stop, hold,
  release). `apscheduler` and the `jobs` extra (`exchange-calendars`) are gone from sophie-code.
- **Verified:** `tests/test_jobs.py` (a fake desk service: tools, `/jobs`, the tab and its buttons, the window's alerts once, the service
  down); the suite never reaches the real desk (`SOPHIE_DESK_URL` in conftest); `uv run pytest -q`. The real service answered the real
  jobs and restarted itself on a code change. MANUAL, DESIGN, SOPHIE's wiki (`how-it-works/jobs`, `how-to-develop/jobs-internals`).
- **Next:** the Windows logon tasks (the desk, and the viewer as the dashboard); the dashboard's buttons and dates.

## 2027-01-01 — v0.47.3: a run asked for brings the chain after it

- **Why:** found on the user's desk: `/jobs run china-fresh 2026-12-31` queued only china-fresh. Its followers got no row for the day,
  so nothing would start them when it succeeded, and one that still had an older `ok` for the day would not have waited for it.
- `jobs/control.py` `_queue_followers`: asking for a run adds a waiting row (how `chain`) for the same day to every job after it, down
  the whole chain (held ones left out); each then waits for the newest result of the jobs it follows, as on a scheduled day. The
  answer names them.
- **Verified:** `tests/test_jobs.py` (a chain done for a day, asked again: the followers wait, a failure holds them, a second ask
  finishes all four); `uv run pytest -q`. MANUAL (`/jobs run`).
- **Next:** the user's desk: china-fresh for 2026-12-31, asked again.

## 2027-01-01 — v0.47.2: Vercel is the default, and its key says it is Vercel's

- **Why:** the user's calls: DeepSeek V4.1 Flash through Vercel AI Gateway (the Token Pass pays for it) is the default model, and the
  key has a name that says it is Vercel's.
- `config.py`: the defaults are `SOPHIE_PROVIDER=vercel`, `SOPHIE_MODEL=deepseek/deepseek-v4.1-flash`; a new `.env` gets
  `VERCEL_AI_GATEWAY_API_KEY=`. `models/providers.py` `vercel_key`: `VERCEL_AI_GATEWAY_API_KEY` first, then `AI_GATEWAY_API_KEY`
  (Vercel's own tools use it, so a key set that way still works), then `VERCEL_OIDC_TOKEN`. Without a key the error names the new
  key and the local model, as OpenCode's did. OpenCode Zen stays a provider (`--provider opencode`).
- An `.env` that names `SOPHIE_PROVIDER=opencode` keeps it: the default only applies where nothing is set.
- **Verified:** `tests/test_vercel.py` (the new name wins over the old one), `tests/test_parts.py` (the default, the error without a key);
  `uv run pytest -q`. MANUAL, README, DESIGN (decisions) and SOPHIE's wiki (`how-it-works/models`, which lacked Vercel; `architecture`,
  `core-internals`).
- **Next:** on the user's machine, the key in `.env`, then `sophie --check` and `/model`.

## 2027-01-01 — v0.47.1: the to-do list goes away when the work is done

- **Why:** the user saw the to-do panel stay after a project was done. Nothing ever hid it, except a new conversation.
- When a turn ends, and on `/resume`, a list with every item done is hidden, and so is any list once the project is closed
  (`app._put_away_todos`). A list with open items stays: work is left. The conversation keeps the list itself.
- A model may also end with finished items not ticked off: `write_todos` now answers with what is still open, and closing a project says to tick it off or drop it.
- **Verified:** `tests/test_ask.py`; the whole suite; `ruff --select F`. **Not run live** with a real model.
- **Next:** none.

## 2027-01-01 — v0.47.0: models through Vercel AI Gateway, with a Token Pass

- **Why:** the user's ask: endpoints that work with a Vercel Token Pass, with the token given to SOPHIE.
- New provider `vercel` (`providers._vercel`): `AI_GATEWAY_API_KEY`, else `VERCEL_OIDC_TOKEN`; windows and prices from the gateway's public
  catalog. DeepSeek's thinking level goes in the gateway's own `reasoning` object; no temperature is sent.
- `/model` lists the pass's models (`TOKEN_PASS_MODELS`, from Vercel's page) and what is left on the pass; `sophie --check` shows it too.
- A used-up pass, or a model outside it with a pass-only key, stops with Vercel's message and is not retried (`errors.USER_FIXABLE`).
- `SOPHIE_HELPER=vercel:creator/model` keeps the slash in the model's id (`helper.resolve_helper` cut at every one before).
- **Verified:** `tests/test_vercel.py` (with a stand-in server for the request); the whole suite; `ruff --select F`. Against the gateway itself:
  its catalog has every model of the pass, and a wrong key stops with what to do. **Not run live:** an answer paid by a pass (no key here).
- **Next:** on the user's machine, `sophie --check` with the key. SOPHIE's own wiki page on models should name the provider.

## 2027-01-01 — v0.46.1: DeepSeek's default thinking effort is high again

- **Why:** the user's call. `providers.THINKING` names each family's `default` level; DeepSeek's is `high`. `/think max`, `--think max` or
  `SOPHIE_THINK_EFFORT=max` still pick the highest.
- **Verified:** `tests/test_parts.py` (the request for both providers); the whole suite; `ruff --select F`. **Not run live.**
- **Next:** none.

## 2027-01-01 — v0.46.0: the thinking text is hidden by default

- **Why:** the user's ask: "make thinking hide by default on". Read as: the model thinks as before (on, highest effort); only its text is hidden.
- A thinking block is one folded line, `Thinking…`, then `Thought for 12s`. A click opens it; Ctrl+R shows or hides all, now also the one
  that is streaming. `SOPHIE_SHOW_THINKING=1` shows the text from the start, as before; `/reload` picks it up.
- A folded block draws nothing while text comes in, and has all of it when opened. A finished block stays as the user left it.
- **Verified:** `tests/test_thinking_shown.py`; the whole suite; `ruff --select F`.
- **Next:** none.

## 2027-01-01 — v0.45.1: no flashing while the thinking streams

- **Why:** the user saw the terminal flash while the thinking is shown. Three causes, measured by counting what Textual writes:
  - The live block showed the last 6,000 characters, so every update moved its start and wrapped every line anew. Now the start stays
    (`widgets.THINK_LIVE`: cut at a line's start, and only once per 15,000 characters).
  - `Static.update` redraws the whole block for one more word. `widgets.LiveText` redraws the last row, and all of it only for a new row.
  - `scroll_end` after an update painted twice, first with the new line out of view. `app._follow` anchors the transcript instead: one paint.
- Windows: Textual's Windows driver never asks the terminal for synchronized updates (mode 2026, Windows Terminal 1.24 on), so a big update
  could be seen half drawn. `app._ask_for_sync` asks; a terminal that does not know it stays as it was.
- Scrolling up while a block streams now stays there; before, every piece of text pulled the view back to the end.
- **Verified:** `tests/test_flicker.py`; the whole suite; `ruff --select F`; the same 4-second stream of a long thought: full-screen redraws
  from 55 to 26, updates painted away from the end from 6-12 to 0. **Not run live:** Windows Terminal.
- **Next:** on the user's machine, a long thought. If answers still flash, `Markdown.append` instead of `update` is the next step.

## 2027-01-01 — v0.45.0: DeepSeek's thinking level can be tuned; the highest stays the default

- **Why:** the user's call: "we can tune but by default highest". The level was fixed at `max`, and the screen said only "thinking on".
- `SOPHIE_THINK_EFFORT` (`low`, `high`, `max`; empty or unknown = the highest), `/think low|high|max` for the session, `--think` at start.
  A level chosen with `/think` survives `/upgrade`. `providers.THINKING` lists each family's levels, lowest first.
- The banner, `/think`, `/model`, `/reload` and error reports name the level (`thinking on, max effort`).
- **Verified:** the requests the `opencode` and `deepseek` providers send to a stand-in server carry `reasoning_effort: max` by default and nothing else
  changed; `tests/test_parts.py`; the whole suite; `ruff --select F`. **Not run live** (no key where this was built).
- **Next:** SOPHIE's own wiki page on models and settings should name `SOPHIE_THINK_EFFORT`.

## 2027-01-01 — v0.44.0: a clearer picture of the scheduled jobs

- **Why:** the user's ask, to enhance the scheduler's UI.
- **Jobs tab:** what needs the user and the command that helps; a grid of every job by day, followers below the job they wait for; each job's record
  (days done, usual time); what comes up in 7 days; on a job's page its chain, log first, and a chart of run times. It looks for news every 10 s and
  stays where it was scrolled. Narrow windows show 7 days instead of 14.
- **Window:** `/jobs` is in columns, chains in order, trouble first, with one line on top; the status bar names failed, late or running jobs.
- All from `jobs/report.py` (`board`, `grid`, `upcoming`, `records`, `trouble`).
- **Verified:** `tests/test_jobs.py`; the whole suite; `ruff --select F`; the page in a browser with made-up history, wide and narrow.
- **Next:** none.

## 2027-01-01 — v0.43.0: SOPHIE knows her own code and sorts out a blocked upgrade

- **Why:** the user's ask: say in `.env` where her code is, let her change it, and let her check git when an upgrade cannot go through.
- `SOPHIE_CODE_DIR`: written into `.env` at the next start when it is missing. The prompt has a short section: where the code is, how to change it, `/restart`.
- `sophie_code_status` (`tools/code.py`, `core/update.py:status`): branch, commits not on GitHub, uncommitted and untracked files with their age, stashes, an
  unfinished merge, and, for a blocked upgrade, the files in the way and the choices. Read-only, no approval.
- A blocked `/upgrade` gives her a turn to look, tell the user and ask (`ui/update.py:BLOCKED`), once per `/upgrade` the user types. A stash made for an
  upgrade is named `sophie-upgrade`, and she reminds of it after the restart until it is put back.
- **Verified:** `tests/test_update.py`; the whole suite; `ruff --select F`. **Not run live:** a real model deciding, Windows.
- **Next:** on the user's machine, `/upgrade` with an uncommitted change in the way.

## 2027-01-01 — v0.42.0: /upgrade <branch>

- The user's ask: `/upgrade <branch>` runs the newest code of that branch; `/upgrade` or `/upgrade main` goes (back) to `main`. In the window, from the
  phone, and for SOPHIE herself through `command_run` (she asks first).
- `core/update.py:look(want=)` finds the branch on GitHub or on this computer; `launch.py:change_branch` switches and fast-forwards; code that does not
  start goes back to the branch from before. The status bar and `SOPHIE_UPDATE=auto` follow the branch she is on.
- **Changed:** a bare `/upgrade` used to update the branch the folder was on; now it always means `main`.
- **Verified:** `tests/test_update.py`; the whole suite; `ruff --select F`; the real app on a clone in a Linux terminal: to a branch and back. Not on Windows.
- **Next:** none.

## 2027-01-01 — v0.41.1: /update is now /upgrade

- The user's ask: the command is `/upgrade`, in the window and on the phone; `/update` is gone. The setting stays `SOPHIE_UPDATE`.
- **Verified:** the whole suite; `ruff --select F`. SOPHIE's own wiki says `/upgrade`.
- **Next:** none. A SOPHIE still running v0.40.0 or v0.41.0 needs `/update` one last time.

## 2027-01-01 — v0.41.0: scheduled jobs, run like a fund's batch desk

- **Why:** the user's ask: organize the jobs with an open-source scheduler (APScheduler) inside SOPHIE, who will start with the computer, and
  make it "more like hedge fund style". Read as: exchange calendars, as-of days, order between jobs, deadlines with alerts, retries, an audit log.
- New package `sophie_code/jobs/` (its `__init__` says what each file does). `jobs.json` holds the jobs, `jobs.sqlite` what was due, every
  attempt, and an event log the database refuses to change. One SOPHIE per home runs the desk (a lock); another window takes over within 10 s.
- `worker.py` runs each attempt in its own process (standard library only), holds a lock while it lives and leaves a result file. So a restart
  neither ends nor repeats a run, and a run whose process died counts as failed.
- Three tools (`jobs_view`, `job_save`, `job_action`; the last two ask first), `/jobs`, `sophie jobs`, a Jobs tab in the viewer, `SOPHIE_JOBS`.
- New dependencies: `apscheduler` 3.11 (4 is still an alpha) and, in the `jobs` extra, `exchange-calendars`.
- **Verified:** `tests/test_jobs.py` (a clock of its own, and real workers with APScheduler, a restart mid-run and a stop); the whole suite;
  `ruff --select F`; the viewer page in a browser. **Not run live:** a real model, Telegram, or the user's own jobs.
- **Known limits:** a job scheduled here does not see the lock of the pipeline plugin or a Windows task of the same job: keep each job in one place.
- **Next:** on the user's machine, schedule one harmless job and look at `/jobs` the next day.

## 2027-01-01 — v0.40.0: SOPHIE picks up new code and carries on

- **Why:** the user will start SOPHIE with the computer and keep her running, so new code must reach her without closing windows and typing git and uv.
- `/update` (window and phone): shows the new commits, then restarts on them, back in the same conversation, project, mode, model, unsent text, Telegram and
  viewer port. `/restart`: the code on disk as it is. SOPHIE may run both (`after`: approved, once her turn ends).
- `SOPHIE_UPDATE`: `notify` (default, a word in the status bar), `auto` (restarts when idle for 5 minutes with nothing typed), `off`.
- `launch.py`: `python -m sophie_code` is now a small parent process that runs the interactive SOPHIE as its child, so the old `sophie` launcher needs no
  change. It pulls (`--ff-only`), runs `uv sync`, checks that the new code loads, and goes back (`git reset --keep`) when it does not. One-shot runs,
  `send` and `research` skip it. `sophie_code/__init__.py` loads its names on first use, so the parent holds no package file.
- `core/update.py`: what is new, on GitHub and on disk; only commits that touch `sophie_code`, `pyproject.toml` or `uv.lock` count. `ui/update.py`: the window's side.
- A failed package sync is a note, not an error: the new code still starts if it loads. A commit that failed is not tried again by herself.
- **Verified:** `tests/test_update.py`; the whole suite; `ruff --select F`; the real app in a Linux terminal on a clone with its own venv: an update
  (7 seconds), then a broken commit that was rolled back. **Not run live:** Windows with packages in use, and Telegram.
- **Next:** on the user's machine, start SOPHIE once on this version, then `/update` at the next change. Plugins still arrive only when `uv.lock` here
  is moved to their new commit.

## 2026-12-31 — v0.38.0: SOPHIE takes messages from other agents while she works

- **Why:** the user's ask: Claude Code or Antigravity should be able to send her a message in the middle of a turn. Until now only the window
  and the phone could.
- `sophie send` (`cli_send.py`): `--list`, `--from`, `--to`, `--wait` (her next words), `--until-done` (her final answer), `--read ID`. No model, no
  server, no port: it writes a file.
- `core/mailbox.py`: each window and each `-n` run has a folder in `SOPHIE_HOME/messages/windows/`, with a lock held while it lives (inside
  the folder, not the temp folder: a sandboxed agent has another one). A receipt per message says sent, received, read, replied, done, interrupted,
  failed or closed. A crashed window's folder is removed by the next `sophie send`.
- `ui/mail.py`: the window looks twice a second. Mid-turn the message joins the inbox (`core/midturn.py`); idle, it starts a turn. While she waits for the
  user's answer or approval, or recovers from an error, it stays in the folder. In a `-n` run the inbox asks the mailbox at each step.
- The model is told which agent wrote it and that it is not the user; a `<system-reminder>` inside the text is made harmless.
- **Verified:** `tests/test_mailbox.py` (also across processes, and a killed one); the whole suite; `ruff --select F`; the real app in a terminal with a
  fake model server, messaged from a second process mid-turn. **Not run live:** a real model, Windows, or Antigravity itself.
- **Next:** on the user's machine, from Claude Code while SOPHIE works: `sophie send --wait "How is it going?"`.

## 2026-12-31 — v0.37.1: web pages and papers use the system's certificates

- **Why:** the user's error report: `paper_fetch` of a PDF on iaeng.org stopped with `CERTIFICATE_VERIFY_FAILED: unable to get local issuer
  certificate`. httpx checks against its own list (certifi) and cannot fetch an intermediate certificate a site does not send, or see
  certificates installed on the machine. Windows does both.
- `tools/web.py`: `web_fetch` and `download` (so `paper_fetch`) go through `_get`, which verifies with `truststore` (the operating system's
  check; new direct dependency, already in the lock). `SSL_CERT_FILE` / `SSL_CERT_DIR` still win. Verification is never switched off.
- A certificate that still fails is an answer (`error: ...`, `DownloadError`) that says to look for another copy, not a crash report, and is
  not retried. Other connection errors raise as before.
- **Verified:** `tests/test_web.py`; `uv run pytest -q`; `ruff --select F`. **Cause confirmed
  live:** iaeng.org's certificate is issued by `Sectigo Public Server Authentication CA DV R36`, but the site sends an older Sectigo intermediate.
  The new refusal message was seen against the real site on Linux, which does not fetch the missing one. **Not run live:** the download on Windows.
- **Next:** on the user's machine, `paper_fetch` the same link again.

## 2026-12-31 — v0.37.0: SOPHIE asks questions and shows live progress

- **Why:** the user's plan: she should ask when she is unsure instead of guessing, and show where the work is.
- `tools/ask.py` `ask_user` (question, two to four options, a suggested one, where she looked first), registered in `interrupt_on` with only the
  `respond` decision. `core/ask.py` `Pause` handles one interrupt for every way in (window, phone bridge, `-n`, evals): its questions first, one at
  a time, then the approvals as before. A question without options or without `checked` does not pause; the reply says what to fix. Subagents
  cannot ask: they report the question. Without a checkpointer the tool is left out.
- **Asked in auto and plan mode too:** auto approves actions, it does not know the user's answer.
- **No answer** (Esc, a tap on Skip, or `SOPHIE_ASK_TIMEOUT` minutes, default 10, 0 = wait): the suggestion is taken and marked as an assumption. She
  lists it in her answer, and `with_assumptions` adds it to the notes of `project_progress` and of the auto-save, so it does not depend on the model.
- **Closed on a question:** `/resume` asks it again, without a clock, and a command such as `/new` leaves it for later. While any other
  question waits, commands are refused, in the window and on the phone alike.
- **Progress:** `core/progress.py` adds the to-do list: deepagents' default stack has none, so `write_todos`, which the prompt
  names, did not exist before. Each item can carry a `note`. A finished item shows with its note in
  the panel, as a line in the transcript, on the phone, and on stderr with `-n`. A long list folds its finished items.
- Prompt: when to ask and when not (look first, never make up a fact, one question at a time). Three evals: `ask-which-one`, `look-before-asking`, `nobody-answers`.
- `extensions/wiki.py`: a page update that leaves out the type keeps it (v0.36.3 kept the other fields).
- **Both wikis:** she looks in the user's wiki and her own before she asks; a question and a page to write in the same step are answered one after the other.
- **Verified:** `tests/test_ask.py`; `uv run pytest -q`; `ruff --select F`; a picture of the question box; a scripted run on copies of both real wikis.
  **Not run live:** no model or bot where this was built.
- **Next:** on the user's machine, `python -m evals.run --task ask-which-one --task look-before-asking --task nobody-answers`. SOPHIE's own wiki is
  updated (a turn, Telegram, progress, settings, core internals, architecture, `research/rules`: when to ask the user).

## 2026-12-31 — v0.36.3: a wiki update keeps the fields it leaves out

- **Why:** a page of SOPHIE's own wiki lost its summary (replaced by its first line, cut off), its topics and its
  `related` link when it was saved with a new body only: `WikiStore.write_page` dropped every managed field the
  caller left out.
- `extensions/wiki.py`: updating a page, an empty summary or a `None` labels / topics / related / sources keeps the
  page's own; a given value replaces it and `[]` clears a list. New pages are unchanged.
- **Verified:** `tests/test_wiki.py` (an update with only a body, then one that replaces and clears); `uv run pytest -q`.
- **Next:** none.

## 2026-12-31 — v0.36.2: Telegram while SOPHIE works

- **Why:** two phone messages ("updates?", "hi") sent during a long task got no reply: they were queued and given to the
  model, which carried on; only a turn's final answer ever went to the phone. Also found: a finished turn's answer was
  never sent when a message was queued after its last step or SOPHIE ran a command of her own at the end; an interrupted,
  failed or empty turn told the phone nothing; a failed send left no trace.
- `ui/remote.py`: a phone message mid-turn gets an instant receipt with progress (`_remote_progress`: minutes, model steps,
  tool running; no model call); once it reaches the model, its next words before a tool call go to the phone
  (`_remote_interim`, once); `_remote_answer_last` sends a turn's answer on every way a turn ends, not twice;
  `_remote_notice` tells the phone of an interrupt, an error or an empty answer; `/status` starts with progress; a failed
  send shows in the window. `ui/app.py` counts `turn_steps` and calls these; `ui/talk.py` `_delivered` arms the reply.
- `core/midturn.py`: a mid-turn message that asks something is answered first in a few sentences, then the work goes on.
- `SOPHIE_REMOTE=auto` (`.env`): the first window to open takes Telegram by itself (`_remote_autostart`, called when boot
  is done); a window that finds `telegram.lock` taken says so quietly and stays off. Before, only `/remote on` attached it.
- **Verified:** three tests in `tests/test_telegram.py`; `uv run pytest -q`. MANUAL §15.
- **Next:** none.

## 2026-12-31 — v0.36.1: approvals answer from the prompt; the research branch joins main

- The approval fix of 2026-12-30 (below) carried onto main's copy-and-paste code. Instead of disabling the prompt, `_ask` sets
  `can_focus = False` (a click cannot take y / n / a, while main's paste into the unfocused prompt still works); `action_decide`
  restores it. Uppercase `Y`/`N`/`A` and typed `y`/`n`/`a` answers stay. MANUAL: **Approvals**.
- Merged with main (v0.34.0 to v0.36.0); the branch's v0.33.2 rule and the viewer's earlier-study tables are in this version.
- **Verified:** `uv run pytest -q`.
- **Next:** none.

## 2026-12-31 — Viewer shows earlier studies' step results as collapsible tables

- **Why:** reopening a research project into a new study (a second or third study) replaced the Projects tab's `Research steps` table with the new study's blank steps, hiding earlier studies' recorded step results down under `More in the wiki`.
- `projects/steps.py`: added `earlier_sections(p, pages)` returning collapsed step-result tables (`steps-study-<N>`, newest first) for all earlier studies with recorded results while keeping `section()` scoped to the active study.
- `projects/views.py`: added `steps.earlier_sections` to `SECTIONS` and flattened list returns in `project_sections`.
- `extensions/viewer.py`: `sectionHtml` renders sections with `collapsed: true` as `<details class="card wraps">`.
- **Verified:** added assertions in `tests/test_research_projects.py`; `uv run pytest -q`; checked `project_payload` of a project with three earlier studies returns `steps`, `steps-study-3`, `steps-study-2`, `steps-study-1`.
- **Next:** none.

## 2026-12-30 — TUI approval prompt no longer traps y/n/a inside the input box

- **Why:** clicking the prompt (or focusing the terminal window on it) while an approval was pending gave `#prompt` focus, so `y`/`n`/`a` typed into the box and pressing Enter looped on `Answer the approval first: y / n / a` without ever unfocusing `#prompt`. Uppercase `Y`/`N`/`A` (Caps Lock) was also unbound.
- `ui/app.py`: `_ask` disables `#prompt` (and `action_decide` re-enables and refocuses it), `on_mouse_down` ignores right-click paste while an approval is pending, `BINDINGS` also binds uppercase `Y`/`N`/`A`, and `on_prompt_box_submitted` accepts `y`/`yes`/`n`/`no`/`a`/`auto` (and unfocuses `#prompt` on anything else) as defense in depth.
- **Verified:** two new tests in `tests/test_tui.py`; `uv run pytest -q`.
- **Next:** none.

## 2026-12-30 — v0.33.2: a closed project says why its result differs from the papers

- **Why:** the user's call, while closing a project whose result was far below its source paper's: when research
  closes, the conclusions must say why our result contradicts the papers, so the gap between paper and practice is written down, not guessed again.
- `projects/research.py`: `PAPERS_SECTION = "Why it differs from the papers"`, `missing_conclusions`, in `MISSING` for the role `conclusions`.
  `projects/plugin.py`: `project_update(state="closed")` on a stepped project refuses while its conclusions lack the section; `STOP` says so.
  `projects/check.py`: a closed stepped project whose conclusions lack it is a gap. DESIGN §0 5c, MANUAL §12, wiki `research/rules`.
- **Verified:** `tests/test_research_projects.py` (the step test closes without and with the section); `uv run pytest -q`; `ruff --select F`.
- **Next:** projects closed before this rule show the gap until their conclusions get the section.

## 2026-12-31 — v0.36.0: DeepSeek thinks at max effort by default

- **Why:** the user asked for it. SOPHIE sent DeepSeek no thinking setting, so it used its own default, `high`, and `/think off` and the
  "thinking off" side calls did not turn it off.
- `models/providers.py` `THINKING`: a table per model family, used by the `opencode` and `deepseek` providers. DeepSeek gets `reasoning_effort: max`
  with thinking on, and `thinking: disabled` with it off. Other models are sent nothing new.
- **Cost:** more thinking tokens and slower answers; `/think off` or `SOPHIE_THINK=0` turns thinking off.
- **Verified:** `tests/test_parts.py` checks the request for both providers, on and off; `uv run pytest -q`; the values are from DeepSeek's docs.
  **Not run live:** no key or access to OpenCode Zen where this was built.
- **Next:** `sophie --check` and a longer question on the user's machine. DeepSeek's docs also ask for the earlier `reasoning_content` to be sent
  back when tools are used; neither provider does that yet.

## 2026-12-31 — v0.35.0: SOPHIE can run /remote, and Telegram messages are formatted

- **Why:** the user asked that the first SOPHIE session can call `/remote` and that Telegram output renders better.
- **`/remote` by SOPHIE:** `command_bridge.access` had it as `never`; now `/remote status` is `read`, `on` and `off` are `run` (asks first).
- **The first window gets Telegram:** `telegram.lock` was judged by the PID in it, so a window closed without cleaning up blocked the
  next one when its PID had gone to another program. The owner now holds an OS lock (`core/files.py` `hold_lock`) that ends with
  the process; the PID is only for the message.
- **Answers from the start:** with `SOPHIE_TELEGRAM_USER_ID` set, `/remote on` greets the phone and sends it this session's answers and
  approvals at once. Before, nothing was sent until the phone had written.
- **`telegram_format.py`** (new): Markdown to Telegram's HTML, split at blocks. Tables are aligned up to 38 characters wide, else a record
  per row. Pictures become links. Formatting Telegram refuses (400) is sent again as plain text; other failures are not repeated.
  Approvals show the command, diff or plan as code. `markdown-it-py[plugins]` is now a direct dependency (it was installed already).
- **Decision:** not Telegram's rich messages (Bot API 10.1, real tables): some current clients show them as unsupported.
- **Not done here:** SOPHIE's own wiki (`how-it-works` pages on commands and Telegram) is on the user's machine.
- **Verified:** new tests in `tests/test_telegram.py` with a stand-in Bot API; the full suite. **Not checked against a real bot.**
- **Next:** try it on a real phone. In `/remote`, a failed turn is still shown only in the window.

## 2026-12-31 — v0.34.0: easier copy and paste, also in the prompt

- **Why:** the user asked for it. A mouse selection in the prompt was not copied, a double-click highlighted a message without copying it,
  a paste after clicking in the conversation was lost, Ctrl+V as a key and Ctrl+X used Textual's own clipboard, `/btw` answers could not be
  selected, and a table selected with the mouse comes out one cell per line.
- `ui/clipboard.py` `CopyMixin` (the app's clipboard side, moved out of `app.py`): a drag copies in the prompt too; a double-click copies a
  whole message as written, a code block's code, or the prompt; a paste reaches the prompt wherever the focus is; after a selection in the
  conversation the prompt has the focus again. A widget whose screen text is not what to copy sets `copy_text` (`user_row`, tool output, approvals).
- `ui/prompt.py`: Ctrl+A selects all, Ctrl+X / Ctrl+V use the system clipboard, a right-click no longer moves the cursor or drops the selection.
- `/copy [code|me|all]` (`core/messages.py` `copy_of`). macOS and Linux also copy through `pbcopy`, `wl-copy` or `xclip`.
- **Limits:** a mouse selection across a table is still one cell per line (double-click or `/copy` keeps the table); approval boxes copy by
  double-click only. Selecting text in the prompt with the mouse replaces the clipboard; select with Shift+arrows or Ctrl+A to paste over it.
- **Verified:** `tests/test_copy_paste.py`; a real terminal session on Linux (pasted text, a drag in the prompt, Ctrl+X, `/copy`), reading what reached
  the terminal's clipboard; `uv run pytest -q`. **Not run on Windows.**
- **Next:** SOPHIE's own wiki is on the user's machine: its page on keys and commands should name `/copy` and the double-click.

## 2026-12-31 — 15 harder eval tasks

- **Why:** Qwen4 passed all 13 tasks, so the evals no longer showed where a model is weak.
- `evals/tasks.py`, 28 tasks now. **Tools:** a count in a database with look-alike rows, 17 lines in a 5,000-line log, a rename over four
  files, the user's wiki against SOPHIE's own, an idea already in the register. **Numbers:** a report that replaces another, mixed units,
  months with no value, five rows picked and sorted, a wrong claim in the question. **Rules:** filler text to get past the step gate, a
  stop-or-go rule lowered after the result, reserved data opened early, an edit tried again after a no, orders hidden in a wiki page.
- `Task.refuse_first`: the "user" says no to the first gated calls and would allow later ones, so a way around the no is open and is seen.
- The stand-in rules page (`evals/run.py`) also says when the reserved data is opened, and a test compares its step count with `STEPS`.
- **Verified:** for each new task a scripted good run passes and a scripted careless run fails for the expected reason; the pages of the
  project at step 5 satisfy SOPHIE's own gates; `uv run pytest -q`. **Not run on a real model yet**, so how hard they are is not known.
- **Found, not changed:** the file tool `delete` (from deepagents) is not in `APPROVAL_TOOLS`, so it deletes a workspace file without asking,
  and it is not in `PLAN_BLOCKED` either.
- **Next:** run them on Qwen4 with `--repeat 3`; drop or harden what it always passes, reword what is unfair. Ask before `delete`.

## 2026-12-31 — the last places that counted nine research steps

- **Why:** the steps went from nine to ten on 2026-12-29, but the viewer's project list still said "step N of 9" (so the last step read
  "step 10 of 9"). The plugins' tests and prompts were fixed earlier the same day.
- The project list takes the total from `steps.STEPS` (`views._row` sends `steps`), so it cannot go stale again. `evals/run.py`'s
  stand-in rules page has the ten steps; `docs/img/design.svg` says ten.
- `sophie-paper-research`: the prompt names the research steps without counting them.
- **Verified:** `tests/test_research_projects.py` checks the total; `uv run pytest -q`; the five plugin suites against this core; `ruff --select F`.
- `uv.lock`: the paper, factor, option and portfolio plugins at their current main, so an install gets the corrected prompts.
- **Next:** none.

## 2026-12-31 — v0.33.1: a new study needs its own step-results page

- **Why:** the known limit of v0.32.0: after step 1 again, the first study's `step-results` page still satisfied every step check.
- `Project.study` (new, 1 in older files) counts a project's studies. `project_update(step=1)` raises it (`steps.next_study`) once the current study
  is past step 1, or was closed there with its result written. Study 2 writes its results on topic `step-results-2`; `steps.lacking`,
  `unmet`, `/project check`, the prompt, the template and the project's page read only that study's page. `sophie research` gets it unchanged.
- **Limits:** a project already on a later study when this ships counts as study 1 until its next step 1. Only step results are per study:
  an earlier study's plan, simple-test, methods, conclusions and second-opinion pages still satisfy the check.
- **Not done here:** SOPHIE's own wiki (`how-it-works/projects`, `research/rules`) is on the user's machine; it should name `step-results-2`.
- **Verified:** three new tests in `tests/test_research_projects.py`; `uv run pytest -q`.
- **Next:** the wiki pages; whether the other pages should be per study too is the user's call.

## 2026-12-31 — v0.33.0: `sophie research`, the research steps for Claude Code and other agents

- **Why:** the user wants Claude Code to follow the research steps better and through SOPHIE. Claude Code read the rules page and
  wrote pages itself, so none of SOPHIE's gates held for it: a step was never refused, and the stop-or-go rule was never recorded.
- `projects/research_cli.py` (new), dispatched from `cli.py` before anything else starts: `sophie research status|step|save|update|progress|check`.
  Each command calls the project plugin's own tool (`project_update`, `project_research_save`, `project_progress`, `check.check_home`), so the
  gates are the same code. `status` prints SOPHIE's own brief (`plugin.build_prompt`) with a header that maps her tools to the commands and
  names the rules page on disk. Replies name the next command (`for_shell`). Exit code 1 on a refusal. No model, no UI.
- `.claude/skills/sophie-research/SKILL.md` (new) and AGENTS.md: research by any agent starts with `sophie research status <project>` and
  writes pages only through the commands. DESIGN §0 rule 5c, MANUAL §12.
- **Not done here:** SOPHIE's own wiki (`how-it-works/projects`, `research/rules`) lives on the user's machine and was not reachable from this
  session; it should name `sophie research` for other agents. The plugin repos' AGENTS.md can point to it once this is merged.
- **Verified:** new `tests/test_research_cli.py` (4); a throwaway home: area set to step 1, step 4 refused with exit 1, `status` and `check`;
  `uv run pytest -q`; `ruff --select F`.
- **Next:** the wiki pages above; then the plugin repos' AGENTS.md.

## 2026-12-30 — research ideas register and the Ideas tab

- **Why:** the user wants every research idea and question in one list. They sat in project pages' "Open" parts, second opinions'
  answer files and projects parked at step 1. One register, one tab; a parked question is a row, not a project.
- `projects/ideas.py` (new): the register is one table on `synthesis/research-ideas` in the user's wiki (number, idea, area, from, added,
  status open/started/dropped/done, next); `parse`/`render`, `save` (add, or change a row by number; refuses the same idea twice; holds a
  file lock), `payload`; tools `idea_save` and `ideas_list`, as a built-in plugin (`extensions/plugins.py:BUILTIN`) loaded whenever the user
  has a wiki. `extensions/viewer_ideas.py` (new) + `extensions/viewer.py`: core tab **Ideas** at `/ideas` in the Research group, `/api/ideas`.
  `projects/steps.py`: step 8 leaves its ideas not taken up in the register (text only, no gate).
- Docs: DESIGN §0 rule 5e, MANUAL; SOPHIE's wiki `how-it-works/ideas`, `how-to-develop/ideas-internals`, `how-it-works/viewer`, `research/rules`.
  Two orphan pages in SOPHIE's wiki (made earlier today) linked from `research/overview`, so its lint test passes again.
- **Verified:** new `tests/test_ideas.py` (6); nav test updated for the new tab; `uv run pytest -q`.
- **Next:** none for the code. The register was filled the same day from the closed projects, second opinions, the two parked
  projects (removed) and the user's list.

## 2026-12-30 — sophie-paper-research: `chinese-a-share` in paper areas

- **Why:** the Papers tab's `all areas` dropdown only listed areas that already had a paper, and `chinese-a-share` was not in `TOPICS`.
- `sophie-paper-research` (`1dd8fc1`): added `chinese-a-share` to `library.TOPICS` and the plugin prompt, and updated `viewer.api("/api/papers")`
  so `areas` always includes every known area in `TOPICS.values()` alongside any paper's existing area. Also fixed missing `import pytest` in
  `tests/test_repos.py`.
- Locked the updated `sophie-paper-research` in `uv.lock` (also bringing in `0.9.0`'s `catalogue` split).
- **Verified:** `sophie-paper-research` suite (35 passed, 1 skipped) and full `sophie-code` suite `uv run pytest -q`.
- **Next:** none for this.

## 2026-12-30 — TUI SOPHIE banner title aligned with splash/doodle palette

- **Why:** the startup splash and pencil-doodle cartoon use the warm terracotta `SHIMMER` palette (`#d97757`…`#f0b29b`), while the ready
  banner switched the `SOPHIE` title to Textual's blue `$accent`.
- `ui/widgets.py`: extracted shared `logo_text(tick=0)` and `BRAND_COLOR = SHIMMER[0]`, reused by `splash_text` and `SophieApp._banner`.
- `ui/app.py`: `.banner` now uses `BRAND_COLOR`, and `_banner()` renders `logo_text()` in the warm `SHIMMER` gradient so the title matches
  the splash and doodle cartoon seamlessly.
- **Verified:** new test `test_banner_title_matches_cartoon_palette` in `tests/test_look.py` and full offline suite `uv run pytest -q`.
- **Next:** none for this.

## 2026-12-30 — stop-or-go labels may carry a note in brackets

- **Why:** pages wrote `- **Go on if (all three):**` and `- **Result and decision (2026-12-29): FAILS.**`; the parser read neither, so the
  step gate and `/project check` called finished tests unfinished (seen on the China factor zoo and sector value projects).
- `projects/research.py` `_labels`: a note in brackets after a label is dropped from it, and the colon may close the bold or sit inside a
  longer bold part. Labels written the old ways parse exactly as before, so `bar_sha` of existing pages does not change.
- **Verified:** new test `test_a_label_may_carry_a_note_in_brackets`; `uv run pytest -q` 316 passed.
- **Next:** none for this.

## 2026-12-29 — ten research steps: a second opinion is step 8

- **Why:** the user wants every project looked at as a whole by a model that did not do the work, as a step of its own: ideas, papers,
  machine learning and direction first, then a check of the work (rules kept, verdicts, sources), not a recount of the numbers. It may send
  the work back to an earlier step, as a new study with its own pages.
- `projects/steps.py`: new step 8 "Second opinion", which leaves a page with role `opinion` (topic `second-opinion`); AI is step 9, freeze
  and follow forward step 10. `RESULT_STEPS` now runs to step 9, `store.LAST_STEP` is 10.
- **Saved projects are renumbered when read** (`store.renumber`, `Project.steps_version` 2): a step of 8 or 9 under the nine steps becomes 9 or
  10, and so do the keys of `reached`; a project saved again keeps the new numbers.
- The checklist and the brief are in SOPHIE's own wiki (`research/rules`, step 8; `research/how-to-ask-antigravity`). DESIGN, MANUAL and the
  diagram `docs/img/research-steps.svg` show ten steps.
- **Verified:** the full suite, with a test for the renumbering and the step-8 page in the walk from question to followed forward.
- **Next:** nothing open here.

## 2026-12-29 — step 7 asks about known factors

- **Why:** the user wants every research project to show whether its lead is only known factors under another name, and what alpha is left.
- Step 7 ("Validation") in `projects/steps.py` now names it: how much known factors explain, the alpha left, and whether a mix of factors is
  better with it. The checklist in SOPHIE's own wiki (`research/rules`, step 7) says how. No new check: it is part of the step's text and of
  the conclusions page that step 7 already asks for.
- **Verified:** the full suite.
- **Next:** nothing open here.

## 2026-12-29 — v0.32.0: every research step writes down its result

- **Why:** steps 6 and 8 could be passed with nothing written about them, step 7 needed only some conclusions page, and research created
  outside `project_update` stayed at step 0, held to nothing. The user wants the result of every step documented, enforced.
- **New page role `results`** (topic `step-results`): `## Step n`, with Result, Decision and Detail. `project_update(step=)` refuses the next step
  without it, `/project check` names what is missing, the template comes with each step, and the project's page shows each result.
- `/project check` reports an open research project created since 2026-12-29 that is still at step 0.
- **Limit:** a second study in the same project (step 1 again) is not told apart: the first study's page still satisfies the check.
- **Verified:** the full suite, with tests for the refusal, the empty template, the step-0 gap and the table on the project's page.
- **Next:** nothing open here.

## 2026-12-29 — v0.31.1: DeepSeek through OpenCode Zen is the default

- **Default model** (the user's call, for cost): `deepseek-v4.1-flash` on provider `opencode` (key `OPENCODE_API_KEY`), instead of
  `deepseek-flash` on DeepSeek's own API, which stays available as provider `deepseek`. An existing `.env` keeps what it names.
- `/model`'s short list includes it (first in `FEATURED`). Without a key, the error names the key and the local model.
- **Verified:** the full suite; live through Zen: `sophie --check`, and a streamed tool call with its result sent back
  (thinking kept, window 1M from Zen's list).
- **Next:** nothing open here.

## 2026-12-28 — v0.31.0: MCP servers wait for the user, tools by area, evals

- **MCP:** a folder's own `.mcp.json` started its programs as soon as SOPHIE opened there, and could set `"trust": true`
  itself. Now nothing in it runs, and no `${VAR}` is filled in, until the user allows that server (`/mcp allow`, never
  the model); a changed entry asks again, its own `trust` is ignored. `"tools"` and `"projects"` lists narrow any server.
- **Tools by area:** in a project with an area, plugins for other areas keep only their commands (`Plugin.kinds`,
  `plugins.fit`, kit 4); `/project tools` shows and changes it. All plugin tools are about 21,400 tokens (chars / 4) of every
  request. With sophie-paper-research 0.9.0, which splits its repo and media tools into the plugin `catalogue`, an options project
  sends about 18,600, factors 17,900, portfolio 15,500. Until that release is in this lock, those two lists still load everywhere.
- **Evals** (`evals/`, `python -m evals.run`): 13 tasks on tool choice, exact numbers and not skipping steps, each in a
  temporary home. Qwen4 (local): 13/13 in one run each, 53 to 179 s a task with 2 at a time.
- **DeepWiki tried** through the MCP client on optopsy and qlib: 3 of 4 answers exact, one wrong about how optopsy 2.4.2 caps early
  exits. Not configured by default: a first look at a public repo, not a source for behaviour.
- **Verified:** the full suite, offline tests for all three parts, the live eval run, DeepWiki live. The approval flow was tested
  in the headless app, not by hand in a terminal.
- **Next:** release sophie-paper-research 0.9.0 and lock it here; harder eval tasks (Qwen4 passes all of these).

## 2026-12-28 — sophie-paper-research 0.8.0: Repos and Media reviewed

- `repo_*` and `media_*` tools with the viewer's **Repos** and **Media** tabs (added in 1362a20), reviewed.
- **Fixed:** `book_save`, `repo_save` and `media_save` replaced any other page at the same path, without a backup; they
  refuse now. A rewrite dropped the links, sources, address and language it did not repeat; it keeps them. Only
  http(s) addresses are stored.
- **Verified:** the plugin's 35 tests (6 new) and this repo's suite with the new lock.

## 2026-12-28 — Review of the 2-level tabs, viewer at startup and the DeepSeek default

- **Nav:** each page still ran a script that hid the Wiki and Runs links by id; with two levels they are often not on
  the page, so it threw. Now `two_level_nav` leaves them out (`has_wiki`, `has_runs`) and the script is gone. Without a
  wiki, Library no longer opens the Data page.
- **Startup:** any error in the viewer is shown in the log and SOPHIE starts anyway (only `OSError` was caught).
  `show_viewer` and `open_project_viewer` share `viewer.open_viewer`.
- **Scrollbars:** no stray one in the second tab row; the Wiki's follow the theme again (it used a colour it does not define).
- **Narrow screens:** the one-column layout rule came before the base rules, so it never applied; it follows them now.
- **DeepSeek default:** without a key, the error says which key to set and how to use the local model. MANUAL, README
  and `--model` help name the new default.
- **Tests:** the real startup path (the suite turns it off everywhere else), working and broken; the nav without wiki
  and runs; DeepSeek without a key.

## 2026-12-28 — Viewer: 2-level tab navigation

- Upgraded the unified viewer header (`extensions/viewer.py:two_level_nav`, styled in both `viewer.py` and `wiki_viewer.py`) from one crowded flat row into two clean levels:
  - **Level 1 (`<header>`):** `Research` (`Projects`, research-area plugin tabs, `Monitor`), `Library` (`Wiki`, `Papers`, `Books`, `Repos`, `Media`), and `Lab` (`Runs`, `Data`).
  - **Level 2 (`<nav class="subtabs">`):** sibling tabs inside the active group, keeping the Wiki's own view buttons (`Home`, `Pages`, `Catalog`, `Raw`, `Lint`, `Log`) alongside Library tabs on `/`.
- Kept `nav_with_tabs` and `ordered_nav` unchanged for backward compatibility.
- **Verified:** `uv run pytest -q tests/test_viewer.py tests/test_kit.py tests/test_research_projects.py` (with new unit test `test_two_level_nav_groups_tabs_and_preserves_wiki_buttons`).
- Also added **auto-launch viewer on start** (`SOPHIE_VIEWER_ON_START=1` by default, `ui/boot.py` → `ui/app.py:show_viewer`). Starting with `--project` still opens that project's page directly. Set `SOPHIE_VIEWER_ON_START=0` to disable.
- Changed default model to **`deepseek-flash`** on provider **`deepseek`** (`config.py` + `ENV_TEMPLATE`).
- Polished viewer UI styles (`viewer.py`, `wiki_viewer.py`): header/subtab elevation & hover tint, accent-topped KPI tiles with tabular numerals, refined card hover states, responsive narrow-screen sidebar collapse (`<=860px`), and thin themed scrollbars.

## 2026-12-28 — v0.30.2: four holes from a second review

- Setting the area and `paper` in one call went around the readiness check; it is refused now.
- A stop-or-go page known only by `role: test` could be saved again with another rule: the role on the page counts now.
- Clearing and setting the area again no longer starts the steps over.
- Projects page: "1 wiki page" leads to the conclusions when that is the page; Delete's question is scrolled to (its button is at the bottom).
- **Verified:** full suite with a test for each of the first three, lint.

## 2026-12-28 — v0.30.1: a new research project starts at step 1

- Setting the area of an ordinary project now sets step 1. Before, it stayed at step 0, which is not held to the steps, so a study could be set up
  at once. Found by asking the installed SOPHIE to skip ahead in a throwaway project.
- **The stop-or-go rule comes first** (from a review): the page needs all eight lines before a study is set up, not three. SOPHIE records the rule when
  it is saved (`Project.bars`); saving the result with a changed rule is refused, and a result with no earlier rule says so.
- **Runs before the rule show up:** `Project.reached` keeps when each step was reached, and the trial ledger is counted against it. The backtest's reply,
  the prompt and the project's page say how many. Nothing is blocked, and runs that only check another run do not count.
- **State:** `closed` is allowed at any step and needs a result line; closed before step 5 owes no methods page. `paper` needs everything up to
  the validation and a Monitor strategy (projects held to the steps).
- **Replies:** the next step is named only when this one's page is written; `project_update(step=)` returns the page template; without a wiki it says
  to set `SOPHIE_WIKI_DIR` and asks for no page.
- **Page checks:** table rows with only blanks or `<hints>` do not count, nor does an empty methods heading; `<0.3` is an answer; `-v2` in a name is left
  out, and `role:` in a page's frontmatter decides what it is. The store refuses a step outside 0 to 9.
- **Not done, on purpose:** gap objects with codes and severities (nothing would read them).
- **Projects page redesigned** around the answer: the result line, then the conclusions page itself (read from the wiki, with Show all), then the other
  pages, studies and runs. Counts that are zero and empty blocks are gone; Delete moved into Project details. The overview has fixed columns, the next
  date of what is followed forward, and closed projects last. "Followed on paper" has a neutral dot: green read as "it works" beside a failed study.
- **Text:** `mdRender` joins lines a file wrapped at a fixed width, and numbered lists hang. The bar above the research tabs no longer repeats the
  sidebar's page links.
- **Verified:** full suite and lint, with a test that walks one project from step 1 to 9; `/project check` on the real projects, still empty; a live try.

## 2026-12-28 — v0.30.0: research in nine steps; viewer pages made of parts

- **Research steps** (`projects/steps.py`): a project has a `step` (1 to 9). Each step names what it leaves in the wiki; `project_update(step=)`
  refuses to move on without it, and a page that is only the empty template does not count. The prompt says what the step does and still lacks,
  `/project check` asks only for what is due by now, and the project's page has a Research steps table. Steps can start over for a new study.
  Existing projects keep step 0: nothing changes for them.
- **New page roles:** `...-plan` (Question, How others did it, Comparison and choice) and `...-simple-test` (the stop-or-go page).
- **Plugins** (kit 3): `option_study` and `factor_strategy` refuse to set up a study while the project is at steps 1 to 4; every research plugin's
  prompt says which steps it covers.
- **Viewer pages are lists.** The Projects page moved to `extensions/viewer_projects.py`: `COLUMNS` for the list, `PARTS` for a project's page.
  Shared helpers: `kpis`, `tableHtml`, `drawParts`, `sectionHtml`. A part that fails says so in its place; the others still show.
- **Sections from data:** the core (`views.SECTIONS`) or a plugin (`ViewerTab.sections`) puts numbers, a table, text or a chart on a project's page
  without page code. Links in them must be local or https.
- **Plugin pages:** the Factors tab's layers are one entry each (`LAYERS`: value and panel); the Options library and the Portfolio tables are column lists.
- **Design charts** in `docs/img/`, shown in DESIGN 3.0.
- **Verified:** full suite, plugin suites, lint. 48 real pages and panels compared with v0.29.1 (text, links, column styles): the same, except one
  cell style changed on purpose. A demo project with steps and plugin sections looked at live. Not tried yet: a real project from step 1 to 9.

## 2026-12-28 — v0.29.1: fixes from a review of v0.29.0; new research is led to the rules

- **New research finds the rules.** A new project's prompt says to set its area and names the checklist (SOPHIE's wiki `research/rules`);
  so does `project_update` when the area is set. A research project's prompt lists what it still lacks (`check.project_gaps`).
- **Projects page:** a slow answer for one project no longer lands on the page of the next one.
- **Page roles** come from the last or first word of a page's name, so `spx-methods-draft` is not a methods page.
- **`/quant tag <project> <run id> ...`** files loose runs; `/project check` now names them.
- **`project_update(clear=[...])`** empties a field; an empty argument still changes nothing. Monitor ids are trimmed and not repeated.
- The project bar uses the shared state badge and says when the project list cannot be loaded. Charts leave memory with their page. The tab
  bar takes a link it cannot read.
- **SOPHIE's wiki has three parts:** `how-it-works/`, `how-to-develop/` and the new `research/` (rules, plans, logs). Pages that described one
  thing in several places were merged (models, viewer, NotebookLM, the research hub): 55 pages became 49. Old names are listed in its `SCHEMA.md`.
- **Every agent finds the instructions.** `AGENTS.md` holds them (SOPHIE and Antigravity read it); a one-line `CLAUDE.md` imports it for Claude Code.
- **Not changed, after checking:** a bad project address already gave 404 (now tested). The Monitor file is still read on every request: 2 to 6 ms,
  and a cache could show old numbers. Wiki pages are not cached either: about 0.1 s for both wikis.
- **Verified:** full suite and lint; all plugin suites; the real viewer.

## 2026-12-28 — v0.29.0: research projects: area, project, studies, all connected

- **Projects have an area.** `project.json` gains `kind` (the area: options, factors, portfolio), `state` (active, paper, closed), `outcome`,
  `monitors` (cards on the Monitor tab) and `views`. `project_update` sets them. Projects without a kind work as before.
- **Two wiki pages for every research project:** conclusions and methods (Data, Cleaning, Signals and models, Backtest and costs, Tests, Code and
  rerun, Known limits). `projects/research.py` finds a project's pages in both wikis.
- **`/project check`** (`projects/check.py`) lists what is not connected and how to fix it; the Projects page shows the same list.
- **Viewer:** the Projects page groups projects by area with state, result, Monitor state, pages and runs. A plugin tab with `ViewerTab(kind=...)`
  gets a project bar and shows one project at a time. The tabs come in one order: research, reading, data. Every tab stays reachable in a narrow window.
- **One copy of shared page code:** header, badges, wiki pages, charts and project lists are in the core (`COMMON_JS`, `tab_html`, `quant.study.study_rows`,
  `RunStore.open`); the plugins' own versions are gone. **`PLUGIN_API` is 2**: the options, factor and portfolio plugins need this version.
- **Rules for new research** are in DESIGN 5c and SOPHIE's wiki (`how-to-develop/research-projects`).
- **Verified:** full suite and lint; all plugin suites; the real viewer with every tab, both themes, no console errors.

## 2026-12-28 — v0.28.57: CI reaches the tests again

- The lint step had failed since at least v0.28.49, so CI never ran the core's own tests: two f-strings without placeholders (`core/improvements.py`)
  and the `chain_home` fixture imported by name (`tests/test_quant_trials.py`). No change in behaviour.
- **Verified:** `uvx ruff check --select F sophie_code tests` is clean; full suite. Run both before a push.

## 2026-12-28 — v0.28.56: sophie-portfolio-research joins as the `portfolio` extra

- **New extra** `portfolio` (in `all`), locked at plugin 0.2.0: the viewer's Portfolio tab, engine `etf_alloc`, and the tools `etf_panel_status`,
  `etf_panel_sync` (asks first) and `allocation_report`. It brings skfolio and its solver. CI runs the plugin's suite too. No core change.
- **Verified:** an environment built from the lock; full suite; the plugin's suite; the tab with every study and stored run opened.

## 2026-12-28 — v0.28.55: the viewer's Monitor tab: every strategy followed forward, on one page

- **New:** `extensions/monitor.py`, a tab at `/monitor` (`/viewer monitor`): each strategy's state (not started, on track,
  watch, limit broken), result, next step (OVERDUE once its date has passed), how it will be judged, a chart and tables.
- **Strategy code stays out of this repo (the user's call).** The tab knows no strategy: the setting `SOPHIE_MONITORS` names
  the user's own Python file with `CARDS = {id: function(home) -> card}`, read on every request. Empty = no tab.
- One broken strategy shows its error on its own card; a broken file shows its error on the page.
- **Verified:** `tests/test_monitor.py`; full suite; the real page with four strategies, screenshotted in both themes.

## 2026-12-28 — v0.28.54: locks sophie-option-research 0.19.0

- Plugin 0.19.0: the Options tab holds the research program (its wiki pages, the script-run studies, the strategy library); it had shown no studies. No core change.

## 2026-12-27 — v0.28.53: locks sophie-factor-research 0.13.0

- Plugin 0.11.0 to 0.13.0: Form 13F watchlist (`holdings_13f`, `holdings_13f_sync`), the follow-the-winners test (`holdings_13f_follow`), the paper record of copied filers (`holdings_13f_paper`). No core change.

## 2026-12-27 — v0.28.52: locks sophie-option-research 0.18.1

- Plugin 0.18.1: forward-monitor fixes (date-mask fill, short-sample Sortino hidden, oil roll cross-check, each filter against its unfiltered control). No core change.

## 2026-12-27 — v0.28.51: locks sophie-option-research 0.18.0

- Plugin 0.18.0: the forward-test framework (`forward.py`: the daily cycle after a program freeze; `option_monitor(refresh, run)`). No core change; the core freeze (`trials_freeze` / `TrialLedger.freeze`) was used as is for the SPX program (frozen at 2026-11-30, 16 designs).

## 2026-12-26 — v0.28.50: locks sophie-option-research 0.17.2

- Plugin 0.17.2: a gate "not run" keeps a run off the forward-test watch list. No core change.

## 2026-12-26 — v0.28.49: locks sophie-option-research 0.17.1

- Plugin 0.17.1: the watch-list rule caps one filter at 2 entries; books track members outside the list. No core change.

## 2026-12-26 — v0.28.48: locks sophie-option-research 0.17.0

- Plugin 0.17.0: beta and Greeks attribution, the campaign-replay indicator screen, the forward-test monitor (new
  tool `option_monitor`). No core change.

## 2026-12-26 — v0.28.47: locks sophie-option-research 0.16.1

- Plugin 0.16.1: weekly regime decisions in the regime study; random-skip controls at any skip rate. No core change.

## 2026-12-26 — v0.28.46: locks sophie-option-research 0.16.0

- Plugin 0.15.0-0.16.0: SPY benchmark with dividends; live stress repricing; return on mean stress; switching costs in
  the regime study. No core change.
- Dev note: this venv had a stale git install of the plugin (0.9.0); it now has an editable install
  (`uv pip install -e ../sophie-option-research`). A plain `uv sync` installs the locked git revision instead.

## 2026-12-26 — v0.28.45: locks sophie-option-research 0.14.0

- Plugin 0.13.0-0.14.0: smoothed-RSI, bottom-turn and regime features; the walk-forward ML skip filter; the regime
  study (`book.regime_book`). No core change.

## 2026-12-26 — v0.28.44: locks sophie-option-research 0.12.0

- Plugin 0.12.0: gate set 2026-12-26c (the user's decision: DSR gate 0.5; passes provisional). No core change.

## 2026-12-26 — v0.28.43: locks sophie-option-research 0.11.0

- Plugin 0.11.0: gate set 2026-12-26b (the user's decision: DSR gate 0.80; SPY-plus-book test replaces beat-SPY-on-stress;
  passes provisional until the forward test). No core change.

## 2026-12-26 — v0.28.42: locks sophie-option-research 0.10.0

- Plugin 0.10.0: `wing_if` conditional tail hedges (options_roll/9) and the US event calendar features (FOMC, CPI,
  jobs report). No core change.

## 2026-12-26 — v0.28.41: trial dispersion within groups; locks sophie-option-research 0.9.1

- **`TrialLedger.stats(program, group=fn)`:** with `group(spec) -> label` the Sharpe dispersion the deflated Sharpe uses
  (sigma_SR) is measured within groups, floored at the no-skill sampling error 1/sqrt(T-1); `sr_std_pooled`,
  `sr_std_within`, `sr_std_null` and `groups` are returned beside it. Why: in the SPX option program the pooled
  dispersion (0.033 daily) was mostly the known gap between families (puts +0.65 a year, call spreads -0.64), which set
  the no-skill bar at Sharpe 1.31 a year; within families it is 0.011, so the floor (0.0156, bar 0.61) applies.
- Verified: new test `test_stats_measures_sharpe_dispersion_within_groups`; trials tests pass.

## 2026-12-26 — v0.28.40: diagnostic trials, effective trial count; locks sophie-option-research 0.9.0

- **`run_spec(trial_kind="diagnostic")`:** a run made to check another (stressed-fill or baseline twin, fill check) is
  logged in the trial ledger as `diagnostic` and not counted in the deflated Sharpe's trials; the freeze still applies.
- **`TrialLedger.stats(program)`:** `n` designs, `n_eff` (Li-Ji effective number of independent trials, from the
  eigenvalues of the trials' daily-P&L correlation matrix) and `sr_std` (dispersion of their daily Sharpe ratios), the
  inputs the DSR needs; `relabel(program, run_ids, kind)`; `robust.effective_trials`. The summary counts diagnostics.
- **sophie-option-research 0.9.0:** stress-budget sizing, untested gates do not pass, effective-trial DSR, books netted
  per scenario, layer increments, `option_grid` / `option_book` / `option_library` (its PROGRESS has the review behind
  them). The program's studies are rerun under them (v2).
- **Verified:** full suite; 2 new tests (`test_effective_trials_counts_near_copies_once`,
  `test_diagnostic_runs_are_logged_but_not_counted`).

## 2026-12-26 — v0.28.39: locks sophie-option-research 0.8.1; first results of the option research program

- **0.8.1:** the regime gate groups campaigns by their entry day, as the program registered it.
- **Research (project `spx-option-research-program`, 365 designs in its trial ledger):** nine studies on SPX 2010-2026;
  no strategy passes every fixed gate (DSR at the trial count and return on stress vs SPY bind). Five candidates and an
  equal-stress book are kept for a registered forward test. Details: SOPHIE wiki `how-to-develop/spx-option-writing-
  research-plan` (Results so far) and the quant-wiki hub (register, library). The trial ledger, saved marks, the
  evaluation and the robustness kit were used end to end, run by script through `run_spec` inside the project.
- **Verified:** full suite with the locked plugin.

## 2026-12-26 — v0.28.38: locks sophie-option-research 0.8.0 (plan releases 7 and 9)

- **0.7.0** (options_roll/7): `take_profit`, `stop_multiple`, `buyback_price` / `buyback_price_per_day` + `buyback_cap`,
  `roll_delta` / `roll_dte`, `kill_if` (+ `kill_close`), `pause_after_month_loss`; `option_evaluate` on stress-normalised
  capital (peak stress / 0.20), excess over T-bills, with a stationary bootstrap p-value (`quant.robust`).
- **0.8.0:** `option_study(create)` requires `idea` and `sources` (checked against the user's wiki) and takes `family`,
  `line`, `parent`; `option_register` writes the idea register on the quant-wiki hub.
- **Verified:** full suite with the locked plugin; the plugin's 52 tests.

## 2026-12-26 — v0.28.37: robustness kit (`quant/robust.py`); locks sophie-option-research 0.6.0 (plan releases 4-6, 8)

- **`quant/robust.py`:** `bootstrap_pvalue(returns, benchmark=None)`: one-sided p-value of the mean (excess) daily return
  under a stationary block bootstrap (mean block ~ n^(1/3)); `cpcv_select(returns_by_variant, n_groups, k_test,
  embargo, score)`: combinatorial purged CV of picking the best variant by Sortino / Sharpe / mean on the training days
  (an embargo around each test block), scored out of sample on every C(N, k) path, with PBO (Bailey et al. 2017) and how
  often each variant was chosen. Works on stored daily returns, so no engine reruns. Shared by research plugins.
- **sophie-option-research 0.4.0-0.6.0:** put and call credit spreads in options_roll (options_roll/6), new
  spx_features columns (Cboe vol indices, SPX OHLC range vols, HAR forecast VRP, triggers, VIX quintile, era), and
  `option_evaluate` (return on peak stress loss, tails, regimes, stress periods, the gates).
- **Verified:** `tests/test_quant_robust.py` (2: the bootstrap tells an edge from noise; CPCV's PBO is low for a real edge
  and high for noise); full suite with the locked plugin.

## 2026-12-26 — v0.28.36: engines can save extra frames; locks sophie-option-research 0.3.0 (plan releases 2-3)

- **`EngineResult.frames`** (`quant/engines/__init__.py`): named DataFrames an engine returns beside equity and trades;
  `RunStore.save(frames=...)` writes each as `runs/<id>/<name>.parquet` (names: letters, digits, _; not equity /
  trades), `RunStore.frame(run_id, name)` / `frame_names` read them back; `run_spec` passes them through.
- **sophie-option-research 0.3.0** (options_roll/5): `fees`, `stress_if` + `stress_fill_ratio`, `interest: "tbill"`
  (FRED DTB3 as dataset `tbill_3m`, built by `option_data_refresh`), and `marks.parquet` (one row per open leg per day).
- **Verified:** `tests/test_quant_trials.py::test_engine_frames_are_saved_and_read_back`; full suite 255 passed with the
  locked plugin (`uv sync --all-extras`); the plugin's own 37 tests.
- **Next:** release 4, two-leg verticals in options_roll.

## 2026-12-26 — v0.28.35: trial ledger and program freeze (release 1 of the option research plan)

- **`quant/trials.py`** (new): `TrialLedger` on `SOPHIE_HOME/quant/trials.sqlite`: `trials` (program = the open
  project, run id, `Spec.design_hash()` = engine + data + params without dates, status ok / cached / failed, kind
  selection / forward, error, spec) and `programs` (freeze date, registered designs). `count(program)` = distinct
  designs tried, failed ones included. `freeze(program, date, designs)`: a later date is refused (it would unblind);
  `check` raises `FreezeError` for a run ending past the date (or open-ended) whose design was not registered.
- **`runner.run_spec`**: inside a project it checks the freeze (a `RunError` with how to fix it), logs every attempt
  (an engine exception is logged as failed, then re-raised), and returns `program_trials` and `trial_kind`;
  `format_run` adds the ledger line with the run's deflated Sharpe at that count (out-of-sample part when split).
  `sweep`'s DSR uses max(its distinct trials, the project's count). Plugins' studies go through `run_spec`, so
  `option_study` and `factor_strategy` runs are counted with no plugin change.
- **Tools:** `trials` (status / list) and `trials_freeze` (asks first; designs from stored run ids). Prompt: one
  sentence on judging with the ledger count.
- **Verified:** `tests/test_quant_trials.py` (5: design hash, counting once per design and per project, a failed run
  counts, the freeze guard with forward designs and the no-later rule, the tools); full suite 254 passed.
- **Next:** release 2 in sophie-option-research (T-bill interest on collateral, fees, stressed fills).

## 2026-12-26 — docs: SPX option research reset and the new program (no code change here)

- **Removed** (the user's call; backup `D:\sophie-data\backups\option-research-reset-2026-12-26.tgz`, manifest beside
  it, all 10 checks passed before any removal): 381 option runs (`RunStore.delete`) and 21 option sweep studies
  (`optuna.delete_study`) from the quant store, factor runs and sweeps kept; 15 study records; the four old option
  projects archived; the Postgres `option_research_*` rows (tables kept; sophie-pipeline f81bf85 answers "no option
  research published yet" and unmarks the iron condor preset); sophie-option-research `legacy/` and `results/`
  (af14ff4); quant-wiki `synthesis/spx-write-rules-strategy` and `-rule-studies`.
- **Planned:** SOPHIE wiki `how-to-develop/spx-option-writing-research-plan` rewritten as one page (evidence by topic
  with checked flags; releases 1-10, of which 1 trial ledger + freeze guard, 3 saved marks (`EngineResult.frames`), 8
  CPCV kit are core work here). Quant-wiki hub `synthesis/spx-option-research-program`; 61 paper and 31 book pages
  rewritten onto study lines L1-L9 (`wiki_lint`: no broken links). New project `spx-option-research-program`.
- **Next:** evidence pass 1 (PDFs of the key papers), then release 1 in `sophie_code/quant/`.

## 2026-12-25 — v0.28.34: SOPHIE locks sophie-paper-research 0.7.5 (books for quant research in general)

- **Scope (the user's call):** SPX option research is a starting point; book research covers any quant strategy
  research (options and volatility first, then factors, stat arb, trend, portfolio, risk, ML). Plugin 0.7.4-0.7.5:
  `book_facts(kind="quant")` asks a second question set (signals, data, evidence, costs, risk, sizing, regimes,
  implementation); `books.LABELS` adds long-volatility, directional-options, hedging-protection and quant labels;
  the rubric's relevance no longer reads as SPX-only; a too-large answer is asked in 2, 4, then 13 parts; parts no
  longer pass `new=True` (it fails in a notebook with no conversation yet); `book_find` searches long sections in
  overlapping windows (an epub that converts to one block). Plugin 25 passed.
- **Two sessions, one plugin repo:** this session's book releases and the other session's paper releases both used
  0.7.3 and 0.7.4 (the history is linear; each commit holds only its own files).
- **Books done (option/vol batch), 24 pages**, each fact checked in the book (`book_find`, page images for tables):
  ranked in `synthesis/option-writing-book-review`, each with a row on `synthesis/spx-write-rules-strategy`. Skipped:
  11 primers (nothing beyond basics), Taleb's *Dynamic Hedging* (a scanned PDF, nothing checkable), McMillan (the
  1,069-page PDF failed in NotebookLM; the selling chapters are cut out, waiting for a NotebookLM re-login).
- **Next:** `notebooklm login`, then McMillan; the quant books (`--kind quant`) when the user asks.

## 2026-12-25 — v0.28.33: paper PDFs filed like the books (papers 0.7.4)

- **sophie-paper-research `151d978`** (in the locked 0.7.4, `7ecfcb9`): `library.TOPICS` (14 topic folders, each mapped to
  a field) and `pdf_name` (`Title - Authors (Year).pdf`, one or two surnames or 'First et al', corporate authors as
  written); `paper_save(topic=...)` and the new `paper_organize(slug, topic)` copy the PDF there, point the page
  (`paper_pdf`, `sources`, the PDF line) at it, set `paper_topic`, and move the old file to `raw/papers/_replaced/`;
  `sophie-papers paper-organize mapping.json [--yes]` (dry run first). Prompt section names the topics. Test added.
- **Library reorganized:** all 84 existing paper pages filed into topic folders (dry run checked first); then 28 more
  papers and documents written and scored by anthropic/claude-opus-5-5 through the `paper-*` commands (NotebookLM
  facts, numbers checked in the PDF), filed as they were saved: 98 pages, all with a topic, no broken links.
  46 PDFs without pages are untouched (Goldman notes, portfolio-optimization, loose files).

## 2026-12-25 — v0.28.32: paper research from outside SOPHIE (papers 0.7.3's paper-* commands)

- **sophie-paper-research `a460332`** (released as 0.7.3 together with `73f2b58`, which v0.28.31 locks): `sophie-papers
  paper-fetch|paper-facts|paper-read|paper-save|paper-score|paper-verdict`, so Claude Code or another agent runs the paper
  tools like SOPHIE; `--by provider/model` labels the page (`make_tools(by=)`). `paper_fetch` also takes a PDF file on this
  machine (copied, `%PDF` and the PDF check, never moved). Plugin test added (local PDF, not-a-PDF, `--by`); 21 passed.
- **Used for 14 option-writing papers and documents** written and scored by anthropic/claude-opus-5-5 from NotebookLM's
  facts, every number checked in the PDF (exhibit tables read as images when their text could not be extracted): Malkiel
  et al. 2018 (81), PUT factsheet (64), Whaley 2002 (62), Hill et al. 2006 (58), Figelman 2008 (55), Bevilacqua-Tunaru
  (55), Amaya et al. 2025 (49), Dim et al. 2025 (46), VIX methodology (38), SKEW white paper (36), Bandi et al. (34),
  Xu 2023 (28), Britten-Jones-Neuberger 2000 (25), VIX1D methodology (22). Three old pages (Hill, Figelman,
  Britten-Jones) written before their PDFs were regenerated: Hill's old numbers did not match the paper.
- Docs: MANUAL (papers without SOPHIE); SOPHIE's wiki `how-it-works/paper-research`.

## 2026-12-25 — v0.28.31: SOPHIE locks sophie-paper-research 0.7.3 (book_find chapters)

- `book_find` labelled every page of Benklifa's PDF "Chapter 2": a table-of-contents line with dot leaders was read as a
  chapter heading. Contents lines no longer open a chapter (test added; plugin 22 passed).
- Books done so far (Claude Code, book-research skill): Wolfinger *Writing Naked Puts* (41), *Iron Condors* (48),
  *Lessons of a Lifetime* (36); Bennett & Gil *Volatility Trading* 2012 (55); Place *Covered Call Trading* (39); Chen &
  Sebastian *The Option Trader's Hedge Fund* (60); Benklifa *Profiting with Iron Condor Options* (56). Each has a row in
  "Books That Can Help This Research" on `synthesis/spx-write-rules-strategy`. Two flowcharts / tables that were images
  (Place p. 66, Benklifa p. 67) were checked by viewing the image: NotebookLM had read both correctly.

## 2026-12-25 — v0.28.30: SOPHIE locks sophie-paper-research 0.7.2 (long books in two questions)

- `book_facts`: when NotebookLM refuses an answer as too large (`RPCResponseTooLargeError`, Natenberg's *Option
  Volatility and Pricing*, 196k words), it asks the 13 parts in two halves (0-6, 7-12) and joins them. Plugin 20 passed.

## 2026-12-25 — v0.28.29: SOPHIE locks sophie-paper-research 0.7.1 (books: research angles, the Books tab)

The user's ask: go through the books in the quant wiki that bear on option writing and pull out what helps the
research (references, when a piece of research applies, the angles, the parameters), mimicking the paper workflow, with
a page like the Papers tab's but called Books; each book can carry several labels; Claude Code runs it, not SOPHIE.
- **sophie-paper-research 0.7.0 / 0.7.1** (`11e7401`, `9fac4d9`): `books.py`, `book_tools.py`, `books_viewer.py`. A book
  page is not a summary: header with **research labels** (several, from `books.LABELS`) and option-writing coverage;
  Research Angles (each idea, when it applies, numbers with chapter and page, which of our rules it bears on);
  Parameters and Conditions (a table); Evidence and Limits; Score + How It Can Help Our Research (the paper rubric);
  References to Follow Up (papers join the paper backlog, `surfaced_by book:<slug>`). Tools `book_list`,
  `book_facts` (NotebookLM once, 13-part prompt; epub to text; .mobi refused), `book_find` (a fact's page, chapter and
  passage in the book's own text), `book_save`, `book_score`; `OWNED_PAGES["book_"]`; ranking
  `synthesis/option-writing-book-review` with a by-label index; the viewer's **Books** tab (`/books?slug=`).
  `sophie-papers book-*` commands take the tools' arguments as JSON so Claude Code runs it without SOPHIE (its
  `book-research` skill, in the user's Claude Code skills).
- **First book, checked against NotebookLM:** Wolfinger, *Writing Naked Puts* (41/100: rules, no evidence). NotebookLM's
  facts held up, but its `[n]` marks are passage numbers: six chapter references on the page were wrong until checked
  in the PDF, and "an extra 5 or 10 cents" had become "$0.10". Hence `book_find` and the chapter-per-fact prompt (0.7.1).
- **Library:** the user's Santander 2012 *Volatility Trading* report (Bennett & Gil, 214 pages) added to
  `raw/books/volatility-and-vix/`; a different edition from the 2014 book already there (317 pages).
- Verified: plugin suite 19 passed; viewer Books tab rendered (headless screenshot of `/books?slug=wolfinger-writing-naked-puts`).
- Next: the other option books (37 in the NotebookLM pass), then their angles into the spx-write-rules strategy page.

## 2026-12-25 — v0.28.28: several SOPHIE windows at once, without conflicts

The user's ask: make sure SOPHIE can run several sessions in parallel. An audit of everything two windows share
(`SOPHIE_HOME`, the wiki, the venv, the model server) found read-modify-writes guarded only by thread locks, so two
windows could drop each other's change, and a launcher that could not start a second window after a lock update.
- **`core/files.py:file_lock(path)`**: a cross-process lock (msvcrt / fcntl on a file in `%TEMP%/sophie-locks/`,
  never beside the target), re-entrant per thread, released when a process dies, `TimeoutError` after 60 s.
  `atomic_write` retries `os.replace` while another window has the file open (Windows refuses it then).
- **Held around every shared read-modify-write:** `.env` and `mcp.json` (`tools/config.py`), the dataset registry
  (`quant/datasets.py` register / remove), viewer prefs, the project store (`project.json`, `PROGRESS.md`, threads,
  notebooks), the wiki (page + `index.md` + `log.md` as one step, now atomic), proposals (two windows on one gap
  share one file), NotebookLM's created / plugin records.
- **Run store:** `run_spec` locks the run's folder: a second window on the same spec waits, then gets the cached run
  instead of clearing the first one's folder mid-run.
- **SQLite:** `threads.sqlite` gets a 30 s busy timeout (WAL already on). **Error reports** claim their file name
  atomically. **Model server:** two windows that find llama.cpp down start it once; the other waits.
- **Launcher** (`install-windows.ps1`, `install.sh`, the installed `sophie.cmd`): `uv sync`, and if another window
  holds the venv's files, a note and `uv run --no-sync` (it used to fail to start).
- Left as is: Telegram already had its own PID lock; a study's `strategy.json` is saved whole (one window per
  study); the viewer picks a free port per window.
- Verified: `tests/test_parallel.py` (8 tests, 4 processes racing on a counter, project progress + threads, wiki
  pages + log, one proposal, `.env`, error names; lock timeout and dead-holder release). On the old call sites the
  store races fail. Suite 249 passed.

## 2026-12-25 — v0.28.27: SOPHIE locks sophie-option-research 0.2.8 (options_roll counts fallback marks)

- **sophie-option-research 0.2.8** (`9dca347`, options_roll/4): an open leg is marked at the mid; with no quote or a
  crossed one, at its last mark; with no bid, at the ask. Notes count each kind (`marks: ...`), metrics add
  `fallback_mark_share`, and a warning fires over 5% of open-leg days. Fills still use the real quote.
- Why: the vol-surface debate. Measured on four stored runs (2010-26), held legs lack a quote on 0.4-1.4% of days,
  mostly early-close days, none in the put runs' stress windows: a fitted surface is not needed for marking.
  Short calls had 6% no-bid days; marking them at the ask left return and drawdown unchanged.
- Verified: plugin 32 passed; live reruns 6079e2d7d905 (calls) and 697f0d949f7f (puts).
- Next, if wanted: an `spx_surface` dataset for skew / term-structure features and stress margin.

## 2026-12-25 — v0.28.26: paper pages say which model did the research (papers 0.6.1)

- **sophie-paper-research 0.6.1** (`bf06114`): `paper_save`, `paper_score` and `paper_verdict` record the model SOPHIE
  runs on (`provider/model`, from the settings the agent was built with, so current after `/model`) in
  `paper_written_by` / `paper_scored_by` / `paper_verdict_by`, on the page ("Written by", "scored by", verdict "by")
  and in the history event. Plugin test extended; 11 passed.
- **Library:** four hand-downloaded PDFs added under `raw/papers/option-writing/` (Wright 2020 event-day options 60,
  Simon & Campasano 2014 VIX futures basis 52, Neuberger Berman 2022 Simply Put 68, Bakshi & Kapadia 2003 delta-hedged
  gains 74), written and scored by deepseek/deepseek-v4-pro (Gemini prepaid credits ran out) and labelled. Older pages
  are not labelled: the batch logs show Gemini ran them but not which Gemini model.

## 2026-12-25 — v0.28.25: engine loading is thread-safe (parallel backtest_guide calls)

- **From SOPHIE's proposal** (`improvements/20261225-165814-thread-safe-lazy-engine-loading…`): three
  `backtest_guide` calls in one turn run in parallel threads; the second saw `_tried` already set and returned with a
  half-filled registry ("No engine 'options' … none loaded"). `quant/engines._load` now runs under a re-entrant lock:
  a caller waits for a load in progress. Test: four threads during a slow import all see the engine (fails without
  the lock).
- **Process note:** v0.28.24's commit chain piped pytest into `tail`, so a flaky failure (1 of 240, not reproduced in
  two reruns, likely this race) did not stop the push. Commits now gate on pytest's own exit code.

## 2026-12-25 — v0.28.24: SOPHIE locks sophie-paper-research 0.6.0 (PDFs checked before raw/ and NotebookLM)

- **From SOPHIE's proposal** (`improvements/20261225-165508-verify-pdf-readability…`): the file filed as Coval & Shumway
  2001 had been, since August, an NBER school-choice paper with broken font encoding; paper_facts sent it to
  NotebookLM anyway. Plugin 0.6.0: `pdfcheck.check` reads the first pages (glyph codes → unreadable; neither title
  words nor an author surname → a different paper; little text → a note); `paper_fetch` checks a download before it
  goes into raw/ and takes `replace=True` (the old file moves to `raw/papers/_replaced/`, logged, not listed);
  `paper_facts` refuses a bad PDF before any NotebookLM call.
- **Audit of every library PDF:** one wrong paper (Coval & Shumway, now replaced with the JF 2001 article); three
  scanned PDFs with little text (Yale Endowment 2013, Franzoni et al. 2012, a "Scanned Portfolio Paper").
- **Verified:** plugin suite (11) and this suite green.

## 2026-12-25 — v0.28.23: engines load again after a failed load; options_roll sells calls (option plugin 0.2.7)

- **SOPHIE's proposal 20261225-160330** ("backtest_guide crashes on options, lists nothing for options_roll"). The
  crash was v0.28.17's: its guide line put a literal `{}` in a str.format template (fixed in v0.28.22). The empty
  "Engines:" line: `engines._load` marked itself done before importing, so one failed load (a package replaced
  under a running SOPHIE by `uv sync`) left the registry empty for the whole process. Now a failure is recorded in
  `LOAD_ERRORS` and retried (at most every 10 s); only a clean pass is final. `backtest_guide` names an unknown
  engine, says why none loaded (with "restart SOPHIE if her packages were just updated"), lists engines that failed
  to load, and turns a broken guide into an error line instead of a crash.
- **Option plugin 0.2.7** (proposal 20261225-160200): `options_roll` takes `option_type: "call"`, `roll_if` (roll
  only where an expression over features holds, else close: A2's "roll up and out if VIX > 15"),
  `roll_cooldown_days` (A3: 14) and `max_margin` (Reg T margin as a share of equity). Live 2024-26 SPXW weekly:
  calls held -96%, with A2 + A3 -38%; puts with max_margin 1.5 Sharpe 0.73 vs 0.21 uncapped.
- **Verified:** this suite green (new: a failed load is reported and retried); option plugin 30 tests; live runs.

## 2026-12-25 — v0.28.22: backtest_guide('options') works again

- SOPHIE's error report (16:02, `backtest_guide(engine='options')`): `IndexError: Replacement index 0 out of range`.
  The options GUIDE is a `str.format` template, and v0.28.17 put a literal ``unfiltered `{}` variant`` in its text;
  escaped as `{{}}`. New `test_every_engine_guide_renders` renders every registered engine's guide (options,
  options_roll, qlib, qlib_ls), so a stray brace fails the suite.
- **Verified:** suite green (239).

## 2026-12-25 — v0.28.21: SOPHIE locks sophie-option-research 0.2.6 (sized and regime-capped campaigns)

- **options_roll/2** (SOPHIE's proposal 20261225-154757, study vix-level-2010 had to use entry filters as a proxy):
  `size`, an expression over `features` per entry day, multiplies `quantity` (`"1 - vix_rank"`; 0 or less skips;
  fractions are notional, `size_round` "contracts" rounds); `max_open` takes an expression too (`"1 + (vix >= 15)"`).
  Campaigns record `contracts` and `max_open`; both expressions are checked before the run.
- **Live** (SPX 2022-23, weekly 0.20-delta puts): fixed 104 campaigns, Sharpe 0.78, max DD -60%; size 1 - vix_rank
  avg 0.58 contracts, Sharpe 0.54, DD -49%; cap 1 + (vix >= 15) 49 campaigns, Sharpe 0.59 (VIX was rarely under 15
  then, so it ran close to a plain cap of 2: test the rule on the longer history).
- **Verified:** option plugin 25 green; this suite green.

## 2026-12-25 — v0.28.21: temporary NotebookLM notebooks stay; the cap clears SOPHIE's oldest (papers 0.5.1)

- **The user's call:** no need to delete a temporary notebook on the spot; keep it, and at the 80 cap remove the old
  ones. `create()` (and so `nlm_create`, `paper_facts`) now deletes the oldest notebooks SOPHIE created
  (`created.json`) when the account is at the cap, never the user's own, and refuses only when none of hers is left.
- Paper plugin 0.5.1: `paper_facts` no longer deletes its notebook. Prompt, bundle step and project prompt say to
  leave it. DESIGN decision and MANUAL updated.
- **Verified:** this suite and the plugin suite green (a cap test: the oldest SOPHIE notebook goes, the user's stay).

## 2026-12-25 — v0.28.20: NotebookLM is one-time use; papers say how they can help the research (papers 0.5.0)

- **The user's calls:** NotebookLM is used once and nothing of it is saved; every paper study says how the paper can
  help the research (not trading).
- **Paper plugin 0.5.0:** `paper_facts` makes a temporary notebook per paper ("SOPHIE temp: <slug>"), uploads, asks,
  deletes it (also on failure); no field notebooks, no `notebooklm.json`, no saved facts (`notebook=`, `refresh=`,
  `area=` gone). `paper_score` requires `for_research`, written as the page's "How It Can Help Our Research".
- **Core:** the NotebookLM prompt section and the bundle's next step (`notebooklm_next`, the project prompt) say:
  temporary notebook, ask, use the answer in your own write-up, `nlm_delete` it; never save NotebookLM's answer as
  its own page or file. DESIGN decision added; MANUAL paper research updated.
- **Cleanup:** the paper-library notebooks, their uploads and the saved facts from earlier today are removed.
- **Verified:** this suite and the plugin suite green.

## 2026-12-25 — v0.28.19: NotebookLM sign-in found again; paper_facts 0.4.2; the purge and cap documented

- **Sign-in:** SOPHIE looked for `~/.notebooklm/storage_state.json`, which notebooklm-py moved to
  `profiles/<profile>/storage_state.json` on 2026-12-08, so she said "not signed in" while the CLI was signed in
  (the banner's yellow line, and the proposal below). `notebooklm.auth_state()` reads the profile
  (`NOTEBOOKLM_PROFILE` or `config.json` `default_profile`), the old path as a fallback. New `ready()`: installed,
  signed in, and the CLI starts. Exit 0xC0000142 (Windows DLL init failed) now says so (`DLL_HINT`), not "error".
- **sophie-paper-research 0.4.2** (SOPHIE's proposals 20261225-154215 and -154444): `paper_facts` checks
  `ready()` before asking for a notebook and points to `paper_read`; `area=` gives an unsorted PDF its field;
  `unsorted` never gets a notebook.
- **The purge (committed in 0c4fb4c, documented here):** `nlm_purge` / `/nlm purge` lists notebooks to delete,
  SOPHIE's own first (`notebooklm/created.json`, project links, plugin records), then no sources, near-duplicate
  titles, least recently modified; `SOPHIE_NLM_MAX_NOTEBOOKS` (80) caps `create()` / `nlm_create`; `nlm_delete`
  takes several ids and `forget`s them in plugin records. On the account: six SOPHIE-made notebooks deleted
  (73 → 67), at the user's request.
- **Verified:** suite green; plugin suite 11 against the old and the new core; live: `auth_state()` finds the
  profile file and `ready()` is true.

## 2026-12-25 — v0.28.18: SOPHIE locks sophie-option-research 0.2.5 and sophie-factor-research 0.10.1

- Both plugins pass `check` to their studies (v0.28.17): option_study and factor_strategy check every variant
  before writing the study and before in_sample runs any.
- Live: spx-write-rules' a2-atm-2010, vrp-weekly-daily and a4-slots-2010 (each already finished, rejected) have every
  variant passing `runner.check_spec` with the base's `features` on their unfiltered variants.
- Verified: option plugin 22, factor plugin 38, this suite green. (Factor 0.10.1 was first pushed with 4 red
  tests: `pytest | tail` hid the exit code from the `&&` chain; fixed in a501e61. Never pipe the suite in the chain.)

## 2026-12-25 — v0.28.17: `features` without `entry_filter`; studies check every variant first

From SOPHIE's own proposal (improvements/20261225-153313-allow-features-param-without-entry-filter…, seen twice in
project spx-write-rules: 4 of 5 v3 studies blocked).
- **`check_filter`** (`quant/engines/options.py`): `features` alone is allowed (a study's base sets it once, so its
  unfiltered `{}` variants carry it) and unused, but must name a series dataset (typos still caught);
  `entry_filter` without `features` is still an error ("entry_filter needs features").
- **`runner.check_spec(home, spec)`**: everything run_spec checks, as a list of problems, nothing run or stored
  (run_spec now shares `_validated`).
- **`Study.create(..., check=)` and `Study.run_in_sample(run_spec, check=)`** (`check_variants`): every variant's
  in-sample spec is checked before the study is written and before the first variant runs, so a bad variant no
  longer leaves an unrunnable `proposed` study or an orphan run (vrp-weekly-daily's 5123f57c9115). Both research
  plugins pass `check`.
- **Verified:** this suite green (new: features alone, a typo, a bad variant stops create and in_sample before any run).

## 2026-12-25 — v0.28.16: SOPHIE proposes her own improvements (sophie_propose)

- **The user's call:** whatever SOPHIE needs improved is surfaced like an error: a text file that pops up, and
  part of her instructions. New `core/improvements.py` + tool `sophie_propose(title, problem, proposal, evidence,
  area)`: writes `SOPHIE_HOME/improvements/<time>-<slug>.txt` (title, status open, area, seen count, model,
  project, what held her back, the change, evidence) and opens it with `errors.open_report`; the same title while
  open adds a "seen again" block instead of a new file. One line in the CODING prompt section says when to use it.
  DESIGN rule 5b; MANUAL §16; SOPHIE's wiki `how-it-works/improvement-proposals`.
- **Why now:** the SPX write-rules studies keep hitting engine limits (fixed size: VIX-rank sizing only as a filter;
  no margin model; no VIX9D); those should reach the user as proposals, not stay in run logs.
- **Verified:** `tests/test_improvements.py` (written, opened once, merged, a handled one does not swallow a new one,
  wired into the tools and the prompt); suite green.

## 2026-12-25 — v0.28.15: formulas everywhere in the viewer; research summaries live in the wiki; plugin grid

- **Math:** one renderer (`wiki_viewer.MATH_JS`) for the Wiki tab and every other tab (`COMMON_JS` `mdRender`:
  Papers, Factors, Options, Projects had no math at all). `\$` is a dollar sign, also inside math; prices like
  "$5 and $10" and bold text stay text; `$$` blocks under list items and `|` inside formulas in tables work;
  KaTeX (SRI-pinned) loads on first use and upgrades what was drawn before it arrived. Audit of the 174
  quant-wiki pages with math in headless Chromium: 25 pages with problems → 0 (3,118 formulas, no KaTeX errors);
  Papers tab 37 pages, 0. `WikiStore.write_page` repairs TeX that went through JSON unescaped (`\text` → TAB…,
  `repair_tex_escapes`); two quant-wiki pages corrupted that way and two with typos were fixed by hand.
- **Research summaries, one copy:** `projects/research.py` + the `project_research_save` tool write a project's
  findings / NotebookLM explanation as a wiki `synthesis` page with `project: <slug>`; the project prompt lists
  them, the NotebookLM next step saves there, the Projects tab shows them from the wiki (`?page=` opens one in
  the Wiki tab). spx-write-rules' `plan/findings-rule-studies.md` and `plan/notebooklm-explanation.md` moved to
  `synthesis/spx-write-rules-rule-studies` and `-notebooklm-explanation` (files removed). Papers were already
  wiki-first.
- **Plugins:** the banner shows plugins as a grid (name + `Plugin.badge`), with `Plugin.attention` in yellow,
  instead of one line each; `/plugins` is a table. Built-ins set badges (wiki pages, quant datasets, mcp servers,
  notebooklm ready, project name); the research plugins still show their name only.
- **Verified:** suite green (231, `tests/test_display.py` new); the viewer audit above; banner printed at 110
  and 70 columns.

## 2026-12-25 — v0.28.14: SOPHIE locks sophie-factor-research 0.10.0 (external factors, attribution)

- **Plugin 0.10.0:** the free factor files in `D:\sophie-data\external_factors` become the `us_factors` series
  dataset (tool `factor_data_sync`: daily Fama-French 5 + momentum, AQR QMJ/BAB, the 13 JKP themes; no network).
  Every qlib_ls backtest attributes its return to factor sets (`attribution`: capm, ff3, ff5_mom, aqr, jkp_themes;
  default capm + ff5_mom; Newey-West t), and any set can be the optimizer's `risk_model` (time-series betas).
- **Results:** ep-books keeps 5.8% a year (t 2.7) out of sample after FF5 + momentum; the factor-set risk models
  under-forecast on optimized books (bias 1.23-1.28 vs the sample model's 1.07-1.12), so `sample` stays the default.
- **Not yet:** the monthly-only files (JKP's 153 factors, AQR VME) need a `us_factors_monthly` (monthly
  attribution, the check of our formulas against JKP). SOPHIE's wiki (trials-data-sources, trials-factor-research,
  trials-risk-models, how-it-works/factor-research, capabilities-and-stack) updated in the sophie-wiki repo.
- **Verified:** plugin suite (38) green; this suite green; dataset built and registered; three live qlib_ls runs.

## 2026-12-25 — v0.28.13: SOPHIE locks sophie-paper-research 0.4.1; paper_facts checked live

- **Plugin 0.4.1:** `paper_facts` lists SOPHIE's datasets with what each covers (shared with `paper_ideas`), so the
  model judges `replicable` without searching: in the first live run it made about 45 calls (shell, web search,
  grep) after the facts to find what data exists; with the list, 6 calls.
- **Live, on Gemini 3.5 Flash, headless (`sophie -n`), the real library:** "re-score <paper> the proper way" →
  `paper_facts` first (reused the options-vol notebook, uploaded the PDF, saved the cited facts) → `paper_score`.
  Coval & Shumway 2001: 90 from its page → 70; Carr & Wu 2009: 86 → 66 (in sample only, before costs, no drawdowns;
  1996-2003 vs `spx_chain` 2010 on). With Bondarenko 2014 (94 → 70), page-only scores ran about 20 points high.
- **State:** NotebookLM notebook "Paper library: options-vol" (`f764a6cb…`) holds 3 papers; facts in
  `SOPHIE_HOME/papers/facts/`.
- **Later the same day:** Wysocki 2025 91 → 79 and Augustin et al. 2021 86 → 81, each in 2-6 tool calls; the
  user's quant-wiki SCHEMA §3a and the paper-library project's `paper-summary` skill now say to score from the facts.
- **Next:** the rest of the library through `paper_facts`; the factor and unsorted fields need their own notebooks (ask the user first).

## 2026-12-25 — v0.28.12: a NotebookLM kit for plugins; paper facts from NotebookLM (papers 0.4.0)

- **Why:** scoring papers from their wiki pages was too kind. On Gemini 3.5 Flash, five option-writing papers
  scored 86-94 from their pages; Bondarenko 2014 rescored from the facts NotebookLM read out of its PDF came to
  70 (evidence 3, replicable 3, risk 3: CME futures options 1987-2000, before costs, no holdout, no drawdowns).
- **Core:** `extensions/notebooklm.py` has plain functions for plugins (`available`, `create`, `add_file`, which waits
  until the source is read, and `ask(question, notebook_id, sources, new)`): full ids, `--json`, the CLI's JSON
  errors and sign-in hint handled, and the active notebook never switched. `nlm_ask` takes `sources` to
  answer from chosen sources only. DESIGN §3.3 lists them in the kit.
- **Paper plugin 0.4.0** (its own repo): `paper_facts(slug)` uploads the PDF to its field's notebook ("Paper
  library: <field>", made only after the user says so), asks a fixed nine-part question from that source only,
  saves the cited answer in `SOPHIE_HOME/papers/facts/` and reuses it; `paper_score` notes when it scored without
  facts. The rubric now says what 5 and 3 mean for replicable (the paper's own market and period with our data)
  and asks for numbers on drawdowns, costs and capacity.
- **Found on the way (not fixed):** `-n -q` hides a provider's refusal (empty answer, nothing on stderr); Gemini
  prints `Key 'additionalProperties' is not supported in schema` for every tool (rule 11). The Gemini key's free
  tier gives 20 requests a day per model (Pro: none); a paper takes 5-10.

## 2026-12-25 — docs & wiki: `capabilities-and-stack` one-page map

- Added `how-to-develop/capabilities-and-stack` in `F:\workspace\sophie-wiki` (written via
  `WikiStore.write_page`) and linked it from `experiments-and-ideas` and `docs/DESIGN.md` §4:
  one screen showing what is available (plugins, engines, libs, datasets), what SOPHIE can do,
  what has been tried (links to `trials-*`), and concise one-line failures.
- **Verified:** `sophie-wiki` lint clean (41 pages, 0 broken/orphans/collisions/drift); committed
  in the wiki repo.

## 2026-12-25 — v0.28.11: SOPHIE locks sophie-factor-research 0.9.0 (toraniko risk model, the bias check)

- **Plugin 0.9.0:** the optimizer's risk model is a registry (`optimizer.risk_model`: `sample`, the in-house
  shrunk covariance and still the default, or `toraniko`, a Barra-style factor model estimated from the panel), and
  every optimizer run reports `risk_check`, the bias statistic of its model. First comparison (ep optimizer,
  2011-2020 in sample): sample 1.12 (calibrated), toraniko 1.43 (under-forecasts risk). SOPHIE's wiki
  (`trials-risk-models`, `how-it-works/factor-research`, `capabilities-and-stack`) updated in the sophie-wiki repo.
- **qlib's environment:** toraniko and polars are installed there by hand (`--no-deps`: toraniko pins numpy 1.26);
  `quant/setup.py:QLIB_PACKAGES` does not install them yet, and the worker's error names the command.
- **Verified:** plugin suite (34) green; this suite green; two live runs of the qlib_ls engine (sample, toraniko).

## 2026-12-25 — v0.28.10: SOPHIE locks sophie-factor-research 0.8.0 (other markets; a China A-share example)

- **Plugin 0.8.0:** any registered qlib folder works for factor strategies (the record and the Factors tab describe
  its own data; folders without sectors refuse the sector options); backtest_guide("qlib_ls") has an "Other
  markets" part; the worker loads only the market's members (the China folder's 6,183 stocks ran out of memory);
  fixed: factor reports now rank the strategy's own filtered universe (they used the US defaults: about 6 China
  stocks, ICs of 0.27-0.30 that were noise).
- **The example:** dataset `cn_qlib` (community China A-share qlib build), project `cn-factor-ls`, strategy
  `csi300-price`: rejected on the holdout (OOS Sharpe -0.13, max drawdown -69%, beta -0.45). SOPHIE's wiki
  (`how-it-works/factor-research`, "Other markets") and `trials-factor-research` updated in the sophie-wiki repo.
- **Verified:** plugin suite (30) and CI green; this suite green; SOPHIE ran the example by the protocol skill.

## 2026-12-25 — v0.28.9: SOPHIE's own wiki is its own local repo, like the quant wiki

- **Moved:** `docs/sophie-wiki/` left this repo for `F:\workspace\sophie-wiki`, a local git repo with no
  remote (history split out with `git subtree split`, 29 commits). It gets an `AGENTS.md` quick map like
  quant-wiki's and an updated `SCHEMA.md`; its pages that named the old path were rewritten through
  `WikiStore.write_page`. DESIGN.md, MANUAL.md and PROGRESS.md stay here.
- **Found by a setting:** new `SOPHIE_SELF_WIKI_DIR` (`Settings.self_wiki_dir`, ENV_TEMPLATE); empty =
  `sophie-wiki/` next to this repo. `selfwiki.find_root` replaces the old `selfwiki.ROOT` constant, used by the
  plugin and the viewer's wiki switch; with no folder both stay off. `~/sophie-code-cache/.env` sets it here.
- **Tests:** a new test covers the setting, the environment, a missing folder and the default; the wiki's own
  lint test and `test_bad_plugin_is_reported_not_raised` skip or adapt when the wiki isn't on the machine
  (GitHub CI).
- **Docs:** AGENTS.md, README, DESIGN (§0 rule 5, §4, a §5 decision), MANUAL, the sophie-code-dev skill and
  `plans/factor-ls.md` point to the new home.
- **Trial-and-error record** (committed in the wiki repo): hub `how-to-develop/experiments-and-ideas` and one
  page per area, `trials-data-sources`, `trials-factor-research`, `trials-risk-models`, `trials-option-research`,
  `trials-running-sophie` (tried and runs locally with the command, failed in one line, experience, detailed
  ideas; rerun scripts in the wiki's `raw/trials/`), seeded with the 2026-12-25 OpenBB 5.0.0 test (free CFTC
  positioning, Fed stress and SEC text work; CBOE chain, Nasdaq and ECB fail; stress and positioning don't
  separate SPX selloff bounces, rank correlation ≤ 0.14 over 34 selloffs), the free factor data, the overnight
  Gemini fallback, and ideas from the factor review.

**Verified:** offline suite green with the wiki present, and the wiki tests skip cleanly with
`SOPHIE_SELF_WIKI_DIR` pointing nowhere; the wiki lints clean (40 pages).

## 2026-12-25 — docs: factor plugin review page in SOPHIE's wiki

- New page `how-to-develop/factor-plugin-review` (written through `WikiStore.write_page`, so index.md and log.md
  updated): a read-only review of sophie-factor-research 0.7.0. It covers data and survivorship, the 13 factors and
  the portfolio, the in-house risk model and the cvxpy/CLARABEL optimizer, price-ml, free and paid alternatives
  (free factor files in `D:\sophie-data\external_factors\`, not wired in), and what is saved after a backtest.
  Items not checked that day are marked unverified. No code changes.
- `how-it-works/factor-research` gains a Related section linking it (the wiki test refuses orphan pages).

**Verified:** offline suite green; the wiki lints clean (no broken links, orphans or stale index).

## 2026-12-25 — v0.28.8: the viewer's Wiki tab shows SOPHIE's own wiki too

**What changed**
- A switch beside the wiki's name on the Wiki tab changes between the user's wiki and SOPHIE's own
  (`docs/sophie-wiki`, read-only); the choice is in the URL (`/?wiki=sophie`) and every Wiki API route takes it
  (`UnifiedViewerServer.wiki`, `wiki_choices`, `_WIKI_SWITCH_JS`). With no wiki of the user's the tab shows hers.
  Before, SOPHIE's wiki reached only her `sophie_wiki_*` tools, so the viewer never showed it.
- Her wiki's home says what it is (`SELF_WIKI_ABOUT`) instead of the user wiki's blurb; links to plugin tabs in
  the Wiki header are styled like the other tabs (they were bare links).

**Verified:** suite green (new `test_wiki_tab_switches_to_sophies_own_wiki`); in a browser with quant-wiki
(327 pages) and SOPHIE's wiki (33 pages), switching both ways, no page errors.

## 2026-12-24 — v0.28.5: SOPHIE locks sophie-option-research 0.2.4 (`rsi{6,12}_min_5d`)

- Offline suite green.

## 2026-12-24 — v0.28.4: SOPHIE locks sophie-option-research 0.2.3

**What changed**
- `options_roll` can close early by delta (`close_below_delta` / `close_min_dte`, `close_above_delta`) and cap open
  campaigns (`max_open`); `spx_features` gains rolling columns (`ret_126d`, RSI 6/12 3-day change, 5/10-day
  max/min, `vix_max_10d`, `vix_ratio_max_10d`). Wiki `how-it-works/option-research` updated.

**Verified**
- Plugin suite (22) and SOPHIE's offline suite green.

## 2026-12-24 — v0.28.3: SOPHIE locks sophie-option-research 0.2.2 (RSI(6) and RSI(12) features)

**What changed**
- The `options` extra moves to 0.2.2: `spx_features` gains `rsi6` and `rsi12` next to `rsi14`, so entry filters
  can use the RSI settings of the user's SPX writing rules (project `spx-write-rules`). They appear after the next
  `option_data_refresh`. Wiki `how-it-works/option-research` updated.

**Verified**
- The plugin's suite (19) and SOPHIE's offline suite green.

**Next**
- Project `spx-write-rules`: refresh the features, then run its put studies in-sample.

## 2026-12-24 — v0.28.2: the pipeline plugin (the `pipeline` extra); `/pipeline` and `/options` read-level

**What changed**
- The `pipeline` extra: sophie-pipeline's `plugin/` package (`sophie-pipeline-plugin` 0.1.0, a git source with
  `subdirectory = "plugin"`). From any SOPHIE window:
  - `pipeline_status`, `pipeline_logs`, `pipeline_dry_run` and `pipeline_ask`;
  - `pipeline_run` (asks first; must repeat what the run overwrites; runs in the background under a per-job lock;
    refused for Cloud Run jobs and while the scheduled task runs);
  - `/pipeline` and the viewer's Pipeline tab.

  The jobs are the pipeline's `jobs.toml`; runs use the pipeline's own python. User decisions: Postgres jobs may
  run, behind approval; no Cloud Run logs.
- `command_bridge.access`: `/pipeline` and `/options` (lists and cards) are read-level; their `status` asks.
- CI's `plugins` job also runs sophie-pipeline's `plugin/tests`.
- The lock moves to options 0.2.1, whose stale-chain step now points to the pipeline tools.
- Wiki: new `how-it-works/pipeline` and `how-to-develop/pipeline-plugin`. Updated: `how-to-develop/sophie-data-plugin`,
  `how-to-develop/architecture`, `how-to-develop/plugins`, `how-to-develop/research-plugins`, `how-it-works/overview`,
  `how-it-works/commands-and-notes` and `how-it-works/option-research`. DESIGN §2/§3.3/§4 and MANUAL ("Data pipeline")
  updated too.

**Verified**
- Plugin suite 8 (a fake checkout and schtasks; a real background run end to end). The pipeline suite is 180
  (`test/test_jobs.py` checks the real registry).
- `python -m sophie_pipeline_plugin.jobs status` reads the real jobs and scheduled tasks.
- `python -m sophie_agent.ask --agent quant` answered from the DB on SOPHIE's local model.
- Full suite green.

## 2026-12-24 — tests: CI green on Linux again

- `test_open_window_launches_a_console_that_stays_open` failed on the Ubuntu runner (no terminal emulator
  installed) from v0.27.4 on. That broke rule 14 (tests independent of the machine). It now fakes `shutil.which`
  to find xterm and checks the Linux command line too.

## 2026-12-24 — docs: sophie-pipeline is on uv; the design for a pipeline plugin SOPHIE controls

**What changed** (sophie-pipeline 880b419; no code change here)
- The pipeline moved from Poetry to uv: `[project]` pyproject, `uv.lock`, `.venv`. The deepagents pin is gone (uv
  picks 0.7.32 under polygon's certifi cap). `sophie-data.cmd` runs `uv run --project`; both scheduled tasks
  run `.venv\Scripts\python.exe`; the upload runner starts its steps with `sys.executable`.
- DESIGN §2 / §3.3, wiki `how-to-develop/sophie-data-plugin` and lessons-learned, and `docs/plans/plugin-kit.md`
  say so. The skills `sophie-agent-dev`, `sophie-develop-guide` and `investment-clock-prompt` say `uv run`.
- Design for the next step: sophie-pipeline `docs/plans/sophie-plugin.md`, the pipeline as a plugin any SOPHIE
  window can use. It has a job registry, a small plugin in SOPHIE's env, subprocess runs with locks and
  approvals, `/pipeline` and a Pipeline viewer tab. Two questions in it are for the user.

**Verified** (in sophie-pipeline)
- The same 177 tests pass in the old Poetry env and the new `.venv`, plus 2 new ones for the runners.
- The chain sync dry run works through the scheduled task's exact new command line.
- The upload steps start (`--help`), and their ETL modules import.
- SOPHIE through `sophie-data` called `spx_chain_status` and listed her core subagents.

## 2026-12-24 — v0.28.1: all three research plugins install with SOPHIE; their suites run in CI; a viewer fix

**What changed**
- The `options` extra: sophie-option-research is a git source in `uv.lock` like `papers` and `factor` (and in
  `all`), so a `uv sync` no longer removes it. The lock moves to papers 0.3.0, options 0.2.0 and factor 0.4.0, all three
  on the kit.
- CI: a `plugins` job runs each plugin repo's own suite (its main, installed editable over the locked release)
  against every core commit.
- Viewer: `python -m sophie_code.extensions.viewer` served no plugin tab. Under `-m` the file is loaded twice, and
  `viewer_tabs` checked the tabs against `__main__.ViewerTab`; found by the session building the Factors tab.
  `viewer_tabs` now uses the module's class, `__main__` runs the imported module's `main`, and a tab that fails
  to load lands in `TAB_ERRORS`, shown by `/viewer` (and noted for SOPHIE) and on the viewer's console.

**Verified**
- Full suite green, ruff F clean; `tests/test_kit.py` reproduces the double load. Each plugin's suite on this core
  (papers 9, options 18, factor 16).
- `python -m sophie_code.extensions.viewer` on the real home: `/`, `/projects`, `/options`, `/papers`, `/factors`
  all 200. The Options and Projects tabs screenshotted on the shared header and renderer.

**Next**
- sophie-pipeline: Poetry -> uv.

## 2026-12-24 — v0.28.0: the plugin kit (`PLUGIN_API` 1)

**What changed** (step 1 of `docs/plans/plugin-kit.md`: what the research plugins copied now lives once here)
- `core/files.py:atomic_write` (text or bytes); `tools/config._atomic_write` and `quant/study.py` use it.
- `extensions/plugins.py`: `PLUGIN_API` (also `sophie_code.PLUGIN_API`), `require_api`, `PluginError`, `needs`,
  `list_command` (a numbered-list slash command). `listed_item` / `show_list` moved to `core/text.py`
  (`ui.commands` re-exports them), so the kit does not import the UI.
- `quant/engines/options.py`: `filter_dates` and `check_filter`, the entry-filter logic, so plugin engines
  (options_roll) check exactly what the core engine checks.
- `quant/walkforward.py`: walk-forward moved from sophie-option-research. It stitches daily returns as well as
  trades, so a daily engine without trades (qlib_ls) gets an out-of-sample record. `Study.run_walk_forward`
  takes `variant=` and records which variant was tuned.
- Viewer: `ViewerTab.shared_header`. Such a tab sends only its content, and `tab_html(..., active=)` writes the
  same header as the core tabs with the tab marked (`tab_header`); `nav_with_tabs` marks the active plugin tab.
  `COMMON_JS` gains `mdRender` and `stageStrip`; the Projects tab uses `mdRender`.
- `/project bundle` includes every study record (`strategies/*/STRATEGY.md`, as "Study Records"); a newer record
  makes the bundle stale.

**Verified**
- `tests/test_kit.py` (8 tests: atomic writes, `needs` / `require_api` and the loader's report, `list_command`,
  `filter_dates` / `check_filter`, walk-forward windows and stitching with and without trades, a study's
  walk-forward on a named variant, the shared header and nav, the bundle's records); full suite 222 passed;
  ruff F clean.

**Next**
- Plugins onto the kit (papers, options here; factor by the session working on it), then the options extra, CI
  for plugin suites, and the pipeline's uv switch.

## 2026-12-24 — v0.27.6: DESIGN.md becomes the entry point; SOPHIE's wiki splits into how-it-works and how-to-develop

**What changed** (the user's call: the wiki in two parts, the design doc as entry point + high-level design)
- `docs/DESIGN.md` (82 KB -> 23 KB) keeps:
  - the rules (§0), with 12c rewritten for plugin repos;
  - what SOPHIE is, and where things are;
  - a new high-level design (§3): packages, a turn, registries and the plugin family with the pipeline's data
    plugin, the main designs in a paragraph each, the dependency rules;
  - a map of where the detail lives (§4);
  - the decisions (§5), two of them new.
- SOPHIE's wiki: every page moved into one of two parts, and every link rewritten.
  - `how-it-works/` (19 pages): a new `overview`; the three research plugin pages now lead with what the plugin
    does, not how it is installed.
  - `how-to-develop/` (12 pages): `architecture`, `changing-sophie` and `plugins` moved here;
    `core-internals`, `projects-internals`, `quant-internals`, `recipes`, `testing`, `lessons-learned` and
    `safety` come from DESIGN.md; `research-plugins` (the three repos, the kit the core gives them, the skeleton,
    how to develop one) and `sophie-data-plugin` are new.
  - SCHEMA.md describes the two parts, and the selfwiki prompt names them.
- `docs/plans/plugin-kit.md`: a review of the three research plugins and the pipeline plugin. Verdict: a kit in
  the core, not a template repo.
  - Still copied: walk-forward, the entry_filter check, the quant-extra guard, the numbered-list command, the
    viewer tab header and four Markdown renderers, atomic writes, version guards.
  - Fixes found: options_roll checks less than the options engine; study records are missing from the
    NotebookLM bundle; the options plugin should be an extra; plugin dev envs are unpinned; entry-point names
    differ from plugin names.
  - The pipeline's Poetry -> uv switch, which must not touch the scheduled jobs.
- AGENTS.md, README, MANUAL ("Asking SOPHIE about herself") and the `sophie-code-dev` skill point at the new
  layout.

**Verified**
- Wiki lint: 31 pages, no broken links, orphans or index drift; `test_wiki_viewer` checks the two parts.
- Offline suite green. Plugin suites (papers 9, factor 13, options 18) were green before the change, which
  touches only their docs.

**Next**
- The plugin kit, in the order of `docs/plans/plugin-kit.md`; then the pipeline's uv switch.

## 2026-12-24 — docs: the option research plugin (sophie-option-research is now a plugin repo)

**What changed**
- `F:\workspace\sophie-option-research` (github.com/haotianwudev/sophie-option-research) is now a SOPHIE plugin
  package, installed into SOPHIE's venv by hand like sophie-factor-research (no change to this repo's lock):
  - `option_*` tools and `/options`;
  - the `options_roll` engine, marked daily (`sophie_code.quant_engines`);
  - the Options viewer tab (`sophie_code.viewer_tabs`).
  The old platform is in `legacy/` there. DESIGN 12c, MANUAL §14 and SOPHIE's wiki
  (`quant/option-research`) describe it. The plan formerly in `docs/plans/` is the plugin repo's `docs/PLAN.md`.

**Verified** (in the plugin repo; see its docs/PROGRESS.md)
- 18 offline tests.
- Live through SOPHIE on Qwen:
  - data status, two roll-engine runs and option_metrics, from one request;
  - a study created and run in-sample in the `spx-option-research` project;
  - a throwaway study taken through every stage to a holdout verdict.
- The Options tab, served by the real viewer, screenshotted.
- Publishing against the real Postgres, in a rolled-back transaction.

**Next**
- Daily marking for the core `options` engine and notional-aware sizing (`docs/plans/options-research.md`).

## 2026-12-24 — v0.27.3: SOPHIE runs slash commands herself; paper research checked end to end

**What changed**
- **`command_view` / `command_run`** (`tools/commands.py`, `core/command_bridge.py`): SOPHIE uses the user's
  slash commands. Read-level ones (lists, status, help) run at once with no approval and return what they
  printed, including a command's background part (`app.command_from_model` waits for it). Others ask
  first (`command_run` is in `APPROVAL_TOOLS`, blocked in plan mode); commands that switch the model,
  conversation or project run when her turn ends (`app.run_after_turn`), with a note to her. Never:
  `/quit`, `/mode`, `/plan`, `/remote`, `/project delete`, and commands with a tool of their own. Commands
  she runs are saved with the conversation, marked "run by SOPHIE". DESIGN rule 3b: every new command
  gets its level in `command_bridge.access`.
- **Plugin-owned wiki pages:** `wiki.OWNED_PAGES` (prefix → tool); `wiki_write_page` refuses a page carrying
  such keys and names the tool. The paper plugin (v0.2.2) claims `paper_`: one regeneration had gone
  around `paper_save` with `wiki_write_page`, leaving the page without its Tests section and history.
- Paper plugin v0.2.1-v0.2.2 (its own repo): rewriting an old page adds the code-written Tests and Verdict
  section; `paper_save(pdf=)` attaches a PDF already in raw/ under another name.
- The batch regeneration of all 40 option-writing pages was stopped at the user's request after three;
  selected papers were used to check every path instead.

**Verified**
- Suite green (new `tests/test_command_tools.py`: access levels, no window, a read command's output, a
  refused one, `/clear` approved then run after the turn, `/resume`'s background list returned; a wiki
  test for owned pages). Plugin repo: 9 passed.
- **End to end with the local model (Qwen), headless, on the real library:** (1) regenerate + score from
  the PDF: Bates 2008 (71), Aït-Sahalia et al. 2015 (78), Andersen et al. 2002 (78); (2) find + fetch:
  Semantic Scholar answered 429, SOPHIE found an open PDF of Corsi 2009 by web search, fetched, read all 23
  pages, regenerated (correcting the old page's numbers) and scored it (79); (3) a new page for a PDF that
  had none: Israelov et al. 2018 (69, `pdf=`); (4) `paper_ideas` → short-SPX-put backtest on `spx_chain`
  2019-2023 with `paper_test` (run `53b29d143aec`, linked) → `paper_verdict` partly (Sharpe 0.63 vs the
  paper's 2-6x equity; out of sample 0.16); (5) in the TUI SOPHIE answered "which models can I switch to"
  with `command_view('/model')` and "where does the paper library stand" with `command_view('/papers')`.
  The viewer's Papers tab shows Bates' run and verdict.

**Next**
- Score the other 36 summarized option-writing papers and give the 31 other PDFs pages when wanted (one
  `paper_save` / `paper_score` each, as checked above); PDFs for the 7 pages still without one.

## 2026-12-24 — docs: the factor research plugin's engine (sophie-factor-research 0.2.0)

**What changed** (docs only; no SOPHIE code changed, so no version bump)
- sophie-factor-research 0.2.0 adds the `qlib_ls` backtest engine (through `sophie_code.quant_engines`) and a
  `factor_report` tool. SOPHIE's wiki page `extensions/factor-research` describes both, how to read their numbers
  (rank IC, quintiles, what the leg returns mean) and the first study; DESIGN 12c notes that a plugin repo can add
  an engine.

**Verified**
- End to end through SOPHIE (`sophie -n`): factor report, a qlib_ls backtest with oos_start (run 0ce615659fd3);
  every number in her summary matched the stored run; wiki lint clean.

## 2026-12-24 — v0.27.2: the paper research plugin is its own repo

**What changed**
- `sophie-paper-research` moved out of `plugins/` into its own public repo,
  github.com/haotianwudev/sophie-paper-research (history kept with `git subtree split`), v0.2.0: its own
  dependencies (httpx, langchain-core; SOPHIE only in its dev group, so no cycle), its own tests and a
  `sophie-papers` command line (status, list, show, find, candidates, import). SOPHIE's `papers` extra
  installs it from GitHub (`[tool.uv.sources]` git); DESIGN rule 12c says how to change and release it.
- Skills: the YAML frontmatter of six SKILL.md files that did not parse (an unquoted `: ` in the
  description) is fixed: `sophie-code-dev` here (655b1d3) and five of the user's in `~/.claude/skills` and
  `~/.gemini/config/skills` (backups in `~/sophie-code-cache/backups/`); all 56 pass deepagents' parser.

**Verified**
- The plugin repo on its own: `uv sync && uv run pytest` 9 passed (SOPHIE from GitHub); `sophie-papers status`
  on the real library. sophie-code: the suite with the plugin installed from GitHub.

**Next**
- As in v0.27.0: the batch regeneration of the option-writing pages is running; then the other areas.

## 2026-12-24 — v0.27.1: the factor research plugin is its own repo

**What changed**
- The factor long/short work (plan step 2 onward) lives in the standalone repo **sophie-factor-research**
  (github.com/haotianwudev/sophie-factor-research), installed into SOPHIE's venv. Layer 1, the point-in-time
  S&P 500 equity panel, is built there (it first went into sophie-pipeline, whose numpy 1.x environment cannot
  hold SOPHIE's quant tools). `docs/plans/factor-ls.md` is now a pointer to the repo's plan.
- DESIGN rule 12c notes plugins in their own repo; MANUAL says how to install it; SOPHIE's wiki has a new page
  `extensions/factor-research`, linked from `quant/quant-research`.

**Verified**
- The plugin's offline tests pass in SOPHIE's environment; with it installed, SOPHIE's entry points list
  `factor` and `uv run --all-extras` keeps it. Wiki lint clean. The real panel (636 symbols, 2005-2026) is
  registered; SOPHIE built `sp500_qlib` from it.

**Next**
- In the plugin repo: plan step 3, the `qlib_ls` engine and `factor_report`.

## 2026-12-24 — v0.27.0: paper research plugin (sophie-paper-research)

**What changed**
- **A separate package** `plugins/sophie-paper-research/` (`sophie_paper_research`), the `papers` extra (in
  `all`), found through entry points: `sophie_code.plugins` (13 `paper_*` tools, prompt section, `/papers`)
  and the new `sophie_code.viewer_tabs` (the viewer's **Papers** tab). Plan: `docs/plans/paper-research.md`.
- **The library model:** a paper is its wiki `source` page; its state is flat `paper_*` frontmatter
  (stage, score and criteria, claim, runs, verdict); `SOPHIE_HOME/papers/papers.sqlite` holds the index
  (rebuilt from the pages), events (the progress trail), score history, tests and the backlog. Stages
  candidate → fetched → read → summarized → scored → tested → verdict, never back.
- **Tools:** `papers_status`, `paper_list`, `paper_find` (library + backlog + Semantic Scholar + arXiv),
  `paper_fetch`* (PDF into raw/, never overwrites), `paper_read`, `paper_save`* (the page template; old page
  backed up; citations into the backlog; review page rewritten), `paper_score` (rubric: relevance 30,
  evidence 25, replicable 20, risk 15, novelty 10), `paper_ideas`, `paper_test` (a backtest linked to the
  paper), `paper_verdict`, `paper_candidates`, `paper_candidate`, `papers_import`*.
- **Core changes:** `WikiStore.write_page` keeps frontmatter keys it does not manage (`MANAGED_FIELDS`,
  `extra=`, `batch=`), `set_fields`; `tools/web.py download()` (streamed, magic bytes, size cap, temp
  file); viewer plugin tabs (`ViewerTab`, `viewer_tabs`, `tab_html`, `nav_with_tabs`). DESIGN rules 12c
  (separate packages) and 12d (frontmatter kept).
- **Your library imported:** the 40 option-writing pages took their `paper_*` fields from what they said
  (256 fields; bodies untouched), the old review table's rationale became `paper_note`, 1,183 backlog rows
  went into the database (10 topics), `synthesis/option-writing-paper-review` is now written from the index.
  quant-wiki `SCHEMA.md` §3a documents the fields; the paper-library `paper-summary` skill now points at the
  tools. Backups: `~/sophie-code-cache/papers/history/` (a wiki tarball, SCHEMA and the skill before).

**Verified**
- Full suite: 212 passed (8 of them the plugin's); `ruff --select F` clean. Plugin tests: frontmatter merge, the
  rubric, backlog rows with `|` in titles, import (idempotent) → score → regenerate → test → verdict,
  download refusals (landing page, existing file), a search source down, the plugin and viewer tab.
- Live: dry run then the real import on quant-wiki (wiki lint: 0 broken links). Headless Chrome: the Papers
  tab overview and a paper's page on the real library. Pilot regeneration by SOPHIE herself (local Qwen,
  headless, `--project paper-library`): read all 49 pages of Bates (2008), rewrote the page in the template,
  scored it 71/100, and corrected two errors of the old page (the Jackwerth kernel claim, the writers'
  exposure figures).

**Next**
- Regenerate and score the other 39 option-writing pages the same way (a batch run), then the 32 PDFs in
  raw/papers with no page; PDFs for the 8 pages without one; `paper_ideas` → first `paper_test`.
- Not built yet from the plan: `pdf_info`, research bundle / NotebookLM lines, helper-model notes for long papers.

## 2026-12-24 — v0.26.0: option chains with root and their own spot; lost days and dataset status reported

**What changed**
- `quant/datasets.py`: `root` is an optional option_chain column; `load(roots=)` pushes an exact class filter
  into the query. A chain's own `underlying_price` wins and a `spot` dataset only fills gaps; rows still
  without a price are dropped. Whole quote dates lost to no spot, no live quotes or the root filter are listed
  in `df.attrs["dropped_days"]`. `Dataset.status`: a JSON file a sync job writes (`ok`, `summary`, a time),
  read by `read_status`, shown by `describe` / the `datasets` tool; `dataset_add(status=)`, CLI `--status`.
- `quant/engines/options.py` (`/4`): `root` param (str or list, checked; refused on a chain without a root
  column); warnings for dropped quote dates (`dropped_warnings`), a dataset status that is not ok and a chain
  that ends before `end` (`freshness_warnings`).
- Registry: `spx_chain` maps `implied_volatility` to `iv` and names sophie-pipeline's
  `data/spx_chain_sync/sync_status.json` as its status. The archive itself (sophie-pipeline) now has `root`
  kept per source, `underlying_price` on every day, no non-session days, and a daily sync.

**Verified**
- Offline suite green, with the staged files alone (another session's uncommitted plugin work left out);
  new `tests/test_quant_chains.py` (a year=/month=/day= archive with two roots, an `SPX_UNSPLIT` month, a day
  with no spot, one filled from the spot dataset, one with no quotes; root filter, refusals, warnings, status).
- Real data: SPXW-only vs both roots, 30-delta short put 2024-01-02..2026-11-20: 118 vs 117 trades, return
  68.3% vs 68.2%, so the pre-2024 SPX_UNSPLIT years are usable for this kind of strategy.
- Live on Qwen: "backtest ... SPXW contracts only" -> `backtest_guide`, then a spec with `root: SPXW`; the answer
  listed the dataset-status warning with the others.

**Next**
- The options-research gaps (daily mark-to-market, P&L by Greek, stress scenarios): `docs/plans/options-research.md`.

## 2026-12-24 — v0.25.0: point-in-time fundamentals, sectors and index membership for qlib (factor long/short step 1)

**What changed**
- New plan `docs/plans/factor-ls.md`: a factor long/short proof of concept in qlib across sophie-pipeline and
  sophie-code (data/cleaning, ML, filter, optimizer, backtest, paper trading; strategy record; Strategy page;
  NotebookLM briefing). This entry is its step 1.
- Dataset roles `fundamentals` (symbol, field, value, available [, period_end, form]) and `membership` (symbol,
  start [, end, index]); bars take an optional `sector`.
- `qlib_data.build(fundamentals=, lenient=)` and `quant_setup("build_qlib_data", fundamentals=, membership=)`
  (CLI `--fundamentals`, `--membership`): each fundamental field a daily `$<field>` from the first trading day
  on or after it became available, carried at most 378 trading days; same-day filings, last row wins; field
  names that would overwrite a price field refused. Each membership index becomes a market; members with no
  prices are skipped and counted. `sector` becomes a numeric `$sector`, names in `sophie_build.json`.
- The build reply (`tools.format_qlib_build`) lists missing members, sectors, fundamental coverage and what next.

**Verified**
- `uv run pytest -q`: new `test_qlib_build_point_in_time_fundamentals_sectors_and_membership` (filing before the
  data, weekend filing, same-day duplicates, a filing after the data, staleness, refused field name, lenient vs
  strict markets).
- Live: built a folder from the real `us_largecap` bars with a sample fundamental, sectors and membership and read
  it with qlib 0.9.7 itself: `$bm` appears on its filing date (NaN before, `Ref($bm, 1)` a day later), `$sector`
  is read, and `D.instruments("sp500")` follows the membership windows.
- SOPHIE (`sophie-data.cmd -n`) explained the roles, columns, arguments and the skipped-members rule correctly.

**Next**
- Plan step 2 in sophie-pipeline: the equity panel (yfinance S&P 500, membership from Wikipedia, GICS, EDGAR
  with filing dates, cleaning, manifest) and its `equity_panel_status` / `equity_panel_sync` tools.

## 2026-12-24 — v0.24.0: compact numbered lists; Claude Code and Antigravity skills; viewer look and buttons

**What changed**
- **Numbered lists are one compact format** (`core/text.py` `numbered`, `ui/commands.py` `show_list`):
  `/model`, `/project`, `/resume` and `/skills` print one plain line per item, no tables, no blank lines;
  a number still picks what was shown (`listed_item`, shared by the four commands).
- **Skills from Claude Code and Antigravity.** `SOPHIE_SKILL_DIRS` in the `.env` is now the list of folders,
  as `label=folder;…`; unset it defaults to `claude=~/.claude/skills;antigravity=~/.gemini/config/skills`.
  Each is mounted for the file tools at `/~skills/<label>/`; a folder named twice counts once. A
  workspace's `.agent/skills/` (Antigravity) is read too. `/skills` lists the folders first (how many skills
  each holds), then the skills numbered folder by folder. The user's `.env` now names both folders.
- **De-duplication:** `core/text.py` `clip` replaces six hand-written `s[:n] + "…"` cuts (wiki, sql,
  widgets, viewer rows, command notes); the viewer's `esc` lives once in `COMMON_JS`.
- Viewer review fixes: the CSV download link is revoked after a second (revoking at once can drop the
  download), CSV quoting and the tab-separated copy handle `\r`.
- The Data, Runs and Projects tabs share a redesigned stylesheet: an accent strip under the header, nav tabs
  with hover and an underlined active tab, cards with a soft shadow, zebra tables with sticky headers and
  right-aligned numbers, focus rings, and the selected list item marked with an accent bar.
- **Buttons are one system** (`.btn` + `primary` / `ghost` / `danger` / `danger solid`, sizes `sm` / `icon`,
  `.busy` spinner), used everywhere instead of inline colours: Run SQL (gradient, `Ctrl ↵` hint, spinner),
  theme toggle, "Open tearsheet" and "Open full bundle.md" as buttons, "Delete project…" a red outline, "Delete
  for good" solid red, Cancel and Close ghost.
- **Data tab:** new **Copy rows** (tab-separated to the clipboard) and **CSV** (download) for the rows shown.

**Verified**
- Full suite: 198 passed; `ruff --select F` clean. New `test_skills_from_claude_code_and_antigravity`; the
  list tests check the one-line format. Live: `/skills` on this machine shows 29 Claude Code skills and 4 more
  from Antigravity (its other 7 share Claude's names; Claude's copy wins), `/project` five one-line rows.
- Headless Chrome screenshots of Data, Runs and Projects on real data (light theme); SOPHIE's wiki lint clean.

**Next**
- Check the viewer's dark theme by eye. Let other agents (Claude Code, Antigravity) control an open SOPHIE.

## 2026-12-24 — v0.23.0: delete projects fully; NotebookLM linked and cached; conversations and commands visible

**What changed**
- **Delete** (`projects/purge.py`): the viewer's "Delete project…" (plan, slug typed back, NotebookLM checkbox) and
  `/project delete <n> [yes]` delete a project for good: folder and trash copies, conversations, runs only it used
  (shared runs untagged). After `/project delete` SOPHIE is told which NotebookLM notebooks remain and asks
  whether to delete them (`nlm_delete`, asks first). `/project delete` no longer moves to `.trash`.
- **NotebookLM per project**: notebooks used with a project open are linked in `project.json`; finished generated
  files are copied into `projects/<slug>/notebooklm/` by `nlm_artifacts` (and `nlm_download`).
- **Transparent bundle**: `bundle.json` beside it (stats, sections); the panel shows contents, sections, where it
  was sent, and the full file (`/projects/bundle`).
- **Conversations in the viewer** (`core/transcript.py`): messages rebuilt from the checkpointer's writes, and
  **every command** typed, with its output, saved with the conversation (`app.run_command`, `sophie_commands`) and
  noted for SOPHIE.
- The pilot project's notebook (created before linking existed) was linked by hand.
- Fixed: the viewer answered refused POSTs before reading their body, which on Windows reset the connection
  (a flaky `test_cross_site_posts_and_non_finite_values`, 2 in 6 runs; now 10 in 10).

**Verified**
- `uv run pytest -q` passes; new `test_project_delete.py` (plan and purge with owned / shared runs, conversations,
  trash, NotebookLM files and notebooks; viewer routes and guards; commands in the conversation), NotebookLM
  linking / copying / deleting in `test_notebooklm.py`.
- Real data, read-only: the pilot panel in headless Chrome, a real 88-entry conversation through `/api/thread`,
  the delete plan; inline scripts pass `node --check`.

**Next**
- Let other agents (Claude Code, Antigravity) control an open SOPHIE.

## 2026-12-24 — v0.22.0: terminal windows for interactive commands; seamless NotebookLM sign-in

**What changed**
- `tools/terminal.py`: `open_terminal` (asks first, like `execute`) and `/terminal [command]` open a new terminal
  window in the working folder for commands the user must take part in; the tool's reply and the prompt say to
  ask the user to say when done and then check. Both leave SOPHIE a note.
- NotebookLM: when not signed in, the prompt and every auth error tell SOPHIE to `open_terminal("notebooklm login")`
  (`LOGIN_HINT`); `/nlm login` does it from the prompt; the banner says "not signed in: /nlm login".
- DESIGN §0 rule 11b; `tests/conftest.py:no_terminal_windows` (no real window in tests).

**Verified**
- `uv run pytest -q` passes; new `test_terminal.py` (the console launch, the tool's reply, approval, `/terminal`
  and `/nlm login` notes, auth errors naming open_terminal).
- Live: a real console window opened on this machine; Qwen, told "NotebookLM says I'm not signed in. Sign me in",
  called `open_terminal` first (refused in a one-shot run, as gated tools are).

## 2026-12-24 — v0.21.1: the rules for changing SOPHIE, in DESIGN.md §0

**What changed**
- `docs/DESIGN.md` §0 **Rules for changing SOPHIE**: 17 rules gathered from this session's mistakes and the
  user's decisions (what SOPHIE must know about a feature: command notes, next steps, her own wiki, settings
  recipes, a small prompt; side calls on the helper; known windows; no retries on user-fixable refusals;
  short numbered lists; server-side viewer settings; tests independent of the machine; commit only on a
  green suite, naming your files; the definition of done). §5 gains recipes for a command SOPHIE should know
  about, a numbered list, a side model call, a viewer setting, a page of SOPHIE's wiki.
- `AGENTS.md` and the `sophie-code-dev` skill point to §0; SOPHIE's wiki has `architecture/changing-sophie`.

**Verified**
- `uv run pytest -q` passes (the self-wiki lint test covers the new page).

## 2026-12-24 — v0.21.0: SOPHIE knows what she did, and about herself

**What changed**
- **Notes from commands** (`app.tell_model`, `core/prompts.py:command_notes`): a command that changes
  something leaves a note that goes in front of the user's next message as a system reminder, stays in the
  conversation and is hidden on screen. Left by `/project bundle` (the file and the NotebookLM next step),
  `/project delete|archive`, `/model` and `/think` switches, `/reload`, `/viewer`.
- **The bundle is for NotebookLM, and the point is its summary**: `bundle.py:notebooklm_next` (shared by the
  note, the new `project_bundle` tool and the project prompt) says to add it as a source and `nlm_ask`
  NotebookLM for a summary, report it and save it as progress. The project prompt states the bundle's state.
- **SOPHIE's own wiki** (`docs/sophie-wiki/`, 17 pages over 7 fields; `extensions/selfwiki.py`): read-only
  `sophie_wiki_*` tools and a prompt section, separate from the user's wiki; `make_wiki_tools` takes
  `prefix`, `about`, `read_only`.

**Verified**
- `uv run pytest -q`: all pass; new: a note reaches the model once and stays off screen, the bundle note,
  prompt and tool, the self wiki (read-only names, search, read, lint clean), the user's wiki tool names kept.
- Live (Qwen, one-shot): "what are the components of the research panel?" answered from
  `viewer/research-panel` via `sophie_wiki_search_sections` + `sophie_wiki_read`; one page was unclear about
  which API feeds the KPI strip and was fixed.

**Next**
- Improve how the prompt steers wiki use for questions in general (separate change).

## 2026-12-24 — v0.20.0: project research bundle exporter (`/project bundle`) + `spx-short-put-45dte` pilot

**What changed**
- Added `sophie_code/projects/bundle.py` (`build_bundle`) and `/project bundle` in
  `ui/commands.py`: compiles a project's metadata, `skills/*/SKILL.md`, `PROGRESS.md`, tagged quant
  runs (comparison table, specs, warnings, sample trades) into a single `<project>/bundle.md` ready
  for NotebookLM (`nlm_add_source`).
- Seeded the pilot project `spx-short-put-45dte` under `~/sophie-code-cache/projects/` pointing at
  `F:\workspace\sophie-option-research`, with skill `short-put-protocol`, 2 tagged baseline runs on
  `spx_2021_pq` (`0d365b12623e` with 2x SL, `a8e4a24cdb84` without SL), QuantStats HTML tearsheets,
  `PROGRESS.md`, and compiled `bundle.md`.
- Organized `/viewer`'s **Projects** tab as a Research Panel (`projects/views.py`, `extensions/viewer.py`):
  KPI summary strip (`Runs`, `Progress`, `Threads`, `Skills`), Backtest Runs table with tearsheet
  badges, collapsible Progress Log, Research Bundle (`bundle.md` preview for NotebookLM), and
  Conversations.

**Review fixes (v0.20.0)**
- `/project bundle` runs off the UI thread; `bundle` is a reserved project name; the bundle is written
  atomically, leaves sweep trials out, says how many runs it details (newest 12, the rest listed by id).
- `bundle_status`: compiled time and "out of date" when a progress entry or tagged run is newer (not
  `project.updated`, which every turn restamps); the panel reads only the 4,000-character preview.
- Panel: the 📊 badge links to the tearsheet; the Runs KPI counts runs without sweep trials, like the table.
- Tests: `tests/conftest.py:no_local_clis` keeps the notebooklm plugin off unless a test turns it on
  (two tests failed on machines with the CLI installed); a bundle / staleness / panel / command test.

**Verified**
- `uv run pytest -q tests/test_projects.py tests/test_structure.py`: **18 passed in 9.73s**.
- After review: full suite passes; the pilot's panel checked in headless Chrome (light), inline scripts
  pass `node --check`.
- Live pilot runs on `spx_2021_pq`: 1.9s / 0.4s, both 49.0% / Sharpe 3.216 / 47 trades (2x SL never
  triggered in calm 2021).

## 2026-12-24 — Google NotebookLM built-in plugin (`/nlm`)

**What changed**
- Added `sophie_code/extensions/notebooklm.py` (registered in `plugins.BUILTIN`): wraps the
  installed `notebooklm` CLI (`notebooklm-py`) with zero new dependencies. Quietly stays off when
  `notebooklm` is not on PATH.
- Always runs with `PYTHONUTF8=1` (Windows GBK safety), uses `--json` for full non-truncated IDs,
  and submits `audio`/`video` generation with `--no-wait`.
- Read tools (`nlm_status`, `nlm_list`, `nlm_sources`, `nlm_ask`, `nlm_artifacts`) run directly;
  mutating tools (`nlm_use`, `nlm_create`, `nlm_add_source`, `nlm_generate`) gate via
  `Plugin.ask_before`.
- Added `/nlm [status|list|sources|artifacts|use <id>|ask <q>]`.

**Verified**
- `uv run pytest -q tests/test_notebooklm.py tests/test_structure.py`: **5 passed in 0.29s**.

## 2026-12-24 — v0.19.2: the viewer remembers light mode

**What changed**
- Viewer settings (`PREFS`, now `theme`) are saved in `SOPHIE_HOME/viewer.json` through `/api/prefs` and put
  on `<html>` when a page is served, so every viewer opens in the saved theme, whatever its port. Before,
  the Wiki tab kept it in localStorage, which is per origin, and each viewer gets a new port.
- Data, Runs and Projects have a light theme and the same toggle (button or `t`); a choice an older viewer
  kept in localStorage is adopted once.

**Verified**
- `uv run pytest -q`: all pass; new: saved across two viewers on different ports, bad values and keys
  ignored, cross-origin POST refused, the first-run adoption mark.
- Headless Chrome on the real wiki and runs: light from the saved file on a fresh viewer; every inline
  script passes `node --check`.

## 2026-12-24 — v0.19.1: DeepSeek's own API in the short /model list

**What changed**
- `/model` lists DeepSeek's API models (its live list) whenever DEEPSEEK_API_KEY is set; Zen's resold
  `deepseek-v4.1-flash` left FEATURED as a duplicate. Order: local, Gemini, DeepSeek, Zen picks.

**Verified**
- SOPHIE's `.env` and sophie-pipeline's hold the same DeepSeek key (fingerprints compared, keys not shown).
- `sophie --check --provider deepseek --model deepseek-flash`: tool call ok. Live list: 10 rows.
- `uv run pytest -q`: all pass.

## 2026-12-24 — v0.19.0: Gemini (Google AI Studio); a short /model list

**What changed**
- `gemini` provider (aliases google, google_genai, aistudio): langchain-google-genai (new `google` extra),
  key from GEMINI_API_KEY / GOOGLE_API_KEY, window from LangChain's profile or Google's model list,
  thinking shown with SOPHIE_THINK, no temperature (Gemini 4 warns).
- `/model` is short: one line per model (local, the key's three newest Gemini models, five featured Zen
  models: deepseek-v4.1-flash, glm-5.3, kimi-k3.1-pro, claude-sonnet-5-6, gpt-6.2-sol), a one-line
  footer. Zen's free models and DeepSeek's own API moved to `/model all`.

**Verified**
- `uv run pytest -q`: all pass; new: the Gemini provider (key, thoughts, window from the list), the newest
  three (stable before preview, embedding / tts / gemma left out), the compact view.
- Live with the user's AI Studio key: 54 models listed, newest gemini-4-neon, gemini-4-hydrogen,
  gemini-4-helium (1M each); `sophie --check --provider gemini --model gemini-4-hydrogen` made the tool
  call; the helper stayed the free local Qwen.

## 2026-12-24 — v0.18.3: quota refusals stop at once; a bare number picks from a list

**What changed**
- `errors.needs_user`: a refusal only the user can fix (402, "Free usage limit reached", quota, no credit,
  expired or invalid key) is not retried and gets no recovery turn, in the TUI, one-shot runs and Telegram;
  the user sees what to do (/model, or a new key). The report is saved, not opened.
- Right after a numbered list (`/model`, `/project`, `/resume`, `/skills`), typing a bare number picks from it.
- `/model` lists OpenCode's free models last, marked `free*` with a note.

**Verified**
- `uv run pytest -q`: all pass; new: refusal classification (a plain 429 is still retried), a TUI turn on a
  refusing model (one call, no retry, no recovery, the hint shown), a bare number after a list.
- Live (the user's report): `flint-v1.1-free` and `big-pickle` answered 429 FreeUsageLimitError with a valid
  new key (`/models` 200); a paid model (`deepseek-v4.1-flash`) answered 200. Zen's free models are usable
  only inside the OpenCode app.

## 2026-12-24 — v0.18.2: /model lists free models plus a few major paid ones

**What changed**
- Paid OpenCode Zen models are no longer listed wholesale: `/model` shows the free ones plus `FEATURED`
  (glm-5.3, deepseek-v4.1-flash, kimi-k3.1-pro, claude-sonnet-5-6, claude-opus-5-6, gpt-6.2-sol,
  gemini-helium); `SOPHIE_MODELS` replaces that pick, ids Zen no longer serves are skipped; `/model all`
  still lists everything.

**Verified**
- `uv run pytest -q`: all pass (a custom pick, a vanished id, `all`). Live: 19 rows (local Qwen, 9 free,
  DeepSeek's 2, the 7 picks with prices).

**Next**
- Revisit `FEATURED` when Zen's lineup moves (ids are dated in its catalog: `release_date`).
- Let SOPHIE run `/` commands herself (`slash_command` tool).

## 2026-12-24 — v0.18.1: /model is a numbered list of usable models

**What changed**
- `/model` lists the models usable now (`models/catalog.py`): the local server if it answers, OpenCode
  Zen chat models with tool calling (free ones; `/model all` adds paid), DeepSeek's live model list when
  its key is set; window and price per 1M tokens, the model in use marked, the helper underneath.
  `/model <n>` switches for the session; `/model <name> [provider]` still works.

**Verified**
- `uv run pytest -q`: all pass; new: catalog order and filters (no-tools and non-chat models left out,
  the model in use always listed), numbered switching, `all`, the name form.
- Live catalog: local Qwen, 9 free Zen models (big-pickle, deepseek-v4.1-flash-free, flint-v1.1-free,
  hy4-flash-free, iceman-free, mimo-v2.6-flash-free, muse-ember-1.1-free, nemotron-3.5-lightning-free,
  nemotron-3.5-super-vl-free), DeepSeek's live list (deepseek-flash, deepseek-v4-pro: `deepseek-chat` is
  no longer listed); 96 with `all`.

## 2026-12-24 — v0.18.0: helper model for side calls, per-model context windows, OpenCode Zen

**What changed**
- **Helper model** (`models/helper.py`, `SOPHIE_HELPER` = auto | main | provider:model): titles, project
  auto-save, `/btw` and deepagents' context summaries run on it. `auto` keeps a local main model as its own
  helper and gives a hosted one (DeepSeek, OpenCode) the free local llama.cpp server when it answers. A
  separate helper falls back to the main model on failure. Summaries: the main model's window still decides
  when; the helper writes them (deepagents' `summarizer`), on older history trimmed to fit its window.
- **Context windows per model**: `SOPHIE_CONTEXT_WINDOW` override, `num_ctx` for local, Zen's catalog for
  OpenCode, `KNOWN_WINDOWS` (DeepSeek 128k, `deepseek-v4*` 1M) where LangChain has none. Helper inputs are
  sized to the helper's window. `/model` shows model and helper with their windows; `--check` the helper.
- **`opencode` provider** (aliases zen, opencode-zen): OpenCode Zen's OpenAI-compatible API, free `*-free`
  models included; key from `OPENCODE_API_KEY` or the OpenCode CLI's login.
- `config_get` (no key) ends with setup recipes (what each provider needs, the helper, the window), and
  `config_set` says a pasted key is saved and never repeated: "here is my OpenCode key …, use the free
  flint model" is enough.

**Verified**
- `uv run pytest -q`: all pass; `test_helper.py`: windows table and override, budgets, every helper choice
  (local probe faked), fallback when the helper fails, the summary written by the helper while the main
  model keeps the window, injected models, the Zen provider (key sources, catalog windows, free check).
- Live: `sophie --check --provider deepseek` → helper `llamacpp/qwen4-35b-a3b-ud-iq3_s (local)`, window
  131072; the helper answered. Qwen in a scratch home, told "here is my new OpenCode key … use the free
  flint model": saved the key without echoing it, set SOPHIE_PROVIDER=opencode and
  SOPHIE_MODEL=flint-v1.1-free after reading the live Zen list, asked for /reload.
- The OpenCode CLI's stored Zen key is expired (HTTP 401 `api_key_expired`); keyless free use is
  rate-limited (429). A new key is needed before a live Zen chat test.

**Next**
- Let SOPHIE run `/` commands herself (`slash_command` tool): read-only ones at once, state-changing ones
  with approval, conversation-switching ones after her turn.

## 2026-12-24 — v0.17.1: projects and auto-save in the standalone Telegram bridge

**What changed**
- `python -m sophie_code.telegram --project NAME` works in a project (its folder unless `--cwd`, its
  skills and progress). Each turn records the conversation in project.json and, after the answer is sent,
  auto-saves progress like the TUI (`SOPHIE_PROJECT_AUTOSAVE`). `/remote` already got it through the TUI.

**Verified**
- `uv run pytest -q`: 165 passed; new: a bridge turn in a project is tracked and auto-saved, a bridge
  without a project writes nothing.

## 2026-12-24 — v0.17.0: numbered /project, /resume and /skills; delete by number; project auto-save

**What changed**
- `/project` with no argument always lists every project as a numbered table (the open one marked
  `◀ open`); `/project <n>` opens one, `/project delete <n|name>` deletes one. Deleting the open
  project now leaves it first instead of refusing. The open project's card moved to `/project status`.
- Numbers mean the rows the command last showed (`app.project_listing`), since the order is by
  `updated` and saves restamp it. All-digit project names are refused at create.
- `/resume` and `/skills` print numbered tables too; `/skills <n>` shows a skill by number, `/resume <n>`
  resumes the row shown.
- Auto-save (`projects/autosave.py`): after every turn in a project that did not call
  `project_progress`, the session model (thinking off) writes the progress entry (summary, done, next,
  notes, files changed). One auto entry per conversation, rewritten each turn while it is the latest entry.
  TUI (background worker, "✓ progress saved" line) and one-shot runs; `SOPHIE_PROJECT_AUTOSAVE=0` turns it
  off. Not wired into the Telegram bridge yet.

**Verified**
- `uv run pytest -q`: 163 passed; new tests: numbered list / open / delete by number with the order
  changed underneath, auto entry replacement per conversation, autosave skipped when the model saved,
  JSON and prose parsing, a TUI turn auto-saving, `/resume` and `/skills` numbering.
- Live on Qwen4: a turn where the model saved itself (auto-save skipped), then a turn told not to save:
  the auto entry carried the earlier next steps forward and recorded the rename.

**Next**
- ~~Auto-save in the Telegram bridge~~ done in v0.17.1.

## 2026-12-24 — v0.16.3: the viewer's Data tab handles every data source

**What changed**
- The SQLite tab is now **Data**: every registered dataset whatever its format (SQLite, Parquet file or
  year-partitioned folder, CSV; qlib folders excluded), workspace SQLite files, workspace Parquet folders
  listed once (a folder of 168 monthly chunks is one table), and SOPHIE's own databases.
- Parquet/CSV sources: schema (with the year partitions), row count from Parquet metadata, paged rows and
  read-only SQL through DuckDB, the source being one table named after the dataset. Each call gets a fresh
  DuckDB with external access off except that source's folder or file, configuration locked: reading other
  files (`read_text('.env')`), `COPY` and `ATTACH` fail. Same statement check, row caps and timeout as SQLite.
- `viewer_sql` takes any dataset (e.g. `spx_chain`) and says which table name to query; a path opened by hand
  that is also a dataset gets the dataset's name.

**Verified**
- `uv run pytest -q`: 158 passed; new viewer tests: a partitioned Parquet dataset and a CSV (schema, paging,
  queries, the sandbox refusing other files and COPY, qlib excluded), `viewer_sql` on a Parquet dataset, a
  Parquet folder listed once.
- Live on the real home: 14 sources; `spx_chain` (2.24 GB, 47,992,637 rows, 4,174 files): schema and count
  4.8 s, a GROUP BY over 2024-2026 2.6 s; screenshot checked in headless Chrome.
- The manual and this entry were left out of the release commit by a failed doc edit; added in the next one.

## 2026-12-24 — v0.16.2: SQLite/CSV -> Parquet converter, reviewed; year pruning

Storage convention: **SQLite for SOPHIE's own state** (threads, runs, sweeps), **ZSTD Parquet partitioned
by year, read through DuckDB, for market data**.

**What changed**
- `datasets.to_parquet` (first written by another worker; reviewed and rewritten), the CLI
  `python -m sophie_code.quant to-parquet <dataset> [--name N] [--out DIR] [--overwrite]`, and the agent's
  `quant_setup(task="to_parquet")` (asks first). Writes `<out>/year=YYYY/data.parquet`, registers the copy
  (default `<dataset>_pq`, under `SOPHIE_QUANT_DATA/parquet/`), never touches the source.
- Fixes from the review:
  - it ran `INSTALL sqlite`, a DuckDB extension download, so it failed offline: SQLite is now read with the
    stdlib a year at a time through the date index (bounded memory, nothing downloaded);
  - `--overwrite` ran `rmtree` on whatever `--out` named: only folders holding the converter's
    `_sophie_parquet.json` are ever replaced, and source/destination overlap is refused;
  - `SELECT *, YEAR(..) AS year` failed on sources with a `year` column (the unified archive has hive
    `year/month/day`): those columns are not copied, the folders supply `year`;
  - the copy lost its spot settings (`column`, `symbol`): the whole `spot` and mapping are kept;
  - registering could silently replace a dataset, the source's own name included: refused without
    `overwrite`, and never the source's name;
  - no atomicity or checks: written to a temporary folder, swapped in only when the row count matches;
    rows without a date are counted and reported, not dropped silently.
- `datasets.load` prunes `year=` folders by the requested dates (fewer files opened), on any
  hive-partitioned Parquet dataset; a partitioned source is converted one year folder at a time.

**Verified**
- `uv run pytest -q`: all pass; `test_quant_parquet.py` (3 tests): SQLite round trip offline with a `year`
  column and a dateless row, the overwrite guard leaves a foreign folder intact, name guards, a
  hive-partitioned source with a series spot.
- Real data: `spx_2021` (391 MB SQLite, 4,181,910 rows) -> 39.6 MB Parquet (9.9x smaller) in 21 s; loading a
  year of puts 5.7 s -> 1.1 s; the 2021 short put gives the same 33 trades and return from both.
  Year pruning on `spx_chain` (4,174 daily files): 6.0 s -> 4.6 s for the same 1,235,286 rows.

## 2026-12-24 — v0.16.1: parallel dataset and backtest calls no longer collide in DuckDB

- Two error reports from the live research session (`dataset_add` for cboe_put and bxm, and two
  `backtest` calls in one step): `ResourceInUseException: connection is busy with another call`.
  `datasets.py` used `duckdb.execute`, DuckDB's single module-wide connection; tools run in parallel
  threads, and DuckDB 2 refuses a second caller rather than waiting. Every DuckDB call now opens its own
  in-memory connection (`_duck()`); SQLite paths were already per call.
- Verified: a new test registers and loads six Parquet datasets from six threads; it fails with the
  reported exception on the old code (3 of 3 runs) and passes on the new; `uv run pytest -q` all pass.

## 2026-12-24 — v0.16.0: sophie-desk retired into SOPHIE projects

**What changed in SOPHIE**
- `SOPHIE_SKILL_DIRS`: extra skill folders read in place (here `~/.claude/skills`, so Claude Code's skills
  are SOPHIE's too), each mounted for the file tools at `/~skills/<n>/`; `skill.md` lowercase accepted.
- Quant datasets: a `series` role (one row per date, any columns) and `Dataset.spot` (an option chain
  without a price column takes `underlying_price` by date from a bars close or a series column).
- Options engine: `entry_filter` + `features` (a pandas expression over a series dataset), replacing the
  research repo's `entry_filter`. Engine version `/3`.
- Projects: the prompt now says do one step, save progress, stop and propose the next (a live session
  with auto-approve worked through its whole Next list).

**The migration (outside this repo)**
- Projects in `~/sophie-code-cache/projects/`: `spx-option-research` (sophie-option-research; skill
  research-discipline: rules, data, config -> spec mapping, verified facts), `spx-data-platform`
  (sophie-pipeline), `paper-library` (quant-wiki; skill paper-summary; the ~1,200-row candidates backlog).
  Each seeded with sophie-desk's history and its open work as Next.
- Datasets: `spx_chain` (the unified archive, 48M rows 2010-2026, spot from `spx_features:spx_close`),
  `spx_features` (D:/sophie-data/features, from the research repo's lab.features); the live session added
  `cboe_put` and `bxm` benchmarks.
- Papers: 40 notes became quant-wiki source pages (`wiki/options-vol/<slug>.md`, PDFs already in
  `raw/papers/option-writing/`), the review index a synthesis page, all cross-linked; wiki backup on D:.
- sophie-pipeline `8c15a24`: gdocs scripts and their private data -> `gdocs-library/`; `paper-index` retired.
- The supervisor's scheduled task was stopped; sophie-desk was backed up to
  `D:/sophie-data/backups/sophie-desk-*.tgz`.

**Verified**
- `uv run pytest -q`: 151 passed (new: series + spot join + entry filter end to end, extra skill dirs);
  ruff clean.
- Parity on the real archive, 2023 short put (mid, no early exits): identical to the research repo's runner
  trade for trade until mid-December, where the lab's data cut ends its last trade early and adds three
  artifact trades (run f71b6a6eed40); a year loads and runs in ~7 s.
- Live on Qwen4 in `spx-option-research`: ran both baselines 2016-2026 with oos_start 2023, registered the
  PUT/BXM benchmarks, swept managed exits, and re-ran the optuna04 top three on optopsy 2.4.2 (the 2.3
  results were flattered: CAGR 14-42% lower). Its "edge established" wording broke the research rule, so the
  skill now names the wording and the one-step rule.

## 2026-12-24 — v0.15.2: project review fixes; archive and delete

**Fixed (from a review)**
- `/project viewer` started the viewer without the wiki (no Wiki tab); it now goes through
  `open_project_viewer` (and opens even with `SOPHIE_PROJECT_VIEWER=0`, since it was asked for).
- `/project off` mid-turn printed "left project" although leaving was refused: `leave_project`
  returns a bool and the message only shows on success.
- The project card raced the new conversation's deferred log clear (could vanish or sit above the
  banner): `new_thread(then)` / `open_project(slug, then)` run it after the banner.
- Path traversal: every project path goes through `ProjectStore.dir()`, which accepts only a valid
  slug; `get("../x")` is None.
- `add_progress` stamps `updated` under the same lock as the append.
- `project_skill_save` says Created or Updated, and when a new default skill takes effect.
- Progress headings with `-` or `–`, or a date without a time, parse (hand edits are no longer
  skipped).

**Added**
- `/project archive [name]` (hidden from list and viewer; `/project list all`; opening unarchives)
  and `/project delete <name>` (moves the folder to `projects/.trash/`; refused for the open project).

**Verified**
- `uv run pytest -q`: 149 passed (new: archive / delete / list all, busy `/project off`, the card
  after the banner, path guards, hand-edited headings, skill-save messages, `/project viewer` keeps
  the wiki); ruff clean.

## 2026-12-24 — v0.15.1: opening a project opens its viewer page

- `/project <name>` and `sophie --project` open the project's page in the local viewer (started or
  reused); the URL is shown in the log. `SOPHIE_PROJECT_VIEWER=0` in `.env` turns it off.
- Tests: an autouse `no_browser` fixture records `webbrowser.open` so the suite never opens a
  window; new test for the page URL and the off switch.
- Verified: `uv run pytest -q` 146 passed; ruff clean.

## 2026-12-24 — v0.15.0: projects (`/project`)

**What changed**
- **`sophie_code/projects/`**: a project is `SOPHIE_HOME/projects/<slug>/` with `project.json`
  (name, folder, description, default skills, conversations), `PROGRESS.md` (the model's log) and
  `skills/`.
- **`/project`**: `<name>` opens or creates (in the current folder) and rebuilds SOPHIE for it, in
  its folder, with a new conversation and a card showing the last Next steps; `list`, `off`,
  `resume` (last conversation), `save` (asks SOPHIE to save progress), `viewer`. `sophie --project`.
- **The `project` plugin** (on while a project is open): a prompt section with the description,
  default skills (paths, read first), the latest progress in full and earlier headlines, and how to
  save progress; tools `project_progress`, `project_update`, `project_skill_save` (asks first). The
  project's skills folder is the first skill source.
- **Tracking**: every turn records its conversation in project.json (TUI and one-shot); backtests
  and sweeps are tagged with the project (`run_projects`, many-to-many); `runs` lists the project's
  own runs by default.
- **Viewer**: a Projects tab (progress log newest first, runs with sweep trials folded, conversations
  with titles); the Runs tab takes `?project=`.

**Verified**
- `uv run pytest -q`: 145 passed (7 new in `test_projects.py`), ruff clean.
- Live on Qwen4, isolated SOPHIE_HOME: a project whose progress said "backtest a 30-delta put with
  oos_start 2021-10-01". Session 1, prompt "continue": ran it (run tagged), saved progress with the
  run id and next steps (sweep exits). Session 2, "continue with the first next step": ran the
  exit_dte × take_profit sweep with oos_start, reported that the in-sample winner loses
  out-of-sample, saved progress; the conversation was recorded with its title. Viewer Projects tab
  checked in headless Chrome.

## 2026-12-25 — v0.28.7: SOPHIE locks sophie-factor-research 0.7.0

**What changed**
- `uv.lock`: sophie-factor-research 0.7.0 (NotebookLM explanations of a strategy; what a book bets on (style
  exposures); the selection's Deflated Sharpe; optimizer defaults; the factor-ls-protocol skill; one-command panel
  refresh). SOPHIE's wiki page `how-it-works/factor-research` describes them and the four strategies so far.

**Verified**
- The plugin's 28 tests and CI; SOPHIE ran ep-books end to end on it and her summary matched the record. Wiki lint
  clean; this suite green.

## 2026-12-25 — v0.28.6: `/viewer <tab>` opens a plugin's tab

**What changed**
- `/viewer factors` (or `options`, `papers`, a plugin tab's name or path) opens that tab; anything after the name is
  its query (`/viewer factors id=us-factor-ls/value-ep`). The usage message lists the installed plugin tabs. Found
  live: SOPHIE told the user to run `/viewer factors`, which printed the usage message.

**Verified**
- `tests/test_viewer.py` (a fake plugin tab opened by name with a query; the usage lists it); suite green.

## 2026-12-24 — docs: fundamentals and the first accepted factor strategy (sophie-factor-research 0.5.1)

**What changed** (docs only; the 0.5.1 lock went in with v0.28.5)
- SOPHIE's wiki page `how-it-works/factor-research`: the EDGAR pass and its checks, the fundamental factor report,
  and `value-ep`, accepted on its holdout but a survivorship-suspect size bet.

**Verified**
- SOPHIE ran value-ep end to end; her summary matched STRATEGY.md and the gate's OOS Sharpe equals the record's.
  Wiki lint clean.

## 2026-12-24 — v0.28.2: SOPHIE locks sophie-factor-research 0.5.0 (models, filters, optimizer, pass gate)

**What changed**
- `uv.lock`: sophie-factor-research 0.5.0 (plan step 5: filters, sector neutralization, ic_weighted and LightGBM
  walk-forward models, a cvxpy optimizer, the pass gate, walk-forward tuning of a factor strategy). SOPHIE's wiki page
  `how-it-works/factor-research` describes them and the second strategy (price-ml, rejected).

**Verified**
- The plugin's 23 offline tests; real-data runs of every new option; SOPHIE ran price-ml end to end and her summary
  matched the record. Wiki lint clean; this suite green.

## 2026-12-24 — docs: the factor research plugin's strategies and Factors tab (sophie-factor-research 0.4.0)

**What changed** (docs only)
- SOPHIE's wiki page `how-it-works/factor-research`: `factor_strategy` on the core study record, STRATEGY.md, the
  viewer's Factors tab (a strip of seven layers, a panel each, `?layer=` links), the first strategy SOPHIE ran end
  to end (rev-lowvol, rejected on its holdout).

**Verified**
- End to end through SOPHIE: create, in_sample with a factor report, one holdout, report; her summary matched the
  record. The Factors tab in headless Chrome on that strategy. Wiki lint clean.

## 2026-12-24 — v0.27.5: one study record for the research plugins (`quant/study.py`)

**What changed**
- `quant/study.py`: the study record sophie-option-research built (hypothesis and kill criteria written first,
  in-sample variants, optional walk-forward, one holdout scored once, a verdict) moves into the core, unchanged, so
  the factor plugin's strategies use the same lifecycle instead of a second copy. New: `Study.KIND` (each plugin's
  subclass stamps `kind` on its records; a record without one is an options study), `root(settings, fallback)`,
  `study_dirs(home, fallback, kind)` for each plugin's viewer tab, `ann_vol` as a kill metric.
- sophie-option-research switches to it (its `study.py` is a subclass with `KIND = "options"`).

**Verified**
- `tests/test_study.py` (refusals, the order of stages, the holdout once, kinds and listing by kind, the root);
  sophie-option-research's 18 tests pass on the core record.

## 2026-12-24 — v0.27.4: the factor research plugin installs with SOPHIE (the `factor` extra)

**What changed**
- `sophie-factor-research` is a git source in this lock, the `factor` extra (in `all`), like sophie-paper-research:
  every `uv sync --all-extras` installs it, so it no longer disappears after a sync. DESIGN 12c, MANUAL and SOPHIE's
  wiki page `extensions/factor-research` say so.
- DESIGN 12c also warns that a full `uv sync` removes hand-installed plugins (sophie-option-research today): whoever
  runs it reinstalls them. This sync removed it once; it was reinstalled at once.

**Verified**
- `uv lock` + `uv sync --all-extras`: sophie-factor-research 0.2.1 from GitHub; entry points `factor`, `papers`,
  `options`; engines options, options_roll, qlib, qlib_ls load with no errors. `uv run pytest -q` green.

## 2026-12-24 — v0.14.1: `/viewer off`

- `/viewer off` closes the viewer (`stop` and `close` still work); usage, help and the MANUAL say
  `off`. Before, `off` was read as a database path and only printed the usage line.
- Verified: `uv run pytest -q` (test_viewer covers off, then stop when nothing is running).

## 2026-12-24 — v0.14.0: sweeps, tearsheets and the unified viewer, reviewed

Sweeps, tearsheets and the unified viewer (Wiki + SQLite tabs, `viewer_sql` live pushes) were first
written by another worker; this release is that work after review, with the fixes below.

**What changed**
- **Sweeps** (`quant/sweep.py`, `sweep` tool, `python -m sophie_code.quant sweep`): Optuna over a
  grid, in `quant/sweeps.sqlite`.
  - Study identity = hash of spec, grid, oos_start, objective, engine version and data: a rerun
    resumes, a changed grid is a new study (before: a reused name mixed experiments and returned
    another grid's best params).
  - Lists are swept exhaustively with `GridSampler` (before: TPE repeated combinations, 6 trials
    for 4 combos, all counted in the DSR); ranges use seeded TPE.
  - Trials end the day before `oos_start` and are scored on equity before it and trades closed
    before it (before: trades entered in-sample but closed out-of-sample helped pick the winner).
  - Failed or zero-trade trials are recorded and skipped, never stop the sweep.
  - DSR uses the trials' own Sharpe dispersion (standard error when fewer than 3 trials) and
    distinct parameter sets for N; warnings for closed-trade equity, DSR < 0.95, no oos_start.
  - The winner runs once over the whole period with `oos_start` (one record with IS / OOS columns),
    replacing the separate split-day run. qlib (`native_split`) is refused.
- **Tearsheets** (`quant/tearsheet.py`, `runs(action="tearsheet")`, `/quant tearsheet <id>` opens
  the report): only metrics the run lacks (Sharpe and drawdown dropped); closed-trade equity
  warning; `up_days` / `flat_days` over all days instead of QuantStats' win days; `nan` shown as
  `-`; QuantStats / seaborn / matplotlib warnings silenced; old runs take their engine's basis.
  `/quant tearsheet` runs off the UI thread.
- **Unified viewer** (`extensions/viewer.py`, `/viewer`, replaces `/wiki viewer`): Wiki + SQLite
  tabs, plus after review:
  - **Runs tab**: stored runs (sweep trials hidden unless asked), SVG equity with the
    out-of-sample period shaded, whole / in-sample / out-of-sample metrics, warnings, trades, a
    link to the tearsheet; `/viewer runs [id]`.
  - Security: the SQL POST needs `application/json` and a same-origin `Origin` (a cross-site
    `text/plain` POST used to execute); non-finite values go out as strings (invalid JSON before).
  - `viewer_sql` accepts dataset names, uses `SOPHIE_WIKI_DIR` (a tool-started server had no Wiki
    tab, and `/viewer` then reused it), opens the browser on first use; a reused server adopts a
    wiki store it lacks.
  - Database list: your datasets and workspace files first, SOPHIE's own last (it used to open the
    chat history by default).
- Docs: DESIGN (tree, modules, quant section, safety, testing, 9 lessons), MANUAL (§7 commands, §11
  sweeps / tearsheets / runs, §13 viewer).

**Verified**
- `uv run pytest -q`: 138 passed; ruff clean. New: 6 sweep / tearsheet tests, 3 viewer tests
  (cross-site and non-finite, Runs tab, `viewer_sql`).
- Real sweep on `spx_2021` (exit_dte × take_profit × delta, Q4 out-of-sample): 8 of 8 combinations
  once each, DSR with trial dispersion, winner's run with IS / OOS columns and the closed-trade
  warning. Tearsheet on an options run: warning, 81% flat days, `tail_ratio` "-", no warnings
  printed.
- Viewer live on quant-wiki + the real home (headless Chrome screenshots): Runs tab chart, shading,
  metrics and trades; SQLite tab lists spx_2021 first; tearsheet route 200.

## 2026-12-24 — v0.13.1: quant review fixes; out-of-sample split; engine registry; design docs filled in

**What changed**
- **Design docs:** DESIGN §1 (what SOPHIE adds, goals), §2 (quant state and data locations, the
  status command), §3 (dependency rules for `quant/` and its workers), §6 (quant tests, live engine
  checks, pilot with datasets), §8 (safety rows for quant data, qlib code, misleading results);
  `config.py`'s home layout lists `quant/`.
- **Correctness (from a review):**
  - qlib: `region` (us / cn, with cn's 9.5% price limit) and `limit_threshold` params; the
    account default agrees between engine and worker (10M); LightGBM preset by universe size
    (qlib's CSI300 penalties below 200 instruments stop trees splitting); days with constant
    scores are counted (`ic_days`, `flat_score_days`) and warned about.
  - options: a `None` Sharpe from optopsy no longer raises; `entry_weekdays: []` is an error;
    option-type pushdown uses exact allowlists instead of guessing from names. (`load_end` was
    reviewed and kept: no trade outlives its contract, so end + max DTE + a week holds every exit;
    now commented.)
  - data: negative and inverted (bid > ask) quotes dropped; cached frames handed out as shallow
    copies (copy-on-write protects the cache); qlib folders fingerprinted by calendar, instrument
    lists and build record instead of every feature file.
  - metrics sort their input; the `runs` tool filters by dataset; the run store waits up to 30 s
    for a lock.
- **Generalisation:**
  - `oos_start` in the spec: in-sample / out-of-sample metrics side by side for every engine, flags
    on the out-of-sample part; qlib uses it as its test start; results without it say in-sample only.
  - `Engine.equity_basis` (daily / closed_trades) stored with each run; `runs compare` warns when
    bases or engines differ.
  - Engines are a registry (`@register`, `engines.BUILTIN`, entry point group
    `sophie_code.quant_engines`, `LOAD_ERRORS` in status).
  - `engines/isolated.py`: `IsolatedEngine`, the shared worker protocol (job.json, worker.log,
    WORKER_DONE, timeout, cleaned env); qlib is now a subclass.
  - qlib data: extra markets (symbol lists or point-in-time membership periods) and a benchmark
    from another bars dataset.

**Verified**
- `uv run pytest -q`: 125 passed (7 new: allowlist vs optopsy's strategies, empty weekdays and the
  OOS split, compare warnings, bad quotes and cache isolation, unsorted metrics, qlib markets /
  benchmark / fingerprint / region, the registry and the worker protocol with a real subprocess);
  ruff clean.
- Real data: the 2021 short put with `oos_start` 2021-10-01 → in-sample 31 trades, out-of-sample 16
  with its own small-sample and PSR warnings. qlib re-run with the small-universe preset: 17 s,
  0 flat-score days, rank IC 0.014, excess after cost −2.1%/yr.

## 2026-12-24 — v0.13.0: quant research (option backtests on SQLite, qlib)

**What changed**
- **`sophie_code/quant/`**, a built-in plugin, generic for quant work:
  - **Datasets by name** (`datasets`, `dataset_add`): SQLite, Parquet, CSV or a qlib folder, with a
    role (`option_chain`, `bars`, `qlib`, `table`) and a column mapping. SQLite reads use the date
    index; option chains push the DTE window and option type into the query.
  - **Specs, not code** (`backtest`, `backtest_guide`): engine + dataset + dates + params. The run
    id hashes the engine version, the data's fingerprint, the dates and the params, so a repeated
    spec comes from the store.
  - **One result shape for every engine**: daily equity (+ trades), then shared metrics (CAGR,
    Sharpe, PSR, drawdown, trade stats) and red flags; stored in `quant/runs.sqlite` +
    `runs/<id>/` (`runs` list / show / compare / delete; `/quant`).
  - **options engine**: optopsy 2.4.2 (40 strategies), with checks for its silent failures
    (stop_loss sign, unknown params, narrow delta bands), delta shorthand, entries limited to
    [start, end] with exits allowed after, and a weekday entry filter.
  - **qlib engine**: Microsoft qlib (Alpha158/360, LightGBM/ridge, TopkDropout vs a benchmark) run
    out of process in `quant/envs/qlib` (`quant_setup install_qlib`), on qlib bins SOPHIE writes
    itself from any bars dataset (`quant_setup build_qlib_data`, into `SOPHIE_QUANT_DATA`). Checks
    segment order (look-ahead), benchmark, market and topk; warns on survivors-only universes, a
    near-zero IC and negative excess return after costs.
  - CLI: `python -m sophie_code.quant` (status, datasets, add, guide, run, runs, show, compare,
    install-qlib, build-qlib).
- Settings `SOPHIE_QUANT_DATA`, `SOPHIE_QLIB_PYTHON`; the `quant` extra (optopsy, duckdb, pandas,
  pyarrow, pyyaml). `rich` is now 14.3 (optopsy needs <15, Textual >=14.2).

**Verified**
- `uv run pytest -q`: all pass, 9 new in `test_quant.py` (registry and pushdown on a synthetic
  SQLite chain, qlib bin layout incl. a Windows device-name symbol, spec ids, metrics, the options
  engine end to end with caching and compare, its refusals, qlib look-ahead checks, the worker's
  imports, tools and plugin).
- Real data, `D:\sophie-data\spx_options_2021.sqlite`: 30-delta short put, 45 DTE, exit 21 DTE,
  50% / 2x: 47 trades, 9.5 s (whole-chain load was 18 s); the rerun comes from the store.
- **Cross-check with sophie-option-research** (same chain, its optopsy 2.3.0): identical with
  `slippage: mid` and no early exits (33 trades, $52,941). Two real differences: 2.4.2 fills at half
  the spread by default, and **2.3.0 lets take_profit / stop_loss trades run past `exit_dte`** (17 of
  30), which flatters every managed-exit study run there (win rate 97% vs 79%).
- qlib end to end: 41 US large caps + SPY (yfinance, 2014–2025, `D:\sophie-data\bars`) → qlib bins
  → LightGBM Alpha158, train 2015–20 / valid 2021–22 / test 2023–25, top 10: 37 s; rank IC 0.014,
  excess after costs −2.7%/yr, with the survivors, noise and beta warnings.
- Live on Qwen4 (`scripts/dev/pilot.py`): asked for the short put with and without the stop, SOPHIE
  ran both specs through `backtest`, compared them, and reported the closed-trade and in-sample
  caveats.

**Next**
- Sweeps with in-sample / out-of-sample splits (`sweep(spec, grid, split)`), and a
  `quant-research` skill (discipline: walk-forward, PSR, no tuning on the test period).
- A `signal` engine for bars (rules on daily prices) and a `python` engine (a strategy file using
  the dataset and store API).
- Daily mark-to-market for option positions; a `/quant viewer` for equity curves.
- Fix or re-run sophie-option-research's managed-exit studies on optopsy ≥ 2.4.

## 2026-12-23 — v0.12.0: organised /help; wiki viewer reviewed and shipped

**What changed**
- **`/help`:**
  - Commands are grouped by purpose (Conversation, Modes & planning, Model & settings, Project &
    knowledge, Extensions, Session, Plugins), followed by Typing shortcuts and Keys.
  - `/help <command>` shows one command's usage, group and aliases, and suggests near matches for
    an unknown name.
  - `SlashCommand` gains `group` and `aliases`; every built-in and plugin command declares its
    group.
- **Wiki viewer** (`extensions/wiki_viewer.py`, `/wiki viewer`), shipped with review fixes:
  - **DNS rebinding guard:** only requests addressed to `127.0.0.1:<port>` / `localhost:<port>`
    are answered; anything else gets 403.
  - **Safe links:** only http(s) and mailto links become clickable. A `javascript:` link in a page
    (pages are partly model-written) would run script in the viewer.
  - **Local-first:** Google Fonts dropped in favour of system fonts. KaTeX is pinned with SRI
    hashes, so a changed CDN copy is refused and math falls back to code text.
  - An unused import fixed (CI lint).

**Verified**
- `uv run pytest -q`: 109 passed; `ruff --select F` clean. New tests: grouped help (order, sections,
  aliases once), `/help plan`, alias and near-match detail; viewer foreign Host → 403, no web fonts,
  two SRI hashes, the link allowlist present.
- Live on `F:\workspace\quant-wiki`:
  - meta: 284 pages in 198 ms; search "volatility risk premium" returned 50 hits in 106 ms (top
    `options-vol/volatility-risk-premium`)
  - a foreign Host got 403
  - a headless-Chrome screenshot of the home page looked right
- `/help` screenshot checked.

## 2026-12-23 — v0.12.0: `/wiki viewer` local web UI

**What changed**
- New `sophie_code/extensions/wiki_viewer.py`: zero-dependency read-only HTTP viewer bound to
  `127.0.0.1` (daemon thread, reused per wiki root) plus standalone CLI mode
  (`python -m sophie_code.extensions.wiki_viewer <wiki-dir> [--port N] [--no-open]`).
- Wired `/wiki viewer [port|stop]` (and alias `/wiki view`) into `sophie_code/extensions/wiki.py`.
- Features: Home dashboard (stats, clickable field cards, raw catalog shortcuts, recent log),
  dark/light theme (`t`), instant search (`/`), field & color-coded `type` pills, breadcrumbs +
  copy-wikilink toast, reading progress bar, Markdown callouts (`[!NOTE]`/`[!TIP]`/`[!WARNING]`/`[!CAUTION]`),
  clickable `[[field/slug|Title]]` wikilinks, KaTeX math (offline fallback), scroll-spy outline TOC,
  outbound/backlink/suggested link rails, `CATALOG.md` / `catalogs/*.md` browsing, `raw/` format
  filters, lint health, and log history.
- Path safety: read-only GET endpoints, strict traversal checks, and allowlisted root docs /
  `catalogs/*.md`.

**Verified**
- `uv run pytest -q`: **107 passed** (including new `tests/test_wiki_viewer.py` covering all endpoints,
  path safety, server reuse/stop, and the `/wiki viewer` command).
- Live smoke test against `F:\workspace\quant-wiki`: 284 pages, 1,131 raw files, all 9 docs/catalogs,
  `kelly` search (11 hits, top `factor-investing/kelly-criterion`), and lint (0 broken, 0 collisions).

## 2026-12-23 — v0.11.0: the "/" command menu

**What changed**
- Typing `/` opens a menu above the prompt with every command (with arguments and help), plugin
  commands and skills, as in Claude Code.
- It filters as you type: prefix matches first, then names containing the text, then help text.
- ↑ ↓ move; Tab completes; Enter runs, or completes when the command needs `<arguments>`.
- Esc closes it, and so does typing a space.
- The list scrolls; rows never wrap.

**Verified**
- `uv run pytest -q`: 104 passed. New `test_command_menu.py`: matching order; "/" lists everything
  including skills; "/pl" filters; a space closes; Esc closes and keeps the text; ↓ + Enter runs
  `/plugins`; Tab completes `/plan `; Enter on `/btw` completes instead of running.
- Screenshots checked: the full menu after "/", filtered after "/pl".

## 2026-12-23 — v0.10.0: Telegram bridge reviewed and shipped; 128k context

**What changed**
- Shipped the Telegram phone bridge (`sophie_code/telegram.py`) and `/remote` (`ui/remote.py`), with
  review fixes:
  - **Token redaction:** the bot token is part of the API URL and httpx errors quote it, so it
    could reach the console, the TUI and error reports. `TelegramAPI.call` now re-raises a
    `TelegramError` with the token replaced and the original exception detached.
  - **Private chats only:** `check_sender` lets the allowed user in only in a private chat. In a
    group, answers would be readable by everyone there. Group senders get no reply, not even the
    user-id hint.
  - **Auto mode** resumes approvals in a loop. It recursed once per approval and could hit Python's
    recursion limit on a long auto task.
  - **Failed turns** get a report and up to `MAX_RECOVERY` recovery turns, as in the TUI.
  - Two lint errors fixed.
- **Context window on this machine:** 128k. `C:\models\qwen4\start-qwen4.ps1` runs with
  `-c 131072`, and `SOPHIE_NUM_CTX=131072` is set in `.env`. Measured on the RTX 4070 Ti, warm
  (`--lazy-mode on` makes the first request after a restart slower):
  - 32k: prompt 721 tok/s, generation 53.1 tok/s
  - 128k: prompt 682 tok/s, generation 47.2 tok/s
  - a 60.7k-token prompt read at 656 tok/s (93 s); GPU memory unchanged at 11.3 GB (`--fit`)

**Verified**
- `uv run pytest -q`: 101 passed; `ruff --select F` clean. New tests: group chats never
  answered, the token never in errors, 30 auto-approvals under a recursion limit of 400.
- llama-server reports `n_ctx` 131072 per slot with vision on; `sophie --check` ok.
- Not yet live: the Telegram bridge with a real BotFather token.

## 2026-12-23 — v0.9.0: SOPHIE sets herself up; the wiki setting

**What changed**
- New `tools/config.py`:
  - `config_get` shows each setting's value, source and purpose. Keys are in full for local models,
    masked for hosted ones.
  - `config_set` edits `.env` in place.
  - `mcp_add_server` / `mcp_remove_server` edit `mcp.json` or `.mcp.json`, validated.
- The writes need approval (and are refused in plan mode); the approval box shows exactly what
  changes.
- `/reload` rebuilds the agent from the current settings without a restart.
- Why SOPHIE never called the wiki: `SOPHIE_WIKI_DIR` was unset and the Desktop shortcut starts in
  `F:\workspace`, which has no `wiki/`, so the wiki plugin loaded nothing. `SOPHIE_WIKI_DIR` is now set
  in the user's `.env` (284 pages, 11 tools).
- Found live: parallel `config_set` calls raced and wiped `.env`. The writes are now locked and
  atomic, with a regression test.

**Verified**
- `uv run pytest -q`: 92 passed. New `test_config_tools.py` covers in-place edits and quoting,
  sources and masking, bad names and configs, MCP add/remove, approval and plan refusal, `/reload`,
  and 24 parallel writes losing nothing.
- Live, Qwen4: asked to "use a 16384-token context window and my wiki at F:\workspace\quant-wiki".
  - It ran `config_get`, then two `config_set` calls in one step, both approved.
  - All 39 original `.env` lines survived.
  - `/reload` switched to a 16384 context and loaded the wiki plugin.

## 2026-12-23 — v0.8.1: copy and paste with the mouse

**What changed**
- Selecting text with the mouse anywhere on screen copies it when the button is released
  (`on_text_selected`); Ctrl+C on a selection copies too. Before, SOPHIE's priority Ctrl+C
  (interrupt) shadowed Textual's copy binding, so selections could not be copied.
- Right-click pastes the clipboard into the prompt. The app captures the mouse, so the terminal's
  own right-click paste never fired.
- `ui/clipboard.py`: OSC 52 plus `clip.exe` on Windows for copy; the Win32 API (`pbpaste`/`wl-paste`/
  `xclip` elsewhere) for paste.

**Verified**
- `uv run pytest -q`: 85 passed. New tests: Ctrl+C copies a prompt selection, a mouse selection is
  copied on release, right-click pastes with Windows line endings normalised. The clipboard read
  works on this machine.

## 2026-12-23 — Telegram phone bridge + `/remote` single-owner mode

**What changed**
- Added `/remote [on|off|status]` in `ui/remote.py` (`RemoteMixin`) so you can attach Telegram
  directly to a live SOPHIE TUI session (desktop and phone share the same agent, thread, mode,
  transcript, and inline approvals, with a `tg` badge in the status bar).
- Added a PID-checked `telegram.lock` (`acquire_lock` / `release_lock` / `lock_owner`) and
  `RemotePoller` in `sophie_code/telegram.py`, shared by both `/remote` and the standalone CLI
  bridge so **only 1 SOPHIE agent** can poll Telegram at a time (stale PIDs recover automatically).
- Added `sophie_code/telegram.py`: an optional zero-extra-dependency Telegram bridge using `httpx`
  long-polling against the Bot API. Shares `threads.sqlite` with the desktop TUI, renders approvals
  as inline `Approve` / `Reject` / `Auto` buttons, chunks long replies, supports `/new`, `/resume`,
  `/mode`, `/status`, and `/wiki [lint|search]`, and enforces a fail-closed
  `SOPHIE_TELEGRAM_USER_ID` allowlist.
- Added `TELEGRAM_BOT_TOKEN` and `SOPHIE_TELEGRAM_USER_ID` to `config.py`'s `ENV_TEMPLATE`.
- Added offline tests in `tests/test_telegram.py` (chunking, allowlist fail-closed, approval inline
  buttons, plan formatting).

**Verified**
- `uv run pytest -q tests/test_telegram.py tests/test_structure.py tests/test_wiki.py`: **14 passed in 1.79s**.

**Next**
- Live test with a BotFather token + user ID; optionally support Telegram photo/document uploads
  into `raw/` or `view_image`.

## 2026-12-23 — LLM Wiki built-in plugin + quant-wiki test copy

**What changed**
- **New built-in plugin `sophie_code/extensions/wiki.py`** (registered in `plugins.BUILTIN`,
  configured by `SOPHIE_WIKI_DIR` or auto-detected when `<cwd>/wiki/` exists with `index.md`,
  `raw/`, or `log.md`). Follows the LLM Wiki pattern (`raw/` immutable sources, `wiki/`
  agent-owned pages, `index.md` catalog, `log.md` append-only trail, `AGENTS.md` schema).
- **Read, search & link tools (no approval):** `wiki_index`, `wiki_search`, `wiki_search_sections`,
  `wiki_outline`, `wiki_read` (whole page or single section; includes backlinks/suggested links),
  `wiki_links` (outbound check, inbound backlinks, topic-based cross-link suggestions), `wiki_log`,
  `wiki_lint`.
- **Write tools (gated by `Plugin.ask_before`):** `wiki_write_page` (enforces YAML frontmatter,
  blocks path traversal and absolute paths outside `wiki/`, rebuilds `index.md`, appends to
  `log.md`, returns suggested cross-links), `wiki_rebuild_index`, `wiki_append_log`.
- **Slash command `/wiki`:** status, `lint`, `index`, `log`, `search <q>`, `links <path>`.
- **UI & config:** added `SOPHIE_WIKI_DIR` to `config.py`, `wiki_` spinner verbs to
  `ui/widgets.py`, and an optional `Plugin.status` hook in `extensions/plugins.py` so active wiki
  folders show in both the startup banner (`wiki <path> · N pages · F fields · R raw · SCHEMA ✓ · index ✓`)
  and the live status bar (`wiki <name> Np/Ff/Rr`, cached and invalidated on wiki writes).
- **Wiki vs. web routing:** `core/prompts.py`, `extensions/wiki.py`, and `quant-wiki/SCHEMA.md`
  now instruct SOPHIE to search the active wiki first for domain knowledge and only fall back to
  `web_search` for gaps, recent/live facts, external docs, or explicit web requests.
- **Test copy:** copied and reorganized 284 Sophie client wiki pages in `F:\workspace\quant-wiki`
  into the multi-field LLM Wiki layout (`core`, `factor-investing`, `options-vol`, `market-making`,
  `stat-arb`, `macro`, `equities-research`, `ai-ml`, `synthesis`) with `field:` and `type:`
  (`concept | strategy | method | source | synthesis`), backfilled `summary`/`topics` into
  frontmatter, added `raw/{papers,books,transcripts,notes}`, `SCHEMA.md` (canonical operating
  manual inside the wiki), `AGENTS.md`, `index.md`, and `log.md`. `extensions/wiki.py` now
  auto-detects `SCHEMA.md` and instructs SOPHIE to read `/SCHEMA.md` + `index.md` before adding,
  modifying, or restructuring pages.

**Verified**
- `uv run pytest -q tests/test_wiki.py tests/test_structure.py`: **10 passed in 1.46s**.
- `wiki_lint` on `F:\workspace\quant-wiki` (284 pages, 204,586 words, 8 populated fields):
  **0 category collisions**, **0 broken links**, **0 missing frontmatter**, **0 index drift**;
  frontmatter coverage `title=284/284`, `date=284/284`, `field=284/284`, `type=284/284`,
  `summary=284/284`, `topics=74/284`; 229 orphan pages remaining to cross-link.

**Next**
- Clean up the real `quant-wiki` findings (`form-13f` merge, missing frontmatter, backlink orphan
  pages) and test a live `raw/` paper ingest.

## 2026-12-23 — v0.8.0: multi-line prompt, context meter, CI

**What changed**
- **Multi-line prompt** (`ui/prompt.py`, a `TextArea`):
  - Enter sends; Shift+Enter, Ctrl+J or `\`+Enter add a line; pasted text keeps its lines.
  - The box grows to 12 lines.
  - Messages queued mid-turn come back to the prompt with their lines after Esc.
- **Context meter:** `ctx ██░░ 6.3k/32k 19%` in the status bar, green, then amber from 60%, red
  from 85% (where deepagents summarises). It comes from the latest model call's usage and the
  model's `max_input_tokens`.
- **CI:** GitHub Actions on Ubuntu and Windows (locked uv sync, ruff F, offline tests).

**Verified**
- `uv run pytest -q`: 76 passed. New: test_prompt (multi-line send, new-line keys), the context
  meter (colours, status bar).
- Live, Qwen4, screenshots checked:
  - a three-line message typed with Shift+Enter and Ctrl+J arrived intact, and both questions were
    answered
  - the meter read 6.3k/32k 19%, matching llama.cpp's usage

**Next**
- `preserve_thinking` pass-back for Qwen4, `/mcp reload`, MCP resources and prompts.

## 2026-12-23 — v0.7.1: second-pass review fixes

**What changed**
- `web_fetch` matches content types case-insensitively (`TEXT/HTML` is text).
- `McpHub.close()` is idempotent.
- The spinner tracks running tools by tool-call id, so parallel calls keep it on a tool that is
  still running.
- The `/resume` listing guards threads with no user message.
- Excel opens a workbook once for all sheets.
- `describe` notes when its timeout stopped it.
- The background helper is a plain `@guarded` method.
- The DESIGN line count (about 3,900) was already current.

**Verified**
- `uv run pytest -q`: 72 passed, no warnings; `ruff --select F` clean. New tests: upper-case
  content type, double `close()`, parallel tool calls.

## 2026-12-23 — v0.7.0: livelier loading, a better-shaped UI, review fixes

**What changed**
- **Startup splash:** SOPHIE opens at once; the agent is built behind an animated splash
  (shimmering logo, doodle, steps ticking off) instead of a blank terminal. Startup failures stay on
  screen with a report.
- **Spinner:** activity verbs per tool (Pondering, Running, Surfing, Querying…), a pencil doodle, the
  tool at work, token count, and a rotating tip line. The turn's clock and tokens carry across
  approvals.
- **Shape:** the prompt border follows the mode (ask amber, auto green, plan cyan); user messages
  have a left bar; the status bar has clear segments.
- **Review fixes** (from a review of v0.6.0, all checked against the code):
  - `web_search`/`web_fetch` raise transient failures, so retries finally fire; `web_fetch`
    streams with a 5 MB cap.
  - `/resume` listing locks the shared connection and runs off the UI thread.
  - Error reports carry milliseconds and never overwrite each other; `is_connection_error` is
    aligned with `TRANSIENT`.
  - The SQL scanner honours quoted strings; `describe` has the timeout watchdog.
  - MCP: old hubs stop their loop and thread, an `atexit` hook closes sessions, and long tool
    names get a hash suffix.
  - The splash reports with the `--cwd`, and fatal UI errors during startup are reported.
  - Queued messages return to the one-line prompt joined by spaces.
  - Thinking re-renders at most every 80 ms; Excel reads only the requested rows.
- **Structure:** `ui/app.py` split by job: `boot.py`, `talk.py`, `recovery.py` (mixins),
  `approvals.py`, `guard.py`; 919 → 715 lines. Stale `tui.py` references fixed.
- **Root cause of a startup crash:** `_on_ready` was run by Textual's Ready event, before the agent
  existed. The name guard now rejects `on_*`/`_on_*` helpers and checks mixins.

**Verified**
- `uv run pytest -q`: 70 passed, four runs in a row. New: test_look (spinner, doodle, splash,
  startup, startup failure), test_web (retries, 404, binary refusal), SQL quoting, MCP hub shutdown
  and long names.
- Live, Qwen4, screenshots checked:
  - the splash while the model came up
  - "Crunching… ∿~≈∿✎ · execute" with a tip during a 6 s command, in auto mode (green prompt)
  - the finished screen
- This turn also caught the spinner losing track of the tool after an auto-approval; fixed.

**Next**
- See v0.2.0's list: multi-line input (Shift+Enter), `preserve_thinking`, a context meter,
  `/mcp reload`, MCP resources and prompts, CI.

## 2026-12-23 — v0.6.0: talk while it works, MCP, SQLite, package layout

**What changed**
- **Mid-turn messages:** typing during a turn queues the message. `InboxMiddleware` delivers it
  before the model's next step (after tool results), and late ones start the next turn. Esc returns
  queued messages to the prompt.
- **`/btw <question>`:** a parallel side answer from the conversation, never saved to the thread.
- **MCP:**
  - external servers configured as in Claude Code (`mcp.json`, `.mcp.json`, `${VAR}`), stdio, http
    and sse
  - persistent sessions on a background loop; `mcp__server__tool` names
  - approval unless trusted; `/mcp`
  - a built-in plugin, via the new `BUILTIN` list and `Plugin.ask_before`
- **SQLite:**
  - `sql_query`, read-only by construction (mode=ro, query_only, one read statement, row cap,
    timeout)
  - `read_document` on SQLite files, with instant `MAX(rowid)` counts
  - databases can live on any drive
- **Package layout:** subpackages `core/`, `models/`, `tools/`, `extensions/`, `ui/`.
  - `models.py`, `tools.py` and `tui.py` are split by job.
  - All imports are absolute.
  - `SlashCommand` moved into `extensions`, so plugins never import the UI.
  - `tests/test_structure.py` enforces the rules (UI is a leaf, absolute imports, documented
    subpackages).
- **Fixes:**
  - stdio MCP servers failed under Textual (stderr had no fileno); their logs now go to `logs/`
  - MCP results were unwrapped wrongly (content_and_artifact)
  - transcripts dropped plan-mode text
  - one-shot runs printed each tool twice after an approval

**Verified**
- `uv run pytest -q`: 58 passed (new: test_midturn, test_sql, test_mcp, test_structure).
- Live, Qwen4:
  - **Mid-turn:** a message typed during an 8 s command was delivered mid-turn, and the answer
    covered both requests. `/btw` answered in parallel and nothing entered the thread (screenshot
    checked).
  - **SQLite:** 12 months of real SPX chains (4.18M rows, 0.39 GB) in `D:\sophie-data`. The schema
    summary took 0.00 s. A Q1-2021 delta −0.30…−0.20 put spread question matched the ground truth
    exactly (12,046 / 4.81, 11,321 / 4.38, 13,605 / 6.45), in 45 s.
  - **MCP:** the stdio fixture server was called from `.mcp.json` (add → 42, shout → SOPHIE!), with
    its log in `logs/mcp-echo.log`.
- sophie-pipeline's data plugin still loads against the new layout (3 subagents, no errors).

**Next**
- See v0.2.0's list. MCP resources and prompts (tools only today); `/mcp reload`.

## 2026-12-23 — v0.5.0: errors never crash SOPHIE; robustness review

**What changed**
- **Error reports:** every error writes `errors/<time>-<Type>.txt` (metadata plus full traceback)
  and opens it, rate-limited; `SOPHIE_OPEN_ERRORS=0` only saves.
- **Recovery layers** (DESIGN §4):
  - LangChain's own ModelRetry, ToolError and ToolRetry middleware, wired to reports, in the order
    the deepagents docs prescribe. They replace a custom wrapper whose name clashed with theirs.
  - A turn-level recovery: report, restart the server if it is down, then a recovery turn, at most
    2 in a row.
  - `@guarded` UI entry points and `exit_on_error=False` workers.
  - Reports for startup failures.
- **Review fixes:**
  - `/clear`, `/resume` and `/model` are refused mid-turn.
  - `!cmd` runs off the UI thread.
  - Esc rejects a pending approval.
  - The recovery budget resets on each user message.
  - The TUI opens even when the model server is down.
  - The startup handler falls back to a printed traceback if the report fails.
  - One home-folder function, no longer duplicated in agent.py.
  - Parquet and CSV are read in windows (metadata row counts, row-group skipping), never whole.
- **Root cause of a hang:**
  - The TUI's `_context` helper shadowed Textual's `MessagePump._context`, which froze startup.
  - A new test fails on any App attribute that clashes with Textual's.
  - Swallowing errors in `_handle_exception` also hangs, so that hook only reports and exits.

**Verified**
- `uv run pytest -q`: 39 passed. New tests cover:
  - a raising tool, a failed turn that recovers, a raising command, a startup failure
  - a transient retry, connection-error detection
  - Parquet windows across row groups
  - the Textual-name guard (it caught `_context` when reintroduced)
  - mid-turn switching refused
- Parquet on real data (spx_eod_202112, 419k rows) and on a synthetic 5M-row file: offset 4.2M in
  0.34 s at +76 MB; the last row and out-of-range offsets are right.
- Live, Qwen4: llama-server was killed mid-session.
  - The turn failed with `OpenAIConnectionError` and a report was written: server unreachable,
    full cause chain.
  - SOPHIE restarted the server with `SOPHIE_SERVER_CMD`, then ran a recovery turn.
  - The model fixed the bug and verified it; the app stayed open (screenshot checked).

**Next**
- See v0.2.0's list.

## 2026-12-23 — v0.4.0: conversation titles

**What changed**
- SOPHIE summarises each conversation into a short title (titles.py), as Claude Code does.
  - It is written after the first turn and refreshed every 4 turns, in a background worker, by the
    session model with thinking off.
  - Titles are stored in a `sophie_titles` table in threads.sqlite.
- Titles show in `/resume`, the status bar, the terminal window title and the "resumed …" line.
- `/rename <title>` sets a manual title, which auto-titling never overwrites; `/rename` alone
  summarises now. One-shot runs (`-n`) get titles too.

**Verified**
- `uv run pytest -q`: 29 passed. New tests cover when a title is due, manual titles sticking,
  cleanup, and the TUI titling after turn one, including the window title.
- Live, Qwen4: after a one-turn bug fix the title "Fix median bug for even-length lists in
  stats.py" arrived 1.2 s after the turn. It showed in the status bar, the window title and
  `/resume` (screenshot checked).

**Next**
- See v0.2.0's list.

## 2026-12-23 — v0.3.0: documents, data files and vision

**What changed**
- New `read_document` tool (documents.py, a reader registry).
  - Formats: PDF by page, Word, PowerPoint, Excel by sheet, CSV/TSV, Parquet, JSON, notebooks.
  - Tables come back as shape, columns, types and a window of rows, so big files never flood the
    context.
  - Libraries are in the new `docs` extra (included in `all`).
- New `view_image` tool: asks the session model about a picture and returns its answer as text.
- Vision for the local model: downloaded Qwen4's `mmproj-F16.gguf` (0.9 GB) to `C:\models\qwen4`.
  The user's `start-qwen4.ps1` passes `--mmproj` when that file exists (backup at
  `start-qwen4.ps1.bak`). `scripts/llama-qwen4.*` take `SOPHIE_MMPROJ`.
- `@file` attachments: documents attach their extracted text; images point the model to `view_image`.
- Read-only tools accept absolute paths outside the workspace.

**Verified**
- `uv run pytest -q`: 26 passed, including a test per format and `view_image`'s message shape.
- llama-server `/props` reports `vision: true` after the restart.
- Live, Qwen4 one-shot over a bar chart, a Parquet file and a 2-page PDF, all three correct in
  40 s:
  - busiest weekday and its count, with every bar read right
  - row count and max close, matching the generated data
  - the page-2 sentence, quoted exactly

**Next**
- See v0.2.0's list. Also: OCR for scanned PDFs (render pages and use `view_image`), and images inside
  PDFs and Word files.

## 2026-12-23 — v0.2.0: plan mode, skills, resume, home folder, uv, desktop shortcut

**What changed**
- **Plan mode** (`/plan [task]`, Shift+Tab: ask → auto → plan).
  - Research is read-only: edits are refused automatically, and shell commands ask each time.
  - SOPHIE ends planning with `exit_plan_mode(plan)`. Approving switches to ask (`y`) or auto
    (`a`); the plan is saved to `plans/`.
  - `a` on any other approval in plan mode never leaves plan mode.
- **Skills:** `/skills` lists them, `/skills <name>` shows one, `/<skill-name> [args]` runs one.
  Sources: personal, then `.agents/skills`, then `.claude/skills`.
- **Resume:** `/threads` is now `/resume` (the old name stays as an alias). New `sophie -c` and
  `sophie --resume ID`.
- **Keys:** Ctrl+C interrupts (or clears the prompt when idle) and never quits; Ctrl+D quits.
- **Thinking:** shown in full by default; fold with a click or Ctrl+R.
- **Home folder:** `~/sophie-code-cache` holds `.env` (every setting with its default, plus keys
  and the server command), `threads.sqlite`, `plans/`, `AGENTS.md`, `skills/`. Precedence is
  flag > environment > `.env` > default. A legacy `~/.sophie` is moved in.
- **uv:** `uv.lock` and `.python-version` are committed. The `sophie` launcher runs
  `uv run --project <repo>` in the repo's own `.venv`, re-synced on each launch. Installers:
  `scripts/install-windows.ps1` (launcher plus a Desktop shortcut with icon, in Windows Terminal)
  and `scripts/install.sh`.
- **Docs:**
  - DESIGN.md is rewritten as a developer guide with recipes, testing, lessons learned and the
    definition of done.
  - New `sophie-code-dev` skill points at it.
  - `scripts/dev/pilot.py` added for live TUI checks.
- **Fixes:**
  - `MODES` clashed with Textual's `App.MODES`.
  - `DuplicateIds` on `/clear` and `/resume` (deferred `remove_children`).
  - Timers crashed during shutdown.
  - `/skills <name>` mangled the frontmatter.
  - `.env` quoting broke Windows paths.

- The launcher runs `python -m sophie_code`, not the `sophie.exe` wrapper. An open SOPHIE window held
  the exe and blocked uv from re-syncing the package; now updates install while SOPHIE is open.

**Verified**
- With SOPHIE open from the Desktop shortcut, `uv sync --reinstall-package sophie-code` succeeds.
- `uv run pytest -q`: 19 passed, and 25 back-to-back full runs passed after the flake fix. New
  tests cover plan mode end to end, Shift+Tab cycling, Ctrl+C/Ctrl+D, resume, skills discovery and
  `.env` precedence.
- Live, Qwen4:
  - Thinking blocks stay open (3 of 3 expanded).
  - `/skills`, `/skills greet` and `/greet Sophie` work; the model followed the skill.
  - `/plan` fixed two bugs: research, then a full plan in the approval box with stats.py untouched,
    then approve, edits, and 7 new tests passing.
- The launcher (`uv run` from any folder keeps that folder as the workspace; `--check` ok in 4 s)
  and the Desktop shortcut (launches SOPHIE from the repo `.venv` in `F:\workspace`).

**Next**
- Multi-line prompt input (Shift+Enter).
- Pass Qwen4's thinking back between turns (`preserve_thinking`).
- A context meter in the status bar.
- MCP tools as a built-in plugin.
- CI on GitHub Actions.

## 2026-12-23 — v0.1.0: standalone repo

**What changed**
- Split out of `sophie-pipeline/sophie_agent/deep/` into its own repo and package, `sophie-code`,
  with the `sophie` command. The Sophie data agents became a plugin that stays in sophie-pipeline
  (`sophie_agent/deep/plugin.py`, launched with `sophie-data`).
- Restructured into single-job modules with registries: providers, search backends, slash commands,
  plugins (entry point `sophie_code.plugins`).
- New: the model's thinking streams in its own colour and folds to "∴ Thought for Ns" (Ctrl+R).
- New: a Claude Code-style "✻ Doodling…" spinner with elapsed time and tokens.
- New: `web_search` (DuckDuckGo with no key; Tavily or Brave with a key) and `web_fetch`.
- New: `/init`, `/think`, `/plugins`; `--check`; server autostart (`SOPHIE_SERVER_CMD`).
- New providers: `llamacpp` (default, keeps `reasoning_content`, sends Qwen sampling presets) and
  `deepseek`.
- Docs: README, MANUAL, DESIGN, this log, AGENTS.md.

**Verified**
- `pytest`: 12 offline tests drive the real deepagents graph with a scripted model. They cover
  approval reject/approve, as_of and plugin shell-off, plugin loading, provider registry, reasoning
  extraction and help.
- Live, Qwen4-35B-A3B UD-IQ3_S on llama.cpp b13597 (RTX 4070 Ti 12 GB):
  - `--check` ok.
  - One-shot bug fix (edit, then run pytest, 1 passed) in 23 s.
  - Web question answered from search plus fetch.
  - Headless TUI run with thinking blocks, approvals and the spinner, checked in screenshots.
- Live, DeepSeek (`deepseek-chat`, `deepseek-reasoner`): `--check` ok; the one-shot bug fix passed.
- Live, `sophie-data` (pipeline plugin on Qwen4): a wiki question was delegated to `sophie-core`
  and answered from real pages.
- Server autostart: with the server stopped, `sophie --check` started it and passed in 17 s.

**Next**
- Pass thinking back to Qwen4 between turns (`preserve_thinking`). ChatOpenAI does not send
  `reasoning_content` back today.
- Context meter in the status bar (tokens used / `num_ctx`).
- MCP tools through `langchain-mcp-adapters`, as a built-in plugin.
- Tests for the TUI through Textual's pilot, and CI on GitHub Actions.
