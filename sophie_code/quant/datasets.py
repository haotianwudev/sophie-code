"""Named datasets: register a file once, then every engine reads it by name.

A dataset is a path plus a *role* that says what shape the engines can expect, and a column mapping
from the role's standard names to the source's own names (only for the ones that differ):

    option_chain  one row per contract per quote date (the options engine)
    bars          one row per symbol per date, OHLCV (qlib_data.build, the SPX price for chains)
    series        one row per date, any columns (VIX, a feature matrix for entry filters)
    qlib          a qlib provider folder (calendars/, instruments/, features/), built or downloaded
    table         anything else; described, not interpreted

Sources: SQLite (read-only, through the stdlib so an index on the date column is used), Parquet (a
file, or a folder read recursively with hive partitions) and CSV, both through DuckDB.
The registry is SOPHIE_HOME/quant/datasets.json; writes are locked and atomic.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from sophie_code.quant.home import QuantHome

ROLES: dict[str, dict] = {
    "option_chain": {
        "date": "quote_date",
        "required": ["quote_date", "expiration", "strike", "option_type", "bid", "ask", "delta", "underlying_price"],
        "optional": ["underlying_symbol", "volume", "open_interest", "implied_volatility", "gamma", "theta", "vega"],
    },
    "bars": {
        "date": "date",
        "required": ["date", "symbol", "close"],
        "optional": ["open", "high", "low", "volume", "factor", "vwap"],
    },
    # one row per date, any columns: VIX, rates, a research feature matrix (entry filters)
    "series": {"date": "date", "required": ["date"], "optional": []},
    "qlib": {"date": None, "required": [], "optional": []},
    "table": {"date": None, "required": [], "optional": []},
}
SQLITE_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".db3")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,63}$")
_LOCK = threading.Lock()


class DatasetError(ValueError):
    pass


@dataclass
class Dataset:
    name: str
    path: str
    role: str
    table: str | None = None
    columns: dict = field(default_factory=dict)  # standard name -> source column, only where they differ
    description: str = ""
    # option_chain without an underlying_price column: where the price comes from, joined by date when
    # the chain is loaded: {"dataset": <bars>, "symbol": "SPX"} (its close) or {"dataset": <series>,
    # "column": "spx_close"}
    spot: dict | None = None

    @property
    def p(self) -> Path:
        return Path(self.path)

    @property
    def kind(self) -> str:
        if self.role == "qlib":
            return "qlib"
        if self.p.suffix.lower() in SQLITE_SUFFIXES:
            return "sqlite"
        if self.p.is_dir() or self.p.suffix.lower() == ".parquet":
            return "parquet"
        if self.p.suffix.lower() in (".csv", ".txt", ".gz"):
            return "csv"
        raise DatasetError(f"{self.path}: cannot tell the format (expected .sqlite/.db, .parquet or a folder, .csv)")

    def src(self, std: str) -> str:
        return self.columns.get(std, std)

    @property
    def date_col(self) -> str | None:
        return ROLES[self.role]["date"]

    def fingerprint(self) -> str:
        """Changes when the data changes (size + modification time), so a run id never silently
        points at different data. A folder is summarised by its file count, total size, newest mtime;
        a qlib folder by its calendar, instrument lists and build record, which every (re)build
        rewrites, so a 5,000-symbol universe is not stat-ed file by file."""
        p = self.p
        if p.is_file():
            st = p.stat()
            return f"{st.st_size}:{st.st_mtime_ns}"
        if self.role == "qlib" and p.is_dir():
            parts = [p / "calendars" / "day.txt", p / "sophie_build.json", *sorted((p / "instruments").glob("*.txt"))]
            stats = [f"{f.name}={f.stat().st_size}:{f.stat().st_mtime_ns}" for f in parts if f.is_file()]
            if (p / "features").is_dir():
                stats.append(f"features={(p / 'features').stat().st_mtime_ns}")
            return "qlib:" + ",".join(stats)
        if p.is_dir():
            n = size = newest = 0
            for f in p.rglob("*"):
                if f.is_file():
                    st = f.stat()
                    n, size, newest = n + 1, size + st.st_size, max(newest, st.st_mtime_ns)
            return f"{n}:{size}:{newest}"
        return "missing"


# ---- registry ----------------------------------------------------------------------------------

def _read(home: QuantHome) -> dict:
    f = home.datasets_file
    if not f.is_file():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DatasetError(f"{f} is not valid JSON ({exc}); fix or delete it") from None


def _write(home: QuantHome, data: dict) -> None:
    from sophie_code.tools.config import _atomic_write

    home.root.mkdir(parents=True, exist_ok=True)
    _atomic_write(home.datasets_file, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def list_datasets(home: QuantHome) -> list[Dataset]:
    return [Dataset(name=k, **{f: v for f, v in d.items() if f != "name"}) for k, d in sorted(_read(home).items())]


def get(home: QuantHome, name: str) -> Dataset:
    data = _read(home)
    if name not in data:
        known = ", ".join(sorted(data)) or "none yet"
        raise DatasetError(f"no dataset named {name!r} (registered: {known}); add one with dataset_add")
    return Dataset(name=name, **{f: v for f, v in data[name].items() if f != "name"})


def add(home: QuantHome, name: str, path: str, role: str, table: str | None = None,
        columns: dict | None = None, description: str = "", spot: dict | str | None = None) -> tuple[Dataset, list[str]]:
    """Validate and register (or replace) a dataset. Returns it and any warnings; raises on errors."""
    name = name.strip().lower()
    if not NAME_RE.match(name):
        raise DatasetError("name: lowercase letters, digits, - and _ only (e.g. spx_2021)")
    if role not in ROLES:
        raise DatasetError(f"role must be one of {', '.join(ROLES)}")
    p = Path(path).expanduser()
    if not p.exists():
        raise DatasetError(f"{p} does not exist")
    if isinstance(spot, str):
        spot = {"dataset": spot} if spot.strip() else None
    ds = Dataset(name=name, path=str(p.resolve()), role=role, table=table, columns=dict(columns or {}),
                 description=description, spot=spot or None)
    warnings: list[str] = []
    if role == "qlib":
        for sub in ("calendars", "instruments", "features"):
            if not (p / sub).is_dir():
                raise DatasetError(f"{p} is not a qlib provider folder (no {sub}/)")
    else:
        if ds.kind == "sqlite" and not ds.table:
            tables = sqlite_tables(p)
            if len(tables) != 1:
                raise DatasetError(f"{p} has tables {tables}; say which one with table=")
            ds.table = tables[0]
        cols = source_columns(ds)
        bad = [s for s in ds.columns.values() if s not in cols]
        if bad:
            raise DatasetError(f"columns mapping names {bad}, which are not in the source ({', '.join(cols)})")
        missing = [c for c in ROLES[role]["required"] if ds.src(c) not in cols]
        if role == "option_chain" and "underlying_price" in missing:
            missing.remove("underlying_price")
            if ds.spot:
                src = get(home, ds.spot.get("dataset", ""))
                if src.role not in ("bars", "series"):
                    raise DatasetError(f"spot comes from a bars or series dataset; {src.name} is {src.role}")
                if src.role == "series" and ds.spot.get("column", "close") not in source_columns(src):
                    raise DatasetError(f"{src.name} has no column {ds.spot.get('column', 'close')!r} for the spot")
            else:
                warnings.append("no underlying_price column: give spot={'dataset': <bars dataset>} so it is "
                                "joined in, or strategies that need the price will fail")
        if missing:
            raise DatasetError(
                f"a {role} dataset needs columns {missing}; map them with columns={{standard: source}} "
                f"(source columns: {', '.join(cols)})")
    with _LOCK:
        data = _read(home)
        data[name] = {k: v for k, v in asdict(ds).items() if k != "name"}
        _write(home, data)
    return ds, warnings


def remove(home: QuantHome, name: str) -> bool:
    with _LOCK:
        data = _read(home)
        if data.pop(name, None) is None:
            return False
        _write(home, data)
    return True


# ---- reading -----------------------------------------------------------------------------------

def _connect(path: Path) -> sqlite3.Connection:
    from sophie_code.tools.sql import connect_ro

    return connect_ro(path)


def sqlite_tables(path: Path) -> list[str]:
    with _connect(path) as conn:
        return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') "
                                           "AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def _duck_from(ds: Dataset) -> str:
    p = ds.p.as_posix().replace("'", "''")
    if ds.kind == "parquet":
        glob = f"{p}/**/*.parquet" if ds.p.is_dir() else p
        return f"read_parquet('{glob}', hive_partitioning = true, union_by_name = true)"
    return f"read_csv_auto('{p}')"


def _duck():
    """A private in-memory DuckDB connection for one call. Never `duckdb.execute`: that uses one
    module-wide connection, and two tools running in parallel (the model often registers or reads
    two datasets in one step) collide on it ("connection is busy with another call")."""
    import duckdb

    return duckdb.connect()


def source_columns(ds: Dataset) -> list[str]:
    if ds.kind == "sqlite":
        with _connect(ds.p) as conn:
            return [r[1] for r in conn.execute(f"PRAGMA table_info({_q(ds.table)})")]
    with _duck() as con:
        return [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {_duck_from(ds)}").fetchall()]


def describe(ds: Dataset) -> dict:
    """Rows, date range and columns, cheaply (SQLite: MAX(rowid) and the date column's index)."""
    out: dict = {"name": ds.name, "role": ds.role, "path": ds.path, "description": ds.description}
    if ds.kind == "qlib":
        cal = ds.p / "calendars" / "day.txt"
        days = cal.read_text().split() if cal.is_file() else []
        inst = ds.p / "instruments" / "all.txt"
        out.update(days=len(days), start=days[0] if days else None, end=days[-1] if days else None,
                   instruments=sum(1 for _ in inst.open()) if inst.is_file() else 0,
                   markets=sorted(f.stem for f in (ds.p / "instruments").glob("*.txt")))
        return out
    cols = source_columns(ds)
    out["columns"] = cols
    out["mapping"] = ds.columns
    if ds.spot:
        out["spot"] = ds.spot
    dc = ds.src(ds.date_col) if ds.date_col else None
    if ds.kind == "sqlite":
        with _connect(ds.p) as conn:
            t = _q(ds.table)
            out["rows"] = conn.execute(f"SELECT MAX(rowid) FROM {t}").fetchone()[0]
            if dc:
                lo, hi = conn.execute(f"SELECT MIN({_q(dc)}), MAX({_q(dc)}) FROM {t}").fetchone()
                out.update(start=str(lo)[:10], end=str(hi)[:10])
    else:

        sel = "COUNT(*)" + (f", MIN({_q(dc)}), MAX({_q(dc)})" if dc else "")
        with _duck() as con:
            row = con.execute(f"SELECT {sel} FROM {_duck_from(ds)}").fetchone()
        out["rows"] = row[0]
        if dc:
            out.update(start=str(row[1])[:10], end=str(row[2])[:10])
    return out


# Loaded frames are cached (a sweep reads the same slice many times). Keyed by the fingerprint, so a
# changed file is re-read. Two slices are kept: a year of SPX chains is a few hundred MB.
_CACHE: OrderedDict = OrderedDict()
_CACHE_SIZE = 2
_CACHE_LOCK = threading.Lock()


def load(ds: Dataset, columns: list[str] | None = None, start: str | None = None, end: str | None = None,
         max_dte: int | None = None, option_types: tuple[str, ...] | None = None, home: QuantHome | None = None):
    """A DataFrame with standard column names, rows with the role's date in [start, end].

    For option chains, `max_dte` and `option_types` are pushed into the query (days to expiry only
    fall, so a contract outside max_dte now can never come back into range) and the frame is
    normalised for the engines: datetime64[ns] dates, option_type 'c'/'p', unquotable rows dropped.
    """
    import pandas as pd

    role = ROLES[ds.role]
    if ds.kind == "qlib":
        raise DatasetError(f"{ds.name} is a qlib folder; only the qlib engine reads it")
    cols = list(columns) if columns else None
    key = (ds.name, ds.fingerprint(), tuple(cols or ()), start, end, max_dte, option_types)
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            # A shallow copy: with pandas' copy-on-write (default in pandas 3) a caller that changes
            # a column changes only its own frame, never the cached one, and nothing is duplicated.
            return _CACHE[key].copy(deep=False)
    available = set(source_columns(ds))
    if cols is None and ds.role == "series":  # every column, the date under its standard name
        inverse = {v: k for k, v in ds.columns.items()}
        cols = [inverse.get(c, c) for c in source_columns(ds)]
    elif cols is None:
        cols = role["required"] + [c for c in role["optional"] if c in available | set(ds.columns)]
    cols = [c for c in cols if ds.src(c) in available]
    dc = ds.src(role["date"]) if role["date"] else None
    where, params = [], []
    if dc and start:
        where.append(f"{_q(dc)} >= ?")
        params.append(str(start)[:10])
    if dc and end:
        where.append(f"{_q(dc)} <= ?")
        params.append(str(end)[:10] + ("T23:59:59" if ds.kind == "sqlite" else ""))
    if ds.role == "option_chain" and max_dte is not None:
        e, qd = _q(ds.src("expiration")), _q(ds.src("quote_date"))
        if ds.kind == "sqlite":
            where.append(f"julianday({e}) - julianday({qd}) <= ?")
        else:
            where.append(f"date_diff('day', CAST({qd} AS DATE), CAST({e} AS DATE)) <= ?")
        params.append(int(max_dte))
    if ds.role == "option_chain" and option_types:
        ot = _q(ds.src("option_type"))
        where.append(f"lower(substr({ot}, 1, 1)) IN ({', '.join('?' * len(option_types))})")
        params.extend(option_types)
    select = ", ".join(f"{_q(ds.src(c))} AS {_q(c)}" for c in cols)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    if ds.kind == "sqlite":
        sql = f"SELECT {select} FROM {_q(ds.table)}{clause}"
        with _connect(ds.p) as conn:
            df = pd.read_sql_query(sql, conn, params=params)
    else:

        with _duck() as con:
            df = con.execute(f"SELECT {select} FROM {_duck_from(ds)}{clause}", params).df()
    if ds.role == "option_chain":
        if "underlying_price" not in df.columns and ds.spot:
            df = _join_spot(df, ds, home, start, end)
        df = _normalise_chain(df, ds)
    elif ds.role == "series":
        df["date"] = pd.to_datetime(df["date"]).dt.normalize().astype("datetime64[ns]")
        df = df.sort_values("date").reset_index(drop=True)
    elif ds.role == "bars":
        df["date"] = pd.to_datetime(df["date"]).astype("datetime64[ns]")
        df["symbol"] = df["symbol"].astype(str).astype(object)
    with _CACHE_LOCK:
        _CACHE[key] = df
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return df.copy(deep=False)


def _join_spot(df, ds: Dataset, home: QuantHome | None, start, end):
    """The chain's underlying_price from another dataset on the same date: a bars dataset's close
    (optionally one symbol) or a series dataset's column. Rows on dates it does not cover are dropped
    (an engine cannot price them)."""
    import pandas as pd

    if home is None:
        raise DatasetError(f"{ds.name} takes its spot from another dataset; load it with home=")
    src = get(home, ds.spot["dataset"])
    if src.role == "series":
        col = ds.spot.get("column", "close")
        frame = load(src, start=start, end=end)
        spot = frame.set_index("date")[col].rename("underlying_price")
    else:
        bars = load(src, columns=["date", "symbol", "close"], start=start, end=end)
        sym = ds.spot.get("symbol")
        if sym:
            bars = bars[bars["symbol"].str.upper() == str(sym).upper()]
        spot = bars.groupby("date")["close"].last().rename("underlying_price")
    spot = spot[~spot.index.duplicated(keep="last")]
    qd = pd.to_datetime(df["quote_date"]).dt.normalize().astype("datetime64[ns]")
    df = df.assign(underlying_price=qd.map(spot))
    return df[df["underlying_price"].notna()]


def _normalise_chain(df, ds: Dataset):
    import pandas as pd

    for c in ("quote_date", "expiration"):
        df[c] = pd.to_datetime(df[c]).dt.normalize().astype("datetime64[ns]")
    df["option_type"] = df["option_type"].astype(str).str[0].str.lower().astype(object)
    if "underlying_symbol" not in df.columns:
        df["underlying_symbol"] = ds.name.upper()
    df["underlying_symbol"] = df["underlying_symbol"].astype(str).astype(object)
    for c in ("strike", "bid", "ask", "delta", "underlying_price"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
    # Unquotable (no bid and no ask) and broken quotes (negative, or bid above a real ask) would
    # distort fills; drop them.
    df = df[((df["bid"] > 0) | (df["ask"] > 0)) & (df["bid"] >= 0) & (df["ask"] >= 0)
            & ~((df["ask"] > 0) & (df["bid"] > df["ask"]))]
    return df.dropna(subset=["delta", "bid", "ask"]).reset_index(drop=True)
