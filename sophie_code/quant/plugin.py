"""The built-in quant plugin (plugins.BUILTIN): tools, prompt section and /quant. Off, quietly, when
the `quant` extra (pandas, duckdb, pyarrow) is not installed."""

from __future__ import annotations

import importlib.util

from sophie_code.extensions.plugins import Plugin, PluginContext, SlashCommand

PROMPT = """## Quant research (datasets, backtests)
A new research question (a strategy, factor or allocation idea) follows the nine steps of `research/rules` in your own wiki, in its own
project: with none open, propose the user opens one (`/project <name>`). A single run the user asks for needs no project.
For any backtest or strategy test, use the quant tools; do NOT write your own backtest loop.
1. `datasets` to see the data (register a file with `dataset_add`).
2. `backtest_guide(engine)` before the first run with an engine (options: option strategies on a
   chain via optopsy; qlib: cross-sectional alpha models via Microsoft qlib).
3. `backtest(spec)` for one run; vary one thing at a time. To tune, `sweep(spec, grid, oos_start)`
   instead of many backtests: it picks on in-sample dates only and reports the Deflated Sharpe.
   `runs` to list / show / compare / tearsheet.
4. Before calling anything an edge, hold out the latest period: tune on the dates before
   `oos_start`, then judge the out-of-sample column only.
Inside a project every run is a trial in its ledger (`trials`): judge a chosen result with the deflated
Sharpe at that count, not the sweep's alone; a frozen project refuses runs past its freeze date.
Report numbers exactly as the tools return them, always with their warnings. A result is in-sample
unless it was tested on dates the choices were not tuned on; say so. Few trades or PSR < 0.95 means
the edge is not established."""


def tag_runs(home, project: str, run_ids: list[str]) -> str:
    """Put stored runs under a project: the fix for the runs `/project check` finds in none."""
    from sophie_code.projects.store import ProjectStore
    from sophie_code.quant.store import RunStore

    p, store = ProjectStore(home).find(project), RunStore.open(home)
    if p is None or store is None:
        return f"No project {project!r} (see /project)." if p is None else "No stored runs yet."
    found = {i: store.get(i) for i in run_ids}
    for r in found.values():
        if r:
            store.tag(r["run_id"], p.slug)
    missing = [i for i, r in found.items() if r is None]
    return (f"{len(found) - len(missing)} run(s) now belong to {p.slug}."
            + (f" Not found, or more than one run starts so: {', '.join(missing)}." if missing else ""))


def _command(tools: dict, home=None) -> SlashCommand:
    def run(app, arg: str):
        sub, _, rest = arg.strip().partition(" ")
        rest = rest.strip()
        sub = sub.lower()
        if sub in ("", "status"):
            app.markdown(tools["quant_setup"].invoke({"task": "status"}))
        elif sub == "datasets":
            app.markdown(tools["datasets"].invoke({"action": "describe", "name": rest} if rest else {"action": "list"}))
        elif sub == "runs":
            app.markdown(tools["runs"].invoke({"action": "list", "name": rest}))
        elif sub in ("run", "show") and rest:
            app.markdown(tools["runs"].invoke({"action": "show", "ids": [rest]}))
        elif sub == "tag" and len(rest.split()) > 1:
            project, *ids = rest.split()
            app.info(tag_runs(home, project, ids))
        elif sub == "compare" and rest:
            app.markdown(tools["runs"].invoke({"action": "compare", "ids": rest.split()}))
        elif sub == "tearsheet" and rest:
            app.info("building the tearsheet…")

            def shown(text: str) -> None:
                app.markdown(text)
                marker = "HTML tearsheet: `"
                if marker in text:  # open the report in the browser, like /wiki viewer
                    import webbrowser
                    from pathlib import Path

                    webbrowser.open(Path(text.rsplit(marker, 1)[-1].rstrip("`")).as_uri())

            # QuantStats takes seconds: off the UI thread
            app.background(lambda: tools["runs"].invoke({"action": "tearsheet", "ids": [rest]}), shown)
        elif sub == "guide":
            app.markdown(tools["backtest_guide"].invoke({"engine": rest}))
        else:
            app.info("usage: /quant [status | datasets [name] | runs [name] | run <id> | compare <id> <id>... "
                     "| tearsheet <id> | tag <project> <id>... | guide [engine]]")

    return SlashCommand(
        name="/quant", usage="/quant [status|datasets|runs|run <id>|compare <ids>|tearsheet <id>|tag <project> <ids>|guide [engine]]",
        help="Quant research: datasets, engines, stored backtest runs and comparisons",
        run=run, group="Project & knowledge",
    )


def load(ctx: PluginContext) -> Plugin | None:
    if any(importlib.util.find_spec(m) is None for m in ("pandas", "duckdb", "pyarrow")):
        return None
    from sophie_code.quant import datasets
    from sophie_code.quant.home import QuantHome
    from sophie_code.quant.tools import ASK_BEFORE, make_tools

    home = QuantHome.from_settings(ctx.settings)
    tools = make_tools(home, project=getattr(ctx.settings, "project", None))
    try:
        n = len(datasets.list_datasets(home))
    except datasets.DatasetError:
        n = 0
    return Plugin(
        name="quant", tools=tools, ask_before=list(ASK_BEFORE), prompt=PROMPT,
        commands=[_command({t.name: t for t in tools}, ctx.settings.home)],
        banner=f"quant: {n} dataset{'s' if n != 1 else ''} (/quant)",
        badge=f"{n} dataset{'s' if n != 1 else ''}",
    )
