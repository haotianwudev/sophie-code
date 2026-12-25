---
path: how-to-develop/testing
title: "Testing: offline and live"
field: how-to-develop
type: workflow
date: 2026-12-24
summary: "The offline suite and what each test file covers, live checks on the real model and UI, and the definition of done."
topics: ["tests", "pytest", "live check", "pilot", "definition of done"]
related: [how-to-develop/changing-sophie, how-to-develop/recipes]
---

## Overview
The offline suite needs no model, network or machine state; live checks cover what the model or UI touches.

## Offline
(`uv run pytest -q`; always run before committing):
- `tests/conftest.py::scripted(*AIMessages)` is a fake chat model that replays the given messages
  through the real deepagents graph.
  - It must be built with `disable_streaming=True`: the fake cannot stream tool-call messages, and
    the TUI streams.
- `test_agent.py` covers the graph and approvals through `run_once`.
- `test_parts.py` covers providers, reasoning, plugins, skills, help, `.env`.
- `test_documents.py` builds a sample of every format (a PDF is written by hand) and checks each
  reader. It also checks `view_image` with a model that records what it was sent.
- `test_titles.py`: when a title is due, cleanup, and the TUI titling a conversation after turn one.
- `test_errors.py`:
  - a raising tool becomes an error result
  - a failed turn gets a report and recovers
  - a raising command keeps the app alive
  - a startup failure writes a report
  - a transient error is retried in place
  - connection errors are recognised through the cause chain
- `test_midturn.py`: mid-turn delivery after a tool result, a late message starting the next turn,
  Esc returning queued messages, `/btw` leaving the thread untouched.
- `test_sql.py`: aggregates, writes impossible (even `WITH … DELETE`), row caps, schema summary.
- `test_mcp.py`: a real stdio server (`tests/fixtures/echo_mcp.py`), config merging and `${VAR}`,
  approvals, trust, a broken server, `/mcp`.
- `test_look.py`: activity verbs, doodle frames, spinner and splash text, startup through the
  splash, a startup failure staying on screen.
- `test_web.py`: a blip and a 503 retried, a 404 not, `web_fetch` refusing binaries unread.
- `test_prompt.py`: Enter sends a multi-line message intact; Shift+Enter, Ctrl+J and `\`+Enter add
  lines.
- `test_structure.py`: `ui/` is a leaf, imports are absolute, every subpackage documents its job.
- `test_tui.py` drives `SophieApp` headlessly with `app.run_test()`. It covers modes, plan flow,
  Ctrl+C/Ctrl+D and resume.
- `test_projects.py`: the store (slugs, threads order, progress parsing), the plugin (prompt, tools,
  thread id from the run config, project skills first), quant run tagging, `/project` through the
  real TUI (open in the project folder, card, thread tracked, off) and a fake app (create, list,
  save, reserved names), one-shot tracking, the viewer's Projects tab.
- `test_quant_research.py`: sweeps on a fake registered engine (in-sample-only scoring beats a
  trade that closes after the cut, study identity and resume, failed / empty trials, refusals),
  DSR, tearsheets (closed-trade warning, no duplicated metrics, threads, old runs' basis).
- `test_viewer.py` / `test_wiki_viewer.py`: Wiki and SQLite tabs, allowlisted ids, read-only SQL,
  DNS rebinding and cross-site POST refusals, non-finite values, the Runs tab and tearsheet route,
  live pushes, `viewer_sql` with dataset names and the configured wiki, `/viewer`.
- `test_quant.py` builds a synthetic option chain in SQLite (Black-Scholes prices, mapped column
  names) and synthetic bars: dataset registry and pushdown, qlib bin layout, spec ids, metrics, the
  options engine end to end (cache, compare, refusals), qlib's look-ahead checks without qlib, the
  worker's imports, tools and plugin. Tests needing optopsy skip where it cannot install.

## Live
(needs the model; do this for anything the model or UI touches):
- `uv run sophie --check`
- one-shot: `uv run sophie -n "<task>" --auto-approve` in a scratch folder with a planted bug, then
  check the file and its tests
- TUI: `scripts/dev/pilot.py <outdir> <workspace> "<prompt>" [--plan]` drives the real app on the
  real model and saves SVG screenshots. Turn them into PNG with headless Chrome
  (`chrome --headless=new --screenshot=out.png --window-size=1500,1150 file:///.../x.svg`) and
  look at them. The pilot uses its own SOPHIE_HOME: copy `quant/datasets.json` into
  `<outdir>/home/quant/` first for a backtest prompt.
- Quant engines against real data (CI cannot install qlib):
  `uv run python -m sophie_code.quant run <spec.json> --force` for the options engine on
  `spx_2021` and the qlib engine on `us_largecap_qlib` (examples in `backtest_guide`). Any change to
  an engine's logic bumps the `/N` in its `version()`, so old stored runs are not reused.

## Definition of done
offline suite green; a live check for anything touching the model or UI;
PROGRESS entry; DESIGN/MANUAL updated where relevant; committed and pushed.

## Related
- [[how-to-develop/changing-sophie|Changing SOPHIE: the rules]]
- [[how-to-develop/recipes|Recipes]]
