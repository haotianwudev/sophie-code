---
path: how-to-develop/sophie-data-plugin
title: "The Sophie data plugin (sophie-pipeline)"
field: how-to-develop
type: component
date: 2026-12-24
summary: "sophie-pipeline's plugin, launched with sophie-data in the pipeline's own environment: the core Sophie agent's profiles as subagents behind task, the SPX chain archive tools, point-in-time mode, and why it lives in a separate environment."
topics: ["sophie-data", "sophie-pipeline", "subagents", "CompiledSubAgent", "spx_chain_status", "spx_chain_sync", "as_of", "point-in-time", "Poetry", "deepagents pin"]
related: [how-to-develop/plugins, how-to-develop/research-plugins, how-it-works/quant-research]
---

## Overview
`sophie-pipeline/sophie_agent/deep/plugin.py` is the `sophie` entry point in `sophie_code.plugins`. It loads only
when SOPHIE runs inside the pipeline's environment: `sophie-data.cmd` starts SOPHIE from there, with sophie-code
as a path dependency (`develop = true`). A normal `sophie` window does not have it.

## What it adds
- **Subagents** behind `task`: `sophie-core` (generalist), `option-strategist` and `quant`, one
  `CompiledSubAgent` each. Each wraps the core `SophieAgent` in a one-node graph, so the core keeps its toolkits,
  its `as_of` clamp and its DataFrameStore. SOPHIE's context pays one line per subagent instead of about 35
  tool schemas. The core shares SOPHIE's model object (`ctx.llm`), so a local server never loads a second model.
- **Chain archive tools**: `spx_chain_status` (read-only) and `spx_chain_sync` (asks first), over
  `src/tools/spx_chain_sync.py`. The sync writes `data/spx_chain_sync/sync_status.json`, which the core reads as
  the `spx_chain` dataset's status, so every SOPHIE sees whether the archive is current. The scheduled task
  `sophie-spx-chain-sync` runs the same sync every session.
- **Point-in-time mode** (`--as-of`): no archive tools, and `disable_shell`, so nothing can read days past
  `as_of`.
- A progress relay sends the core's tool calls to SOPHIE's stream as `custom` events.

## Why a separate environment
The pipeline needs numpy 1.x, and `deepagents` is pinned at 0.7.30 there because `polygon-api-client` blocks
`certifi>=2026.10`. SOPHIE's quant tools need newer libraries. The research plugins therefore live in
sophie-code's environment and the data plugin in the pipeline's. They share data through files (the archive,
status files, the dataset registry), never through imports. The equity panel moved out of the pipeline to
sophie-factor-research for this reason.

## Changing it
Keep the public API it uses stable (`from sophie_code import Plugin, PluginContext`). A switch of the pipeline
from Poetry to uv is agreed. It must leave the scheduled jobs and the Sophie client untouched:
`docs/plans/plugin-kit.md` in sophie-code gives the order.

## Related
- [[how-to-develop/plugins|Plugins and extension points]]
- [[how-to-develop/research-plugins|Research plugins]]
- [[how-it-works/quant-research|Quant research]]
