---
path: how-it-works/research-bundle-notebooklm
title: "The research bundle and NotebookLM"
field: how-it-works
type: workflow
date: 2026-12-24
summary: "How a project becomes one bundle.md for Google NotebookLM, and the steps to add it as a source and have NotebookLM summarize it."
labels: ["SOPHIE"]
topics: ["bundle", "/project bundle", "project_bundle", "NotebookLM", "nlm_add_source", "nlm_ask", "summary"]
related: [how-it-works/projects-and-progress, how-it-works/notebooklm, how-it-works/research-panel, how-it-works/commands-and-notes]
---

## Overview
The research bundle exists for **Google NotebookLM**: one Markdown file with everything about a project, so
NotebookLM can summarize and critique the research.

## Building it
`/project bundle` (the user) or `project_bundle` (SOPHIE) runs `projects/bundle.py:build_bundle` and writes
`projects/<slug>/bundle.md`: description, skills, the progress log, and the tagged backtest runs (comparison,
specs, red flags, sample trades; sweep trials left out; newest 12 in detail).

## What happens next
After `/project bundle`, SOPHIE gets a note with the file and the next step (`bundle.py:notebooklm_next`):
1. ask the user whether to put it in NotebookLM and summarize it;
2. `nlm_list` to find the project's notebook (or `nlm_create`), `nlm_use <full id>`;
3. `nlm_add_source <bundle path>`;
4. `nlm_ask` for a summary: findings, what the backtests support, risks (overfitting, few trades), open questions;
5. report NotebookLM's summary and save it with `project_progress`.

## Out of date
`bundle_status` compares the bundle's time with the newest progress entry and run; the project prompt and the
research panel say when it is out of date.

## Related
- [[how-it-works/notebooklm|NotebookLM tools]]
- [[how-it-works/research-panel|The research panel]]
