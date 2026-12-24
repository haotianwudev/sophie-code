---
path: interface/commands-and-notes
title: "Commands, numbered picks and notes to the model"
field: interface
type: component
date: 2026-12-24
summary: "Slash commands, numbered lists you pick from by typing a number, and how commands tell SOPHIE what happened."
labels: ["SOPHIE"]
topics: ["slash commands", "/model", "/project", "/resume", "/skills", "tell_model", "notes"]
related: [architecture/turn-lifecycle, projects/research-bundle-notebooklm, models/choosing-a-model]
---

## Overview
Commands live in a registry (`ui/commands.py`, `@command`); plugins add theirs as `SlashCommand`s.

## Numbered lists
`/model`, `/project`, `/resume` and `/skills` print numbered lists. Right after one, typing a bare number picks
from it (`app.pick_command`); `/project 3`, `/model 2` work any time. A number means the row that was shown,
even if the order changed since (`app.project_listing`, `model_listing`, `resume_listing`, `skills_listing`).

## Notes to the model
Commands run outside the conversation, so the model would not know about them. A command that changes
something leaves a note (`app.tell_model`); it is put in front of the user's next message as a
`<system-reminder>` (`core/prompts.py:command_notes`), stays in the conversation, and is hidden on screen.
Notes are left by `/project bundle` (with the NotebookLM next step), `/project delete|archive`, `/model` and
`/think` switches, `/reload` and `/viewer`.

## Related
- [[projects/research-bundle-notebooklm|The NotebookLM research bundle]]
- [[models/choosing-a-model|Choosing a model]]
