---
path: how-it-works/commands-and-notes
title: "Commands, numbered picks and notes to the model"
field: how-it-works
type: component
date: 2026-12-24
summary: "Slash commands, numbered lists you pick from by typing a number, and how commands tell SOPHIE what happened."
labels: ["SOPHIE"]
topics: ["command_view", "command_run", "SOPHIE runs commands", "slash commands", "/model", "/project", "/resume", "/skills", "skill folders", "SOPHIE_SKILL_DIRS", "Claude Code skills", "Antigravity skills", "tell_model", "notes"]
related: [how-it-works/turn-lifecycle, how-it-works/research-bundle-notebooklm, how-it-works/choosing-a-model]
---

## Overview
Commands live in a registry (`ui/commands.py`, `@command`); plugins add theirs as `SlashCommand`s.

## Numbered lists
`/model`, `/project`, `/resume` and `/skills` print numbered lists. Right after one, typing a bare number picks
from it (`app.pick_command`); `/project 3`, `/model 2` work any time. A number means the row that was shown,
even if the order changed since (`app.project_listing`, `model_listing`, `resume_listing`, `skills_listing`,
read back by `listed_item`). Every list has the same compact look: one plain line per item with the number
right-aligned, then one hint line (`core/text.py` `numbered`, shown by `show_list` as plain text).

## Skill folders
`/skills` first lists the folders skills come from, in priority order, with how many skills each holds:
the open project's, SOPHIE's personal `~/sophie-code-cache/skills`, the `SOPHIE_SKILL_DIRS` entries
(`label=folder;…` in the `.env`; by default Claude Code's `~/.claude/skills` and Antigravity's
`~/.gemini/config/skills`), then the workspace's `.agents/skills`, `.claude/skills` and `.agent/skills`.
An earlier folder wins a name, so a skill both agents have shows once, from Claude Code. To add a folder,
add an entry to `SOPHIE_SKILL_DIRS` (SOPHIE can do it with `config_set`).

## Terminal windows
`/terminal [command]` (or SOPHIE's `open_terminal` tool, which asks first) opens a new terminal window in the
working folder running the command and staying open (`tools/terminal.py:open_window`: a new console on Windows,
Terminal on macOS, the desktop's terminal on Linux). It is for commands the user must take part in: sign-ins like
`notebooklm login` or `gh auth login`, anything interactive. SOPHIE does not see that window's output; she asks the
user to say when it is done and then checks the result.

## Commands are part of the conversation
Every command typed goes through `app.run_command`: its line and everything it prints (also later output from
background work) are saved with the conversation (`core/transcript.py`, table `sophie_commands`, placed between
messages by `pos`), shown in the viewer's conversation view, and noted for SOPHIE ("the user ran `/x` showed: ...")
with the next message.

## SOPHIE runs commands herself
Two tools (`tools/commands.py`) reach the live window through `core/command_bridge.py`:
- `command_view(command)`: read-level commands (`/help`, `/model`, `/resume`, `/project`, `/project status`,
  `/skills`, `/papers`, `/options`, `/pipeline`, `/wiki`, `/quant`, `/mcp`, `/plugins`, `/agents`, `/tokens`, `/nlm status`), at once,
  no approval; she gets what the command printed, including the part it builds in the background.
- `command_run(command)`: the rest, after approval (blocked in plan mode). `after`-level commands (`/model <n>`,
  `/think on|off`, `/resume <n>`, `/clear`, `/reload`, `/project <name>|off|resume`) wait for her turn to end,
  then run with a note to her ("you asked for this after your last turn"); `run`-level ones (`/viewer`,
  `/terminal`, `/rename`, `/project bundle|archive|viewer`, plugin commands) run at once.
- Never: `/quit`, `/mode`, `/plan`, `/remote`, `/project delete`, and commands that have a tool of their own
  (`/project save` → `project_progress`, `/papers import` → `papers_import`, `/init`, `/remember`, `/btw`).
Without a window (`sophie -n`, Telegram) the tools say commands need the SOPHIE window.

## Notes to the model
Commands run outside the conversation, so the model would not know about them. A command that changes
something leaves a note (`app.tell_model`); it is put in front of the user's next message as a
`<system-reminder>` (`core/prompts.py:command_notes`), stays in the conversation, and is hidden on screen.
Notes are left by `/project bundle` (with the NotebookLM next step), `/project delete|archive`, `/model` and
`/think` switches, `/reload`, `/viewer`, `/terminal` and `/nlm login`.

## Related
- [[how-it-works/research-bundle-notebooklm|The NotebookLM research bundle]]
- [[how-it-works/choosing-a-model|Choosing a model]]
