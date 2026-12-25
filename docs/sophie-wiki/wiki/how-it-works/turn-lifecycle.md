---
path: how-it-works/turn-lifecycle
title: "A turn, start to finish (and when it fails)"
field: how-it-works
type: workflow
date: 2026-12-24
summary: "How a typed message becomes a model turn, how approvals and modes apply, and how errors are handled."
labels: ["SOPHIE"]
topics: ["turn", "approvals", "errors", "recovery", "mid-turn"]
related: [how-to-develop/architecture, how-it-works/commands-and-notes, how-it-works/helper-model, how-it-works/telegram]
---

## Overview
`ui/app.py` turns input into a run of the deepagents graph in a worker thread and streams it back.

## Steps
1. **Input.** `/name` runs a command (or a skill of that name); `!cmd` runs a shell command; `@path` attaches a
   file; a bare number right after a numbered list picks from it; anything else is a message. Notes left by
   commands (`tell_model`) and the plan-mode reminder are added to the message.
2. **Run.** The graph streams thinking, answer text, tool rows and todos (`_worker`).
3. **Approvals.** File edits and shell commands stop for approval in ask mode, are approved in auto mode, and
   edits are refused in plan mode until a plan is approved (`_finish`).
4. **Finish.** The title is refreshed and, in a project, progress is auto-saved, both on the helper model.

## Messages while it works
A message typed during a turn is delivered before the model's next step (`core/midturn.py`); `/btw` answers a
side question from the conversation without interrupting.

## When something fails
- Tool errors become an error result the model reacts to; network blips and 5xx are retried.
- A failed turn writes a report to `~/sophie-code-cache/errors/` and SOPHIE gets up to two recovery turns.
- A refusal only the user can fix (used-up free tier, no credit, expired key) stops at once with what to do
  (`core/errors.py:needs_user`): no retries.

## Related
- [[how-it-works/commands-and-notes|Commands and notes to the model]]
- [[how-it-works/helper-model|The helper model]]
- [[how-it-works/telegram|Telegram: the same turn from the phone]]
