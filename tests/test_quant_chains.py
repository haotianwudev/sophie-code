"""Option chains in an archive's shape: two option classes per day (root), the chain's own spot with gaps,
days with no live quotes, and the engine saying which quote dates it lost and why. Offline."""

from __future__ import annotations

from pathlib import Path

import pytest

pd = pytest.importorskip("pandas")
pytest.importorskip("duckdb")

from sophie_code.quant import datasets, runner  # noqa: E402
from tests.test_quant import _bs_put, _home  # noqa: E402

DAYS = pd.bdate_range("2021-01-04", "2021-04-30")
NO_SPOT = "2021-02-01"      # the chain's underlying_price is null and the spot dataset has no row either
JOINED = "2021-02-02"       # the chain's underlying_price is null, the spot dataset fills it
DEAD = "2021-02-03"         # every bid and ask 0 (a capture after the close)
UNSPLIT = "2021-01"         # January: a source that cannot tell SPX from SPXW


def _archive(root: Path) -> Path:
    """year=/month=/day=/chain.parquet, like the unified SPX archive."""
    expiries = [pd.Timestamp(x) for x in ("2021-02-19", "2021-03-19", "2021-04-16", "2021-05-21", "2021-06-18")]
    for i, d in enumerate(DAYS):
        spot = 3700 + 2.0 * i
        rows = []
        for e in expiries:
            dte = (e - d).days
            if not 0 <= dte <= 60:
                continue
            for k in range(3300, 4200, 25):
                p, delta = _bs_put(spot, k, dte / 365)
                for cls in (("SPX_UNSPLIT",) if d.strftime("%Y-%m") == UNSPLIT else ("SPX", "SPXW")):
                    rows.append({"biz_date": d.date(), "root": cls, "expiration": e.date(), "strike": float(k),
                                 "type": "PUT", "bid": max(p - 0.1, 0.0), "ask": p + 0.1, "delta": delta,
                                 "iv": 0.18, "underlying_price": spot})
        df = pd.DataFrame(rows)
        day = d.strftime("%Y-%m-%d")
        if day in (NO_SPOT, JOINED):
            df["underlying_price"] = None
        if day == DEAD:
            df["bid"] = df["ask"] = 0.0
        out = root / f"year={d.year}" / f"month={d.month:02d}" / f"day={d.day:02d}"
        out.mkdir(parents=True)
        df.to_parquet(out / "chain.parquet", index=False)
    return root


@pytest.fixture
def home(tmp_path):
    home = _home(tmp_path)
    spot = pd.DataFrame({"date": DAYS, "spx_close": [3700 + 2.0 * i for i in range(len(DAYS))]})
    spot = spot[spot["date"] != pd.Timestamp(NO_SPOT)]
    spot.to_parquet(tmp_path / "spot.parquet", index=False)
    datasets.add(home, "spot", str(tmp_path / "spot.parquet"), "series")
    datasets.add(home, "arch", str(_archive(tmp_path / "arch")), "option_chain",
                 columns={"quote_date": "biz_date", "option_type": "type", "implied_volatility": "iv"},
                 spot={"dataset": "spot", "column": "spx_close"})
    return home


def test_roots_spot_and_dropped_days(home):
    ds = datasets.get(home, "arch")
    df = datasets.load(ds, start="2021-01-04", end="2021-02-26", home=home)
    assert set(df["root"]) == {"SPX", "SPXW", "SPX_UNSPLIT"} and "implied_volatility" in df.columns
    assert df["underlying_price"].notna().all()
    assert df.attrs["dropped_days"] == {"no_spot": [NO_SPOT], "no_quotes": [DEAD]}
    day = df[df["quote_date"] == pd.Timestamp(JOINED)]
    assert len(day) and (day["underlying_price"] == 3700 + 2.0 * list(DAYS).index(pd.Timestamp(JOINED))).all()

    w = datasets.load(ds, start="2021-01-04", end="2021-02-26", home=home, roots=("SPXW",))
    assert set(w["root"]) == {"SPXW"}
    january = sorted(d.strftime("%Y-%m-%d") for d in DAYS if d.strftime("%Y-%m") == UNSPLIT)
    assert w.attrs["dropped_days"]["root"] == january
    both = datasets.load(ds, start="2021-01-04", end="2021-02-26", home=home, roots=("SPXW", "SPX_UNSPLIT"))
    assert "root" not in both.attrs["dropped_days"] and set(both["root"]) == {"SPXW", "SPX_UNSPLIT"}


def test_a_chain_without_a_root_column_refuses_a_root_filter(home, tmp_path):
    flat = pd.read_parquet(next((tmp_path / "arch").rglob("chain.parquet"))).drop(columns=["root"])
    flat.to_parquet(tmp_path / "noroot.parquet", index=False)
    datasets.add(home, "noroot", str(tmp_path / "noroot.parquet"), "option_chain",
                 columns={"quote_date": "biz_date", "option_type": "type"})
    with pytest.raises(datasets.DatasetError, match="no root column"):
        datasets.load(datasets.get(home, "noroot"), roots=("SPXW",), home=home)


SPEC = {"name": "root short put", "engine": "options", "data": "arch", "start": "2021-01-04", "end": "2021-03-31",
        "params": {"strategy": "short_puts", "max_entry_dte": 45, "exit_dte": 10, "root": "SPXW",
                   "leg1_delta": {"min": 0.15, "target": 0.3, "max": 0.45}, "slippage": "mid"}}


def test_engine_trades_one_root_and_reports_lost_days(home):
    pytest.importorskip("optopsy")
    run = runner.run_spec(home, SPEC)
    assert run["metrics"]["trades"] > 0 and any("roots ['SPXW']" in n for n in run["notes"])
    warns = " | ".join(run["warnings"])
    assert "no contracts of the chosen root" in warns and "had no live quotes" in warns and DEAD in warns
    assert "had no underlying price" in warns and NO_SPOT in warns
    other = runner.run_spec(home, {**SPEC, "params": {**SPEC["params"], "root": ["SPXW", "SPX_UNSPLIT"]}})
    assert other["run_id"] != run["run_id"]
    assert "chosen root" not in " | ".join(other["warnings"])


def test_engine_refuses_a_bad_root(home):
    pytest.importorskip("optopsy")
    with pytest.raises(Exception, match="root is an option class"):
        runner.run_spec(home, {**SPEC, "params": {**SPEC["params"], "root": []}})


def test_status_file_is_described_and_warned_about(home, tmp_path):
    import json

    from sophie_code.quant.tools import _fmt_describe

    st = tmp_path / "sync_status.json"
    ds = datasets.get(home, "arch")
    datasets.add(home, "arch", ds.path, "option_chain", columns=ds.columns, spot=ds.spot, status=str(st))
    ds = datasets.get(home, "arch")
    assert datasets.read_status(ds)["ok"] is False and "unreadable" in datasets.read_status(ds)["summary"]
    st.write_text(json.dumps({"ok": False, "summary": "sessions never captured: 2021-02-01",
                              "synced_at": "2021-05-01T00:00:00"}))
    shown = _fmt_describe(datasets.describe(ds))
    assert "NEEDS ATTENTION - sessions never captured" in shown and "2021-05-01" in shown
    pytest.importorskip("optopsy")
    run = runner.run_spec(home, {**SPEC, "end": "2021-06-30"})
    warns = " | ".join(run["warnings"])
    assert "arch status (2021-05-01T00:00:00) is not ok" in warns
    assert "arch ends 2021-04-30, before end 2021-06-30" in warns
