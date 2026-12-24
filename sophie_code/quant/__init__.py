"""Quant research for SOPHIE: named datasets, pluggable backtest engines, one results store.

The model never writes a backtest loop. It fills in a *spec* (engine + dataset + params), a tested
engine runs it, and the runner computes the same metrics and red flags for every engine:

    spec (dict / JSON / YAML)
      └── runner.run_spec ── datasets.Dataset (SQLite / Parquet / CSV / qlib dir, by name)
            ├── engines.get(spec.engine).check(...)   errors stop the run, warnings travel with it
            ├── engine.run(...) -> EngineResult       daily equity (+ trades), engine metrics
            ├── metrics.standard(...) + metrics.flags(...)
            └── store.RunStore                        runs.sqlite + runs/<run_id>/ (parquet)

Engines:
- options  optopsy (in-process): 40 option strategies on an option-chain dataset.
- qlib     Microsoft qlib, out of process in its own environment (its dependencies would break
           SOPHIE's): alpha models (Alpha158/Alpha360 + LightGBM/linear) on a bars dataset turned
           into qlib's binary format by qlib_data.build.

A new engine is one module in engines/ with a class following engines.Engine, registered in
engines.engine_classes(). Everything here needs the `quant` extra (pandas, duckdb, pyarrow, optopsy); the
plugin (plugin.py) quietly stays off without it.
"""
