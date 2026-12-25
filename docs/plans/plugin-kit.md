# Plan: a plugin kit for the research plugins (review of 2026-12-24)

Status: proposed 2026-12-24 (review across sophie-code 0.27.5, sophie-paper-research 0.2.2,
sophie-factor-research 0.2.1, sophie-option-research 0.1.1, sophie-pipeline's data plugin). Step 0 (the study
record) is done: `quant/study.py`, v0.27.5. Step 1 (the core kit) is done: v0.28.0, `PLUGIN_API` 1. Step 2: papers 0.3.0, options 0.2.0 and factor 0.4.0 are on it. Step 3 (the options extra, plugin suites in CI) is v0.28.1. Read DESIGN.md §0 first.

## Verdict: a kit in the core, not a template repo

Three research plugins now exist, and each one rebuilt the same pieces. A cookiecutter-style template would
copy those pieces into a fourth repo, so the next fix would need four commits. The core should instead own
the shared pieces as a small, stable **plugin kit**, the way it already owns `Plugin`, `ViewerTab`, `Engine`,
`IsolatedEngine` and now `Study`. A new plugin is then mostly domain code. The only template is a skeleton
page, `how-to-develop/research-plugins` in SOPHIE's wiki, with the files every plugin repo has: pyproject
entry points, AGENTS.md, docs/PLAN.md, docs/PROGRESS.md, `plugin.py` with `load(ctx)` and `PROMPT`, tests with
`isolated_environ`.

## What is duplicated today (and where the shared piece goes)

| Piece | Copies today | Into the core as |
|---|---|---|
| Study record (stages, kill criteria, holdout once) | options' `study.py`; factor plan step 4 planned its own `strategy.py` | **done**: `quant/study.py` (`Study.KIND`, `root`, `study_dirs`) |
| Walk-forward on core sweeps (windows, stitched OOS, stability) | options `validate.walk_forward`; factor plan step 5 needs one too | `quant/walkforward.py`; `Study.run_walk_forward` calls it by default |
| `entry_filter` + `features` (a pandas expression over a series dataset) | core `options` engine `_filter_dates` and `check`; options plugin `roll._entries`, with a weaker check | `quant/engines/options.py:filter_dates(home, features, expr, start, end)` plus `check_filter(...)`, used by both engines |
| "Is the quant extra here?" guard (`import duckdb` in `load`) | factor, options | `extensions.plugins.needs(*modules) -> bool` |
| Numbered-list slash command (`listed_item`, `numbered`, `show_list`, `pick_command`) | papers `/papers`, options `/options` | `ui`-free helper `extensions.plugins.ListCommand` (rows, card, hint) |
| Viewer tab header and nav (brand, tabs, read-only pill, theme button, `__HAS_WIKI__`/`__HAS_RUNS__`) | Papers and Options tabs, each hard-coding the nav | `tab_html(title, body, active=path)` writes the header; the tab sends only `<main>` |
| Markdown renderer in the page script | Wiki tab, Projects tab, Papers tab, Options tab (four copies) | one `md()` in `viewer.COMMON_JS`; run ids link to the Runs tab |
| Stage strip (proposed › in_sample › …) | Papers and Options tabs | `COMMON_JS` `stageStrip(stages, current)` |
| Atomic write (temp file + `os.replace`) | 7 copies across the repos | `core/files.py:atomic_write(path, text|bytes)` |
| "Is this data current?" status file | core `Dataset.status` reads it; pipeline `sync_status.json`, factor `manifest.json` write it | already one convention; document the JSON shape (`ok`, `summary`, `synced_at`) as the contract |
| Version guards (`hasattr(wiki, "OWNED_PAGES")`) | papers | `sophie_code.PLUGIN_API` (an int); a plugin states the lowest one it needs, and `load` refuses older SOPHIEs with a clear message |

## Fixes found in the review

1. **options_roll `check` misses what the core engine checks**: a bad `entry_filter` expression or a
   non-series `features` dataset passes the check and fails mid-run. Fixed by the shared `check_filter`
   (above). Bump `options_roll/1` → `/2` only if results change (they should not).
2. **STRATEGY.md is not in the NotebookLM bundle.** The factor plan (§4) and the option plan both expect
   `/project bundle` to include every study record; `projects/bundle.py` reads only skills, progress and runs.
   Add the project's `strategies/*/STRATEGY.md` to `build_bundle`, and count them in `bundle_status`'s staleness.
3. **`option_study(walk_forward)` ignores `objective` and tunes only the first variant.** Pass the objective
   through, and say in the tool's docstring which variant is tuned (or take `variant=`).
4. **`STRATEGY.md` is written non-atomically** in the options plugin (`tools.write_record`), though
   `strategy.json` is. Use `atomic_write`.
5. **sophie-option-research is installed by hand**, so a full `uv sync` in sophie-code removes it; its own
   pyproject already says "installs it as its `options` extra". Make it a git-source extra like `papers` and
   `factor` (`options = ["sophie-option-research"]`, in `all`). Then all three research plugins install the same
   way, and DESIGN 12c needs only one install path.
6. **Plugin dev environments test against SOPHIE's GitHub HEAD, unpinned.** A core change that a plugin needs
   must be pushed before the plugin's own `uv run pytest` sees it, and a core change can break a plugin
   unnoticed. Pin a minimum (`sophie-code>=0.27.5`) and add a CI job in sophie-code that installs
   `--all-extras` and runs each plugin's suite (each repo's tests already run offline).
7. **Entry-point names do not match plugin names** (`options` → `option-research`, `factor` →
   `factor-research`, `papers` → `papers`). `/plugins` shows one and pyproject the other. Use one name each.
8. **The options tool's "chain needs attention" next step** says "sophie-pipeline spx_chain_sync; tell the
   user". In a normal `sophie` window that tool does not exist (it is only in `sophie-data`), but the scheduled
   task `sophie-spx-chain-sync` keeps the archive current. Say that instead.

## sophie-pipeline

- Its data plugin (`sophie_agent/deep/plugin.py`, launched by `sophie-data`) loads only in the pipeline's
  own env (numpy 1.x; polygon caps `certifi`, which keeps `deepagents` below the release needing `certifi>=2026.10`), with
  sophie-code as a path dependency. The research plugins live in sophie-code's env, so the two envs do not meet.
  That split is deliberate. Keep it.
- **Poetry → uv: done** (sophie-pipeline 880b419). `pyproject` [project] + `uv.lock` + `.venv`; the deepagents pin is
  gone (uv resolves 0.7.32 under polygon's certifi cap); the scheduled tasks run `.venv\Scripts\python.exe`, the
  upload runner its steps with `sys.executable`; the same tests pass in both envs and each job's command was
  dry-run. The Poetry env is left in place (unused) for a rollback.
- **Next: the pipeline as a plugin SOPHIE can control** (the user's ask): sophie-pipeline
  `docs/plans/sophie-plugin.md`.
- Nothing in the pipeline duplicates the research plugins. The equity panel already moved to
  sophie-factor-research, and `spx_chain_sync` writes the status file that the core reads.

## Order

1. Core kit, one version: `atomic_write`, `needs`, `ListCommand`, `filter_dates` / `check_filter`,
   `walkforward.py`, viewer `tab_html(active=)` + `md()` / `stageStrip()` in `COMMON_JS`, `PLUGIN_API`, the bundle
   reading study records. Offline tests for each; the viewer tabs checked in headless Chrome.
2. Each plugin moves onto it (one version each), deleting its copies; the options plugin becomes an extra.
3. CI: plugin suites in sophie-code's workflow.
4. The pipeline's uv switch, as above.
