"""Turn a `bars` dataset into a qlib provider folder (qlib's own binary format), without qlib.

    <out>/calendars/day.txt                 one trading date per line
    <out>/instruments/all.txt               SYMBOL<TAB>first date<TAB>last date
    <out>/features/<symbol>/<field>.day.bin float32 little-endian: [calendar index of the first
                                            date, then one value per calendar day to the last date]

Fields written: open, high, low, close, volume, vwap (if present), factor (1.0 when the source has
none: prices are then taken as already adjusted) and change (close / previous close - 1, which
qlib's exchange uses). Symbol folders are lowercased and Windows device names (CON, PRN, ...) get
qlib's `_qlib_` prefix, exactly as qlib.utils.code_to_fname does. The calendar is the union of all
dates in the data, so a symbol missing a day gets NaN for it (qlib treats that as not tradable).

Markets (instrument lists) besides `all`: `markets={"tech": ["AAPL", "MSFT"], "sp500": [["AAPL",
"2010-01-04", "2025-12-30"], ...]}`. A plain symbol is a member for its whole history; a
[symbol, start, end] row is a membership period (repeat the symbol for several periods), which is
how a point-in-time index universe avoids survivorship bias. A member missing from the data is an
error, unless its market is in `lenient` (a membership list naming delisted stocks the prices lack):
then it is skipped and counted in the build record's `missing`.

Point-in-time fundamentals (`fundamentals=`, the long `fundamentals` dataset role: symbol, field,
value, available): each field becomes `<field>.day.bin`, a value usable from the first trading day on
or after its `available` date and carried forward at most `max_age` trading days (a stale filing
goes to NaN, never on forever). Several filings known the same day: the last row wins. A `sector`
column on the bars becomes `sector.day.bin`, a numeric code; the build record maps codes to names.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import re

FIELDS = ("open", "high", "low", "close", "volume", "vwap", "factor", "change")
FIELD_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
MAX_AGE = 378  # trading days (about 18 months) a fundamental value stays usable without a newer filing
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)), *(f"LPT{i}" for i in range(10))}


def code_to_fname(code: str) -> str:
    return ("_qlib_" + code) if code.upper() in _RESERVED else code


def _fundamentals(fund, calendar):
    """Long fundamentals -> {symbol: DataFrame (calendar position x field)}, each value placed on the
    first trading day on or after it became available."""
    import numpy as np
    import pandas as pd

    f = fund.dropna(subset=["symbol", "field", "value", "available"]).copy()
    f["symbol"] = f["symbol"].astype(str).str.strip().str.upper()
    f["field"] = f["field"].astype(str).str.strip().str.lower()
    bad = sorted({x for x in f["field"].unique() if not FIELD_RE.match(x) or x in FIELDS or x == "sector"})
    if bad:
        raise ValueError(f"fundamental field names {bad}: lowercase letters, digits and _, "
                         f"not a price field ({', '.join(FIELDS)}) or sector")
    f["pos"] = np.searchsorted(calendar.values, pd.to_datetime(f["available"]).dt.normalize().values, side="left")
    f = f[f["pos"] < len(calendar)]
    f = f.sort_values(["symbol", "field", "pos"], kind="stable").drop_duplicates(["symbol", "field", "pos"], keep="last")
    return {sym: g.pivot(index="pos", columns="field", values="value") for sym, g in f.groupby("symbol")}


def build(df, out: Path, overwrite: bool = False, source: str = "", markets: dict | None = None,
          fundamentals=None, max_age: int = MAX_AGE, lenient: set | None = None) -> dict:
    """df: standard bars columns (date, symbol, close, [open, high, low, volume, factor, vwap, sector]).
    fundamentals: the long point-in-time frame (symbol, field, value, available). lenient: market names
    whose members may be missing from the data (skipped and counted)."""
    import numpy as np
    import pandas as pd

    out = Path(out)
    if out.exists() and any(out.iterdir()):
        if not overwrite:
            raise FileExistsError(f"{out} is not empty; pass overwrite to rebuild it")
        for sub in ("calendars", "instruments", "features"):
            shutil.rmtree(out / sub, ignore_errors=True)
    df = df.dropna(subset=["date", "symbol", "close"]).copy()
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df["symbol"] = df["symbol"].astype(str).str.strip().str.upper()
    df = df.drop_duplicates(["symbol", "date"], keep="last").sort_values(["symbol", "date"])
    if "factor" not in df.columns:
        df["factor"] = 1.0
    calendar = pd.DatetimeIndex(sorted(df["date"].unique()))
    pos = {d: i for i, d in enumerate(calendar)}
    (out / "calendars").mkdir(parents=True, exist_ok=True)
    (out / "instruments").mkdir(parents=True, exist_ok=True)
    (out / "features").mkdir(parents=True, exist_ok=True)
    (out / "calendars" / "day.txt").write_text("\n".join(d.strftime("%Y-%m-%d") for d in calendar) + "\n")
    sectors: dict[str, int] = {}
    if "sector" in df.columns:
        names = sorted({str(s).strip() for s in df["sector"].dropna() if str(s).strip()})
        sectors = {n: i + 1 for i, n in enumerate(names)}  # codes from 1; no sector is NaN
        df["sector"] = df["sector"].map(lambda s: sectors.get(str(s).strip()) if pd.notna(s) else None)
    fund = _fundamentals(fundamentals, calendar) if fundamentals is not None and len(fundamentals) else {}
    fund_fields = sorted({c for g in fund.values() for c in g.columns})
    fund_count = dict.fromkeys(fund_fields, 0)
    full = pd.RangeIndex(len(calendar))
    instruments, spans = [], {}
    for sym, g in df.groupby("symbol", sort=True):
        g = g.set_index("date")
        first, last = g.index[0], g.index[-1]
        span = calendar[pos[first]:pos[last] + 1]
        g = g.reindex(span)
        g["change"] = g["close"] / g["close"].ffill().shift(1) - 1.0
        folder = out / "features" / code_to_fname(sym).lower()
        folder.mkdir(parents=True, exist_ok=True)
        for field in FIELDS:
            if field not in g.columns:
                continue
            values = pd.to_numeric(g[field], errors="coerce").to_numpy(dtype="float64")
            np.hstack([[pos[first]], values]).astype("<f4").tofile(folder / f"{field}.day.bin")
        if sectors:
            values = pd.to_numeric(g["sector"], errors="coerce").ffill().bfill().to_numpy(dtype="float64")
            np.hstack([[pos[first]], values]).astype("<f4").tofile(folder / "sector.day.bin")
        if sym in fund:
            # carried over the whole calendar first, so a filing before the symbol's first bar still counts
            wide = fund[sym].reindex(full).ffill(limit=max_age).iloc[pos[first]:pos[last] + 1]
            for field in wide.columns:
                values = wide[field].to_numpy(dtype="float64")
                if np.isfinite(values).any():
                    np.hstack([[pos[first]], values]).astype("<f4").tofile(folder / f"{field}.day.bin")
                    fund_count[field] += 1
        instruments.append(f"{sym}\t{first:%Y-%m-%d}\t{last:%Y-%m-%d}")
        spans[sym] = (first, last)
    (out / "instruments" / "all.txt").write_text("\n".join(instruments) + "\n")
    written = {"all": len(instruments)}
    missing: dict[str, int] = {}
    for name, members in (markets or {}).items():
        name = str(name).strip().lower()
        if not name or name == "all" or not name.replace("_", "").replace("-", "").isalnum():
            raise ValueError(f"market name {name!r}: letters, digits, - and _ (and not 'all')")
        rows = []
        for m in members:
            sym, start, end = (m, None, None) if isinstance(m, str) else (m[0], m[1], m[2])
            sym = str(sym).strip().upper()
            if sym not in spans:
                if name in (lenient or set()):
                    missing[name] = missing.get(name, 0) + 1
                    continue
                raise ValueError(f"market {name}: {sym} is not in the data")
            lo, hi = spans[sym]
            lo = max(lo, pd.Timestamp(start)) if start else lo
            hi = min(hi, pd.Timestamp(end)) if end else hi
            if lo <= hi:
                rows.append(f"{sym}\t{lo:%Y-%m-%d}\t{hi:%Y-%m-%d}")
        (out / "instruments" / f"{name}.txt").write_text("\n".join(rows) + "\n")
        written[name] = len(rows)
    meta = {"source": source, "symbols": len(instruments), "days": len(calendar), "markets": written,
            "start": f"{calendar[0]:%Y-%m-%d}", "end": f"{calendar[-1]:%Y-%m-%d}",
            "fields": [f for f in FIELDS if f in df.columns or f == "change"] + (["sector"] if sectors else []) + fund_fields,
            "missing": missing, "sectors": {str(v): k for k, v in sectors.items()},
            "fundamentals": fund_count, "max_age": max_age if fund_fields else None}
    (out / "sophie_build.json").write_text(json.dumps(meta, indent=2))
    return meta


def read_bin(path: Path):
    """(first calendar index, values): for tests and debugging."""
    import numpy as np

    a = np.fromfile(path, dtype="<f4")
    return int(a[0]), a[1:]
