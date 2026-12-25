---
path: how-it-works/telegram
title: "Telegram: SOPHIE from the phone"
field: how-it-works
type: component
date: 2026-12-24
summary: "The Telegram bridge: a standalone bot or /remote attached to the live session, with tap-button approvals and projects."
labels: ["SOPHIE"]
topics: ["telegram", "/remote", "phone"]
related: [how-it-works/projects-and-progress, how-it-works/turn-lifecycle]
---

## Overview
`telegram.py` long-polls the Bot API; only the allowed user id is answered, never groups.

## Two ways
- **Standalone:** `python -m sophie_code.telegram --cwd <folder> [--project NAME]`; with a project, each turn is
  recorded in it and progress auto-saved.
- **`/remote`** in the TUI attaches the bot to the live session (one owner, `telegram.lock`).

Approvals come as tap buttons (Approve / Reject / Auto). Refusals only the user can fix stop at once, as in the TUI.

## Related
- [[how-it-works/projects-and-progress|Projects]]
