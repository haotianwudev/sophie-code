"""Native SQLite: read-only by construction, capped results, a schema summary that stays fast."""

import sqlite3

import pytest

from sophie_code.tools import documents
from sophie_code.tools.sql import check_sql, describe, make_sql_tools, run_query


@pytest.fixture
def chain_db(tmp_path):
    db = tmp_path / "options.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE chain (quote_date TEXT, expiration TEXT, strike REAL, option_type TEXT, bid REAL, ask REAL)")
    con.execute("CREATE INDEX ix_chain_date ON chain (quote_date)")
    rows = [(f"2021-12-{d:02d}", "2021-12-31", 4000 + 25 * k, t, 1.0 + k, 1.2 + k)
            for d in range(1, 11) for k in range(40) for t in ("c", "p")]
    con.executemany("INSERT INTO chain VALUES (?,?,?,?,?,?)", rows)
    con.execute("CREATE VIEW calls AS SELECT * FROM chain WHERE option_type = 'c'")
    con.commit(), con.close()
    return db


def test_queries_and_aggregates(chain_db):
    out = run_query(chain_db, "SELECT quote_date, COUNT(*) n, ROUND(AVG(ask - bid), 3) spread FROM chain GROUP BY 1 ORDER BY 1 LIMIT 2")
    assert "2021-12-01 | 80 | 0.2" in out and "(2 rows)" in out


def test_writes_are_impossible(chain_db):
    assert run_query(chain_db, "DELETE FROM chain").startswith("error: read-only")
    assert run_query(chain_db, "SELECT 1; DROP TABLE chain").startswith("error: one statement")
    # passes the statement check, but SQLite itself refuses: the file is opened mode=ro
    sneaky = run_query(chain_db, "WITH x AS (SELECT 1) DELETE FROM chain")
    assert sneaky.startswith("error:") and "readonly" in sneaky.replace(" ", "").lower()
    assert sqlite3.connect(chain_db).execute("SELECT COUNT(*) FROM chain").fetchone()[0] == 800


def test_results_are_capped(chain_db):
    out = run_query(chain_db, "SELECT * FROM chain", max_rows=5)
    assert "(5 rows shown; more rows exist" in out


def test_check_sql():
    assert check_sql("  -- comment\n select 1 ;") is None
    assert check_sql("pragma table_info(chain)") is None
    assert check_sql("") == "empty query"


def test_schema_summary_and_document_reader(chain_db, tmp_path):
    text = describe(chain_db)
    assert "table chain: ~800 rows" in text and "strike REAL" in text and "ix_chain_date" in text
    assert "view calls" in text
    assert "Query it with sql_query" in documents.read(chain_db)
    (tmp_path / "fake.db").write_text("not sqlite")
    assert "not a SQLite database" in documents.read(tmp_path / "fake.db")


def test_tool_takes_workspace_or_absolute_paths(chain_db, tmp_path):
    (sql_query,) = make_sql_tools(tmp_path)
    assert "(1 rows)" in sql_query.invoke({"path": "/options.sqlite", "sql": "SELECT COUNT(*) FROM chain"})
    assert "(1 rows)" in sql_query.invoke({"path": str(chain_db), "sql": "SELECT COUNT(*) FROM chain"})
    assert "no file" in sql_query.invoke({"path": "/missing.db", "sql": "SELECT 1"})


def test_string_literals_survive_comment_and_statement_checks(chain_db):
    assert check_sql("SELECT 'a--b', 'x;y', \"odd;name\" FROM chain") is None
    assert check_sql("SELECT 'it''s; fine' -- trailing comment\n") is None
    assert check_sql("SELECT 1; SELECT 2") == "one statement per call"
    assert check_sql("SELECT 1 /* ; */ ;") is None
    out = run_query(chain_db, "SELECT 'a--b' AS s, 'x;y' AS t")
    assert "a--b" in out and "x;y" in out
