"""SQLite / CSV / Parquet -> ZSTD year-partitioned Parquet (datasets.to_parquet), and year pruning on load."""

import json
import sqlite3

import pytest

pd = pytest.importorskip("pandas")
pytest.importorskip("duckdb")
pytest.importorskip("pyarrow")

from sophie_code.quant import datasets  # noqa: E402
from sophie_code.quant.home import QuantHome  # noqa: E402

ROWS = [
    ("2021-01-04", "2021-02-19", 3600.0, "P", 42.0, 44.0, -0.30, 3700.0, 2021),
    ("2021-01-04", "2021-06-18", 3600.0, "P", 110.0, 114.0, -0.35, 3700.0, 2021),
    ("2022-01-03", "2022-02-18", 4600.0, "C", 55.0, 57.0, 0.28, 4700.0, 2022),
    (None, "2022-02-18", 4600.0, "C", 55.0, 57.0, 0.28, 4700.0, 2022),   # no date: left out, counted
]


def _home(tmp_path):
    return QuantHome(root=tmp_path / "home" / "quant", data_dir=tmp_path / "data", qlib_python=tmp_path / "x")


def _sqlite(tmp_path):
    db = tmp_path / "chain.sqlite"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE quotes (qd TEXT, expiration TEXT, strike REAL, option_type TEXT, bid REAL, "
                     "ask REAL, delta REAL, underlying_price REAL, year INTEGER)")
        conn.executemany("INSERT INTO quotes VALUES (?,?,?,?,?,?,?,?,?)", ROWS)
        conn.execute("CREATE INDEX ix ON quotes (qd)")
    return db


def test_sqlite_to_parquet_matches_the_source_offline(tmp_path):
    home = _home(tmp_path)
    db = _sqlite(tmp_path)
    before = db.read_bytes()
    src, _ = datasets.add(home, "syn", str(db), "option_chain", columns={"quote_date": "qd"})
    dest, meta = datasets.to_parquet(home, "syn")
    assert db.read_bytes() == before  # the source is only read
    assert dest == (tmp_path / "data" / "parquet" / "syn_pq").resolve()
    assert sorted(p.parent.name for p in dest.rglob("*.parquet")) == ["year=2021", "year=2022"]
    assert meta["rows"] == 3 and meta["rows_without_date"] == 1 and meta["columns_not_copied"] == ["year"]
    assert json.loads((dest / datasets.PARQUET_MARKER).read_text())["dataset"] == "syn_pq"
    pq = datasets.get(home, "syn_pq")
    assert pq.kind == "parquet" and pq.columns == {"quote_date": "qd"}
    a = datasets.load(src, max_dte=60, option_types=("p",))
    b = datasets.load(pq, max_dte=60, option_types=("p",))
    assert len(a) == len(b) == 1 and b.iloc[0]["strike"] == a.iloc[0]["strike"]
    # year pruning on load gives the same answer as without it
    only22 = datasets.load(pq, start="2022-01-01", end="2022-12-31")
    assert list(only22["strike"]) == [4600.0]


def test_overwrite_only_replaces_its_own_folders_and_names_are_guarded(tmp_path):
    home = _home(tmp_path)
    datasets.add(home, "syn", str(_sqlite(tmp_path)), "option_chain", columns={"quote_date": "qd"})
    precious = tmp_path / "precious"
    precious.mkdir()
    (precious / "keep.txt").write_text("mine")
    with pytest.raises(FileExistsError):
        datasets.to_parquet(home, "syn", out_dir=precious)
    with pytest.raises(datasets.DatasetError, match="not written by to_parquet"):
        datasets.to_parquet(home, "syn", out_dir=precious, overwrite=True)
    assert (precious / "keep.txt").read_text() == "mine"
    with pytest.raises(datasets.DatasetError, match="new name"):
        datasets.to_parquet(home, "syn", register_as="syn")
    datasets.to_parquet(home, "syn")
    with pytest.raises(datasets.DatasetError, match="exists"):
        datasets.to_parquet(home, "syn")
    dest, _ = datasets.to_parquet(home, "syn", overwrite=True)  # its own folder: replaced
    assert dest.is_dir() and not any(p.name.startswith(".") for p in dest.parent.iterdir())  # no temp left


def test_partitioned_parquet_source_and_spot_survive(tmp_path):
    """A hive-partitioned source (like the unified archive: year=/month=/day=) converts without a
    duplicate `year` column, and the chain's spot setting (series + column) is kept."""
    home = _home(tmp_path)
    src = tmp_path / "arch"
    for day in ("2021-03-01", "2022-03-01"):
        d = pd.Timestamp(day)
        f = src / f"year={d.year}" / f"month={d.month:02d}" / "chain.parquet"
        f.parent.mkdir(parents=True)
        pd.DataFrame({"biz_date": [d.date()], "expiration": ["2022-06-17"], "strike": [4000.0], "type": ["P"],
                      "bid": [10.0], "ask": [11.0], "delta": [-0.2]}).to_parquet(f)
    feats = tmp_path / "f.parquet"
    pd.DataFrame({"date": pd.to_datetime(["2021-03-01", "2022-03-01"]), "spx": [3900.0, 4300.0]}).to_parquet(feats)
    datasets.add(home, "feats", str(feats), "series")
    datasets.add(home, "arch", str(src), "option_chain", columns={"quote_date": "biz_date", "option_type": "type"},
                 spot={"dataset": "feats", "column": "spx"})
    dest, meta = datasets.to_parquet(home, "arch", register_as="arch_flat")
    assert meta["rows"] == 2 and set(meta["columns_not_copied"]) == {"year", "month"}
    copy = datasets.get(home, "arch_flat")
    assert copy.spot == {"dataset": "feats", "column": "spx"}
    df = datasets.load(copy, home=home)
    assert sorted(df["underlying_price"]) == [3900.0, 4300.0]
