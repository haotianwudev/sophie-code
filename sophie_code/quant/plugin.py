"""The built-in quant plugin (plugins.BUILTIN): tools, prompt section and /quant. Off, quietly, when
the `quant` extra (pandas, duckdb, pyarrow) is not installed."""

from __future__ import annotations

import importlib.util

from sophie_code.extensions.plugins import Plugin, PluginContext, SlashCommand

PROMPT = """## Quant research (datasets, backtests)
For any backtest or strategy test, use the quant tools; do NOT write your own backtest loop.
1. `datasets` to see the data (register a file with `dataset_add`).
2. `backtest_guide(engine)` before the first run with an engine (options: option strategies on a
   chain via optopsy; qlib: cross-sectional alpha models via Microsoft qlib).
3. `backtest(spec)`; vary one thing at a time; `runs` to list / show / compare.
4. Before calling anything an edge, hold out the latest period: tune on the dates before
   `oos_start`, then judge the out-of-sample column only.
Report numbers exactly as the tools return them, always with their warnings. A result is in-sample
unless it was tested on dates the choices were not tuned on; say so. Few trades or PSR < 0.95 means
the edge is not established."""


def _command(tools: dict) -> SlashCommand:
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
        elif sub == "compare" and rest:
            app.markdown(tools["runs"].invoke({"action": "compare", "ids": rest.split()}))
        elif sub == "guide":
            app.markdown(tools["backtest_guide"].invoke({"engine": rest}))
        else:
            app.info("usage: /quant [status | datasets [name] | runs [name] | run <id> | compare <id> <id>... | guide [engine]]")

    return SlashCommand(
        name="/quant", usage="/quant [status|datasets|runs|run <id>|compare <ids>|guide [engine]]",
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
    tools = make_tools(home)
    try:
        n = len(datasets.list_datasets(home))
    except datasets.DatasetError:
        n = 0
    return Plugin(
        name="quant", tools=tools, ask_before=list(ASK_BEFORE), prompt=PROMPT,
        commands=[_command({t.name: t for t in tools})],
        banner=f"quant: {n} dataset{'s' if n != 1 else ''} (/quant)",
    )
