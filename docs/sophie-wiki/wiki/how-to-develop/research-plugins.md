---
path: how-to-develop/research-plugins
title: "Research plugins: the repos, what the core gives them, how to build one"
field: how-to-develop
type: workflow
date: 2026-12-24
summary: "The three research plugin repos (papers, factor, options): how each is installed and found, what SOPHIE's core gives a plugin (the kit), the skeleton every plugin repo has, how to develop and test one, and the duplication still to move into the core."
topics: ["research plugins", "plugin repo", "plugin kit", "template", "entry points", "sophie-paper-research", "sophie-factor-research", "sophie-option-research", "Study", "ViewerTab", "IsolatedEngine", "uv extra"]
related: [how-to-develop/plugins, how-to-develop/quant-internals, how-to-develop/sophie-data-plugin, how-it-works/paper-research, how-it-works/factor-research, how-it-works/option-research]
---

## Overview
A domain big enough to have its own plan lives in **its own repo**, as a Python package that SOPHIE finds
through entry points (DESIGN.md rule 12c). Three exist so far. Each one imports SOPHIE's modules but does not
depend on the `sophie-code` package: that would be a cycle, so SOPHIE is in the plugin's dev group instead.
What a plugin needs from the core is generic and lives in the core (the kit below). The plugin holds only its
own domain.

## The three repos
| Repo (F:\workspace\…, github.com/haotianwudev/…) | Package | Installed | Entry points | User page |
|---|---|---|---|---|
| sophie-paper-research | `sophie_paper_research` | `papers` extra (git source in sophie-code's lock) | plugin `papers`, viewer tab Papers; script `sophie-papers` | [[how-it-works/paper-research|Paper research]] |
| sophie-factor-research | `sophie_factor_research` | `factor` extra (git source) | plugin `factor`, engine `qlib_ls` | [[how-it-works/factor-research|Factor research]] |
| sophie-option-research | `sophie_option_research` | `options` extra (git source) | plugin `options`, engine `options_roll`, viewer tab Options | [[how-it-works/option-research|Option research]] |

The entry point groups are `sophie_code.plugins` (`load(ctx) -> Plugin | None`: tools, prompt section,
commands), `sophie_code.quant_engines` (an `Engine` class) and `sophie_code.viewer_tabs` (a function returning a
`ViewerTab`). The pipeline's data plugin is different: it runs in the pipeline's own environment
([[how-to-develop/sophie-data-plugin|the Sophie data plugin]]). Built on the same kit but not a research plugin:
[[how-to-develop/pipeline-plugin|the pipeline plugin]] (sophie-pipeline `plugin/`, the `pipeline` extra).

## What the core gives a plugin (the kit)
| Need | Use |
|---|---|
| tools, prompt, commands, approvals | `extensions.plugins`: `Plugin`, `PluginContext` (settings, the session's `llm`, cwd), `SlashCommand`; `ask_before` for tools that change things |
| to load only where it works | `require_api(1, "<plugin>")` (refuses an older SOPHIE with a clear message; `PLUGIN_API` is the kit's version) and `needs("duckdb", …)` (return None when an optional module is missing) |
| a numbered list command | `extensions.plugins.list_command(name, usage, help, rows=, card=, hint=, actions=)`: the list, a card per number, bare numbers after the list, `all`, words like `status` |
| a viewer tab | `extensions.viewer`: `ViewerTab(..., shared_header=True)` (a tab that fails to load is listed in `TAB_ERRORS`, shown by `/viewer` and on the viewer's console) (send only the content; the viewer writes the shared header with the tab marked), `COMMON_JS` (`__COMMON_JS__`): `esc`, `mdRender(text, {wikilink})` (headings, bullets, tables, bold, code, links; a 12-hex run id links to the Runs tab), `stageStrip(stages, current)`; the shared stylesheet classes (`.btn`, `.card`, `.kpi`, `.pill`) |
| files no reader sees half of | `core/files.py:atomic_write(path, text or bytes)` |
| data | `quant.datasets` (register, `get`, `load` with pushdown); a sync job's status file read through `Dataset.status` (`ok`, `summary`, `synced_at`) |
| backtests | `quant.runner.run_spec` (the one way to run), `quant.store.RunStore`, `quant.sweep.run_sweep`, `quant.walkforward.walk_forward` (rolling windows on sweeps; stitched out-of-sample trades and daily returns, so engines without trades get one too); an engine is an `Engine` or, for another Python environment, an `IsolatedEngine` with a worker that imports nothing from `sophie_code` |
| option entry filters | `quant.engines.options.filter_dates(home, features, expr, start, end)` and `check_filter(home, params, start, end)` (add its errors in your engine's `check`) |
| a research question with a holdout | `quant.study.Study` (v0.27.5): hypothesis and kill criteria first, in-sample variants, optional walk-forward (`run_walk_forward(walk, train, test, variant=)`), ONE holdout, a verdict. `/project bundle` puts every `strategies/*/STRATEGY.md` in the NotebookLM bundle. A plugin subclasses it with `KIND` and renders its own `STRATEGY.md`; `root(settings, fallback)` and `study_dirs(home, fallback, kind)` find the records |
| state on wiki pages | flat `<plugin>_*` frontmatter keys, kept by `WikiStore.write_page`; claim the prefix in `wiki.OWNED_PAGES` so `wiki_write_page` refuses those pages |
| a home for files | `QuantHome.from_settings(ctx.settings)` (`data_dir` = SOPHIE_QUANT_DATA), or `settings.home / <plugin>` |

## The skeleton every plugin repo has (the template)
- `pyproject.toml`: the package, its own dependencies only, the entry points, a `dev` dependency group with
  `sophie-code[...]` from GitHub (`[tool.uv.sources]`) and pytest.
- `<package>/plugin.py`: `PROMPT` (short: the order of the work, the rules; rare detail goes in the tools'
  guide text) and `load(ctx)`. It returns None when what it needs is missing (the quant extra, a wiki).
- `<package>/tools.py`: `make_tools(...)`. Each docstring says when to use the tool, and each reply ends with
  `Next: …`.
- `tests/`: offline and machine-independent. Synthetic data, no network, no real SOPHIE_HOME. Reuse the
  patterns in sophie-code's `tests/conftest.py`.
- `AGENTS.md` (DESIGN §0 applies here too; generic pieces go to the core), `docs/PLAN.md`,
  `docs/PROGRESS.md` (dated, newest first), `README.md`.
- In sophie-code: a page in `how-it-works/` for users and a row in the table above.

## Developing one
1. Change the plugin in its repo. Test with SOPHIE's environment
   (`F:\workspace\sophie-code\.venv\Scripts\python.exe -m pytest -q` from the repo) or its own (`uv run pytest`,
   which installs SOPHIE from GitHub, so a core change must be pushed first).
2. Commit and push the plugin, then run `uv lock --upgrade-package <name>` in sophie-code and commit `uv.lock`.
   While you develop it editable (`uv pip install -e <repo> --python .venv`), `uv run` and `uv sync` put the
   locked release back: run tests with `.venv`'s python and reinstall after a sync.
3. sophie-code's CI (`plugins` job) runs every plugin's suite, from its main branch, against each core commit.
4. A piece another plugin could use goes into the core as a generic extension point, with its own version
   bump and tests, before the plugin uses it.
5. Update the plugin's `how-it-works/` page when the change makes it wrong.

## The kit and what is left
The review of 2026-12-24 (`docs/plans/plugin-kit.md`) found the plugins copying the same pieces; v0.28.0 put
each in the core (the table above, `PLUGIN_API` 1). Each plugin then moves onto it and deletes its copy. The
Wiki tab keeps its own Markdown renderer, because it renders maths and wiki links of its own.

## Related
- [[how-to-develop/plugins|Plugins and extension points]]
- [[how-to-develop/quant-internals|Quant internals]]
- [[how-to-develop/sophie-data-plugin|The Sophie data plugin (sophie-pipeline)]]
- [[how-it-works/paper-research|Paper research]]
- [[how-it-works/factor-research|Factor research]]
- [[how-it-works/option-research|Option research]]
