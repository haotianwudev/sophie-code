---
path: how-it-works/research-panel
title: "The research panel (Projects tab), part by part"
field: how-it-works
type: component
date: 2026-12-24
summary: "Each component of the viewer's research panel: what it shows, where its data comes from, and the code behind it."
labels: ["SOPHIE"]
topics: ["research panel", "projects tab", "KPI", "runs table", "progress log", "bundle card", "conversations"]
related: [how-it-works/viewer-overview, how-it-works/projects-and-progress, how-it-works/research-bundle-notebooklm, how-it-works/runs-and-data]
---

## Overview
The Projects tab (`/projects`, `extensions/viewer.py:_PROJECTS_BODY`) lists projects on the left and shows one
project's research panel on the right. Data: the list on the left comes from `GET /api/projects`
(`projects/views.py:projects_payload`); **every part on the right** (header, KPI strip, runs, progress, bundle,
conversations) comes from one call, `GET /api/project?slug=` (`project_payload`).

## Project list (left)
Each project: name, last update, progress entries, conversations, runs, and its latest progress summary.
Archived projects are left out.

## Header card
Name, a `bundle.md · size` badge (plus **out of date** when the project changed since), slug, folder, creation
date, description, default skills and the project's own skills.

## KPI strip
Four tiles, counted from the same project payload: **Runs** (tagged backtests, sweep trials not counted),
**Progress** (entries), **Threads** (conversations), **Skills** (the project's own).

## Backtest runs
Table of tagged runs: name (links to the Runs tab), engine and data, period, Sharpe, return, trades, and flags:
`OOS` when an out-of-sample period exists, 📊 linking to the QuantStats tearsheet, ⚠n red flags. A checkbox
shows sweep trials (`<study>#<n>`). Data: `project_runs` -> RunStore, `has_tearsheet` from `runs/<id>/tearsheet.html`.

## Progress log
Newest first, collapsible entries with Done / Next / Notes, from `PROGRESS.md` (`ProjectStore.progress`).

## Research bundle (NotebookLM)
Path, compile time, out-of-date state, and a preview of the first 4,000 characters of `bundle.md`
(`projects/bundle.py:bundle_status`). It also says what the bundle contains (skills, progress entries, runs;
from `bundle.json` written beside it), lists its sections, says which NotebookLM notebooks it was sent to, and
links the full file (`/projects/bundle?slug=`). Empty state says to run `/project bundle`.

## NotebookLM
The notebooks linked to the project (title, id, when linked, sources added) and the generated files copied into
the cache (`projects/<slug>/notebooklm/<notebook>/<kind>/`), each opening in the browser
(`/projects/file?slug=&path=`, only files under that folder).

## Conversations
The project's conversations with their titles. Clicking one shows it as the user saw it: messages, SOPHIE's
thinking and tool calls, tool results, and the commands typed with their output (`GET /api/thread?slug=&id=`,
`projects/views.py:thread_payload` -> `core/transcript.py:read`; only the project's own conversations).

## Delete project
"Delete project…" lists what goes (`GET /api/project/delete-plan`, `projects/purge.py:plan`), asks for the
project's slug typed back, and offers to delete the linked NotebookLM notebooks too (ticked by default; in the
user's Google account, cannot be undone). `POST /api/project/delete` (JSON, same origin, `confirm` = slug) runs
`purge`. The Projects page pill says "local": this is the viewer's one write.

## Related
- [[how-it-works/research-bundle-notebooklm|The research bundle and NotebookLM]]
- [[how-it-works/runs-and-data|Runs and Data tabs]]
