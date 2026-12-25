---
path: how-to-develop/pipeline-plugin
title: "The pipeline plugin (sophie-pipeline plugin/)"
field: how-to-develop
type: component
date: 2026-12-24
summary: "How SOPHIE controls the data pipeline: jobs.toml as the registry, the small plugin package in SOPHIE's env, subprocess runs with the pipeline's own python, background runs under locks, the approval that must repeat what a run overwrites, sophie_agent.ask, the Pipeline tab, tests."
topics: ["pipeline plugin", "sophie-pipeline-plugin", "jobs.toml", "runner.py", "sophie_agent.ask", "core_agent", "schtasks", "locks", "pipeline extra", "subdirectory git source"]
related: [how-to-develop/sophie-data-plugin, how-to-develop/research-plugins, how-to-develop/plugins, how-it-works/pipeline]
---

## Overview
The pipeline and SOPHIE cannot share an environment: the pipeline has numpy 1.x and its own caps. So the plugin
that lets SOPHIE control the pipeline is a small package in SOPHIE's environment that reaches the pipeline only
through the pipeline's own python, in a subprocess, the way `IsolatedEngine` reaches qlib. It is `plugin/` in the
sophie-pipeline repo (`sophie-pipeline-plugin`, 0.1.0), installed as SOPHIE's `pipeline` extra: a git source with
`subdirectory = "plugin"`, so none of the pipeline's dependencies come with it. Design and the user's decisions:
sophie-pipeline `docs/plans/sophie-plugin.md`. What it does for users: [[how-it-works/pipeline|The data pipeline]].

## The parts
| File | Job |
|---|---|
| `jobs.toml` (pipeline root) | the one registry of jobs. Each job has `about`, `run`, `dry_run`, `writes` (local / postgres / cloud), `overwrites`, `status`, `log`, `task`, `takes` and `timeout`. A new ETL is an entry here; `test/test_jobs.py` checks every entry |
| `plugin/sophie_pipeline_plugin/jobs.py` | stdlib only: `load` (validated), `state` (status file, `schtasks /query` read-only, SOPHIE's last run, `running`), `log_tail`, `dry_run` (waits, captured), `start` (background run under `logs/sophie-locks/<job>.json`; refuses cloud jobs, a wrong `overwrites`, a running job); CLI `python -m sophie_pipeline_plugin.jobs list|status|dry-run` |
| `runner.py` | run by the pipeline's python: runs the job, writes `logs/sophie-runs/<job>-<time>.json` (exit, times), removes the lock whatever happens |
| `tools.py` | `pipeline_status`, `pipeline_logs`, `pipeline_dry_run`, `pipeline_run`* (asks first), `pipeline_ask`; every reply ends with `Next:` (`next_for` is shared with the `/pipeline` card) |
| `plugin.py` | `load`: `require_api(1)`; off without a checkout or its `.venv`; `/pipeline` via `list_command`; in point-in-time mode only status, logs and ask (forced to the session's date) |
| `viewer.py` | the Pipeline tab (`shared_header=True`): `/api/pipeline`, `/api/pipeline/log?job=` (name validated) |
| `sophie_agent/ask.py` (pipeline) | one question to a core agent on SOPHIE's model, from SOPHIE's own settings: `deep/plugin.py:core_agent`, shared with the `sophie-data` window's subagents |

## How a real run is guarded
1. Only names in `jobs.toml` are accepted. The model passes no command or arguments.
2. `overwrites` must repeat the job's own text (whitespace aside). The approval box therefore shows what the run
   replaces, and a model that has not read it is refused.
3. `pipeline_run` is in `ask_before`: ask and plan mode stop for approval. The prompt says to start a `postgres`
   job only when the user asked for that run, even in auto mode.
4. The job's lock, or its scheduled task in state Running, refuses a second start. A lock older than twice the
   job's timeout is stale.
5. The subprocess gets `clean_env()`, runs in the checkout, and is detached, so a 40-minute job never holds a
   tool call.

## Finding the checkout
`SOPHIE_PIPELINE_DIR` (SOPHIE's `.env`), else a `sophie-pipeline` folder next to sophie-code's checkout. The plugin
is off when neither has a `jobs.toml` and a `.venv`.

## Tests
- `plugin/tests/` (8): a fake checkout and a fake `schtasks`, with SOPHIE's python standing in for the pipeline's.
  They cover the registry's refusals, state, dry runs, a real background run end to end (lock, record, output),
  every refusal of `start`, the tools' next steps, `as_of` forcing, the plugin's subsets and `/pipeline`, and the
  viewer routes.
- The pipeline's `test/test_jobs.py` checks the real registry.
- sophie-code's CI `plugins` job runs `plugin/tests` too.

## Related
- [[how-to-develop/sophie-data-plugin|The Sophie data plugin]] (the full core agents, in the pipeline's own window)
- [[how-to-develop/research-plugins|Research plugins]] (the kit this is built on)
- [[how-to-develop/plugins|Plugins and extension points]]
- [[how-it-works/pipeline|The data pipeline (how it works)]]
