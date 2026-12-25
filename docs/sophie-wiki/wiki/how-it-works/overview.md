---
path: how-it-works/overview
title: "How SOPHIE works: overview"
field: how-it-works
type: overview
date: 2026-12-24
summary: "What SOPHIE is and does, and the page that explains each part: turns and modes, commands, models, projects, the viewer, quant research, the wikis, NotebookLM, Telegram and the research plugins."
topics: ["SOPHIE", "overview", "what SOPHIE can do", "how it works"]
related: [how-it-works/turn-lifecycle, how-to-develop/architecture]
---

## Overview
SOPHIE is a terminal coding agent in the spirit of Claude Code. She reads and edits code in any folder, runs
commands behind approvals, searches the web, and reads documents. A local model (Qwen4 on llama.cpp) is the
default, and hosted models work too. Around that core she does research work: named datasets and tested
backtest engines, projects that remember where work stopped, a local web viewer, two wikis, NotebookLM, and
research plugins for papers, factors and options.

This wiki has two parts. **How SOPHIE works** (these pages) says what each part does and how to use it.
**How to develop SOPHIE** (`how-to-develop/`) says how each part is built and how to change it. It starts at
[[how-to-develop/architecture|Architecture]] and [[how-to-develop/changing-sophie|the rules for changing SOPHIE]].

## The parts
| Part | Page |
|---|---|
| A turn: input, approvals, the three modes, errors and recovery | [[how-it-works/turn-lifecycle|A turn, start to finish]] |
| Slash commands, numbered picks, notes to the model, commands SOPHIE runs herself | [[how-it-works/commands-and-notes|Commands and notes]] |
| Settings, the home folder, SOPHIE setting herself up | [[how-it-works/settings-and-home|Settings and the home folder]] |
| Models: the `/model` list, providers and context windows, the helper model | [[how-it-works/choosing-a-model|Choosing a model]], [[how-it-works/providers-and-windows|Providers and windows]], [[how-it-works/helper-model|The helper model]] |
| Projects, progress and auto-save; the NotebookLM bundle | [[how-it-works/projects-and-progress|Projects]], [[how-it-works/research-bundle-notebooklm|The research bundle]] |
| The viewer: tabs, the research panel, runs and data | [[how-it-works/viewer-overview|The viewer]], [[how-it-works/research-panel|The research panel]], [[how-it-works/runs-and-data|Runs and Data]] |
| Quant research: datasets, engines, runs, sweeps, studies | [[how-it-works/quant-research|Quant research]] |
| The user's wiki and SOPHIE's own; NotebookLM; Telegram | [[how-it-works/wikis|The two wikis]], [[how-it-works/notebooklm|NotebookLM]], [[how-it-works/telegram|Telegram]] |
| The data pipeline: its jobs, status, logs, dry runs and approved runs from any window | [[how-it-works/pipeline|The data pipeline]] |
| Research plugins: papers, factor long/short, SPX options | [[how-it-works/paper-research|Paper research]], [[how-it-works/factor-research|Factor research]], [[how-it-works/option-research|Option research]] |

For more detail than a page gives: `docs/MANUAL.md` in the repo (every command, key and setting).

## Related
- [[how-it-works/turn-lifecycle|A turn, start to finish]]
- [[how-to-develop/architecture|Architecture (for developers)]]
