"""SQLite, natively: `sql_query` runs read-only SQL on a SQLite file (option chains for a backtest,
an app's database, any .db/.sqlite file), and read_document summarises one (documents.py).

Safe by construction, so it needs no approval:
- the file is opened with `mode=ro`, so SQLite itself refuses any write;
- only SELECT / WITH / PRAGMA / EXPLAIN / VALUES statements are accepted, one per call;
- results are capped at `max_rows` (default 200, at most 2000) and long queries are interrupted
  after `TIMEOUT` seconds.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from pathlib import Path

from langchain_core.tools import tool

from sophie_code.core.text import clip

from sophie_code.tools.files import resolve_path

SQLITE_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".db3")
READ_ONLY = re.compile(r"^\s*(select|with|pragma|explain|values)\b", re.I)
TIMEOUT = 60.0
MAX_ROWS = 2000


def _watchdog(conn: sqlite3.Connection) -> threading.Timer:
    """Interrupt whatever `conn` is running after TIMEOUT seconds; cancel it when done."""
    timer = threading.Timer(TIMEOUT, conn.interrupt)
    timer.daemon = True
    timer.start()
    return timer


def connect_ro(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
    conn.execute("PRAGMA query_only = ON")
    return conn


QUOTES = {"'": "'", '"': '"', "`": "`", "[": "]"}


def scan(sql: str) -> tuple[str, int]:
    """(the SQL without comments, the number of statement-ending `;`), honouring quoted strings and
    identifiers ('…', "…", `…`, […]), so `SELECT 'a--b'` and `SELECT 'a;b'` are left alone."""
    out, semis, i, n = [], 0, 0, len(sql)
    while i < n:
        c = sql[i]
        if c in QUOTES:
            close = QUOTES[c]
            j = i + 1
            while j < n:
                if sql[j] == close:
                    if close != "]" and j + 1 < n and sql[j + 1] == close:  # '' escapes a quote
                        j += 2
                        continue
                    break
                j += 1
            out.append(sql[i:j + 1])
            i = j + 1
        elif sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j == -1 else j
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j == -1 else j + 2
            out.append(" ")
        else:
            if c == ";":
                semis += 1
            out.append(c)
            i += 1
    return "".join(out).strip(), semis


def _strip_comments(sql: str) -> str:
    return scan(sql)[0]


def check_sql(sql: str) -> str | None:
    """An error message if `sql` is not a single read-only statement, else None."""
    body, semis = scan(sql)
    trailing = body.endswith(";")
    body = body.rstrip(";").strip()
    if not body:
        return "empty query"
    if semis > (1 if trailing else 0) or (semis and not trailing):
        return "one statement per call"
    if not READ_ONLY.match(body):
        return "read-only: use SELECT, WITH, PRAGMA, EXPLAIN or VALUES"
    return None


def format_rows(cols: list[str], rows: list[tuple], more: bool, max_cell: int = 60) -> str:
    def cell(v) -> str:
        s = "NULL" if v is None else str(v)
        return clip(s, max_cell, squash=False)

    table = [cols] + [[cell(v) for v in r] for r in rows]
    widths = [max(len(r[i]) for r in table) for i in range(len(cols))]
    lines = [" | ".join(c.ljust(w) for c, w in zip(r, widths)) for r in table]
    lines.insert(1, "-+-".join("-" * w for w in widths))
    tail = f"\n({len(rows)} rows shown; more rows exist: add LIMIT/OFFSET or aggregate)" if more else f"\n({len(rows)} rows)"
    return "\n".join(lines) + tail


def run_query(path: Path, sql: str, max_rows: int = 200) -> str:
    problem = check_sql(sql)
    if problem:
        return f"error: {problem}"
    max_rows = max(1, min(int(max_rows), MAX_ROWS))
    conn = connect_ro(path)
    timer = _watchdog(conn)
    try:
        cur = conn.execute(_strip_comments(sql).rstrip(";").strip())
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(max_rows + 1)
    except sqlite3.OperationalError as exc:
        return f"error: {exc}" + (f" (stopped after {TIMEOUT:.0f}s)" if "interrupted" in str(exc) else "")
    except sqlite3.DatabaseError as exc:
        return f"error: {exc}"
    finally:
        timer.cancel()
        conn.close()
    if not cols:
        return "ok (no result set)"
    return format_rows(cols, rows[:max_rows], more=len(rows) > max_rows)


def _row_count(conn: sqlite3.Connection, q: str, kind: str) -> str:
    """Instant at any size: MAX(rowid) walks one b-tree edge instead of COUNT(*)'s full scan, which
    takes minutes on a multi-GB table. Approximate when rows were deleted; exact for append-only
    data such as option chains. Views and WITHOUT ROWID tables say how to count exactly."""
    if kind == "table":
        try:
            n = conn.execute(f"SELECT MAX(rowid) FROM {q}").fetchone()[0]
            return f"~{n or 0:,} rows"
        except sqlite3.OperationalError:
            pass
    return "rows: run SELECT COUNT(*) for an exact count"


def describe(path: Path, sample_rows: int = 1) -> str:
    """Every table and view: approximate row count, columns with types, indexes, a sample row.
    Under the same TIMEOUT watchdog as queries, since a slow view could otherwise hang it."""
    conn = connect_ro(path)
    timer = _watchdog(conn)
    try:
        objects = conn.execute(
            "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
        parts = [f"SQLite database, {len(objects)} tables/views"]
        for name, kind in objects:
            q = '"' + name.replace('"', '""') + '"'
            cols = conn.execute(f"PRAGMA table_info({q})").fetchall()
            parts.append(f"\n{kind} {name}: {_row_count(conn, q, kind)}")
            parts.append("  columns: " + ", ".join(f"{c[1]} {c[2] or 'ANY'}" for c in cols))
            idx = [r[1] for r in conn.execute(f"PRAGMA index_list({q})").fetchall()]
            if idx:
                parts.append("  indexes: " + ", ".join(idx))
            for row in conn.execute(f"SELECT * FROM {q} LIMIT {int(sample_rows)}").fetchall():
                parts.append("  sample: " + ", ".join(f"{c[1]}={row[i]!r}" for i, c in enumerate(cols))[:400])
        return "\n".join(parts)
    except sqlite3.OperationalError as exc:
        return f"error describing {path.name}: {exc}" + (f" (stopped after {TIMEOUT:.0f}s)" if "interrupted" in str(exc) else "")
    finally:
        timer.cancel()
        conn.close()


def make_sql_tools(cwd: Path) -> list:
    @tool
    def sql_query(path: str, sql: str, max_rows: int = 200) -> str:
        """Run read-only SQL on a SQLite database file (.db, .sqlite, .sqlite3): option chains for a
        backtest, an app's data, anything stored in SQLite. One SELECT/WITH/PRAGMA/EXPLAIN statement
        per call; the database is opened read-only. Aggregate in SQL (GROUP BY, AVG, window
        functions) rather than pulling many rows. To see the schema first, call read_document on the
        file or run `SELECT name, sql FROM sqlite_master`. `path` is a workspace path or absolute."""
        p = resolve_path(path, cwd)
        if not p.is_file():
            return f"error: no file at {path}"
        return run_query(p, sql, max_rows)

    return [sql_query]
