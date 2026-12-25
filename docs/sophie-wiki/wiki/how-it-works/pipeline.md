---
path: how-it-works/pipeline
title: "The data pipeline: jobs, status, runs (/pipeline)"
field: how-it-works
type: component
date: 2026-12-24
summary: "What SOPHIE can see and do with the Sophie data pipeline from any window: each job's state and scheduled runs, logs, dry runs, real runs after you approve them, questions to the core Sophie agents; /pipeline and the viewer's Pipeline tab."
topics: ["pipeline", "sophie-pipeline", "jobs", "pipeline_status", "pipeline_logs", "pipeline_dry_run", "pipeline_run", "pipeline_ask", "/pipeline", "Pipeline tab", "scheduled tasks", "spx-chain-sync", "weekly-upload", "approval"]
related: [how-it-works/quant-research, how-it-works/option-research, how-to-develop/pipeline-plugin]
---

## Overview
sophie-pipeline is the data side of Sophie. It feeds the Sophie website and app (Postgres) and SOPHIE's own datasets
(the SPX chain archive). The `pipeline` plugin, installed with SOPHIE as her `pipeline` extra, lets any SOPHIE window
see its jobs and, when you ask, run them. How it is built: [[how-to-develop/pipeline-plugin|The pipeline plugin (for
developers)]].

## The jobs
They are listed in the pipeline's `jobs.toml`:
- `spx-chain-sync` (local: the chain archive; has a dry run);
- `weekly-upload`, `investment-clock`, `quant-trending`, `vol-regime` (postgres: what the website reads);
- `spx-snapshot` (Cloud Run: dry run only from here).

Each job says what a real run overwrites.

## Ask in plain words
| Ask / type | What happens |
|---|---|
| "did last night's chain sync work?", `/pipeline status` | `pipeline_status`: each job's status file, its scheduled task (last run, result, next run), SOPHIE's last run of it, and whether it is running now |
| `/pipeline`, `/pipeline <n>` | the jobs as a numbered list; a job's card: its state, what it overwrites, the last log lines |
| "why did it fail?" | `pipeline_logs`: the tail of the job's newest log |
| "check the chain sync" | `pipeline_dry_run`: the job end to end, nothing written |
| "sync the chain now", "rerun the weekly upload" | `pipeline_run`: **asks you first**, and the approval repeats what the run overwrites. It runs in the background; check it with `pipeline_status` or `pipeline_logs` |
| "ask the quant agent for the newest SPX close" | `pipeline_ask`: one question to a core Sophie agent (`sophie-core`, `option-strategist`, `quant`) in the pipeline's environment |

## The rules
- A real run always needs your approval. A `postgres` job changes what the website and app show, so SOPHIE starts
  one only when you asked for that run, even in auto mode.
- A job that is running (its scheduled task, or a run SOPHIE started) is not started again.
- Cloud Run jobs are not run from here, and their logs are not read (the user's call, 2026-12-24).
- The scheduled tasks are yours. SOPHIE reads them and never creates, changes or deletes them.
- In point-in-time mode (`--as-of`) she can read status and logs and ask the core agents as of that date, but she
  cannot run anything.

## The Pipeline tab
The viewer's **Pipeline** tab is read-only. It shows the jobs with their state, last and next scheduled runs, and
status summaries; click a job for what it overwrites and its log.

## Related
- [[how-it-works/quant-research|Quant research]] (the `spx_chain` dataset this keeps current)
- [[how-it-works/option-research|Option research]] (a stale chain sends you here)
- [[how-to-develop/pipeline-plugin|The pipeline plugin (for developers)]]
