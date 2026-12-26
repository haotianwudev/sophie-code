"""Named datasets: register a file once, then every engine reads it by name.

A dataset is a path plus a *role* that says what shape the engines can expect, and a column mapping
from the role's standard names to the source's own names (only for the ones that differ):

    option_chain  one row per contract per quote date (the options engine)
    bars          one row per symbol per date, OHLCV [, sector] (qlib_data.build, the SPX price for chains)
    fundamentals  point in time, long: one row per symbol, field and filing, with the date the value
                  became known (`available`); qlib_data.build forward-fills it from that date
    membership    index membership periods: symbol, start [, end, index]; qlib_data.build makes each
                  index an instrument list (a point-in-time universe)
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
        # root: the option class (SPX AM-settled monthlies vs SPXW PM-settled weeklies trade side by side)
        "optional": ["underlying_symbol", "root", "volume", "open_interest", "implied_volatility", "gamma", "theta",
                     "vega"],
    },
    "bars": {
        "date": "date",
        "required": ["date", "symbol", "close"],
        "optional": ["open", "high", "low", "volume", "factor", "vwap", "sector"],
    },
    # point in time: `available` is the first date the value could be known (a filing date, not the
    # period it describes), so nothing is used before it was published
    "fundamentals": {
        "date": "available",
        "required": ["symbol", "field", "value", "available"],
        "optional": ["period_end", "form"],
    },
    "membership": {"date": None, "required": ["symbol", "start"], "optional": ["end", "index"]},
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
    # A JSON file written by whatever keeps this dataset current (a sync job): {"ok": bool, "summary": str,
    # plus a time such as "synced_at"}. Shown by describe; a run warns when it says ok is false.
    status: str | None = None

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
        columns: dict | None = None, description: str = "", spot: dict | str | None = None,
        status: str | None = None) -> tuple[Dataset, list[str]]:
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
                 description=description, spot=spot or None,
                 status=str(Path(status).expanduser().resolve()) if status else None)
    warnings: list[str] = []
    if ds.status and not Path(ds.status).is_file():
        warnings.append(f"status file {ds.status} does not exist yet")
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
    from sophie_code.core.files import file_lock

    with _LOCK, file_lock(home.datasets_file):  # two SOPHIE windows may register at once
        data = _read(home)
        data[name] = {k: v for k, v in asdict(ds).items() if k != "name"}
        _write(home, data)
    return ds, warnings


def remove(home: QuantHome, name: str) -> bool:
    from sophie_code.core.files import file_lock

    with _LOCK, file_lock(home.datasets_file):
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


STATUS_TIMES = ("synced_at", "checked_at", "updated_at", "as_of")


def read_status(ds: Dataset) -> dict | None:
    """The dataset's status file, reduced to {"ok", "summary", "as_of"}; None when it has none. A file that
    cannot be read is itself a status (ok false), never an exception."""
    if not ds.status:
        return None
    try:
        raw = json.loads(Path(ds.status).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "summary": f"status file unreadable: {exc}", "as_of": None}
    as_of = next((raw[k] for k in STATUS_TIMES if raw.get(k)), None)
    return {"ok": bool(raw.get("ok", True)), "summary": str(raw.get("summary") or "")[:600], "as_of": as_of}


def describe(ds: Dataset) -> dict:
    """Rows, date range and columns, cheaply (SQLite: MAX(rowid) and the date column's index)."""
    out: dict = {"name": ds.name, "role": ds.role, "path": ds.path, "description": ds.description}
    if ds.status:
        out["status"] = read_status(ds)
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
         max_dte: int | None = None, option_types: tuple[str, ...] | None = None, home: QuantHome | None = None,
         roots: tuple[str, ...] | None = None):
    """A DataFrame with standard column names, rows with the role's date in [start, end].

    For option chains, `max_dte`, `option_types` and `roots` (exact option classes, e.g. ("SPXW",)) are
    pushed into the query (days to expiry only fall, so a contract outside max_dte now can never come back
    into range) and the frame is normalised for the engines: datetime64[ns] dates, option_type 'c'/'p',
    unquotable rows and rows without a spot dropped. Whole quote dates lost that way are listed in
    `df.attrs["dropped_days"]` ({reason: [dates]}), so an engine can say so instead of a day vanishing.
    """
    import pandas as pd

    role = ROLES[ds.role]
    if ds.kind == "qlib":
        raise DatasetError(f"{ds.name} is a qlib folder; only the qlib engine reads it")
    cols = list(columns) if columns else None
    roots = tuple(str(r) for r in roots) if roots else None
    key = (ds.name, ds.fingerprint(), tuple(cols or ()), start, end, max_dte, option_types, roots)
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            # A shallow copy: with pandas' copy-on-write (default in pandas 3) a caller that changes
            # a column changes only its own frame, never the cached one, and nothing is duplicated.
            return _CACHE[key].copy(deep=False)
    available = set(source_columns(ds))
    if roots and ds.src("root") not in available:
        raise DatasetError(f"{ds.name} has no root column, so it cannot be limited to roots {list(roots)}")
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
    if (start or end) and "year" in available and _has_year_partitions(ds):
        # year=YYYY folders: let DuckDB skip whole years instead of opening every file's footer
        if start:
            where.append("year >= ?")
            params.append(int(str(start)[:4]))
        if end:
            where.append("year <= ?")
            params.append(int(str(end)[:4]))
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
    dates_before_roots = None
    if ds.role == "option_chain" and roots:
        # the dates that had quotes of any class, so days the root filter empties can be reported
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        dates_before_roots = _distinct_dates(ds, clause, params)
        rt = _q(ds.src("root"))
        where.append(f"{rt} IN ({', '.join('?' * len(roots))})")
        params.extend(roots)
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
        dropped: dict[str, list] = {}
        if dates_before_roots is not None:
            dropped["root"] = sorted(dates_before_roots - _dates(df))
        before = _dates(df)
        if ds.spot and ("underlying_price" not in df.columns or df["underlying_price"].isna().any()):
            df = _join_spot(df, ds, home, start, end)   # fills only what the chain lacks
        if "underlying_price" in df.columns:
            df = df[df["underlying_price"].notna()]
        dropped["no_spot"] = sorted(before - _dates(df))
        before = _dates(df)
        df = _normalise_chain(df, ds)
        dropped["no_quotes"] = sorted(before - _dates(df))
        df.attrs["dropped_days"] = {k: v for k, v in dropped.items() if v}
    elif ds.role == "series":
        df["date"] = pd.to_datetime(df["date"]).dt.normalize().astype("datetime64[ns]")
        df = df.sort_values("date").reset_index(drop=True)
    elif ds.role == "bars":
        df["date"] = pd.to_datetime(df["date"]).astype("datetime64[ns]")
        df["symbol"] = df["symbol"].astype(str).astype(object)
    elif ds.role == "fundamentals":
        df["available"] = pd.to_datetime(df["available"]).dt.normalize().astype("datetime64[ns]")
        df["symbol"] = df["symbol"].astype(str).str.strip().str.upper().astype(object)
        df["field"] = df["field"].astype(str).str.strip().str.lower().astype(object)
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
    elif ds.role == "membership":
        df["symbol"] = df["symbol"].astype(str).str.strip().str.upper().astype(object)
    with _CACHE_LOCK:
        _CACHE[key] = df
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return df.copy(deep=False)


def _dates(df) -> set:
    import pandas as pd

    if df.empty:
        return set()
    return set(pd.to_datetime(df["quote_date"]).dt.normalize().dt.strftime("%Y-%m-%d").unique())


def _distinct_dates(ds: Dataset, clause: str, params: list) -> set:
    import pandas as pd

    qd = _q(ds.src("quote_date"))
    if ds.kind == "sqlite":
        with _connect(ds.p) as conn:
            rows = conn.execute(f"SELECT DISTINCT {qd} FROM {_q(ds.table)}{clause}", params).fetchall()
    else:
        with _duck() as con:
            rows = con.execute(f"SELECT DISTINCT {qd} FROM {_duck_from(ds)}{clause}", params).fetchall()
    return {pd.Timestamp(r[0]).strftime("%Y-%m-%d") for r in rows}


def _join_spot(df, ds: Dataset, home: QuantHome | None, start, end):
    """The chain's underlying_price from another dataset on the same date: a bars dataset's close
    (optionally one symbol) or a series dataset's column. Fills only rows without one: a chain that
    stores its own spot (the one its greeks were computed with) keeps it."""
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
    joined = qd.map(spot)
    if "underlying_price" in df.columns:
        joined = pd.to_numeric(df["underlying_price"], errors="coerce").fillna(joined)
    return df.assign(underlying_price=joined)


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


PARQUET_MARKER = "_sophie_parquet.json"   # written by to_parquet; only such folders are ever replaced


def _has_year_partitions(ds: Dataset) -> bool:
    return ds.kind == "parquet" and ds.p.is_dir() and any(ds.p.glob("year=*"))


def to_parquet(home: QuantHome, name: str, *, out_dir: str | Path | None = None, register_as: str | None = None,
               overwrite: bool = False) -> tuple[Path, dict]:
    """Copy a SQLite / CSV / Parquet dataset into ZSTD-compressed Parquet partitioned by year
    (`<out>/year=YYYY/data.parquet`) and register it. Non-destructive: the source is only read.

    SQLite is read through the stdlib one year at a time using the date index (bounded memory, no DuckDB
    extension download); CSV and Parquet go through DuckDB. Written to a temporary folder first and
    swapped in only after the row count matches the source, so a failure leaves nothing half-written. An
    existing destination is replaced only with `overwrite` and only if this function created it (it holds
    `_sophie_parquet.json`), so `--out` can never wipe an unrelated folder. Rows with no date are left
    out and counted. Column names and types are kept, so the dataset's mapping and spot still apply.
    """
    import json
    import shutil
    import uuid

    import pandas as pd

    ds = get(home, name.strip().lower())
    if ds.kind == "qlib" or ds.role == "qlib":
        raise DatasetError(f"{ds.name} is a qlib folder, not a table")
    new_name = (register_as or f"{ds.name}_pq").strip().lower()
    if new_name == ds.name:
        raise DatasetError("register the Parquet copy under a new name; the source stays registered as it is")
    existing = {d.name for d in list_datasets(home)}
    if new_name in existing and not overwrite:
        raise DatasetError(f"a dataset named {new_name!r} exists; pick another name or pass overwrite")
    dest = Path(out_dir).expanduser().resolve() if out_dir else (home.data_dir / "parquet" / new_name).resolve()
    src = ds.p.resolve()
    if dest == src or src.is_relative_to(dest) or dest.is_relative_to(src):
        raise DatasetError(f"{dest} overlaps the source {src}")
    if dest.exists() and any(dest.iterdir()):
        if not overwrite:
            raise FileExistsError(f"{dest} is not empty; pass overwrite to rebuild it")
        if not (dest / PARQUET_MARKER).is_file():
            raise DatasetError(f"{dest} was not written by to_parquet (no {PARQUET_MARKER}); refusing to replace it")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f".{dest.name}.tmp-{uuid.uuid4().hex[:8]}"
    tmp.mkdir()

    dc = ds.src(ds.date_col) if ds.date_col else None
    # Columns not written into the files: the source's own hive keys, and any `year` column when the
    # output is partitioned by year (the folder name supplies it; a column too would collide on read).
    hive = {"year", "month", "day"} if _has_year_partitions(ds) else set()
    skip = {c for c in source_columns(ds) if c in hive or (dc and c.lower() == "year")}
    source_rows = dropped = 0
    try:
        with _duck() as con:
            def write(frame_sql: str, target: Path, params=None) -> None:
                target.parent.mkdir(parents=True, exist_ok=True)
                t = target.as_posix().replace("'", "''")
                con.execute(f"COPY ({frame_sql}) TO '{t}' (FORMAT PARQUET, COMPRESSION ZSTD)", params or [])

            if ds.kind == "sqlite":
                with _connect(ds.p) as conn:
                    t = _q(ds.table)
                    source_rows = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                    if dc:
                        lo, hi = conn.execute(f"SELECT MIN({_q(dc)}), MAX({_q(dc)}) FROM {t}").fetchone()
                        dropped = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE {_q(dc)} IS NULL").fetchone()[0]
                        if lo is not None and not (str(lo)[:4].isdigit() and str(hi)[:4].isdigit()):
                            raise DatasetError(f"{dc} holds {lo!r}..{hi!r}; the converter needs ISO dates "
                                               "(YYYY-MM-DD...) in SQLite")
                        for year in range(int(str(lo)[:4]), int(str(hi)[:4]) + 1) if lo is not None else []:
                            chunk = pd.read_sql_query(f"SELECT * FROM {t} WHERE {_q(dc)} >= ? AND {_q(dc)} < ?",
                                                      conn, params=[f"{year}-01-01", f"{year + 1}-01-01"])
                            chunk = chunk.drop(columns=[c for c in chunk.columns if c in skip])
                            if len(chunk):
                                con.register("chunk", chunk)
                                write("SELECT * FROM chunk", tmp / f"year={year}" / "data.parquet")
                                con.unregister("chunk")
                    else:
                        chunk = pd.read_sql_query(f"SELECT * FROM {t}", conn)
                        con.register("chunk", chunk)
                        write("SELECT * FROM chunk", tmp / "data.parquet")
            else:
                frm = _duck_from(ds)
                source_rows = con.execute(f"SELECT COUNT(*) FROM {frm}").fetchone()[0]
                cols = source_columns(ds)
                keep = ", ".join(_q(c) for c in cols if c not in skip)
                if dc:
                    ycol = f"YEAR(TRY_CAST({_q(dc)} AS TIMESTAMP))"
                    dropped = con.execute(f"SELECT COUNT(*) FROM {frm} WHERE {ycol} IS NULL").fetchone()[0]
                    years = [r[0] for r in con.execute(f"SELECT DISTINCT {ycol} AS y FROM {frm} WHERE y IS NOT NULL ORDER BY y").fetchall()]
                    # a hive-partitioned source is read one year= folder at a time, not rescanned per year
                    hive_year = " AND year = ?" if _has_year_partitions(ds) else ""
                    for year in years:
                        write(f"SELECT {keep} FROM {frm} WHERE {ycol} = ?{hive_year}", tmp / f"year={year}" / "data.parquet",
                              [year, year] if hive_year else [year])
                else:
                    write(f"SELECT {keep} FROM {frm}", tmp / "data.parquet")
            written = con.execute(
                f"SELECT COUNT(*) FROM read_parquet('{tmp.as_posix()}/**/*.parquet', hive_partitioning = true)"
            ).fetchone()[0] if any(tmp.rglob("*.parquet")) else 0
        if written != source_rows - dropped:
            raise DatasetError(f"row count check failed: source {source_rows} (- {dropped} without a date) "
                               f"but {written} written; nothing was replaced")
        files = list(tmp.rglob("*.parquet"))
        meta = {"source": ds.name, "dataset": new_name, "path": str(dest), "files": len(files),
                "rows": written, "rows_without_date": dropped,
                "parquet_bytes": sum(f.stat().st_size for f in files),
                "source_bytes": src.stat().st_size if src.is_file() else sum(f.stat().st_size for f in src.rglob("*") if f.is_file()),
                "partitioned_by": "year" if dc else None, "columns_not_copied": sorted(skip)}
        (tmp / PARQUET_MARKER).write_text(json.dumps(meta, indent=2), encoding="utf-8")
        if dest.exists():
            shutil.rmtree(dest)  # verified above: ours (marker) and overwrite was asked for
        tmp.replace(dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    desc = f"{ds.description} [Parquet copy of {ds.name}]" if ds.description else f"Parquet (ZSTD) copy of {ds.name}"
    add(home, new_name, str(dest), ds.role, columns=dict(ds.columns), description=desc,
        spot=dict(ds.spot) if ds.spot else None)
    return dest, meta
