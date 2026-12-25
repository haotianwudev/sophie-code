---
path: how-it-works/helper-model
title: "The helper model: side calls on a free model"
field: how-it-works
type: component
date: 2026-12-24
summary: "Titles, project auto-save, /btw and context summaries run on a helper model so a paid main model is billed only for real work."
labels: ["SOPHIE"]
topics: ["helper", "SOPHIE_HELPER", "summarisation", "auto-save", "titles"]
related: [how-it-works/providers-and-windows, how-it-works/projects-and-progress]
---

## Overview
`Agent.helper` (`models/helper.py:resolve_helper`) is the model for repeated side calls.

## SOPHIE_HELPER
| Value | Helper |
|---|---|
| `auto` (default) | a local main model helps itself (thinking off); a hosted one uses the local llama.cpp server when it answers, else the main model |
| `main` | the main model, thinking off |
| `provider:model` | a given model, e.g. `gemini:gemini-4-hydrogen` |

A separate helper falls back to the main model if it fails, so a title or progress entry is never lost.

## Sized to its own window
What is sent to the helper is cut to fit its window (`Agent.helper_chars`). Context summaries: the main model's
window still decides when to summarise; the helper writes the summary (deepagents' `summarizer`) of the older
history, trimmed to 60% of the helper's window (`core/agent.py:helper_summarization`).

## Related
- [[how-it-works/providers-and-windows|Providers and context windows]]
- [[how-it-works/projects-and-progress|Projects and auto-save]]
