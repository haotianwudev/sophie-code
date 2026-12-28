"""The agent's quant tools. Few and coarse on purpose (a small local model drives them):

    datasets         list / describe registered datasets
    dataset_add      register a file as a dataset (asks first)
    backtest_guide   an engine's params, an example spec, its pitfalls
    backtest         run one spec (or fetch it from the store) and get metrics + red flags
    runs             list / show / compare / delete stored runs
    quant_setup      install_qlib | build_qlib_data | status (asks first)
"""

from __future__ import annotations

import json

from langchain_core.tools import tool

from sophie_code.projects.steps import run_note
from sophie_code.quant import datasets, engines, runner, setup, tearsheet
from sophie_code.quant import sweep as sweep_mod
from sophie_code.quant.home import QuantHome
from sophie_code.quant.spec import SpecError
from sophie_code.quant.store import RunStore

ASK_BEFORE = ["dataset_add", "quant_setup", "trials_freeze"]
EXPECTED = (datasets.DatasetError, SpecError, runner.RunError, FileExistsError)


def _fmt_describe(d: dict) -> str:
    lines = [f"**{d['name']}** ({d['role']}) `{d['path']}`"]
    if d.get("description"):
        lines.append(d["description"])
    for k in ("rows", "days", "instruments", "start", "end", "markets"):
        if d.get(k) is not None:
            lines.append(f"- {k}: {d[k]}")
    if d.get("columns"):
        lines.append(f"- columns: {', '.join(d['columns'])}")
    if d.get("mapping"):
        lines.append(f"- mapping (standard: source): {d['mapping']}")
    st = d.get("status")
    if st:
        head = "OK" if st["ok"] else "NEEDS ATTENTION"
        lines.append(f"- status ({st.get('as_of') or 'no time'}): {head}" + (f" - {st['summary']}" if st["summary"] else ""))
    return "\n".join(lines)


def format_parquet(meta: dict) -> str:
    ratio = (f", {meta['source_bytes'] / meta['parquet_bytes']:.1f}x smaller"
             if meta["source_bytes"] and meta["parquet_bytes"] else "")
    out = (f"Copied `{meta['source']}` to `{meta['dataset']}` at `{meta['path']}`: {meta['rows']:,} rows in "
           f"{meta['files']} file(s), {meta['parquet_bytes'] / 1e6:.1f} MB{ratio}; the source is unchanged.")
    if meta.get("rows_without_date"):
        out += f" {meta['rows_without_date']:,} rows had no date and were left out."
    return out


def format_qlib_build(ds, meta: dict) -> str:
    """The build_qlib_data reply: what was built, what is missing, and what to do next."""
    mk = ", ".join(f"{k} ({v})" for k, v in meta["markets"].items())
    out = [f"Built `{ds.name}` at `{ds.path}`: {meta['symbols']} symbols, {meta['days']} days, "
           f"{meta['start']} to {meta['end']}; markets: {mk}."]
    if meta.get("missing"):
        out.append("Members without prices (skipped; usually delisted, which a survivors-only price source lacks): "
                   + ", ".join(f"{k} {v}" for k, v in meta["missing"].items()) + ".")
    if meta.get("sectors"):
        out.append(f"$sector: {len(meta['sectors'])} sectors (codes in sophie_build.json).")
    if meta.get("fundamentals"):
        out.append("Fundamentals as daily fields, usable from each filing date, carried at most "
                   f"{meta['max_age']} trading days: " + ", ".join(f"${k} ({v} symbols)" for k, v in meta["fundamentals"].items()) + ".")
    out.append("Next: use the fields in qlib expressions (e.g. $close, $sector, a fundamental), and pass "
               "`market` to a backtest to use a point-in-time universe.")
    return "\n".join(out)


def make_tools(home: QuantHome, project: str | None = None) -> list:
    """`project`: the open project (Settings.project); every run made through these tools is tagged."""
    store = RunStore(home)

    @tool("datasets")
    def datasets_tool(action: str = "list", name: str = "") -> str:
        """Quant datasets registered with SOPHIE. action="list" names them all; action="describe" with
        a name gives rows, date range and columns. Use the name as a spec's "data"."""
        try:
            if action == "describe":
                return _fmt_describe(datasets.describe(datasets.get(home, name.strip().lower())))
            items = datasets.list_datasets(home)
            if not items:
                return ("No datasets yet. Register one with dataset_add (an option chain SQLite/Parquet, or "
                        "daily bars).")
            return "\n".join(f"- `{d.name}` ({d.role}) {d.description or d.path}" for d in items)
        except EXPECTED as exc:
            return f"Error: {exc}"

    @tool
    def dataset_add(name: str, path: str, role: str, table: str = "", columns: dict | None = None,
                    description: str = "", spot: str = "", status: str = "") -> str:
        """Register a data file as a named dataset for backtests.
        role: option_chain (needs quote_date, expiration, strike, option_type, bid, ask, delta,
        underlying_price), bars (date, symbol, close [, open, high, low, volume, factor, sector]),
        fundamentals (symbol, field, value, available: the date the value became known, e.g. a filing
        date [, period_end, form]), membership (symbol, start [, end, index]: index membership periods),
        qlib (a qlib provider folder) or table. path: a .sqlite/.db file (give table if it has several), a .parquet
        file or folder, or a .csv. columns maps standard names to the source's where they differ, e.g.
        {"quote_date": "biz_date", "option_type": "type"}. role series: one row per date, any columns
        (VIX, a feature matrix for entry filters). spot: for an option_chain without an
        underlying_price column, where the price comes from, joined by date: a bars dataset name (its
        close), or "series_name:column" (e.g. "spx_features:spx_close"); a chain that has its own
        underlying_price keeps it and the spot only fills gaps. status: a JSON file a sync job writes
        ({"ok", "summary", "synced_at"}); describe shows it and backtests warn when it is not ok."""
        try:
            spot_cfg = None
            if spot:
                sname, _, col = spot.partition(":")
                spot_cfg = {"dataset": sname.strip().lower(), **({"column": col.strip()} if col else {})}
            ds, warns = datasets.add(home, name, path, role, table or None, columns, description, spot_cfg,
                                     status or None)
        except EXPECTED as exc:
            return f"Error: {exc}"
        out = f"Registered `{ds.name}`.\n\n" + _fmt_describe(datasets.describe(ds))
        return out + ("\n\nWarnings:\n- " + "\n- ".join(warns) if warns else "")

    @tool
    def backtest_guide(engine: str = "") -> str:
        """How to write a backtest spec. With no engine: the engines and what each is for. With an
        engine name (options, qlib): its params, an example spec and its pitfalls. Read it before the
        first backtest with an engine."""
        found = engines.all_engines(home)
        name = engine.strip()
        if name in found:
            try:
                return found[name].guide()
            except Exception as exc:  # noqa: BLE001 - a broken guide is a bug to report, not a reason to stop
                return f"Error: the {name} engine's guide failed ({type(exc).__name__}: {exc}); this is a SOPHIE bug."
        lines = ([f"No engine {name!r}."] if name else []) + ["Spec: {name, engine, data, start, end, params}. Engines:"]
        for n, eng in found.items():
            ok, why = eng.available()
            lines.append(f"- `{n}` (reads a {eng.role} dataset): {eng.summary}" + ("" if ok else f" [not ready: {why}]"))
        if not found:
            lines.append("- none loaded" + (": " + "; ".join(engines.LOAD_ERRORS) if engines.LOAD_ERRORS else "")
                         + ". Restart SOPHIE if her packages were just updated.")
        elif engines.LOAD_ERRORS:
            lines.append("Not loaded: " + "; ".join(engines.LOAD_ERRORS))
        return "\n".join(lines)

    @tool
    def backtest(spec: dict | str, force: bool = False) -> str:
        """Run one backtest from a spec and return its metrics and red flags. The spec:
        {"name": "...", "engine": "options" | "qlib", "data": <dataset name>, "start": "YYYY-MM-DD",
        "end": "YYYY-MM-DD", "oos_start": "YYYY-MM-DD", "params": {engine params, see backtest_guide}}.
        oos_start = the first date the params were NOT tuned on: metrics are then split into
        in-sample and out-of-sample. Without it the whole result is in-sample.
        The same spec on the same data is served from the store; force=True runs it again.
        Report the numbers exactly as returned, with the warnings; never compute or invent your own."""
        try:
            run = runner.run_spec(home, spec, force=force, project=project)
        except EXPECTED as exc:
            return f"Error: {exc}"
        except RuntimeError as exc:
            return f"The engine failed: {exc}"
        return runner.format_run(run, home) + run_note(home.root.parent, project)

    @tool
    def sweep(spec: dict | str, grid: dict, oos_start: str = "", objective: str = "sharpe", n_trials: int = 0,
              study_name: str = "") -> str:
        """Tune params: try every combination in `grid` (lists, e.g. {"exit_dte": [14, 21],
        "take_profit": [0.5, 0.75]}; or {"low": 0.2, "high": 0.4} ranges, sampled n_trials times,
        default 20) on the base `spec`, choose the best by `objective` (sharpe, cagr, psr,
        total_return) using ONLY dates before `oos_start`, then run the winner over the whole period
        so its out-of-sample column is the honest result. Reports the Deflated Sharpe (luck-adjusted
        for the number of trials). Always give oos_start (or put it in the spec); the same sweep
        again resumes instead of starting over."""
        try:
            res = sweep_mod.run_sweep(home, spec, grid, oos_start=oos_start or None, n_trials=n_trials or None,
                                      project=project,
                                      objective=objective, study_name=study_name or None)
        except EXPECTED as exc:
            return f"Error: {exc}"
        except RuntimeError as exc:
            return f"The engine failed: {exc}"
        return sweep_mod.format_sweep(res, home) + run_note(home.root.parent, project)

    @tool
    def runs(action: str = "list", ids: list[str] | None = None, name: str = "", engine: str = "",
             data: str = "", limit: int = 20, this_project: bool = True) -> str:
        """Stored backtest runs. action:
        - "list" (newest first; filter by name, engine, data; inside a project only its runs unless
          this_project=False)
        - "show" (one id: metrics, warnings, spec, first trades)
        - "compare" (2+ ids side by side, with the params that differ)
        - "tearsheet" (one id: QuantStats risk summary + HTML tearsheet path)
        - "delete" (ids)."""
        ids = [i for i in (ids or []) if i]
        if action == "tearsheet":
            if not ids:
                return "Error: give ids=[<run id>]"
            try:
                m = tearsheet.summary(home, ids[0])
                path = tearsheet.html_report(home, ids[0])
            except Exception as exc:  # noqa: BLE001
                return f"Error: {exc}"
            return tearsheet.format_summary(m) + f"\n\nHTML tearsheet: `{path}`"
        if action == "show":
            if not ids:
                return "Error: give ids=[<run id>]"
            run = store.get(ids[0])
            if not run:
                return f"Error: no single run matches {ids[0]!r}"
            out = runner.format_run(run, home) + "\n\nSpec:\n```json\n" + json.dumps(run["spec"], indent=1) + "\n```"
            trades = store.trades(run["run_id"])
            if trades is not None and len(trades):
                cols = [c for c in ("entry_date", "exit_date", "description", "exit_type", "pnl") if c in trades.columns]
                out += "\n\nFirst trades:\n" + trades[cols].head(10).to_string(index=False)
            return out
        if action == "compare":
            found = [store.get(i) for i in ids]
            missing = [i for i, r in zip(ids, found) if not r]
            if missing or len(found) < 2:
                return f"Error: need 2+ existing run ids (not found: {missing})"
            return runner.format_compare(found)
        if action == "delete":
            gone = [i for i in ids if store.delete(i)]
            return f"Deleted {len(gone)} run(s)."
        rows = store.list(name=name or None, engine=engine or None, data=data or None, limit=limit,
                          project=project if this_project else None)
        if not rows:
            return "No runs stored yet."
        lines = ["| id | name | engine | data | period | sharpe | total return | trades | flags |", "|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            m = r["metrics"]
            lines.append(f"| `{r['run_id']}` | {r['spec'].get('name', '')} | {r['engine']} | {r['data']} | "
                         f"{m.get('start')}→{m.get('end')} | {runner.metrics.fmt(m.get('sharpe'))} | "
                         f"{runner.metrics.fmt(m.get('total_return'), 'total_return')} | {m.get('trades', '-')} | "
                         f"{len(r['warnings'])} |")
        return "\n".join(lines)

    @tool
    def quant_setup(task: str, dataset: str = "", name: str = "", start: str = "", end: str = "",
                    overwrite: bool = False, markets: dict | None = None, benchmark: str = "",
                    fundamentals: str = "", membership: str = "") -> str:
        """Quant setup. task="status": engines, datasets, paths. task="install_qlib": create the
        separate qlib environment (a few minutes, downloads packages). task="build_qlib_data": turn a
        bars dataset into a qlib folder (registered as dataset `name`, default <dataset>_qlib), for
        the qlib engine. task="to_parquet": copy a SQLite/CSV/Parquet dataset into ZSTD Parquet
        partitioned by year (registered as `name`, default <dataset>_pq; the source is untouched); use
        it for big market data, SQLite stays for SOPHIE's own state. For build_qlib_data: optional start/end, overwrite=True to rebuild; markets = extra instrument
        lists {"tech": ["AAPL", "MSFT"]} or membership periods {"sp500": [["AAPL", "2010-01-04",
        "2025-12-30"]]}; benchmark = another bars dataset to add (e.g. one holding SPY);
        fundamentals = a fundamentals dataset (point in time: each field becomes a daily $<field>, usable from
        its filing date); membership = a membership dataset (each index becomes a point-in-time market; members
        without prices are skipped and counted). A `sector` column on the bars becomes $sector."""
        try:
            if task == "install_qlib":
                return setup.install_qlib(home)
            if task == "to_parquet":
                dest, meta = datasets.to_parquet(home, dataset.strip().lower(), register_as=name.strip() or None,
                                                 overwrite=overwrite)
                return format_parquet(meta)
            if task == "build_qlib_data":
                ds, meta = setup.build_qlib_data(home, dataset.strip().lower(), name.strip() or None,
                                                 start or None, end or None, overwrite, markets,
                                                 benchmark.strip().lower() or None,
                                                 fundamentals.strip().lower() or None, membership.strip().lower() or None)
                return format_qlib_build(ds, meta)
            return setup.status(home)
        except EXPECTED as exc:
            return f"Error: {exc}"
        except RuntimeError as exc:
            return f"Failed: {exc}"

    @tool
    def trials(action: str = "status", limit: int = 30) -> str:
        """The open project's trial ledger: every backtest, sweep trial and study run in the project counts.
        action "status": distinct designs tried (the n_trials the deflated Sharpe must use), attempts by status,
        and the freeze; "list": the latest attempts. Use the count when judging any result chosen in the project."""
        from sophie_code.quant.trials import TrialLedger, format_summary

        if not project:
            return "No project open: the ledger counts trials per project. Open one with /project."
        led = TrialLedger(home)
        if action == "list":
            rows = led.rows(project, limit)
            if not rows:
                return "No trials logged in this project yet."
            lines = ["| when | run | design | status | kind | name |", "|---|---|---|---|---|---|"]
            for r in rows:
                name = json.loads(r["spec"]).get("name", "") if r["spec"] else ""
                lines.append(f"| {r['created']} | `{r['run_id']}` | `{r['design']}` | {r['status']} | {r['kind']} | {name} |")
            return "\n".join(lines)
        return format_summary(led.summary(project))

    @tool
    def trials_freeze(freeze_date: str, forward_run_ids: list[str], note: str = "") -> str:
        """Freeze the open project's research at `freeze_date` (YYYY-MM-DD, usually the last date selection used):
        from then on a run ending after it is refused unless its design is one of `forward_run_ids` (stored runs whose
        engine, data and params are the strategies to forward-test). Asks first; a freeze cannot move later."""
        from sophie_code.quant.spec import Spec, _date
        from sophie_code.quant.trials import FreezeError, TrialLedger, format_summary

        if not project:
            return "No project open: a freeze belongs to a project."
        try:
            day = _date(freeze_date)
            designs = []
            for rid in forward_run_ids or []:
                run = store.get(rid)
                if not run:
                    return f"Error: no single run matches {rid!r}"
                raw = {k: v for k, v in run["spec"].items() if k != "engine_version"}
                designs.append(Spec.parse(raw).design_hash())
            led = TrialLedger(home)
            led.freeze(project, day, designs, note)
        except (EXPECTED + (FreezeError,)) as exc:
            return f"Error: {exc}"
        return format_summary(led.summary(project)) + ("\nNext: run each registered design over dates after the "
                                                       "freeze (its forward test); every other run must end by "
                                                       f"{day}.")

    return [datasets_tool, dataset_add, backtest_guide, backtest, sweep, runs, quant_setup, trials, trials_freeze]
