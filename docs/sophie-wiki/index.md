# Wiki Index

_21 pages across 7 categories · updated 2026-12-24_

## architecture (4)

- [[architecture/turn-lifecycle|A turn, start to finish (and when it fails)]] — How a typed message becomes a model turn, how approvals and modes apply, and how errors are handled.
- [[architecture/changing-sophie|Changing SOPHIE: the rules]] — The rules every change to SOPHIE follows (DESIGN.md §0): what SOPHIE must know about a feature, cost, interface, tests and committing.
- [[architecture/settings-and-home|Settings and the home folder]] — Where SOPHIE keeps settings and data (~/sophie-code-cache), and how SOPHIE changes her own settings.
- [[architecture/overview|SOPHIE: overview and architecture]] — What SOPHIE is, the packages it is built from, and how they fit together.

## extensions (6)

- [[extensions/factor-research|Factor research (sophie-factor-research)]] — The factor long/short research plugin, a standalone repo: the equity panel, the qlib_ls engine, factor reports, how a study runs, first findings and what is still to build.
- [[extensions/notebooklm|NotebookLM tools]] — The built-in NotebookLM plugin: list, use and create notebooks, add sources, ask grounded questions, generate artifacts.
- [[extensions/paper-research|Paper research (sophie-paper-research)]] — The paper research plugin: papers as wiki pages with paper_* state, a SQLite history and backlog, 13 paper tools, scoring, strategy tests, /papers and the viewer's Papers tab.
- [[extensions/plugins|Plugins and extension points]] — How plugins add tools, prompt sections, commands and subagents, which plugins are built in, and the other registries.
- [[extensions/telegram|Telegram: SOPHIE from the phone]] — The Telegram bridge: a standalone bot or /remote attached to the live session, with tap-button approvals and projects.
- [[extensions/wikis|The two wikis: the user's and SOPHIE's own]] — SOPHIE reads two LLM Wikis: the user's (wiki_* tools, SOPHIE_WIKI_DIR) for their subject, and her own (sophie_wiki_*) for questions about herself.

## interface (1)

- [[interface/commands-and-notes|Commands, numbered picks and notes to the model]] — Slash commands, numbered lists you pick from by typing a number, and how commands tell SOPHIE what happened.

## models (3)

- [[models/choosing-a-model|Choosing a model (/model)]] — The short numbered /model list: which models it shows, where they come from, and how to switch or make one the default.
- [[models/providers-and-windows|Model providers and context windows]] — The providers SOPHIE can use (local llama.cpp, Gemini, DeepSeek, OpenCode Zen, others) and how each model's context window is known.
- [[models/helper-model|The helper model: side calls on a free model]] — Titles, project auto-save, /btw and context summaries run on a helper model so a paid main model is billed only for real work.

## projects (2)

- [[projects/projects-and-progress|Projects, progress and auto-save]] — Projects keep a piece of work's skills, progress log, conversations and runs, and pick it up next session; progress is auto-saved after every turn.
- [[projects/research-bundle-notebooklm|The research bundle and NotebookLM]] — How a project becomes one bundle.md for Google NotebookLM, and the steps to add it as a source and have NotebookLM summarize it.

## quant (2)

- [[quant/option-research|Option research (sophie-option-research)]] — The SPX option research plugin, a standalone repo: studies (hypothesis and kill criteria first, in-sample, walk-forward, one holdout), the daily-marked roll engine, option metrics, the Options tab, first findings.
- [[quant/quant-research|Quant research: datasets, engines, runs]] — How SOPHIE runs backtests from specs on tested engines (optopsy, qlib), with shared metrics, red flags, sweeps and one results store.

## viewer (3)

- [[viewer/research-panel|The research panel (Projects tab), part by part]] — Each component of the viewer's research panel: what it shows, where its data comes from, and the code behind it.
- [[viewer/runs-and-data|The Runs and Data tabs]] — The viewer's Runs tab (each backtest: equity, metrics, trades, tearsheet), Data tab (every data source: schema, rows, read-only SQL, copy / CSV) and the shared button styles.
- [[viewer/viewer-overview|The viewer: tabs, settings and safety]] — SOPHIE's local read-only web viewer: its tabs, how its settings (light mode) are saved, and what keeps it safe.
