---
path: how-it-works/choosing-a-model
title: "Choosing a model (/model)"
field: how-it-works
type: component
date: 2026-12-24
summary: "The short numbered /model list: which models it shows, where they come from, and how to switch or make one the default."
labels: ["SOPHIE"]
topics: ["/model", "catalog", "featured models", "SOPHIE_MODELS"]
related: [how-it-works/providers-and-windows, how-it-works/commands-and-notes]
---

## Overview
`/model` shows a short numbered list built by `models/catalog.py:available`, one line per model: id, provider,
window, price, and the model in use marked. Type a number to switch for the session.

## What is listed
1. the local llama.cpp server, if it answers;
2. the AI Studio key's three newest Gemini chat models;
3. DeepSeek's own API models (its live list) when its key is set;
4. a few major OpenCode Zen models (`FEATURED`; `SOPHIE_MODELS` replaces them).

`/model all` adds every Gemini and Zen chat model with tool calling, and Zen's free models (marked `free*`).
Only models that support tool calls are listed: the agent needs tools.

## Keeping a choice
A switch is for the session. To keep it, ask SOPHIE ("make gemini-4-hydrogen the default"): she sets
`SOPHIE_PROVIDER` and `SOPHIE_MODEL` with `config_set`.

## Related
- [[how-it-works/providers-and-windows|Providers and context windows]]
