---
path: how-it-works/projects-and-progress
title: "Projects, progress and auto-save"
field: how-it-works
type: component
date: 2026-12-24
summary: "Projects keep a piece of work's skills, progress log, conversations and runs, and pick it up next session; progress is auto-saved after every turn."
labels: ["SOPHIE"]
topics: ["/project", "PROGRESS.md", "auto-save", "project_progress"]
related: [how-it-works/research-bundle-notebooklm, how-it-works/research-panel, how-it-works/helper-model]
---

## Overview
A project is a folder of plain files in `~/sophie-code-cache/projects/<slug>/` (`projects/store.py`):
`project.json` (name, folder, description, default skills, conversations), `PROGRESS.md`, `skills/`, `bundle.md`.

## Opening one
`/project <n|name>` rebuilds the agent for it: its folder, its skills first, and a prompt section with the
description, default skills and the latest progress with its Next steps (`projects/plugin.py:build_prompt`).
"continue" is enough to pick up.

## Progress
- SOPHIE saves progress with `project_progress` (summary, done, next steps, notes).
- **Auto-save** (`projects/autosave.py`): after every turn in which she did not, the helper model writes the entry;
  each conversation keeps one auto entry, rewritten every turn. `SOPHIE_PROJECT_AUTOSAVE=0` turns it off.

## Deleting a project
`/project delete <n|name>` says what goes and waits for `/project delete <n|name> yes`; the viewer's "Delete
project…" asks for the slug typed back. Both run `projects/purge.py:purge`: the project folder (progress, skills,
bundle, NotebookLM files) and its trash copies, its conversations (checkpoints, writes, titles, commands), and the
runs only it used are deleted for good; shared runs are untagged. NotebookLM notebooks are deleted only when the
user ticks it in the viewer; after `/project delete` SOPHIE is told which notebooks remain and asks whether to
delete them (`nlm_delete`, asks first).

## Tools in a project
`project_progress`, `project_update`, `project_skill_save` (asks first), `project_bundle`. Backtests and sweeps
are tagged with the project.

## Related
- [[how-it-works/research-bundle-notebooklm|The NotebookLM research bundle]]
- [[how-it-works/research-panel|The research panel]]
