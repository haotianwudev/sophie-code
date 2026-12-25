---
path: how-it-works/providers-and-windows
title: "Model providers and context windows"
field: how-it-works
type: component
date: 2026-12-24
summary: "The providers SOPHIE can use (local llama.cpp, Gemini, DeepSeek, OpenCode Zen, others) and how each model's context window is known."
labels: ["SOPHIE"]
topics: ["providers", "llamacpp", "gemini", "deepseek", "opencode", "context window"]
related: [how-it-works/helper-model, how-it-works/choosing-a-model, how-it-works/settings-and-home]
---

## Overview
A provider is a function `Settings -> chat model`, registered by name (`models/providers.py`, `@register`).

## Providers
| Provider | Notes |
|---|---|
| `llamacpp` (default) | local Qwen4 on llama.cpp; thinking shown; started by `SOPHIE_SERVER_CMD` when down |
| `gemini` | Google AI Studio; `GEMINI_API_KEY`; billed to AI Studio credit; no temperature sent |
| `deepseek` | DeepSeek's API; `DEEPSEEK_API_KEY` |
| `opencode` | OpenCode Zen, OpenAI-compatible; `OPENCODE_API_KEY` or the OpenCode CLI's login; its free models are refused outside the OpenCode app |
| `ollama`, any LangChain provider | through `init_chat_model` |

## Context windows
The window drives the context meter and when deepagents summarises (at 85%). `models/registry.py:build_model`
takes, in order: `SOPHIE_CONTEXT_WINDOW`, `SOPHIE_NUM_CTX` for local models, the provider's own profile (LangChain,
Zen's catalog, Google's model list), then `KNOWN_WINDOWS` (conservative: too small only summarises early).

## Related
- [[how-it-works/helper-model|The helper model]]
- [[how-it-works/choosing-a-model|Choosing a model]]
