---
path: how-to-develop/changing-sophie
title: "Changing SOPHIE: the rules"
field: how-to-develop
type: reference
date: 2026-12-24
summary: "The rules every change to SOPHIE follows (DESIGN.md §0): what SOPHIE must know about a feature, cost, interface, tests and committing."
labels: ["SOPHIE"]
topics: ["rules", "development", "DESIGN.md", "definition of done", "contributing"]
related: [how-it-works/commands-and-notes, how-it-works/helper-model, how-it-works/wikis, how-to-develop/architecture, how-to-develop/testing]
---

## Overview
Every change to SOPHIE follows **DESIGN.md §0 Rules for changing SOPHIE** (`docs/DESIGN.md` in the repo), whoever
makes it. This page is the short version; read §0 itself before changing code.

## Before
- Read DESIGN.md and PROGRESS.md; use the matching [[how-to-develop/recipes|recipe]]; add to a registry rather than branching code.
- Check `git status` / `git log`: other agents may be working; never touch their uncommitted files unasked.

## What SOPHIE must know
- A command that changes something leaves her a note with the next step (`tell(app, note)`).
- A tool says when to use it, and its reply says what comes next; share that text with the command and prompt.
- A change that makes a page of this wiki wrong updates it; a new part gets a page: in `how-it-works/` what it
  does and how to use it, in `how-to-develop/` how it is built.
- A new setting goes in Settings, the `.env` template and, if it goes with others, the setup recipes.
- The system prompt stays small and cacheable; per-turn reminders ride on the user message.

## Cost, models, failures
- Repeated side calls use the helper model, sized to its window.
- Every model has a known context window.
- Refusals only the user can fix are not retried (`needs_user`).

## Interface
- Lists to pick from are short and numbered; a bare number picks from what was shown.
- The viewer keeps settings on the server (`viewer.json`), not in browser storage.

## Tests and committing
- Tests never depend on this machine (home, browser, network, model, installed CLIs).
- Commit only when the full suite passes (`&&`, never `;`), naming your own files.
- Done means: suite green, a live check for model or UI changes, PROGRESS entry, DESIGN / MANUAL / this wiki
  updated, version bumped, committed and pushed.

## Related
- [[how-to-develop/architecture|SOPHIE: overview and architecture]]
- [[how-it-works/commands-and-notes|Commands and notes to the model]]
- [[how-it-works/helper-model|The helper model]]
- [[how-it-works/wikis|The two wikis]]
