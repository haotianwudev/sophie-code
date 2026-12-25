---
path: how-to-develop/sophie-data-plugin
title: "The Sophie data plugin (sophie-pipeline)"
field: how-to-develop
type: component
date: 2026-12-24
summary: "sophie-pipeline's plugin, launched with sophie-data in the pipeline's own environment: the core Sophie agent's profiles as subagents behind task, the SPX chain archive tools, point-in-time mode, and why it lives in a separate environment."
topics: ["sophie-data", "sophie-pipeline", "subagents", "CompiledSubAgent", "spx_chain_status", "spx_chain_sync", "as_of", "point-in-time", "uv", "pipeline plugin", "jobs.toml"]
related: [how-to-develop/plugins, how-to-develop/research-plugins, how-it-works/quant-research]
---

## Overview
`sophie-pipeline/sophie_agent/deep/plugin.py` is the `sophie` entry point in `sophie_code.plugins`. It loads only
when SOPHIE runs inside the pipeline's environment (uv: `sophie-pipeline/.venv`, from its `uv.lock`):
`sophie-data.cmd` starts SOPHIE there with `uv run --project`, with sophie-code as an editable path source. A
normal `sophie` window does not have it.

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
The pipeline needs numpy 1.x, and `polygon-api-client` caps `certifi`, which keeps `deepagents` below the release
that needs `certifi>=2026.10` (uv resolves that by itself: 0.7.32 on 2026-12-24). SOPHIE's quant tools need newer
libraries. The research plugins therefore live in sophie-code's environment and the data plugin in the
pipeline's. They share data through files (the archive, status files, the dataset registry), never through
imports. The equity panel moved out of the pipeline to sophie-factor-research for this reason.

## Changing it
Keep the public API it uses stable (`from sophie_code import Plugin, PluginContext`). The pipeline moved from Poetry
to uv on 2026-12-24: `uv sync`, `uv run python <script>`, tests with `.venv/Scripts/python.exe -m pytest test`. The
scheduled tasks run `.venv\Scripts\python.exe` directly.

## Planned: SOPHIE controls the pipeline from any window
sophie-pipeline `docs/plans/sophie-plugin.md` (design). It covers:
- a job registry (`jobs.toml`);
- a small `pipeline` plugin in SOPHIE's env that runs jobs through the pipeline's own python in a subprocess,
  behind approvals and per-job locks;
- the `pipeline_status`, `pipeline_logs`, `pipeline_run` and `pipeline_ask` tools, `/pipeline`, and a Pipeline
  viewer tab.

Writes to Postgres (what the Sophie site reads) only ever run after the user approves them.

## Related
- [[how-to-develop/plugins|Plugins and extension points]]
- [[how-to-develop/research-plugins|Research plugins]]
- [[how-it-works/quant-research|Quant research]]
