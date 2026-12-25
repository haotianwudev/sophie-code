"""Quant from the command line (the same code the agent's tools call):

    python -m sophie_code.quant status
    python -m sophie_code.quant datasets [name]
    python -m sophie_code.quant add <name> <path> <role> [--table T] [--map std=src ...] [--desc TEXT]
                                                          [--spot <bars dataset>] [--status <status.json>]
    python -m sophie_code.quant guide [engine]
    python -m sophie_code.quant run <spec.json|spec.yaml> [--force]
    python -m sophie_code.quant runs [name] | show <id> | compare <id> <id> ... | tearsheet <id>
    python -m sophie_code.quant sweep <spec.json> <grid.json> [--oos D] [--trials N] [--objective sharpe]
    python -m sophie_code.quant install-qlib
    python -m sophie_code.quant build-qlib <bars dataset> [--name N] [--start D] [--end D] [--overwrite]
                                                          [--benchmark <bars dataset>]
                                                          [--fundamentals <dataset>] [--membership <dataset>]
    python -m sophie_code.quant to-parquet <dataset> [--name N] [--out DIR] [--overwrite]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sophie_code.config import Settings, init_home
from sophie_code.quant.home import QuantHome
from sophie_code.quant.tools import make_tools


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sophie_code.quant")
    ap.add_argument("cmd")
    ap.add_argument("args", nargs="*")
    ap.add_argument("--table", default="")
    ap.add_argument("--map", nargs="*", default=[])
    ap.add_argument("--desc", default="")
    ap.add_argument("--spot", default="")
    ap.add_argument("--status", default="")
    ap.add_argument("--name", default="")
    ap.add_argument("--start", default="")
    ap.add_argument("--end", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--benchmark", default="")
    ap.add_argument("--fundamentals", default="")
    ap.add_argument("--membership", default="")
    ap.add_argument("--oos", default="")
    ap.add_argument("--trials", type=int, default=0)
    ap.add_argument("--objective", default="sharpe")
    a = ap.parse_args(argv)
    init_home(Settings().home)
    home = QuantHome.from_settings(Settings())
    t = {tool.name: tool for tool in make_tools(home)}
    c, args = a.cmd, a.args
    if c == "status":
        out = t["quant_setup"].invoke({"task": "status"})
    elif c == "datasets":
        out = t["datasets"].invoke({"action": "describe", "name": args[0]} if args else {"action": "list"})
    elif c == "add" and len(args) == 3:
        mapping = dict(m.split("=", 1) for m in a.map)
        out = t["dataset_add"].invoke({"name": args[0], "path": args[1], "role": args[2], "table": a.table,
                                       "columns": mapping, "description": a.desc, "spot": a.spot,
                                       "status": a.status})
    elif c == "guide":
        out = t["backtest_guide"].invoke({"engine": args[0] if args else ""})
    elif c == "run" and args:
        out = t["backtest"].invoke({"spec": Path(args[0]).read_text(encoding="utf-8"), "force": a.force})
    elif c == "runs":
        out = t["runs"].invoke({"action": "list", "name": args[0] if args else ""})
    elif c == "show" and args:
        out = t["runs"].invoke({"action": "show", "ids": args})
    elif c == "compare" and len(args) >= 2:
        out = t["runs"].invoke({"action": "compare", "ids": args})
    elif c == "sweep" and len(args) == 2:
        import json as _json

        out = t["sweep"].invoke({"spec": Path(args[0]).read_text(encoding="utf-8"),
                                 "grid": _json.loads(Path(args[1]).read_text(encoding="utf-8")),
                                 "oos_start": a.oos, "n_trials": a.trials, "objective": a.objective})
    elif c == "tearsheet" and args:
        out = t["runs"].invoke({"action": "tearsheet", "ids": [args[0]]})
    elif c == "install-qlib":
        out = t["quant_setup"].invoke({"task": "install_qlib"})
    elif c == "build-qlib" and args:
        out = t["quant_setup"].invoke({"task": "build_qlib_data", "dataset": args[0], "name": a.name,
                                       "start": a.start, "end": a.end, "overwrite": a.overwrite,
                                       "benchmark": a.benchmark, "fundamentals": a.fundamentals,
                                       "membership": a.membership})
    elif c == "to-parquet" and args:
        from sophie_code.quant import datasets as ds_mod
        from sophie_code.quant.tools import format_parquet

        try:
            _, meta = ds_mod.to_parquet(home, args[0], out_dir=a.out or None, register_as=a.name or None,
                                        overwrite=a.overwrite)
            out = format_parquet(meta)
        except (ds_mod.DatasetError, FileExistsError) as exc:
            out = f"Error: {exc}"
    else:
        print(__doc__)
        return 2
    print(out)
    return 1 if str(out).startswith(("Error", "Failed", "The engine failed")) else 0


if __name__ == "__main__":
    sys.exit(main())
