# Wiki Index

_34 pages across 2 categories · updated 2026-12-25_

## how-it-works (20)

- [[how-it-works/turn-lifecycle|A turn, start to finish (and when it fails)]] — How a typed message becomes a model turn, how approvals and modes apply, and how errors are handled.
- [[how-it-works/choosing-a-model|Choosing a model (/model)]] — The short numbered /model list: which models it shows, where they come from, and how to switch or make one the default.
- [[how-it-works/commands-and-notes|Commands, numbered picks and notes to the model]] — Slash commands, numbered lists you pick from by typing a number, and how commands tell SOPHIE what happened.
- [[how-it-works/factor-research|Factor research (sophie-factor-research)]] — The factor long/short research plugin, a standalone repo: the equity panel, the qlib_ls engine, factor reports, strategies with STRATEGY.md and the Factors tab, first findings and what is still to build.
- [[how-it-works/overview|How SOPHIE works: overview]] — What SOPHIE is and does, and the page that explains each part: turns and modes, commands, models, projects, the viewer, quant research, the wikis, NotebookLM, Telegram and the research plugins.
- [[how-it-works/providers-and-windows|Model providers and context windows]] — The providers SOPHIE can use (local llama.cpp, Gemini, DeepSeek, OpenCode Zen, others) and how each model's context window is known.
- [[how-it-works/notebooklm|NotebookLM tools]] — The built-in NotebookLM plugin: list, use and create notebooks, add sources, ask grounded questions, generate artifacts.
- [[how-it-works/option-research|Option research (sophie-option-research)]] — The SPX option research plugin: studies (hypothesis and kill criteria first, in-sample, walk-forward, one holdout), the daily-marked roll engine, option metrics, the Options tab, first findings.
- [[how-it-works/paper-research|Paper research (sophie-paper-research)]] — The paper research plugin: papers as wiki pages with paper_* state, a SQLite history and backlog, 13 paper tools, scoring, strategy tests, /papers and the viewer's Papers tab.
- [[how-it-works/projects-and-progress|Projects, progress and auto-save]] — Projects keep a piece of work's skills, progress log, conversations and runs, and pick it up next session; progress is auto-saved after every turn.
- [[how-it-works/quant-research|Quant research: datasets, engines, runs]] — How SOPHIE runs backtests from specs on tested engines (optopsy, qlib), with shared metrics, red flags, sweeps and one results store.
- [[how-it-works/settings-and-home|Settings and the home folder]] — Where SOPHIE keeps settings and data (~/sophie-code-cache), and how SOPHIE changes her own settings.
- [[how-it-works/telegram|Telegram: SOPHIE from the phone]] — The Telegram bridge: a standalone bot or /remote attached to the live session, with tap-button approvals and projects.
- [[how-it-works/pipeline|The data pipeline: jobs, status, runs (/pipeline)]] — What SOPHIE can see and do with the Sophie data pipeline from any window: each job's state and scheduled runs, logs, dry runs, real runs after you approve them, questions to the core Sophie agents; /pipeline and the viewer's Pipeline tab.
- [[how-it-works/helper-model|The helper model: side calls on a free model]] — Titles, project auto-save, /btw and context summaries run on a helper model so a paid main model is billed only for real work.
- [[how-it-works/research-bundle-notebooklm|The research bundle and NotebookLM]] — How a project becomes one bundle.md for Google NotebookLM, and the steps to add it as a source and have NotebookLM summarize it.
- [[how-it-works/research-panel|The research panel (Projects tab), part by part]] — Each component of the viewer's research panel: what it shows, where its data comes from, and the code behind it.
- [[how-it-works/runs-and-data|The Runs and Data tabs]] — The viewer's Runs tab (each backtest: equity, metrics, trades, tearsheet), Data tab (every data source: schema, rows, read-only SQL, copy / CSV) and the shared button styles.
- [[how-it-works/wikis|The two wikis: the user's and SOPHIE's own]] — SOPHIE reads two LLM Wikis: the user's (wiki_* tools, SOPHIE_WIKI_DIR) for their subject, and her own (sophie_wiki_*) for questions about herself.
- [[how-it-works/viewer-overview|The viewer: tabs, settings and safety]] — SOPHIE's local read-only web viewer: its tabs, how its settings (light mode) are saved, and what keeps it safe.

## how-to-develop (14)

- [[how-to-develop/architecture|Architecture: packages, dependency rules, modules]] — The package tree, how a turn flows through the code, the dependency rules tests enforce, and every module's job and extension point.
- [[how-to-develop/changing-sophie|Changing SOPHIE: the rules]] — The rules every change to SOPHIE follows (DESIGN.md §0): what SOPHIE must know about a feature, cost, interface, tests and committing.
- [[how-to-develop/core-internals|Core internals: turns, errors, models, MCP, settings]] — How the core is built: a turn in the code, the error layers, mid-turn messages, SQLite, MCP, modes, models, context windows and the helper, the context meter, CI, settings precedence.
- [[how-to-develop/factor-plugin-review|Factor plugin review (2026-12-25)]] — A read-only review of sophie-factor-research on 2026-12-25: data and its survivorship limit, the 13 factors and portfolio, the in-house risk model and cvxpy optimizer, price-ml, free and paid alternatives, and what is saved after a backtest. Unchecked items are marked unverified.
- [[how-to-develop/lessons-learned|Lessons learned (gotchas)]] — Every bug already hit, its cause and the rule that prevents it: Textual name clashes, DuckDB connections, optopsy versions, Windows encodings, the viewer.
- [[how-to-develop/plugins|Plugins and extension points]] — How plugins add tools, prompt sections, commands and subagents, which plugins are built in, and the other registries.
- [[how-to-develop/projects-internals|Projects internals]] — How projects are built: the store, rebuilding the agent on a switch, auto-save, numbered lists, runs tagged many-to-many, the viewer page.
- [[how-to-develop/quant-internals|Quant internals: datasets, engines, runner, sweeps, viewer]] — How the quant layer is built: the run pipeline, storage, datasets and pushdown, oos_start, option roots, data status, equity basis, the engine registry, isolated engines, sweeps, tearsheets, the viewer, optopsy and qlib.
- [[how-to-develop/recipes|Recipes: how to add each kind of thing]] — Step by step for each extension point: a provider, a tool, a file format, a command, a setting, an engine, a dataset role, a viewer setting, a wiki page.
- [[how-to-develop/research-plugins|Research plugins: the repos, what the core gives them, how to build one]] — The three research plugin repos (papers, factor, options): how each is installed and found, what SOPHIE's core gives a plugin (the kit), the skeleton every plugin repo has, how to develop and test one, and the duplication still to move into the core.
- [[how-to-develop/safety|Safety controls]] — Each risk (edits, commands, slash commands, secrets, quant data, the viewer, qlib, misleading results) and the control that handles it.
- [[how-to-develop/testing|Testing: offline and live]] — The offline suite and what each test file covers, live checks on the real model and UI, and the definition of done.
- [[how-to-develop/pipeline-plugin|The pipeline plugin (sophie-pipeline plugin/)]] — How SOPHIE controls the data pipeline: jobs.toml as the registry, the small plugin package in SOPHIE's env, subprocess runs with the pipeline's own python, background runs under locks, the approval that must repeat what a run overwrites, sophie_agent.ask, the Pipeline tab, tests.
- [[how-to-develop/sophie-data-plugin|The Sophie data plugin (sophie-pipeline)]] — sophie-pipeline's plugin, launched with sophie-data in the pipeline's own environment: the core Sophie agent's profiles as subagents behind task, the SPX chain archive tools, point-in-time mode, and why it lives in a separate environment.
