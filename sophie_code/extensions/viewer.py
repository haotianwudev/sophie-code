"""Unified local web viewer for SOPHIE (`127.0.0.1`, read-only): Wiki, SQLite explorer, quant runs.

Tabs: Wiki (`/`, when a wiki is active), Data (`/sqlite`: SQLite files and every registered dataset,
Parquet folders and CSV included, read through DuckDB), Runs (`/runs`: stored backtests with
their equity curve, metrics, in-sample / out-of-sample split and tearsheet, when the quant extra is
installed). Launched from SOPHIE via `/viewer [wiki|sql [path]|runs [id]|port|stop]`, or standalone:

    uv run python -m sophie_code.extensions.viewer --cwd F:\\workspace\\quant-wiki

Security:
- Loopback only (`127.0.0.1`) with strict DNS rebinding `Host` check.
- The one POST (SQL) needs `Content-Type: application/json` and, when the browser sends one, a
  same-origin `Origin`: a page on another site cannot make the browser run queries here (a
  cross-site "simple" POST would otherwise execute even though its answer is unreadable).
- Allowlisted database IDs only (never accepts arbitrary filesystem paths over HTTP).
- SQLite opened with `mode=ro` + `PRAGMA query_only = ON`, checked by `tools.sql.check_sql`,
  capped at 200 rows per page (max 1000 for queries), and guarded by `tools.sql._watchdog`.
- Parquet / CSV: a fresh in-memory DuckDB per call with one view over the dataset, then
  `enable_external_access=false` with only that dataset's folder (or file) allowed, and the configuration
  locked: a query can read the dataset and nothing else on disk (no read_text of .env, no COPY, no ATTACH).
  Same statement check, row caps and timeout as SQLite.
- Reuses `wiki_viewer.py`'s Wiki API and local-first HTML (pinned KaTeX SRI, zero web fonts).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sqlite3
import threading
import webbrowser
from html import escape as html_escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from sophie_code.extensions import monitor, viewer_ideas, viewer_jobs, viewer_projects, wiki_viewer
from sophie_code.extensions.wiki import WikiStore
from sophie_code.tools import sql as sql_tools
from sophie_code.core.text import clip

_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".next"}
_ACTIVE: dict[str, "UnifiedViewerServer"] = {}
_ACTIVE_LOCK = threading.Lock()
MAX_PREVIEW_ROWS = 200
MAX_QUERY_ROWS = 1000


def _db_id(path: Path) -> str:
    return hashlib.sha1(str(path.resolve()).encode("utf-8")).hexdigest()[:10]


CSV_SUFFIXES = (".csv", ".tsv")
_DIR_SIZES: dict[tuple[str, int], int] = {}


def data_kind(p: Path) -> str | None:
    """sqlite (by its header), parquet (a file, or a folder holding .parquet files), csv; None otherwise."""
    try:
        if p.is_dir():
            return "parquet" if next(p.rglob("*.parquet"), None) else None
        if not p.is_file():
            return None
        if p.suffix.lower() == ".parquet":
            return "parquet"
        if p.suffix.lower() in CSV_SUFFIXES:
            return "csv"
        with p.open("rb") as f:
            return "sqlite" if f.read(16).startswith(b"SQLite format 3") else None
    except OSError:
        return None


def _size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    key = (str(p), p.stat().st_mtime_ns)  # a folder: summed once per change of its top level
    if key not in _DIR_SIZES:
        _DIR_SIZES[key] = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    return _DIR_SIZES[key]


def _view_name(name: str) -> str:
    out = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in name).strip("_").lower()
    return out or "data"


def discover_sqlite_dbs(home: Path | None, cwd: Path, extra: list[Path] | None = None) -> dict[str, dict]:
    """`{id: {"id", "name", "path", "source", "size", "kind", "table"}}` for every data source the viewer
    shows: SQLite files, and Parquet folders / files and CSV files (registered datasets, workspace files).
    `table` is the view name a Parquet/CSV source is queried by (the dataset's name)."""
    found: dict[str, dict] = {}

    def add(p: Path, source: str, label: str = "", table: str = "") -> None:
        try:
            rp = p.expanduser().resolve()
        except OSError:
            return
        kind = data_kind(rp)
        if kind is None:
            return
        try:
            size = _size(rp)
        except OSError:
            return
        did = _db_id(rp)
        entry = {"id": did, "name": label or rp.name, "path": str(rp), "source": source, "size": size,
                 "kind": kind, "table": _view_name(table or rp.stem)}
        if did not in found:
            found[did] = entry
        elif source == "dataset":  # opened by path and also registered: the dataset's name and table win
            found[did].update(name=entry["name"], table=entry["table"], source="dataset")

    for p in extra or []:
        add(p, "opened")

    # Order = the sidebar's order, and the first is opened by default: the user's data first,
    # SOPHIE's own bookkeeping last.
    if home is not None:
        ds_file = home / "quant" / "datasets.json"
        if ds_file.is_file():
            try:
                data = json.loads(ds_file.read_text(encoding="utf-8"))
                for name, entry in (data or {}).items():
                    p_str = entry.get("path", "")
                    if p_str and entry.get("role") != "qlib":  # every table-like dataset, whatever its format
                        add(Path(p_str), "dataset", f"{name} ({entry.get('role', 'table')})", table=name)
            except (OSError, ValueError):
                pass

    if cwd.is_dir():
        for root_dir, dirs, files in _walk_limited(cwd, max_depth=2):
            dirs[:] = [d for d in sorted(dirs) if d not in _SKIP_DIRS]
            parquets = [fn for fn in sorted(files) if fn.lower().endswith(".parquet")]
            for fn in sorted(files):
                if Path(fn).suffix.lower() in sql_tools.SQLITE_SUFFIXES:
                    add(root_dir / fn, "workspace")
            # a folder of Parquet files is one table (monthly chunks, per-run trades): list it once
            if len(parquets) > 1:
                rel = root_dir.relative_to(cwd).as_posix() if root_dir != cwd else "."
                add(root_dir, "workspace", f"{rel}/ ({len(parquets)} files)", table=root_dir.name)
            elif parquets:
                add(root_dir / parquets[0], "workspace")

    if home is not None:
        for rel, label in (
            ("quant/runs.sqlite", "runs.sqlite (quant)"),
            ("quant/sweeps.sqlite", "sweeps.sqlite (optuna)"),
            ("threads.sqlite", "threads.sqlite (chats)"),
        ):
            add(home / rel, "home", label)

    return found


def _walk_limited(base: Path, max_depth: int = 2):
    import os

    base_depth = len(base.parts)
    for root, dirs, files in os.walk(base):
        rp = Path(root)
        if len(rp.parts) - base_depth >= max_depth:
            dirs[:] = []
        yield rp, dirs, files


def _q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def sqlite_schema(path: Path) -> dict:
    conn = sql_tools.connect_ro(path)
    timer = sql_tools._watchdog(conn)
    try:
        rows = conn.execute(
            "SELECT name, type, sql FROM sqlite_master "
            "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
        objects = []
        for name, kind, ddl in rows:
            qn = _q(name)
            cols = [
                {"name": c[1], "type": c[2] or "ANY", "pk": bool(c[5]), "notnull": bool(c[3])}
                for c in conn.execute(f"PRAGMA table_info({qn})").fetchall()
            ]
            indexes = [r[1] for r in conn.execute(f"PRAGMA index_list({qn})").fetchall()]
            approx_rows: int | None = None
            if kind == "table":
                try:
                    n = conn.execute(f"SELECT MAX(rowid) FROM {qn}").fetchone()[0]
                    approx_rows = int(n or 0)
                except sqlite3.OperationalError:
                    approx_rows = None
            objects.append({
                "name": name,
                "type": kind,
                "approx_rows": approx_rows,
                "columns": cols,
                "indexes": indexes,
                "sql": ddl or "",
            })
        return {"path": str(path), "name": path.name, "objects": objects}
    finally:
        timer.cancel()
        conn.close()


def sqlite_rows(path: Path, table: str, limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(int(limit), MAX_PREVIEW_ROWS))
    offset = max(0, int(offset))
    conn = sql_tools.connect_ro(path)
    timer = sql_tools._watchdog(conn)
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
            (table,),
        ).fetchone()
        if not exists:
            raise ValueError(f"no table or view named {table!r}")
        cur = conn.execute(f"SELECT * FROM {_q(table)} LIMIT ? OFFSET ?", (limit + 1, offset))
        cols = [d[0] for d in cur.description or []]
        raw = cur.fetchmany(limit + 1)
        more = len(raw) > limit
        return {"table": table, "columns": cols, "rows": [_json_row(r) for r in raw[:limit]],
                "offset": offset, "limit": limit, "more": more}
    finally:
        timer.cancel()
        conn.close()


def sqlite_query(path: Path, sql: str, max_rows: int = 200) -> dict:
    problem = sql_tools.check_sql(sql)
    if problem:
        raise ValueError(problem)
    max_rows = max(1, min(int(max_rows), MAX_QUERY_ROWS))
    conn = sql_tools.connect_ro(path)
    timer = sql_tools._watchdog(conn)
    try:
        cleaned = sql_tools._strip_comments(sql).rstrip(";").strip()
        cur = conn.execute(cleaned)
        cols = [d[0] for d in cur.description or []]
        raw = cur.fetchmany(max_rows + 1)
        more = len(raw) > max_rows
        return {"columns": cols, "rows": [_json_row(r) for r in raw[:max_rows]],
                "count": min(len(raw), max_rows), "more": more}
    except sqlite3.OperationalError as exc:
        msg = str(exc) + (f" (stopped after {sql_tools.TIMEOUT:.0f}s)" if "interrupted" in str(exc) else "")
        raise ValueError(msg) from None
    except sqlite3.DatabaseError as exc:
        raise ValueError(str(exc)) from None
    finally:
        timer.cancel()
        conn.close()


def _duck_view(entry: dict):
    """(connection, view) for a Parquet/CSV source, locked down to that source's files."""
    import duckdb

    p = Path(entry["path"])
    q = p.as_posix().replace("'", "''")
    if entry["kind"] == "parquet":
        src = (f"read_parquet('{q}/**/*.parquet', hive_partitioning = true, union_by_name = true)"
               if p.is_dir() else f"read_parquet('{q}')")
    else:
        src = f"read_csv_auto('{q}')"
    con = duckdb.connect()
    view = entry.get("table") or "data"
    con.execute(f"CREATE VIEW {_q(view)} AS SELECT * FROM {src}")
    con.execute(f"SET allowed_directories = ['{q}']" if p.is_dir() else f"SET allowed_paths = ['{q}']")
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return con, view


def _duck_run(entry: dict, fn):
    """Run fn(con, view) with the SQLite-like timeout; DuckDB errors come back as ValueError."""
    import duckdb

    con, view = _duck_view(entry)
    timer = threading.Timer(sql_tools.TIMEOUT, con.interrupt)
    timer.daemon = True
    timer.start()
    try:
        return fn(con, view)
    except duckdb.InterruptException:
        raise ValueError(f"stopped after {sql_tools.TIMEOUT:.0f}s") from None
    except duckdb.Error as exc:
        raise ValueError(str(exc).splitlines()[0]) from None
    finally:
        timer.cancel()
        con.close()


def duck_schema(entry: dict) -> dict:
    def go(con, view):
        cols = [{"name": r[0], "type": r[1], "pk": False, "notnull": r[2] == "NO"}
                for r in con.execute(f"DESCRIBE {_q(view)}").fetchall()]
        rows = None
        if entry["kind"] == "parquet" or entry.get("size", 0) < 100_000_000:  # Parquet counts from metadata
            rows = int(con.execute(f"SELECT COUNT(*) FROM {_q(view)}").fetchone()[0])
        return cols, rows

    cols, rows = _duck_run(entry, go)
    p = Path(entry["path"])
    years = sorted(d.name[5:] for d in p.glob("year=*")) if p.is_dir() else []
    note = f"partitioned by year: {years[0]}..{years[-1]} ({len(years)} folders)" if years else ""
    return {"path": str(p), "name": entry["name"], "kind": entry["kind"], "note": note,
            "objects": [{"name": entry.get("table") or "data", "type": entry["kind"], "approx_rows": rows,
                         "columns": cols, "indexes": [], "sql": ""}]}


def duck_rows(entry: dict, table: str, limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(int(limit), MAX_PREVIEW_ROWS))
    offset = max(0, int(offset))
    if table != entry.get("table"):
        raise ValueError(f"no table or view named {table!r}")

    def go(con, view):
        cur = con.execute(f"SELECT * FROM {_q(view)} LIMIT ? OFFSET ?", [limit + 1, offset])
        cols = [d[0] for d in cur.description or []]
        return cols, cur.fetchmany(limit + 1)

    cols, raw = _duck_run(entry, go)
    return {"table": table, "columns": cols, "rows": [_json_row(r) for r in raw[:limit]], "offset": offset,
            "limit": limit, "more": len(raw) > limit}


def duck_query(entry: dict, sql: str, max_rows: int = 200) -> dict:
    problem = sql_tools.check_sql(sql)
    if problem:
        raise ValueError(problem)
    max_rows = max(1, min(int(max_rows), MAX_QUERY_ROWS))

    def go(con, view):
        cur = con.execute(sql_tools._strip_comments(sql).rstrip(";").strip())
        cols = [d[0] for d in cur.description or []]
        return cols, cur.fetchmany(max_rows + 1)

    cols, raw = _duck_run(entry, go)
    return {"columns": cols, "rows": [_json_row(r) for r in raw[:max_rows]], "count": min(len(raw), max_rows),
            "more": len(raw) > max_rows}


def data_schema(entry: dict) -> dict:
    if entry.get("kind", "sqlite") == "sqlite":
        return {**sqlite_schema(Path(entry["path"])), "kind": "sqlite", "note": ""}
    return duck_schema(entry)


def data_rows(entry: dict, table: str, limit: int = 50, offset: int = 0) -> dict:
    if entry.get("kind", "sqlite") == "sqlite":
        return sqlite_rows(Path(entry["path"]), table, limit=limit, offset=offset)
    return duck_rows(entry, table, limit=limit, offset=offset)


def data_query(entry: dict, sql: str, max_rows: int = 200) -> dict:
    if entry.get("kind", "sqlite") == "sqlite":
        return sqlite_query(Path(entry["path"]), sql, max_rows=max_rows)
    return duck_query(entry, sql, max_rows=max_rows)


def _json_row(row: tuple) -> list[Any]:
    out = []
    for v in row:
        if isinstance(v, float) and not math.isfinite(v):
            out.append(str(v))  # NaN / inf are not JSON; the browser would fail to parse the page
        elif v is None or isinstance(v, (int, float, bool)):
            out.append(v)
        elif isinstance(v, bytes):
            out.append(f"<blob {len(v)} bytes>")
        else:
            out.append(clip(v, 400, squash=False))
    return out


def _self_wiki() -> WikiStore | None:
    """SOPHIE's own wiki (its own folder: SOPHIE_SELF_WIKI_DIR or sophie-wiki/ next to the repo), when it is there."""
    from sophie_code.extensions.selfwiki import find_root

    root = find_root()
    return WikiStore(root) if root is not None else None


SELF_WIKI_ABOUT = ("SOPHIE's own wiki, read-only: how-it-works pages say what each part of SOPHIE does and how to use it, "
                   "how-to-develop pages how it is built, research pages the rules, plans and logs of research. She answers questions about herself from these pages.")


# The Wiki tab's switch between the user's wiki and SOPHIE's own (`?wiki=sophie`): every Wiki API call carries
# the page's choice, and the select reloads the page with the other one. Shown only when both exist.
_WIKI_SWITCH_JS = r"""<script>
const WIKI = new URLSearchParams(location.search).get("wiki") || "";
const _fetchWiki = window.fetch.bind(window);
window.fetch = (url, opts) => (typeof url === "string" && url.startsWith("/api/") && url !== "/api/prefs" && WIKI)
  ? _fetchWiki(url + (url.includes("?") ? "&" : "?") + "wiki=" + encodeURIComponent(WIKI), opts) : _fetchWiki(url, opts);
const sw = document.getElementById("wikiSwitch");
if (sw) { sw.value = WIKI; sw.onchange = () => { location.search = sw.value ? "?wiki=" + sw.value : ""; }; }
</script>"""


def _wiki_switch(choices: list[tuple[str, str]]) -> str:
    """The select between wikis, for the Wiki tab's header (nothing when there is only one)."""
    if len(choices) < 2:
        return ""
    opts = "".join(f'<option value="{key}">{html_escape(name)}</option>' for key, name in choices)
    return (f'<select id="wikiSwitch" class="wiki-pill" title="Which wiki: yours or SOPHIE\'s own" '
            f'style="cursor:pointer;font:inherit">{opts}</select>')


def _wiki_html_with_sqlite_link(has_runs: bool = False, choices: list[tuple[str, str]] | None = None) -> str:
    """Reuse wiki_viewer's local-first HTML with SQLite, Runs and Projects tab links in the header, and the switch
    between wikis (`choices`: (query value, name) pairs) beside the wiki's name."""
    style = ("height:29px;padding:0 12px;border-radius:7px;display:inline-flex;align-items:center;"
             "color:var(--muted);text-decoration:none;font-size:12.5px;font-weight:500;")
    nav = (f'<a href="/sqlite" style="{style}">Data</a>' + (f'<a href="/runs" style="{style}">Runs</a>' if has_runs else "")
           + f'<a href="/projects" style="{style}">Projects</a>')
    html = wiki_viewer._HTML.replace("</nav>", f"{nav}</nav>", 1)
    html = html.replace('<span class="wiki-pill" id="wikiName">', _wiki_switch(choices or []) + '<span class="wiki-pill" id="wikiName">', 1)
    # the switch's script runs before the page's own, so its first /api/meta call already asks for the chosen wiki
    return html.replace("<script>", _WIKI_SWITCH_JS + "\n<script>", 1) if html.count("<script>") else html


# Viewer settings kept across viewers and ports: a browser keeps localStorage per origin, and the
# viewer gets a new port each time, so it would forget them. Stored in SOPHIE_HOME/viewer.json and
# applied as the page is served (no flash of the other theme). Each key lists its allowed values.
PREFS: dict[str, tuple[str, ...]] = {
    "theme": ("dark", "light"),
    "wiki_sort": tuple(wiki_viewer.PAGE_SORTS),
}
PREFS_FILE = "viewer.json"
_PREFS_LOCK = threading.Lock()


def load_prefs(home: Path | None) -> dict[str, str]:
    prefs = {k: v[0] for k, v in PREFS.items()}
    if home is None:
        return prefs
    try:
        saved = json.loads((Path(home) / PREFS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return prefs
    if isinstance(saved, dict):
        prefs.update({k: v for k, v in saved.items() if k in PREFS and v in PREFS[k]})
    return prefs


def save_prefs(home: Path | None, changes: dict) -> dict[str, str]:
    """Apply the known keys with allowed values; anything else is ignored. Atomic, locked."""
    from sophie_code.tools.config import _atomic_write

    from contextlib import nullcontext

    from sophie_code.core.files import file_lock

    with _PREFS_LOCK, (file_lock(Path(home) / PREFS_FILE) if home is not None else nullcontext()):
        prefs = load_prefs(home)
        prefs.update({k: v for k, v in (changes or {}).items() if k in PREFS and v in PREFS[k]})
        if home is not None:
            Path(home).mkdir(parents=True, exist_ok=True)
            _atomic_write(Path(home) / PREFS_FILE, json.dumps(prefs, indent=2) + "\n")
        return prefs


def prefs_saved(home: Path | None) -> bool:
    return home is not None and (Path(home) / PREFS_FILE).is_file()


def with_prefs(html: str, prefs: dict[str, str], saved: bool = True) -> str:
    """The page with the saved theme and wiki sort already on <html>. Before anything is saved, the page is marked
    `data-prefs="new"` so it adopts (and saves) a theme an older viewer kept in localStorage."""
    mark = "" if saved else ' data-prefs="new"'
    return html.replace(
        "<html lang=\"en\">",
        f'<html lang="en" data-theme="{prefs["theme"]}" data-wiki-sort="{prefs["wiki_sort"]}"{mark}>',
        1,
    )


# Older viewers kept the theme in localStorage (per port); adopted once, then the server's copy rules.
ADOPT_JS = """if (document.documentElement.getAttribute("data-prefs") === "new") {
    const old = localStorage.getItem("sophie-wiki-theme");
    if (old === "light" || old === "dark") window.sophieSetTheme(old);
  }"""


# The toggle every tab page carries: flips data-theme and saves it on the server.
# ---- tabs from plugins -------------------------------------------------------------------------
# A package adds a viewer tab with an entry point in this group whose target returns a ViewerTab
# (e.g. sophie-paper-research's Papers tab). The viewer loads them itself, so the tab is there whether
# the viewer was opened from SOPHIE or on its own.
VIEWER_TAB_GROUP = "sophie_code.viewer_tabs"


@dataclass(frozen=True)
class ViewerTab:
    name: str                     # the nav label
    path: str                     # the page, e.g. "/papers"
    body: Callable[[], str]       # the page from <body> on; tab_html adds the shared head and stylesheet
    api_prefix: str               # GET routes under this prefix go to `api`
    api: Callable[[str, dict, Any, Any], tuple[int, Any]]   # (route, query, home, wiki store) -> (status, JSON)
    # True: `body` is only what goes under the header (no <body>, <header>, nav or theme button); the viewer
    # writes the same header as every core tab (tab_header), with this tab marked active. New tabs set it.
    shared_header: bool = False
    # The research area this tab shows (Project.kind). The viewer then puts the area's projects in a bar under the header:
    # which one is chosen (?project=<slug>), its state, result, wiki pages and Monitor state. The page reads `PROJECT` and
    # `await window.PROJECTS` ({list, current}).
    kind: str = ""
    studies: Callable[[Any, str], list[dict]] | None = None   # (home, slug) -> [{"name", "status", "note", "href"}], for the project's page
    # More sections on that page: (home, slug) -> [{"id", "title", "kind", ...}], plain data that the viewer draws (sectionHtml):
    #   kpis   "items": [[label, value], ...]
    #   table  "columns": [name, ...], "rows": [[cell, ...], ...]; a cell is text, a number, {"text", "href"} or {"state"}
    #   text   "text": Markdown
    #   chart  "chart": {"title", "dates", "series": [{"name", "values"}], "unit"...} as chartHtml takes it
    sections: Callable[[Any, str], list[dict]] | None = None


# Plugin tabs that failed to load, "<entry point>: <why>" (shown by /viewer and on the viewer's console), like
# quant.engines.LOAD_ERRORS: a broken tab must not take the viewer down, and must not vanish without a word.
TAB_ERRORS: list[str] = []


def viewer_tabs(home: Path | None = None) -> list[ViewerTab]:
    from importlib.metadata import entry_points

    # The class plugins build: this module's own copy. Run as `python -m`, this file is also __main__, whose
    # ViewerTab is a different class, so an isinstance check against it would drop every plugin tab.
    from sophie_code.extensions.viewer import ViewerTab as tab_class

    tabs, TAB_ERRORS[:] = [monitor.tab()] if monitor.source() else [], []
    if viewer_jobs.wanted(home):
        tabs.append(viewer_jobs.tab())
    for ep in entry_points(group=VIEWER_TAB_GROUP):
        try:
            tab = ep.load()()
        except Exception as exc:  # noqa: BLE001 - one broken tab must not take the viewer down
            TAB_ERRORS.append(f"{ep.name}: {type(exc).__name__}: {exc}")
            continue
        if isinstance(tab, tab_class):
            tabs.append(tab)
        else:
            TAB_ERRORS.append(f"{ep.name}: returned {type(tab).__name__}, not a ViewerTab")
    return tabs


CORE_TABS = (("Wiki", "/", "wikiTab"), ("Data", "/sqlite", ""), ("Runs", "/runs", "runsTab"), ("Projects", "/projects", ""), ("Ideas", "/ideas", ""))


def tab_header(active: str, pill: str = '<span class="pill">read-only</span>') -> str:
    """The header every tab shares: brand, the core tabs (plugin tabs are added by nav_with_tabs, `active` marked),
    the read-only pill and the theme button; two_level_nav leaves out Wiki and Runs when this viewer has none."""
    def link(name, path, elem_id):
        attrs = (f' id="{elem_id}"' if elem_id else "") + (' class="active"' if path == active else "")
        return f'<a{attrs} href="{path}">{name}</a>'

    links = "".join(link(*tab) for tab in CORE_TABS)
    return (f'<header>\n  <div class="brand"><span class="mark">S</span> SOPHIE Viewer</div>\n'
            f'  <nav class="tabs" data-active="{active}">{links}</nav>\n  {pill}\n'
            '  <button class="btn sm theme-btn" id="themeBtn" title="Toggle light/dark theme (t)"><span class="ico">◐</span> '
            '<span id="themeLabel">Light</span></button>\n</header>\n')


def tab_html(title: str, body: str, active: str | None = None, kind: str = "", pill: str | None = None) -> str:
    """A plugin tab's page: the Data tab's head (stylesheet, theme) with the tab's own body. With `active` (the
    tab's path), `body` is only the content: the shared header (tab_header) goes above it, and with `kind` the bar
    of that area's projects."""
    head = _HEAD.replace("__TITLE__", title)
    if active is None:
        return head + body
    if "</html>" not in body:
        body += "\n</body>\n</html>\n"
    header = tab_header(active, pill) if pill is not None else tab_header(active)
    bar = _PROJECT_BAR.replace("__KIND__", kind).replace("__PATH__", active) if kind else ""
    return head + "<body>\n" + header + bar + body


def nav_with_tabs(html: str, tabs: list[ViewerTab]) -> str:
    """Every page's nav, plus a link to each plugin tab it does not have yet (marked active when the nav says so)."""
    import re

    m = re.search(r'<nav class="tabs" data-active="([^"]*)"', html)
    active = m.group(1) if m else None
    on = ' class="active"'
    links = "".join(f'<a{on if t.path == active else ""} href="{t.path}">{t.name}</a>'
                    for t in tabs if f'href="{t.path}"' not in html)
    return html.replace("</nav>", links + "</nav>", 1) if links else html


def ordered_nav(html: str, tabs: list[ViewerTab]) -> str:
    """The nav's links in one order on every page: projects, the research areas, what is followed; then the reading (wiki,
    papers, ...); then runs and data. The Wiki tab's own buttons stay before them."""
    import re

    areas = [t.path for t in tabs if t.kind]
    others = [t.path for t in tabs if not t.kind and t.path not in ("/monitor", "/jobs")]
    groups = [["/projects", "/ideas", *areas, "/monitor"], ["/", *others], ["/runs", "/sqlite", "/jobs"]]
    place = {path: (g, i) for g, paths in enumerate(groups) for i, path in enumerate(paths)}

    def sort(m):
        found = re.findall(r"<a\b[^>]*>.*?</a>", m[2], re.S)
        rows = sorted((place.get("".join(re.findall(r'href="([^"]*)"', a)[:1]), (1, 99)), n, a) for n, a in enumerate(found))
        out, last = [], None
        for (g, _), _, a in rows:
            out.append(('<i class="gap"></i>' if last is not None and g != last else "") + a)
            last = g
        return m[1] + re.sub(r"<a\b[^>]*>.*?</a>\s*", "", m[2], flags=re.S) + "".join(out) + m[3]

    return re.sub(r'(<nav class="tabs"[^>]*>)(.*?)(</nav>)', sort, html, count=1, flags=re.S)


def two_level_nav(html: str, tabs: list[ViewerTab], default_active: str = "", has_runs: bool = True,
                  has_wiki: bool = True) -> str:
    """Upgrade the single-row nav into 2 levels:
    Level 1 (in <header>): Research | Library | Lab
    Level 2 (under </header>, <nav class="subtabs">): the sibling tabs in the active group
    (plus any Wiki inner <button> tabs on the Wiki page). Wiki and Runs are left out when this viewer has none,
    so a group never opens on a page that is not there."""
    import re

    m_nav = re.search(r'<nav class="tabs"([^>]*)>(.*?)</nav>', html, re.S)
    if not m_nav:
        return html
    attrs, inner = m_nav.group(1), m_nav.group(2)
    m_act = re.search(r'data-active="([^"]*)"', attrs)
    active = m_act.group(1) if m_act else default_active

    links = re.findall(r"<a\b[^>]*>.*?</a>", inner, re.S)
    buttons = re.findall(r"<button\b[^>]*>.*?</button>", inner, re.S)
    if not links:
        return html

    def href_of(a: str) -> str:
        hs = re.findall(r'href="([^"]*)"', a)
        return hs[0] if hs else ""

    def label_of(a: str) -> str:
        return re.sub(r"<[^>]+>", "", a).strip()

    # Map each link to one of the 3 top-level groups
    areas = [t.path for t in tabs if t.kind]
    research_paths = ["/projects", "/ideas", *areas, "/monitor"]
    lab_paths = ["/runs", "/sqlite", "/jobs"]
    others = [t.path for t in tabs if not t.kind and t.path not in ("/monitor", "/jobs")]
    library_paths = ["/", *others]
    group_defs = [
        ("research", "Research", research_paths),
        ("library", "Library", library_paths),
        ("lab", "Lab", lab_paths),
    ]
    path_to_group = {p: gid for gid, _, paths in group_defs for p in paths}

    grouped: dict[str, list[tuple[int, str, str]]] = {gid: [] for gid, _, _ in group_defs}
    missing = {path for path, there in (("/", has_wiki), ("/runs", has_runs)) if not there}
    for idx, a in enumerate(links):
        h = href_of(a)
        if h in missing:
            continue
        gid = path_to_group.get(h, "library")
        # Order within group follows the group's list, unknowns at end
        paths = next(ps for g, _, ps in group_defs if g == gid)
        order = paths.index(h) if h in paths else 99 + idx
        grouped[gid].append((order, h, a))

    for gid in grouped:
        grouped[gid].sort(key=lambda row: row[0])

    # On Wiki page (`/`), ensure there is an explicit active "Wiki" link inside Library subtabs
    if active == "/" and not any(h == "/" for _, h, _ in grouped["library"]):
        grouped["library"].insert(0, (-1, "/", '<a id="wikiTab" class="active" href="/">Wiki</a>'))

    # Determine which Level-1 group is active
    active_group = path_to_group.get(active, "")
    if not active_group:
        for gid, _, _ in group_defs:
            if any('class="active"' in a or " active" in a for _, _, a in grouped[gid]):
                active_group = gid
                break
    if not active_group:
        active_group = next((gid for gid, _, _ in group_defs if grouped[gid]), "research")

    # Build Level-1 group links (each goes to its first visible tab)
    l1_parts = []
    for gid, gname, _ in group_defs:
        items = grouped[gid]
        if not items:
            continue
        target = items[0][1]
        cls = ' class="active"' if gid == active_group else ""
        l1_parts.append(f'<a{cls} data-group="{gid}" href="{target}">{gname}</a>')
    l1_nav = f'<nav class="tabs" data-level="1" data-active-group="{active_group}">' + "".join(l1_parts) + "</nav>"

    # Build Level-2 subtabs bar for the active group
    sub_links = []
    for _, h, a in grouped[active_group]:
        # Clean inline style overrides from old wiki_viewer links so subtabs style uniformly
        clean_a = re.sub(r'\s*style="[^"]*"', "", a)
        if active and h == active and "active" not in clean_a:
            clean_a = clean_a.replace("<a ", '<a class="active" ', 1)
        sub_links.append(clean_a)

    sub_inner = '<div class="subtabs-group">' + "".join(sub_links) + "</div>"
    if buttons:
        sub_inner += '<i class="subgap"></i><div class="subtabs-group wiki-views" id="tabs">' + "".join(buttons) + "</div>"
    sub_nav = f'<nav class="subtabs" aria-label="Section tabs">{sub_inner}</nav>'

    # Replace old <nav class="tabs"> with Level-1 nav, and insert Level-2 bar right after </header>
    html = html[:m_nav.start()] + l1_nav + html[m_nav.end():]
    hdr_end = html.find("</header>")
    if hdr_end != -1:
        pos = hdr_end + len("</header>")
        html = html[:pos] + "\n" + sub_nav + html[pos:]
    return html


# Helpers every tab's script uses, put in place of __COMMON_JS__ by UnifiedViewerServer.page.
COMMON_JS = r"""__MATH_JS__
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
// Markdown for records, pages and progress logs: # to ### headings, - / * bullets, tables, **bold**, `code`,
// _italics_, [text](https://…) links, a 12-hex `run id` links to the Runs tab; [[path|text]] goes through
// opts.wikilink(path, text) (default: the text); $…$ / $$…$$ math through KaTeX (MATH_JS). Escaped first, so page
// text can never inject markup.
function mdRender(text, opts = {}) {
  const wl = opts.wikilink || ((path, t) => `<span class="link">${t || path}</span>`);
  const inline = s => withMath(s, inlineText);
  const inlineText = s => esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([0-9a-f]{12})`/g, `<a class="link" href="/runs?id=$1"><code>$1</code></a>`)
    .replace(/`([^`]+)`/g, "<code>$1</code>").replace(/(^|\s)_(.+?)_(?=\s|$|[.,;:])/g, "$1<em>$2</em>")
    .replace(/\[\[([^|\]]+)\|([^\]]+)\]\]/g, (m, p, t) => wl(p, t)).replace(/\[\[([^\]]+)\]\]/g, (m, p) => wl(p, ""))
    .replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, `<a class="link" href="$2" target="_blank" rel="noopener">$1</a>`);
  const out = []; let table = null, fence = false;
  const lines = String(text ?? "").split("\n");
  // A file wrapped at a fixed width is one paragraph: a long line goes on in the next, unless that starts something of its own.
  const goesOn = (a, b) => !fence && b != null && a.length >= 80 && b.trim() && !/^\s*([-*] |\d+[.)] |#|\||>|```)/.test(b) && !mathBlockOpen(b);
  for (let i = 0; i < lines.length; i++) {
    let line = lines[i];
    const block = mathBlockOpen(line) ? mathBlock(lines, i) : null;
    if (block) {
      if (table) { out.push(table + "</tbody></table></div>"); table = null; }
      out.push(`<div style="overflow-x:auto">${renderMath(block[0].trim(), true)}</div>`);
      i = block[1] - 1; continue;
    }
    if (/^\|/.test(line)) {
      if (/^\|[\s:|-]+\|$/.test(line.trim())) continue;
      const cells = splitCells(line);
      if (!table) { table = `<div class="table-wrap"><table><thead><tr>${cells.map(c => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>`; continue; }
      table += `<tr>${cells.map(c => `<td>${inline(c)}</td>`).join("")}</tr>`; continue;
    }
    if (table) { out.push(table + "</tbody></table></div>"); table = null; }
    if (/^\s*```/.test(line)) fence = !fence;
    if (!/^#/.test(line)) while (goesOn(lines[i], lines[i + 1])) line += " " + lines[++i].trim();
    if (/^### /.test(line)) out.push(`<h4 style="margin:12px 0 4px">${inline(line.slice(4))}</h4>`);
    else if (/^## /.test(line)) out.push(`<h3 style="margin:16px 0 6px">${inline(line.slice(3))}</h3>`);
    else if (/^# /.test(line)) out.push(`<h2>${inline(line.slice(2))}</h2>`);
    else if (/^\s*[-*] /.test(line)) out.push(`<div style="padding-left:14px;text-indent:-10px">• ${inline(line.replace(/^\s*[-*] /, ""))}</div>`);
    else if (/^\d+[.)] /.test(line)) out.push(`<div style="padding-left:21px;text-indent:-17px;margin:3px 0">${inline(line)}</div>`);
    else out.push(line.trim() ? `<div>${inline(line)}</div>` : `<div style="height:6px"></div>`);
  }
  if (table) out.push(table + "</tbody></table></div>");
  return out.join("");
}
// A record's stages in order with the current one marked: proposed › in_sample › …
function stageStrip(stages, current) {
  return stages.map(s => `<span style="padding:2px 7px;border-radius:6px;font-size:11px;${s === current ? "background:var(--accent-soft);color:var(--accent);font-weight:700" : "color:var(--muted)"}">${esc(s)}</span>`).join("›");
}
// The state of a study, project or followed strategy, in one look on every tab.
const STATE_LOOK = {accepted: "ok", ok: "ok", paper: "", rejected: "breach", breach: "breach", watch: "watch", waiting: "waiting", closed: "off", dropped: "off", done: "ok", missing: "breach", later: "off", lead: ""};
const STATE_WORDS = {ok: "on track", watch: "watch", breach: "limit broken", waiting: "not started", paper: "followed on paper"};
// A state may say more than its word ("dropped for now"): the first word gives the look.
const stateLook = s => STATE_LOOK[s] ?? STATE_LOOK[String(s).toLowerCase().split(/[^a-z]/)[0]];
const statusBadge = s => s ? `<span class="st ${stateLook(s) || ""}"><i></i>${esc(STATE_WORDS[s] || String(s).replace(/_/g, " "))}</span>` : "";
const pageUrl = p => `/?${p.wiki ? "wiki=" + p.wiki + "&" : ""}page=${encodeURIComponent(p.path)}`;
// The research project chosen in the bar under the header (tabs with a `kind`); await window.PROJECTS for its details.
const PROJECT = new URLSearchParams(location.search).get("project") || "";
// This tab's address for a query, keeping the chosen project: tabUrl("/options", "view=library", "puts")
const tabUrl = (path, q, project) => { const all = [project ? "project=" + encodeURIComponent(project) : "", q].filter(Boolean).join("&"); return path + (all ? "?" + all : ""); };
// A project's wiki pages as sidebar items; open(page) shows one.
function researchList(el, pages, open) {
  el.innerHTML = pages.map((p, i) => `<button class="item" data-page="${esc(p.path)}" data-i="${i}" title="${esc(p.summary)}"><span class="t">${esc(p.label[0].toUpperCase() + p.label.slice(1))}</span></button>`).join("");
  el.querySelectorAll("[data-page]").forEach(b => b.onclick = () => open(pages[+b.dataset.i]));
}
// One wiki page as cards: the wiki's own copy, its links opening in the Wiki tab (or where `link(path)` says).
async function wikiPageHtml(p, link) {
  const r = await fetch(`/api/page?${p.wiki ? "wiki=" + p.wiki + "&" : ""}path=${encodeURIComponent(p.path)}`).then(x => x.json());
  if (r.error) return `<div class="card err">${esc(r.error)}</div>`;
  const wikilink = (path, t) => `<a class="link" href="${(link && link(path)) || pageUrl({wiki: p.wiki, path: path.split("#")[0]})}">${t || path}</a>`;
  return `<div class="card"><div class="head"><strong style="font-size:17px">${esc(p.title)}</strong><span class="end"><a class="link" href="${pageUrl(p)}">Open in the wiki</a></span></div></div>` +
    `<div class="card wraps text">${mdRender(r.body, {wikilink})}</div>`;
}
// ---- page parts: a new number, column or section is one more entry in a list ----
// Headline numbers: [[label, value], ...]; an entry that is null or false is left out.
const kpis = items => `<div class="kpis">${items.filter(Boolean).map(([label, value]) => `<div class="kpi"><b>${esc(value ?? "–")}</b><span>${esc(label)}</span></div>`).join("")}</div>`;
// A table from its columns: [{name, html: row => ..., num, id, style, w}] (id: the row's name, never wrapped; w: its width, "20%"); `html` returns HTML, so it escapes its own text.
const tableHtml = (columns, rows, style = "") => { const cols = columns.filter(Boolean);
  return `<div class="table-wrap"${style ? ` style="${style}"` : ""}><table><thead><tr>${cols.map(c => `<th${c.num ? ' class="num"' : ""}${c.w ? ` style="width:${c.w}"` : ""}>${esc(c.name)}</th>`).join("")}</tr></thead><tbody>` +
    rows.map(r => `<tr>${cols.map(c => `<td${c.num ? ' class="num"' : c.id ? ' class="id"' : ""}${c.style ? ` style="${c.style}"` : ""}>${c.html(r)}</td>`).join("")}</tr>`).join("") + `</tbody></table></div>`; };
// A long text clamped in a card (`.txt.clamp` inside a `.tw` that holds its `.more` button): the button shows only when
// the text really is cut off. Inside a closed <details> it waits for the first open, where it can be measured. A box
// with no `.tw` or no button still clamps: only its button is missing, never the rest of the page.
function wireClamps(root) {
  root.querySelectorAll(".txt.clamp:not([data-wired])").forEach(el => {
    const d = el.closest("details");
    if (d && !d.open) { d.addEventListener("toggle", () => wireClamps(root), {once: true}); return; }
    el.dataset.wired = "1";
    const btn = el.closest(".tw")?.querySelector(".more");
    const long = el.scrollHeight > el.clientHeight + 8;
    if (!long) el.classList.remove("clamp");
    if (btn) { btn.hidden = !long; if (long) btn.onclick = () => { btn.textContent = el.classList.toggle("clamp") ? "Show all" : "Show less"; }; }
  });
}
// A page from its parts, in order: [{id, html: ctx => ..., after: ctx => ...}]. An empty part is left out; one that fails
// says so in its place and the others still show. `after` runs once the page is there (clicks, late data).
function drawParts(el, parts, ctx) {
  const failed = (p, e) => `<div class="card err">${esc(p.id)}: ${esc(e.message)}</div>`;
  const drawn = parts.map(p => { try { return [p, p.html(ctx) || ""]; } catch (e) { return [{id: p.id}, failed(p, e)]; } }).filter(x => x[1]);
  el.innerHTML = drawn.map(([p, html]) => `<section data-part="${esc(p.id)}">${html}</section>`).join("");
  wireClamps(el);
  drawn.forEach(([p]) => { const box = el.querySelector(`[data-part="${p.id}"]`);
    if (p.after) Promise.resolve().then(() => p.after(ctx, box)).catch(e => box.insertAdjacentHTML("beforeend", failed(p, e))); });
}
// A section given as data (ViewerTab.sections, projects/views.py SECTIONS). A new kind is one more entry here.
const cellHtml = c => c == null ? "–" : typeof c !== "object" ? esc(c) : c.state ? statusBadge(c.state)
  : /^(\/(?!\/)|https:\/\/)/.test(c.href || "") ? `<a class="link" href="${esc(c.href)}">${esc(c.text)}</a>` : esc(c.text);
// The research steps (projects/steps.py): rows [number, name, {state}, text] where the text is Markdown, the step's
// result or what it still leaves. Readable lines, not a table's column; a long result is clamped with Show all.
const STEP_LOOK = {done: "ok", now: "", later: "waiting", missing: "breach"};
const stepBadge = st => `<span class="st ${STEP_LOOK[st] ?? ""}"><i></i>${esc(st)}</span>`;
const stepsHtml = s => `<div class="steps">` + s.rows.map(row => {
  const [n, name, state, text] = row, st = (state && state.state) || "";
  const body = mdRender(text, {wikilink: (path, t) => `<a class="link" href="${pageUrl({path: path.split("#")[0]})}">${t || path}</a>`});
  return `<div class="step ${esc(st)}"><span class="n">${esc(n)}</span><div class="sb"><strong>${esc(name)}</strong>${stepBadge(st)}</div>` +
    `<div class="tw"><div class="txt clamp">${body}</div><button class="btn ghost sm more" hidden>Show all</button></div></div>`;
}).join("") + `</div>`;
const SECTION_KINDS = {
  kpis: s => kpis(s.items),
  table: s => tableHtml(s.columns.map((name, i) => ({name, num: s.rows.length > 0 && s.rows.every(r => typeof r[i] === "number"), html: r => cellHtml(r[i])})), s.rows),
  steps: s => stepsHtml(s),
  text: s => `<div class="text">${mdRender(s.text, {wikilink: (path, t) => `<a class="link" href="${pageUrl({path})}">${t || path}</a>`})}</div>`,
  chart: s => chartHtml(s.chart),
  error: s => `<div class="err">${esc(s.text)}</div>`,
};
const sectionHtml = s => {
  const inner = SECTION_KINDS[s.kind] ? SECTION_KINDS[s.kind](s) : `<div class="err">No section kind ${esc(s.kind)}.</div>`;
  return s.collapsed
    ? `<details class="card wraps"><summary class="label" style="margin:0">${esc(s.title)}</summary><div style="margin-top:10px">${inner}</div></details>`
    : `<div class="card wraps"><div class="label">${esc(s.title)}</div>${inner}</div>`;
};
// A line chart as HTML to put anywhere in a page; it draws itself once it is on screen and again when the window changes.
// {title, dates, series: [{name, values}] (or [{name, points: [[date, value]]}]), unit: "%", fmt, log, cut: date, cutLabel, h}: at most 4 lines.
const CHARTS = new Map(); let chartNo = 0;  // charts not drawn yet; once drawn, a chart belongs to its box and goes with it
function chartHtml(c) {
  if (c.series.some(s => s.points)) {
    const dates = [...new Set(c.series.flatMap(s => s.points.map(p => p[0])))].sort();
    c = {...c, dates, series: c.series.map(s => { const at = new Map(s.points); return {name: s.name, values: dates.map(d => at.get(d) ?? null)}; })};
  }
  if (c.dates.length < 2 || !c.series.some(s => s.values.some(v => v != null))) return `<div class="muted">No data.</div>`;
  CHARTS.set(String(++chartNo), c);
  return `<div data-chart="${chartNo}"></div>`;
}
function drawChartIn(box) {
  const c = box.chart ??= CHARTS.get(box.dataset.chart);
  CHARTS.delete(box.dataset.chart);
  if (!c) return;
  const W = Math.max(320, box.clientWidth), H = c.h || 260, L = 56, R = 12, T = 10, B = 24, u = c.unit || "";
  const f = c.fmt || (v => (Math.abs(v) < 10 ? v.toFixed(2) : v.toLocaleString("en-US", {maximumFractionDigits: 0})) + u), z = c.log ? Math.log : v => v;
  const all = c.series.flatMap(s => s.values).filter(v => v != null), zero = !c.log && Math.min(...all) <= 0;
  let lo = z(Math.min(...all)), hi = z(Math.max(...all)); const pad = (hi - lo || 1) * .06; lo -= pad; hi += pad;
  const t = c.dates.map(d => Date.parse(d)), n = t.length, x = i => L + (t[i] - t[0]) / (t[n - 1] - t[0] || 1) * (W - L - R), y = v => T + (hi - z(v)) * (H - T - B) / (hi - lo);
  let ticks = [];
  if (c.log) ticks = [.01, .02, .05, .1, .2, .5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].filter(v => z(v) > lo && z(v) < hi);
  if (ticks.length < 2) {
    const a = c.log ? Math.exp(lo) : lo, b = c.log ? Math.exp(hi) : hi, raw = (b - a) / 4, p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map(k => k * p).find(k => k >= raw);
    ticks = []; for (let v = Math.ceil(a / step) * step; v <= b; v += step) ticks.push(Math.abs(v) < step / 1e6 ? 0 : v);
  }
  const line = s => { let d = "", up = true; s.values.forEach((v, i) => { if (v == null) return; d += `${up ? "M" : "L"}${x(i).toFixed(1)},${y(v).toFixed(1)}`; up = false; }); return d; };
  const cut = c.cut ? t.findIndex(d => d >= Date.parse(c.cut)) : -1, last = s => s.values.findLast(v => v != null);
  const key = (s, k, v) => `<span><span class="key" style="border-color:var(--s${k + 1})"></span><b>${v == null ? "–" : f(v)}</b> ${esc(s.name)}</span>`;
  box.innerHTML = `<svg width="${W}" height="${H}" role="img" aria-label="${esc(c.title || c.series.map(s => s.name).join(", "))}" style="display:block">` +
    ticks.map(v => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--border${(zero && !v) || (c.log && v === 1) ? "-strong" : ""})"/><text x="${L - 7}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="var(--muted)">${f(v)}</text>`).join("") +
    [0, Math.floor((n - 1) / 2), n - 1].filter((i, k, a) => a.indexOf(i) === k).map(i => `<text x="${x(i)}" y="${H - 6}" font-size="11" fill="var(--muted)" text-anchor="${i === 0 ? "start" : i === n - 1 ? "end" : "middle"}">${esc(c.dates[i])}</text>`).join("") +
    (cut > 0 ? `<line x1="${x(cut)}" x2="${x(cut)}" y1="${T}" y2="${H - B}" stroke="var(--muted)" stroke-dasharray="4 4"/><text x="${x(cut) + 5}" y="${T + 11}" font-size="11" fill="var(--muted)">${esc(c.cutLabel || "out of sample")}</text>` : "") +
    c.series.map((s, k) => `<path d="${line(s)}" fill="none" stroke="var(--s${k + 1})" stroke-width="2" stroke-linejoin="round"/>`).reverse().join("") +
    `<line class="hair" y1="${T}" y2="${H - B}" stroke="var(--muted)" visibility="hidden"/></svg>` +
    `<div style="display:flex;gap:18px;flex-wrap:wrap;margin:6px 0 4px;font-size:12.5px">${c.series.map((s, k) => key(s, k, last(s))).join("")}</div>` +
    `<details><summary class="muted">Show the numbers</summary></details>`;
  box.querySelector("details").ontoggle = e => {
    if (e.target.open && !e.target.querySelector("table")) e.target.insertAdjacentHTML("beforeend", `<div class="table-wrap" style="max-height:320px"><table><thead><tr><th>date</th>${c.series.map(s => `<th class="num">${esc(s.name)}</th>`).join("")}</tr></thead><tbody>` +
      c.dates.map((d, i) => `<tr><td>${esc(d)}</td>${c.series.map(s => `<td class="num">${s.values[i] == null ? "–" : f(s.values[i])}</td>`).join("")}</tr>`).reverse().join("") + `</tbody></table></div>`);
  };
  let tip = document.getElementById("chartTip");
  if (!tip) { tip = document.createElement("div"); tip.id = "chartTip"; document.body.append(tip); }
  const svg = box.querySelector("svg"), hair = box.querySelector(".hair");
  svg.onpointermove = e => {
    const px = e.clientX - svg.getBoundingClientRect().left;
    let a = 0, b = n - 1; while (b - a > 1) { const m = (a + b) >> 1; if (x(m) < px) a = m; else b = m; }
    const i = px - x(a) < x(b) - px ? a : b;
    hair.setAttribute("x1", x(i)); hair.setAttribute("x2", x(i)); hair.setAttribute("visibility", "visible");
    tip.innerHTML = `<div class="muted">${esc(c.dates[i])}</div>` + c.series.map((s, k) => `<div>${key(s, k, s.values[i])}</div>`).join("");
    tip.style.display = "block"; tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = e.clientY + 14 + "px";
  };
  svg.onpointerleave = () => { hair.setAttribute("visibility", "hidden"); tip.style.display = "none"; };
}
new MutationObserver(() => document.querySelectorAll("[data-chart]:empty").forEach(drawChartIn)).observe(document.documentElement, {childList: true, subtree: true});
addEventListener("resize", () => document.querySelectorAll("[data-chart]").forEach(drawChartIn));
"""
COMMON_JS = COMMON_JS.replace("__MATH_JS__", wiki_viewer.MATH_JS)

THEME_SCRIPT = r"""<script>
(function () {
  const btn = document.getElementById("themeBtn"), label = document.getElementById("themeLabel");
  const cur = () => document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
  const show = () => { if (label) label.textContent = cur() === "light" ? "Dark" : "Light"; };
  window.sophieSetTheme = (t) => {
    document.documentElement.setAttribute("data-theme", t); show();
    fetch("/api/prefs", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({theme: t})})
      .catch(() => {});
  };
  if (btn) btn.onclick = () => window.sophieSetTheme(cur() === "light" ? "dark" : "light");
  document.addEventListener("keydown", (e) => {
    const typing = ["INPUT", "TEXTAREA"].includes((e.target.tagName || "").toUpperCase());
    if (e.key === "t" && !typing && !e.ctrlKey && !e.metaKey && !document.getElementById("searchInput")) btn && btn.click();
  });
  show();
  __ADOPT__
})();
</script>
"""


def quant_available() -> bool:
    import importlib.util

    return all(importlib.util.find_spec(m) is not None for m in ("pandas", "pyarrow"))


def runs_payload(home: Path, limit: int = 300, project: str = "") -> dict:
    from sophie_code.quant.store import RunStore

    store, out = RunStore.open(home), []
    for r in store.list(limit=limit, project=project or None) if store else []:
        m = r["metrics"]
        out.append({"id": r["run_id"], "name": r["spec"].get("name", ""), "engine": r["engine"], "data": r["data"],
                    "created": r["created"], "start": m.get("start"), "end": m.get("end"),
                    "sharpe": m.get("sharpe"), "total_return": m.get("total_return"), "trades": m.get("trades"),
                    "oos": "out_of_sample" in m, "warnings": len(r["warnings"])})
    return {"runs": out}


def run_payload(home: Path, run_id: str, max_points: int = 600) -> dict | None:
    """One run: record, equity (downsampled to max_points), first trades, tearsheet presence."""
    from sophie_code.quant.store import RunStore

    store = RunStore.open(home)
    run = store.get(run_id) if store else None
    if not run or run["run_id"] != run_id:
        return None
    eq = store.equity(run_id)
    points = []
    if eq is not None and len(eq):
        eq = eq.sort_index()
        step = max(1, -(-len(eq) // max_points))  # ceiling, so the result fits max_points
        sample = eq.iloc[sorted(set(range(0, len(eq), step)) | {len(eq) - 1})]  # keep the last point
        points = [[str(i)[:10], float(v)] for i, v in sample.items() if math.isfinite(float(v))]
    trades = store.trades(run_id)
    tr = {"columns": [], "rows": [], "total": 0}
    if trades is not None and len(trades):
        cols = [c for c in ("entry_date", "exit_date", "description", "exit_type", "pnl") if c in trades.columns]
        head = trades[cols].head(100)
        tr = {"columns": cols, "total": int(len(trades)),
              "rows": [_json_row(tuple(str(v)[:10] if c.endswith("_date") else v for c, v in zip(cols, row)))
                       for row in head.itertuples(index=False)]}
    from sophie_code.quant.tearsheet import equity_basis

    def clean(d):
        if isinstance(d, dict):
            return {k: clean(v) for k, v in d.items()}
        if isinstance(d, float) and not math.isfinite(d):
            return None
        return d

    return {"id": run_id, "spec": run["spec"], "engine": run["engine"], "data": run["data"],
            "created": run["created"], "metrics": clean(run["metrics"]), "warnings": run["warnings"],
            "notes": run["notes"], "equity_basis": equity_basis(run), "equity": points, "trades": tr,
            "tearsheet": (store.folder(run_id) / "tearsheet.html").is_file()}


def _make_handler(server_obj: "UnifiedViewerServer"):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: Any) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _host_ok(self) -> bool:
            port = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _project_extra(self, route: str, slug: str, rel: str) -> None:
            """The full bundle (text), a NotebookLM file copied into the project, or the delete plan."""
            from sophie_code.projects.store import ProjectError, ProjectStore

            store = ProjectStore(server_obj.home)
            try:
                folder = store.dir(slug)          # refuses anything but a valid slug
            except ProjectError:
                self._json(404, {"error": "project not found"})
                return
            if store.get(slug) is None:
                self._json(404, {"error": "project not found"})
                return
            if route == "/projects/bundle":
                f = folder / "bundle.md"
                if not f.is_file():
                    self._json(404, {"error": "no bundle.md yet: /project bundle in SOPHIE"})
                    return
                self._send(200, f.read_bytes(), "text/plain; charset=utf-8")
                return
            if route == "/projects/file":
                import mimetypes

                base = store.notebooklm_dir(slug).resolve()
                f = (base / rel).resolve()
                if not rel or base not in f.parents or not f.is_file():   # only files copied from NotebookLM
                    self._json(404, {"error": "file not found"})
                    return
                ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                if ctype.startswith("text/") or f.suffix in (".md", ".json", ".csv"):
                    ctype = "text/plain; charset=utf-8"
                self._send(200, f.read_bytes(), ctype)
                return
            from sophie_code.projects.purge import plan

            self._json(200, plan(server_obj.home, slug))

        def _delete_project(self, body: dict) -> None:
            """Delete a project for good: only with its slug typed back as `confirm` (projects/purge.py)."""
            from sophie_code.projects.purge import purge, summary
            from sophie_code.projects.store import ProjectError

            slug = str(body.get("slug") or "")
            if server_obj.home is None or not slug or body.get("confirm") != slug:
                self._json(400, {"error": "type the project's name (its slug) to confirm"})
                return
            try:
                report = purge(server_obj.home, slug, notebooklm=bool(body.get("notebooklm")))
            except (ProjectError, OSError) as exc:
                self._json(400, {"error": str(exc)})
                return
            self._json(200, {**report, "summary": summary(report)})

        def do_GET(self) -> None:  # noqa: N802
            if not self._host_ok():
                self._json(403, {"error": "forbidden host"})
                return
            parsed = urlparse(self.path)
            route = parsed.path
            qs = parse_qs(parsed.query)
            store = server_obj.wiki(qs.get("wiki", [""])[0])

            # Root: Wiki if available, else SQLite explorer
            if route in ("/", "/index.html"):
                if store is not None:
                    wiki_html = _wiki_html_with_sqlite_link(server_obj.has_runs, server_obj.wiki_choices())
                    wiki_html = two_level_nav(ordered_nav(nav_with_tabs(wiki_html, server_obj.tabs), server_obj.tabs),
                                              server_obj.tabs, default_active="/", has_runs=server_obj.has_runs)
                    self._send(200, with_prefs(wiki_html,
                                               load_prefs(server_obj.home), prefs_saved(server_obj.home)
                                               ).encode("utf-8"), "text/html; charset=utf-8")
                else:
                    self._send(200, server_obj.page(_SQLITE_HTML), "text/html; charset=utf-8")
                return
            if route in ("/sqlite", "/sqlite/"):
                self._send(200, server_obj.page(_SQLITE_HTML), "text/html; charset=utf-8")
                return
            for tab in server_obj.tabs:
                if route in (tab.path, tab.path + "/"):
                    page = tab_html(tab.name, tab.body(), active=tab.path if tab.shared_header else None, kind=tab.kind)
                    self._send(200, server_obj.page(page), "text/html; charset=utf-8")
                    return
                if route.startswith(tab.api_prefix):
                    try:
                        code, data = tab.api(route, qs, server_obj.home, server_obj.store)
                    except Exception as exc:  # noqa: BLE001 - a plugin error is a 500, not a dead viewer
                        code, data = 500, {"error": f"{type(exc).__name__}: {exc}"}
                    self._json(code, data)
                    return
            if route in ("/runs", "/runs/"):
                if not server_obj.has_runs:
                    self._json(404, {"error": "quant runs need the quant extra"})
                    return
                self._send(200, server_obj.page(_RUNS_HTML), "text/html; charset=utf-8")
                return
            if route == "/api/prefs":
                self._json(200, load_prefs(server_obj.home))
                return
            if route == "/api/runs" and server_obj.has_runs:
                self._json(200, runs_payload(server_obj.home, project=qs.get("project", [""])[0]))
                return
            if route in ("/projects", "/projects/") and server_obj.home is not None:
                self._send(200, server_obj.page(_PROJECTS_HTML), "text/html; charset=utf-8")
                return
            if route in ("/ideas", "/ideas/") and server_obj.home is not None:
                self._send(200, server_obj.page(_IDEAS_HTML), "text/html; charset=utf-8")
                return
            if route == "/api/ideas" and server_obj.home is not None:
                from sophie_code.projects.ideas import payload

                self._json(200, payload(server_obj.wikis()))
                return
            if route == "/api/projects" and server_obj.home is not None:
                from sophie_code.projects.views import projects_payload

                self._json(200, projects_payload(server_obj.home, server_obj.wikis(), server_obj.tabs, monitor.card_ids()))
                return
            if route == "/api/project" and server_obj.home is not None:
                from sophie_code.projects.views import project_payload

                slug = qs.get("slug", [""])[0]
                data = (project_payload(server_obj.home, slug, server_obj.wikis(), server_obj.tabs)
                        if slug.replace("-", "").isalnum() else None)
                self._json(200, data) if data is not None else self._json(404, {"error": "project not found"})
                return
            if route in ("/projects/bundle", "/projects/file", "/api/project/delete-plan") and server_obj.home is not None:
                self._project_extra(route, qs.get("slug", [""])[0], qs.get("path", [""])[0])
                return
            if route == "/api/thread" and server_obj.home is not None:
                from sophie_code.projects.views import thread_payload

                slug = qs.get("slug", [""])[0]
                data = thread_payload(server_obj.home, slug, qs.get("id", [""])[0]) if slug.replace("-", "").isalnum() else None
                self._json(200, data) if data is not None else self._json(404, {"error": "conversation not found"})
                return
            if route == "/api/run" and server_obj.has_runs:
                data = run_payload(server_obj.home, qs.get("id", [""])[0])
                self._json(200, data) if data is not None else self._json(404, {"error": "run not found"})
                return
            if route == "/runs/tearsheet" and server_obj.has_runs:
                rid = qs.get("id", [""])[0]
                if not (rid.isalnum() and len(rid) == 12):  # run ids are 12 hex chars; never a path
                    self._json(404, {"error": "run not found"})
                    return
                f = Path(server_obj.home) / "quant" / "runs" / rid / "tearsheet.html"
                if not f.is_file():
                    self._json(404, {"error": "no tearsheet yet: ask SOPHIE for one, or /quant tearsheet <id>"})
                    return
                self._send(200, f.read_bytes(), "text/html; charset=utf-8")
                return

            # SQLite API (allowlisted DB IDs only)
            if route == "/api/sqlite/dbs":
                dbs = server_obj.refresh_dbs()
                self._json(200, {"dbs": list(dbs.values())})
                return
            if route == "/api/sqlite/state":
                try:
                    since = int(qs.get("since", ["0"])[0])
                except ValueError:
                    since = 0
                st = server_obj.get_sql_state(since)
                self._json(200, st)
                return
            if route == "/api/sqlite/schema":
                db = server_obj.get_db(qs.get("db", [""])[0])
                if db is None:
                    self._json(404, {"error": "database not found"})
                    return
                try:
                    self._json(200, data_schema(db))
                except (sqlite3.DatabaseError, ValueError, OSError) as exc:
                    self._json(400, {"error": str(exc)})
                return
            if route == "/api/sqlite/rows":
                db = server_obj.get_db(qs.get("db", [""])[0])
                table = qs.get("table", [""])[0]
                if db is None or not table:
                    self._json(404, {"error": "database or table not found"})
                    return
                try:
                    limit = int(qs.get("limit", ["50"])[0])
                    offset = int(qs.get("offset", ["0"])[0])
                    self._json(200, data_rows(db, table, limit=limit, offset=offset))
                except (sqlite3.DatabaseError, ValueError, OSError) as exc:
                    self._json(400, {"error": str(exc)})
                return

            # Wiki API (reused directly from wiki_viewer)
            if store is None:
                self._json(404, {"error": "no wiki active"})
                return
            if route == "/api/meta":
                meta = wiki_viewer._meta_payload(store)
                if store is server_obj.self_wiki:
                    meta["about"] = SELF_WIKI_ABOUT
                self._json(200, meta)
                return
            if route == "/api/pages":
                self._json(
                    200,
                    wiki_viewer._pages_payload(
                        store,
                        category=qs.get("category", [""])[0],
                        page_type=qs.get("type", [""])[0],
                        query=qs.get("q", [""])[0],
                        sort=qs.get("sort", [""])[0],
                    ),
                )
                return
            if route == "/api/page":
                path = qs.get("path", [""])[0]
                data = wiki_viewer._page_payload(store, path)
                self._json(200, data) if data is not None else self._json(404, {"error": f"page not found: {path}"})
                return
            if route == "/api/doc":
                name = qs.get("name", [""])[0]
                doc = wiki_viewer._safe_doc_path(store.root, name)
                if doc is None:
                    self._json(404, {"error": f"document not found: {name}"})
                else:
                    self._json(200, {"name": name, "content": doc.read_text(encoding="utf-8", errors="replace")})
                return
            if route == "/api/raw":
                self._json(200, wiki_viewer._raw_payload(store, query=qs.get("q", [""])[0]))
                return
            if route == "/api/lint":
                self._json(200, store.lint())
                return
            if route == "/api/log":
                self._json(200, {"entries": store.recent_log(60)})
                return
            self._json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            # Read the body before any answer: closing a socket with unread data resets the connection on
            # Windows, so a refused request would show as a reset instead of its 403 / 404.
            try:
                length = max(0, int(self.headers.get("Content-Length", "0") or 0))
            except ValueError:
                length = 0
            if length > 65536:
                self.close_connection = True
                self._json(413, {"error": "request too large"})
                return
            raw = self.rfile.read(length) if length else b""
            if not self._host_ok():
                self._json(403, {"error": "forbidden host"})
                return
            route = urlparse(self.path).path
            if route not in ("/api/sqlite/query", "/api/prefs", "/api/project/delete", "/api/jobs/action"):
                self._json(404, {"error": "not found"})
                return
            # JSON only (a cross-site form or text/plain POST would need no CORS preflight), and
            # same-origin when the browser says where the request comes from.
            ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
            origin = self.headers.get("Origin")
            port = self.server.server_address[1]
            if ctype != "application/json" or (origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")):
                self._json(403, {"error": "cross-origin or non-JSON request refused"})
                return
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._json(400, {"error": "invalid JSON body"})
                return
            if route == "/api/prefs":
                try:
                    self._json(200, save_prefs(server_obj.home, body if isinstance(body, dict) else {}))
                except OSError as exc:
                    self._json(500, {"error": str(exc)})
                return
            if route == "/api/project/delete":
                self._delete_project(body if isinstance(body, dict) else {})
                return
            if route == "/api/jobs/action":   # the Jobs tab's buttons (extensions/viewer_jobs.py)
                from sophie_code.extensions import viewer_jobs

                self._json(*viewer_jobs.action(body if isinstance(body, dict) else {}))
                return
            db = server_obj.get_db(str(body.get("db") or ""))
            if db is None:
                self._json(404, {"error": "database not found"})
                return
            try:
                res = data_query(db, str(body.get("sql") or ""), int(body.get("max_rows") or 200))
                self._json(200, res)
            except (sqlite3.DatabaseError, ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)})

    return Handler


class UnifiedViewerServer:
    """Running loopback server exposing both Wiki and SQLite explorer tabs."""

    def __init__(self, *, home: Path | None, cwd: Path, store: WikiStore | None = None, port: int = 0,
                 self_wiki: WikiStore | None | bool = True) -> None:
        self.home = home
        self.cwd = cwd.resolve()
        self.store = store  # the user's wiki (SOPHIE_WIKI_DIR or found in cwd)
        # SOPHIE's own wiki (read-only), at /?wiki=sophie; True = find it (selfwiki.find_root), when it is there
        self.self_wiki = _self_wiki() if self_wiki is True else (self_wiki or None)
        self.has_runs = home is not None and quant_available()
        self.tabs = viewer_tabs(home)
        self.extra_dbs: list[Path] = []
        self._dbs_lock = threading.Lock()
        self._dbs = discover_sqlite_dbs(home, self.cwd, self.extra_dbs)
        self._state_lock = threading.Lock()
        self._sql_state: dict[str, Any] = {"seq": 0, "db": "", "table": "", "sql": "", "result": None, "error": "", "note": ""}
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(self))
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._closed = False

    def wiki(self, key: str) -> WikiStore | None:
        """The wiki a request asks for: `sophie` is SOPHIE's own, anything else the user's (SOPHIE's own when the
        user has none, so the Wiki tab still has something to show)."""
        if key == "sophie" or self.store is None:
            return self.self_wiki
        return self.store

    def wikis(self) -> dict[str, WikiStore | None]:
        """Both wikis by the key their pages are asked with (?wiki=)."""
        return {"": self.store, "sophie": self.self_wiki}

    def wiki_choices(self) -> list[tuple[str, str]]:
        """(query value, name) of each wiki this viewer shows, the user's first."""
        out = [("", self.store.root.name)] if self.store is not None else []
        return out + ([("sophie", "SOPHIE's own wiki")] if self.self_wiki is not None else [])

    def page(self, html: str) -> bytes:
        """A tab page with the nav set to what this server has and the saved theme applied."""
        html = two_level_nav(ordered_nav(nav_with_tabs(html, self.tabs), self.tabs), self.tabs,
                             has_runs=self.has_runs, has_wiki=self.wiki("") is not None)
        html = (with_prefs(html, load_prefs(self.home), prefs_saved(self.home))
                .replace("</body>", THEME_SCRIPT.replace("__ADOPT__", ADOPT_JS) + "</body>", 1))
        return (html.replace("__COMMON_JS__", COMMON_JS).replace("__HAS_WIKI__", "true" if self.wiki("") is not None else "false")
                .replace("__HAS_RUNS__", "true" if self.has_runs else "false").encode("utf-8"))

    def add_db(self, path: Path) -> str | None:
        rp = path.expanduser().resolve()
        if data_kind(rp) is None:
            return None
        with self._dbs_lock:
            if rp not in self.extra_dbs:
                self.extra_dbs.append(rp)
            self._dbs = discover_sqlite_dbs(self.home, self.cwd, self.extra_dbs)
            return _db_id(rp) if _db_id(rp) in self._dbs else None

    def refresh_dbs(self) -> dict[str, dict]:
        with self._dbs_lock:
            self._dbs = discover_sqlite_dbs(self.home, self.cwd, self.extra_dbs)
            return dict(self._dbs)

    def get_db(self, db_id: str) -> dict | None:
        with self._dbs_lock:
            return self._dbs.get(db_id)

    def push_sql(self, path: Path, sql: str = "", table: str = "", max_rows: int = 200, note: str = "") -> dict:
        """Open `path` in the viewer and push a table preview or read-only SQL query to the browser."""
        did = self.add_db(path)
        if did is None:
            raise ValueError(f"not a SQLite database, Parquet file or folder, or CSV: {path}")
        result = None
        err = ""
        if sql.strip():
            try:
                result = data_query(self.get_db(did), sql, max_rows=max_rows)
            except (sqlite3.DatabaseError, ValueError, OSError) as exc:
                err = str(exc)
        elif table.strip():
            try:
                result = data_rows(self.get_db(did), table.strip(), limit=50, offset=0)
            except (sqlite3.DatabaseError, ValueError, OSError) as exc:
                err = str(exc)
        with self._state_lock:
            seq = self._sql_state["seq"] + 1
            self._sql_state = {
                "seq": seq, "db": did, "table": table.strip(), "sql": sql.strip(),
                "result": result, "error": err, "note": note.strip(),
            }
            return dict(self._sql_state)

    def get_sql_state(self, since: int = 0) -> dict:
        with self._state_lock:
            if self._sql_state["seq"] <= since:
                return {"changed": False, "seq": self._sql_state["seq"]}
            return {"changed": True, **self._sql_state}

    def start(self) -> "UnifiedViewerServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        if not self._closed:
            self._closed = True
            self.httpd.shutdown()
            self.httpd.server_close()

    @property
    def alive(self) -> bool:
        return not self._closed and self._thread.is_alive()


DASHBOARD_PORT = 8766   # the dashboard: this viewer on a fixed port, started at logon (scripts/dashboard.pyw)


def running_dashboard() -> str | None:
    """The dashboard's URL when it answers, else None. A quick look (a closed port on Windows takes ~2 s to refuse, so the
    connection gets 0.3 s); SOPHIE_DASHBOARD=0 never uses it."""
    import socket
    import urllib.request

    if os.environ.get("SOPHIE_DASHBOARD", "1").strip() == "0":
        return None
    port = int(os.environ.get("SOPHIE_DASHBOARD_PORT") or DASHBOARD_PORT)
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/prefs", timeout=2) as r:
            json.load(r)   # a SOPHIE viewer answers this
    except (OSError, ValueError):
        return None
    return f"http://127.0.0.1:{port}"


class SharedViewer:
    """The dashboard, used in place of a viewer of this window's own: it serves the same pages from another process, so it can
    show everything but cannot take a query or a file pushed by this one (viewer_sql and `/viewer sql <file>` start a local viewer)."""

    def __init__(self, url: str, home: Path | None) -> None:
        self.url, self.port, self.alive, self.shared = url, int(url.rsplit(":", 1)[1]), True, True
        self.store = None
        self.tabs = viewer_tabs(home)
        self.has_runs = home is not None and quant_available()

    def stop(self) -> None:   # not ours to stop
        pass


def start_viewer(
    *,
    home: Path | None,
    cwd: Path,
    store: WikiStore | None = None,
    port: int = 0,
    open_browser: bool = True,
    route: str = "",
    db_path: Path | None = None,
    shared: bool = True,
) -> tuple[UnifiedViewerServer, bool, str]:
    """Start (or reuse) the unified viewer for `cwd`. Returns `(server, reused, target_url)`. When this process has none and no
    port, file or push is asked for (`shared`), the dashboard is used if it runs (`SharedViewer`), so a window never starts a
    second viewer beside it."""
    key = str(cwd.resolve())
    with _ACTIVE_LOCK:
        existing = _ACTIVE.get(key)
    if (existing is None or not existing.alive) and shared and not port and db_path is None and (dash := running_dashboard()):
        target = dash + route
        if open_browser:
            webbrowser.open(target)
        return SharedViewer(dash, home), True, target
    with _ACTIVE_LOCK:
        existing = _ACTIVE.get(key)
        if existing is not None and existing.alive:
            server, reused = existing, True
            if server.store is None and store is not None:  # started without a wiki (e.g. by a tool)
                server.store = store
        else:
            server = UnifiedViewerServer(home=home, cwd=cwd, store=store, port=port).start()
            _ACTIVE[key] = server
            reused = False
    target = server.url + route
    if db_path is not None:
        did = server.add_db(db_path)
        if did:
            target = f"{server.url}/sqlite?db={did}"
    if open_browser:
        webbrowser.open(target)
    return server, reused, target


def active_port(cwd: Path) -> int | None:
    """The port of the viewer running for `cwd` in this process, if any."""
    with _ACTIVE_LOCK:
        server = _ACTIVE.get(str(cwd.resolve()))
    return server.port if server is not None and server.alive else None


def open_viewer(settings, cwd: Path, route: str = "", port: int = 0, open_browser: bool = True) -> str:
    """Start (or reuse) the viewer, with the configured wiki, and open `route` in the browser. The URL."""
    from sophie_code.extensions.wiki import resolve_wiki_root

    root = resolve_wiki_root(getattr(settings, "wiki_dir", None), cwd)
    return start_viewer(home=settings.home, cwd=cwd, store=WikiStore(root) if root else None, route=route,
                        port=port, open_browser=open_browser)[2]


def open_project_viewer(settings, cwd: Path, slug: str | None, force: bool = False) -> str | None:
    """Start (or reuse) the viewer, with the configured wiki, and open project `slug`'s page (the
    project list when None) in the browser. The URL, or None when SOPHIE_PROJECT_VIEWER=0 and not
    `force` (an explicit /project viewer)."""
    if not force and not getattr(settings, "project_viewer", True):
        return None
    return open_viewer(settings, cwd, "/projects" + (f"?slug={slug}" if slug else ""))


def stop_viewer(cwd: Path) -> bool:
    key = str(cwd.resolve())
    with _ACTIVE_LOCK:
        server = _ACTIVE.pop(key, None)
    if server is None:
        return False
    server.stop()
    return True


def main(argv: list[str] | None = None) -> None:
    from sophie_code.config import Settings, init_home, resolve_home
    from sophie_code.extensions.wiki import resolve_wiki_root

    ap = argparse.ArgumentParser(description="Unified local web viewer for SOPHIE (Wiki + SQLite).")
    ap.add_argument("--cwd", default=".", help="Workspace directory")
    ap.add_argument("--port", type=int, default=0, help="Port on 127.0.0.1 (default: ephemeral)")
    ap.add_argument("--no-open", action="store_true", help="Do not open a browser window")
    ap.add_argument("--db", default="", help="Extra SQLite file to open")
    args = ap.parse_args(argv)

    init_home(resolve_home())
    settings = Settings()
    cwd = Path(args.cwd).expanduser().resolve()
    wiki_root = resolve_wiki_root(settings.wiki_dir, cwd)
    store = WikiStore(wiki_root) if wiki_root is not None else None
    db_path = Path(args.db) if args.db else None
    server, _, url = start_viewer(home=settings.home, cwd=cwd, store=store, port=args.port,
                                  open_browser=not args.no_open, db_path=db_path)
    print(f"SOPHIE Viewer running at {url} (Ctrl+C to stop)")
    for err in TAB_ERRORS:
        print(f"  tab not loaded: {err}")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("\nStopping viewer...")
        server.stop()


_HEAD = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>SOPHIE Viewer — __TITLE__</title>
<style>
  :root {
    --bg: #0b0e14; --panel: #0f131d; --panel-2: #171d2b; --panel-3: #1e2638; --border: #232b3d; --border-strong: #33405a;
    --text: #e8edf5; --text-soft: #c5cedf; --muted: #8492a9;
    --accent: #6ea8fe; --accent-strong: #93c5fd; --accent-soft: rgba(110,168,254,0.14); --violet: #a78bfa;
    --green: #34d399; --red: #fb7185; --red-soft: rgba(251,113,133,0.12); --amber: #fbbf24; --code-bg: #080a0f;
    --ring: 0 0 0 3px rgba(110,168,254,0.35); --shadow: 0 1px 2px rgba(0,0,0,.35), 0 6px 18px rgba(0,0,0,.18);
  }
  [data-theme="light"] {
    --bg: #f6f8fc; --panel: #ffffff; --panel-2: #f1f5f9; --panel-3: #e8eef6; --border: #e2e8f0; --border-strong: #cbd5e1;
    --text: #0f172a; --text-soft: #334155; --muted: #64748b;
    --accent: #2563eb; --accent-strong: #1d4ed8; --accent-soft: rgba(37,99,235,0.09); --violet: #7c3aed;
    --green: #059669; --red: #e11d48; --red-soft: rgba(225,29,72,0.08); --amber: #d97706; --code-bg: #f8fafc;
    --ring: 0 0 0 3px rgba(37,99,235,0.25); --shadow: 0 1px 2px rgba(15,23,42,.06), 0 6px 18px rgba(15,23,42,.06);
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); }
  body { display: flex; flex-direction: column; overflow: hidden; }
  ::selection { background: var(--accent-soft); }
  * { scrollbar-width: thin; scrollbar-color: var(--border-strong) transparent; }
  code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: .92em; background: var(--panel-2);
    border: 1px solid var(--border); border-radius: 5px; padding: 0 4px; }
  a.link, .card a:not(.btn) { color: var(--accent); text-decoration: none; }
  a.link:hover, .card a:not(.btn):hover { color: var(--accent-strong); text-decoration: underline; text-underline-offset: 2px; }

  header {
    position: relative; height: 56px; display: flex; align-items: center; gap: 14px; padding: 0 20px;
    background: var(--panel); border-bottom: 1px solid var(--border); flex-shrink: 0;
    box-shadow: 0 1px 0 rgba(0,0,0,.08); z-index: 5;
  }
  header::before { content: ""; position: absolute; inset: 0 0 auto 0; height: 2px; background: linear-gradient(90deg, var(--accent), var(--violet)); }
  .brand { font-weight: 700; font-size: 14.5px; display: flex; align-items: center; gap: 9px; letter-spacing: -.015em; white-space: nowrap; }
  .mark {
    width: 26px; height: 26px; border-radius: 8px; display: grid; place-items: center;
    background: linear-gradient(135deg, var(--accent), var(--violet)); color: #fff; font-size: 12.5px; font-weight: 800;
    box-shadow: 0 2px 10px rgba(110,168,254,.38);
  }
  nav.tabs { display: flex; gap: 2px; background: var(--bg); padding: 3px; border-radius: 10px; border: 1px solid var(--border); }
  nav.tabs a {
    height: 29px; padding: 0 14px; border-radius: 7px; display: inline-flex; align-items: center;
    color: var(--muted); text-decoration: none; font-size: 12.5px; font-weight: 500; transition: color 140ms, background 140ms, box-shadow 140ms;
  }
  nav.tabs a:hover { color: var(--text); background: var(--panel-2); }
  nav.tabs a.active { color: var(--text); background: var(--panel-3); box-shadow: 0 1px 2px rgba(0,0,0,.22), inset 0 -2px 0 var(--accent); font-weight: 600; }
  nav.tabs a:focus-visible { outline: none; box-shadow: var(--ring); }
  nav.tabs[data-level="1"] a { padding: 0 18px; font-weight: 600; letter-spacing: .01em; }
  nav.subtabs {
    display: flex; align-items: center; gap: 6px; padding: 0 20px; min-height: 38px;
    background: var(--panel-2); border-bottom: 1px solid var(--border); flex-shrink: 0; overflow: auto hidden;
    scrollbar-width: thin; z-index: 4;
  }
  nav.subtabs .subtabs-group { display: flex; align-items: center; gap: 4px; }
  nav.subtabs a, nav.subtabs button {
    height: 38px; padding: 0 12px; display: inline-flex; align-items: center; border: none; background: transparent;
    color: var(--muted); text-decoration: none; font-family: inherit; font-size: 12.5px; font-weight: 500;
    cursor: pointer; white-space: nowrap; border-bottom: 2px solid transparent; margin-bottom: -1px;
    transition: color 140ms, border-color 140ms, background 140ms;
  }
  nav.subtabs a:hover, nav.subtabs button:hover { color: var(--text); background: var(--accent-soft); }
  nav.subtabs a.active, nav.subtabs button.active { color: var(--text); border-bottom-color: var(--accent); font-weight: 600; background: transparent; }
  nav.subtabs a:focus-visible, nav.subtabs button:focus-visible { outline: none; box-shadow: var(--ring); }
  nav.subtabs .subgap { width: 1px; height: 18px; margin: 0 10px; background: var(--border-strong); flex: none; }
  @media (max-width: 1180px) { header .pill { display: none; } nav.tabs a { padding: 0 10px; } .brand { white-space: nowrap; } }
  * { scrollbar-width: thin; scrollbar-color: var(--border-strong) transparent; }

  .pill { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 600; color: var(--green);
    background: rgba(52,211,153,0.12); border: 1px solid rgba(52,211,153,0.3); padding: 2px 9px; border-radius: 999px; white-space: nowrap; }
  .pill.warn { color: var(--amber); background: rgba(251,191,36,.12); border-color: rgba(251,191,36,.35); }
  .pill.info { color: var(--accent); background: var(--accent-soft); border-color: rgba(110,168,254,.35); }

  /* Buttons: .btn + one variant (primary, ghost, danger, danger solid) + optional size (sm, icon) */
  .btn {
    height: 32px; padding: 0 14px; border-radius: 8px; border: 1px solid var(--border);
    background: var(--panel-2); color: var(--text); font-family: inherit; font-size: 12.5px; font-weight: 600; line-height: 1;
    display: inline-flex; align-items: center; justify-content: center; gap: 7px; cursor: pointer;
    text-decoration: none; white-space: nowrap; user-select: none;
    transition: background 120ms, border-color 120ms, color 120ms, box-shadow 120ms, transform 60ms;
  }
  .btn:hover:not(:disabled) { background: var(--panel-3); border-color: var(--border-strong); }
  .btn:active:not(:disabled) { transform: translateY(1px); }
  .btn:focus-visible { outline: none; box-shadow: var(--ring); }
  .btn[hidden] { display: none; }
  .btn:disabled { opacity: .45; cursor: not-allowed; }
  .btn .ico { font-size: 13px; line-height: 1; opacity: .9; }
  .btn.primary { background: linear-gradient(135deg, var(--accent), var(--violet)); border-color: transparent; color: #fff;
    box-shadow: 0 1px 2px rgba(0,0,0,.2), 0 4px 12px rgba(110,168,254,.25); }
  .btn.primary:hover:not(:disabled) { background: linear-gradient(135deg, var(--accent-strong), var(--violet)); border-color: transparent;
    box-shadow: 0 1px 2px rgba(0,0,0,.2), 0 6px 16px rgba(110,168,254,.35); }
  .btn.ghost { background: transparent; border-color: transparent; color: var(--text-soft); }
  .btn.ghost:hover:not(:disabled) { background: var(--panel-2); border-color: var(--border); color: var(--text); }
  .btn.danger { background: transparent; border-color: rgba(251,113,133,.5); color: var(--red); }
  .btn.danger:hover:not(:disabled) { background: var(--red-soft); border-color: var(--red); }
  .btn.danger.solid { background: var(--red); border-color: var(--red); color: #fff; }
  .btn.danger.solid:hover:not(:disabled) { filter: brightness(1.08); background: var(--red); }
  .btn.danger:focus-visible { box-shadow: 0 0 0 3px rgba(251,113,133,.35); }
  .btn.sm { height: 28px; padding: 0 10px; font-size: 12px; border-radius: 7px; gap: 5px; }
  .btn.icon { width: 32px; padding: 0; }
  .btn.busy { pointer-events: none; opacity: .8; }
  .btn.busy::before { content: ""; width: 12px; height: 12px; border-radius: 50%; border: 2px solid currentColor;
    border-right-color: transparent; animation: spin .7s linear infinite; }
  .btn.ok { border-color: var(--green); color: var(--green); }
  @keyframes spin { to { transform: rotate(360deg); } }
  .theme-btn { margin-left: auto; }
  kbd { font: 600 10.5px ui-monospace, monospace; padding: 1px 5px; border-radius: 4px; border: 1px solid currentColor; opacity: .7; }

  .input {
    height: 32px; border-radius: 8px; border: 1px solid var(--border); background: var(--code-bg); color: var(--text);
    padding: 0 10px; font-family: inherit; font-size: 12.5px; transition: border-color 120ms, box-shadow 120ms;
  }
  .input:focus, textarea:focus { outline: none; border-color: var(--accent); box-shadow: var(--ring); }
  .input.full { width: 100%; }
  input[type="checkbox"] { accent-color: var(--accent); vertical-align: -2px; margin: 0 5px 0 0; }
  .check { display: flex; align-items: center; font-size: 12px; color: var(--muted); cursor: pointer; }
  .check:hover { color: var(--text-soft); }

  .layout { flex: 1; display: grid; grid-template-columns: 290px 1fr; min-height: 0; }
  aside { background: var(--panel); border-right: 1px solid var(--border); overflow-y: auto; padding: 14px; }
  main { overflow: auto; padding: 18px 22px 60px; display: flex; flex-direction: column; gap: 14px; }
  @media (max-width: 860px) { .layout { grid-template-columns: 1fr; grid-template-rows: minmax(180px, 34vh) 1fr; } aside { border-right: none; border-bottom: 1px solid var(--border); } main { padding: 14px 14px 48px; } }
  [data-part] { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
  .label { font-size: 10.5px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); font-weight: 700; margin: 14px 0 7px; }
  .label:first-child { margin-top: 0; }
  .card > .label:first-child { margin-bottom: 10px; }
  .item {
    position: relative; display: block; width: 100%; text-align: left; border: 1px solid transparent;
    background: transparent; color: var(--text); padding: 8px 10px; border-radius: 8px;
    cursor: pointer; font-family: inherit; margin-bottom: 2px; transition: background 120ms, border-color 120ms;
  }
  .item:hover { background: var(--panel-2); }
  .item:focus-visible { outline: none; box-shadow: var(--ring); }
  .item.active { background: var(--accent-soft); border-color: rgba(110,168,254,0.35); color: var(--accent); }
  .item.active::before { content: ""; position: absolute; left: -1px; top: 8px; bottom: 8px; width: 3px; border-radius: 3px; background: var(--accent); }
  .item .t { font-size: 12.8px; font-weight: 600; display: block; word-break: break-word; }
  .item .m { font-size: 11px; color: var(--muted); display: block; margin-top: 2px; }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 13px; padding: 16px 19px; box-shadow: var(--shadow); transition: border-color 140ms; }
  .card:hover { border-color: var(--border-strong); }
  .card.danger { border-color: var(--red); box-shadow: 0 0 0 3px var(--red-soft); }
  .head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  .head .end { margin-left: auto; display: flex; gap: 6px; align-items: center; }
  .head .end a.link { font-size: 12.5px; font-weight: 600; }
  .result { margin-top: 12px; padding: 10px 14px; border-left: 3px solid var(--accent); border-radius: 0 9px 9px 0; background: var(--accent-soft); font-size: 14.5px; line-height: 1.5; font-weight: 600; }
  .facts { display: flex; flex-wrap: wrap; gap: 4px 18px; margin-top: 12px; font-size: 12.5px; color: var(--muted); }
  .facts button { all: unset; cursor: pointer; } .facts button:hover, .facts button:focus-visible { color: var(--accent); text-decoration: underline; } .facts b { color: var(--text); font-size: 13.5px; }
  .lines2 { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .clamp { max-height: 460px; overflow: hidden; position: relative; }
  .clamp::after { content: ""; position: absolute; inset: auto 0 0 0; height: 70px; background: linear-gradient(transparent, var(--panel)); pointer-events: none; }
  .pagelist { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 9px 14px; align-items: baseline; font-size: 13px; }
  .pagelist .pill { justify-content: center; }
  .kpis { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 14px; }
  .kpi { flex: 1; min-width: 112px; background: var(--panel-2); border: 1px solid var(--border); border-top: 2px solid var(--accent); border-radius: 10px; padding: 11px 14px; }
  .kpi b { display: block; font-size: 21px; font-weight: 700; letter-spacing: -.02em; font-variant-numeric: tabular-nums; }
  .kpi span { font-size: 10.5px; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; font-weight: 600; }
  .bubble { margin: 8px 0; padding: 9px 12px; border-radius: 10px; border: 1px solid var(--border); border-left: 3px solid var(--accent); background: var(--panel-2); }
  .bubble .who { font-size: 10.5px; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; font-weight: 700; margin-bottom: 3px; }
  details > summary { cursor: pointer; }
  details > summary:hover { color: var(--accent); }
  pre.box { margin-top: 8px; max-height: 360px; overflow: auto; background: var(--code-bg); border: 1px solid var(--border); border-radius: 8px; padding: 10px; font-size: 12px; white-space: pre-wrap; }
  textarea {
    width: 100%; min-height: 96px; resize: vertical; border-radius: 9px;
    border: 1px solid var(--border); background: var(--code-bg); color: var(--text); line-height: 1.5;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 13px; padding: 10px 12px;
    transition: border-color 120ms, box-shadow 120ms;
  }
  .row { display: flex; align-items: center; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
  .row .sep { width: 1px; height: 20px; background: var(--border); margin: 0 2px; }
  .muted { color: var(--muted); font-size: 12px; }
  .err { color: var(--red); font-size: 12.5px; font-family: ui-monospace, monospace; white-space: pre-wrap; }
  .err:empty { display: none; }
  .table-wrap { overflow: auto; border: 1px solid var(--border); border-radius: 10px; max-height: 60vh; }
  table { border-collapse: collapse; width: 100%; font-size: 12.5px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
  th, td { padding: 7px 11px; border-bottom: 1px solid rgba(148,163,184,0.12); text-align: left; white-space: nowrap; max-width: 320px; overflow: hidden; text-overflow: ellipsis; }
  th { background: var(--panel-2); position: sticky; top: 0; z-index: 1; color: var(--text); font-weight: 700; font-size: 11.5px; letter-spacing: .02em; }
  tbody tr:nth-child(even) td { background: rgba(148,163,184,0.035); }
  tbody tr:hover td { background: var(--accent-soft); }
  td.num { text-align: right; font-variant-numeric: tabular-nums; }
  .null { color: var(--muted); font-style: italic; }
  .cols { font-size: 12px; color: var(--text-soft); font-family: ui-monospace, monospace; line-height: 1.6; }
  /* one look for states, charts and long text on every tab */
  :root { --s1: #3987e5; --s2: #d95926; --s3: #199e70; --s4: #c98500; }
  [data-theme="light"] { --s1: #2a78d6; --s2: #eb6834; --s3: #1baf7a; --s4: #eda100; }
  nav.tabs .gap { width: 1px; margin: 5px 5px; background: var(--border-strong); }
  .st { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 600; white-space: nowrap; }
  .st i { width: 9px; height: 9px; border-radius: 50%; flex: none; background: var(--accent); }
  .st.ok i { background: var(--green); } .st.watch i { background: var(--amber); } .st.breach i { background: var(--red); }
  .st.waiting i { background: none; box-shadow: inset 0 0 0 2px var(--muted); } .st.off i { background: var(--border-strong); }
  .late { color: var(--red); font-weight: 700; }
  .text { font-size: 13.5px; line-height: 1.6; }
  /* the research steps: one line each, the step's name beside its state, its result in Markdown below */
  .steps { display: flex; flex-direction: column; gap: 2px; }
  .step { display: grid; grid-template-columns: 20px minmax(0, 1fr) minmax(0, 2.1fr); gap: 4px 10px; align-items: baseline;
    padding: 9px 10px; border-radius: 9px; border: 1px solid transparent; }
  .step + .step { border-top: 1px solid var(--border); border-radius: 0; }
  .step:hover { background: var(--panel-2); }
  .step.now { background: var(--accent-soft); border-color: rgba(110,168,254,0.35); border-radius: 9px; }
  .step .n { font-size: 11.5px; font-weight: 700; color: var(--muted); font-variant-numeric: tabular-nums; }
  .step.now .n { color: var(--accent); }
  .step.missing .n { color: var(--red); }
  .step .sb { display: flex; flex-direction: column; gap: 3px; }
  .step .sb strong { font-size: 13.5px; }
  .step.later .sb strong, .step.later .txt { color: var(--muted); font-weight: 500; }
  .step .sb .st { font-size: 11.5px; }
  .step .tw { min-width: 0; }
  .step .txt { font-size: 13px; line-height: 1.6; max-width: 78ch; overflow-wrap: break-word; }
  .step .txt.clamp { display: -webkit-box; -webkit-line-clamp: 7; -webkit-box-orient: vertical; max-height: none; }  /* .clamp's fade is not wanted here */
  .step .txt.clamp::after { content: none; }
  .step .txt strong { color: var(--text); }
  .step .txt div + div { margin-top: 4px; }
  .step .more { margin-top: 6px; padding: 0; height: 22px; color: var(--accent); }
  .step.missing .txt { color: var(--red); }
  @media (max-width: 980px) { .step { grid-template-columns: 22px minmax(0, 1fr); } .step .tw { grid-column: 2; } }  /* narrow: the text goes under its step */
  .wraps td { white-space: normal; max-width: 460px; overflow: visible; text-overflow: clip; vertical-align: top; overflow-wrap: break-word; }
  .wraps table { font-family: inherit; }
  .wraps td.num, .wraps td.id { white-space: nowrap; max-width: none; } th.num { text-align: right; }
  .wraps .table-wrap { max-height: none; }
  .key { display: inline-block; width: 14px; height: 0; border-top: 2px solid; margin-right: 6px; vertical-align: middle; }
  #chartTip { position: fixed; display: none; pointer-events: none; z-index: 9; background: var(--panel-3); border: 1px solid var(--border-strong); border-radius: 8px; padding: 7px 10px; font-size: 12px; }
  #projbar { background: var(--panel); border-bottom: 1px solid var(--border); padding: 9px 18px; font-size: 12.5px; flex-shrink: 0; }
  #projbar:empty { display: none; }
  #projbar .chips { display: flex; gap: 6px; flex-wrap: wrap; }
  #projbar .chip { padding: 4px 11px; border-radius: 999px; border: 1px solid var(--border); color: var(--text-soft); text-decoration: none; font-weight: 600; }
  #projbar .chip:hover { border-color: var(--border-strong); } #projbar .chip.closed { opacity: .65; }
  #projbar .chip.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); opacity: 1; }
  #projbar .about { margin-top: 7px; line-height: 1.7; } #projbar .about > span + span::before { content: " · "; color: var(--muted); }
</style>
</head>
"""

_PROJECT_BAR = r"""<div id="projbar" data-kind="__KIND__" data-path="__PATH__"></div>
<script>
(() => {  // the area's projects: which one this tab shows, its state, result, wiki pages and followed strategies
  const bar = document.getElementById("projbar"), {kind, path} = bar.dataset, q = new URLSearchParams(location.search);
  const ready = new Promise(done => document.readyState === "loading" ? addEventListener("DOMContentLoaded", done, {once: true}) : done());  // esc and statusBadge come with the page's script
  window.PROJECTS = fetch("/api/projects").then(async r => { if (!r.ok) throw new Error("status " + r.status); await ready; return r.json(); }).then(r => {
    const list = (r.projects || []).filter(p => p.kind === kind), named = q.get("project") || (q.get("id") || "").split("/")[0];
    const current = (list.find(p => p.slug === named) || (list.length === 1 ? list[0] : null) || {}).slug || "";
    const p = list.find(x => x.slug === current), chip = (href, name, on, cls) => `<a class="chip${on ? " active" : ""}${cls}" href="${href}">${esc(name)}</a>`;
    if (list.length) bar.innerHTML = `<div class="chips">${list.length > 1 ? chip(path, "All projects", !current, "") : ""}${list.map(x => chip(`${path}?project=${x.slug}`, x.name, x.slug === current, x.state === "closed" ? " closed" : "")).join("")}</div>` +
      (p ? `<div class="about"><span>${statusBadge(p.state)}</span>${p.outcome ? `<span>${esc(p.outcome)}</span>` : ""}<span><a class="link" href="/projects?slug=${p.slug}">project page</a></span>` +
        p.monitors.map((m, i) => `<span><a class="link" href="/monitor?id=${encodeURIComponent(m)}">followed forward${p.monitors.length > 1 ? " " + (i + 1) : ""}</a></span>`).join("") + `</div>` : "");
    return {list, current, project: p || null, error: ""};
  }).catch(err => {
    bar.textContent = "The list of projects could not be loaded: " + err.message;
    return {list: [], current: "", project: null, error: err.message};
  });
})();
</script>
"""

_DATA_BODY = r"""<div class="layout">
  <aside>
    <div class="label">Data</div>
    <div id="dbList" class="muted">Loading…</div>
    <div class="label">Tables &amp; Views</div>
    <div id="tableList" class="muted">Select a database</div>
  </aside>
  <main>
    <div class="card">
      <div id="schemaInfo" class="muted">Pick a database on the left to inspect its schema, preview rows, or run read-only SQL.</div>
    </div>
    <div class="card">
      <textarea id="sqlInput" placeholder="SELECT * FROM ... LIMIT 50  (Ctrl+Enter to run, read-only)"></textarea>
      <div class="row">
        <button class="btn primary" id="runBtn" title="Run the query (Ctrl+Enter)"><span class="ico">▶</span> Run SQL <kbd>Ctrl ↵</kbd></button>
        <span class="sep"></span>
        <button class="btn" id="prevBtn" disabled title="Previous page">← Prev</button>
        <button class="btn" id="nextBtn" disabled title="Next page">Next →</button>
        <span id="status" class="muted"></span>
        <span style="margin-left:auto;display:flex;gap:6px">
          <button class="btn ghost sm" id="copyBtn" disabled title="Copy the shown rows as tab-separated text (pastes into a spreadsheet)"><span class="ico">⧉</span> Copy rows</button>
          <button class="btn ghost sm" id="csvBtn" disabled title="Download the shown rows as CSV"><span class="ico">⤓</span> CSV</button>
        </span>
      </div>
      <div id="errBox" class="err" style="margin-top:10px;"></div>
    </div>
    <div class="table-wrap" id="resultWrap" style="display:none;"></div>
  </main>
</div>
<script>

const state = { db: "", table: "", offset: 0, limit: 50, more: false };
__COMMON_JS__
const fmtBytes = b => b >= 1073741824 ? (b/1073741824).toFixed(2)+" GB" : b >= 1048576 ? (b/1048576).toFixed(1)+" MB" : b >= 1024 ? (b/1024).toFixed(0)+" KB" : b+" B";

function renderTable(cols, rows) {
  const wrap = document.getElementById("resultWrap");
  state.shown = cols && cols.length ? {cols, rows} : null;
  document.getElementById("copyBtn").disabled = document.getElementById("csvBtn").disabled = !state.shown;
  if (!cols || !cols.length) { wrap.style.display = "none"; return; }
  const th = cols.map(c => `<th>${esc(c)}</th>`).join("");
  const td = v => v === null ? `<td class="null">NULL</td>` : `<td${typeof v === "number" ? ' class="num"' : ""} title="${esc(v)}">${esc(v)}</td>`;
  const tr = rows.map(r => "<tr>" + r.map(td).join("") + "</tr>").join("");
  wrap.innerHTML = `<table><thead><tr>${th}</tr></thead><tbody>${tr}</tbody></table>`;
  wrap.style.display = "block";
}

async function loadDbs() {
  const res = await fetch("/api/sqlite/dbs").then(r => r.json());
  const el = document.getElementById("dbList");
  if (!res.dbs || !res.dbs.length) {
    el.innerHTML = `<div class="muted">No data found.<br>Register a dataset, or <code>/viewer sql &lt;path&gt;</code> (SQLite, Parquet, CSV).</div>`;
    return;
  }
  el.innerHTML = res.dbs.map(d =>
    `<button class="item" data-db="${esc(d.id)}" title="${esc(d.path)}">` +
    `<span class="t">${esc(d.name)}</span>` +
    `<span class="m">${esc(d.kind || "sqlite")} · ${esc(d.source)} · ${fmtBytes(d.size)}</span></button>`
  ).join("");
  el.querySelectorAll(".item").forEach(btn => btn.onclick = () => selectDb(btn.dataset.db));
  const wanted = new URLSearchParams(location.search).get("db");
  const pick = (wanted && res.dbs.find(d => d.id === wanted)) ? wanted : res.dbs[0].id;
  selectDb(pick);
}

async function selectDb(id) {
  state.db = id; state.table = ""; state.offset = 0;
  document.querySelectorAll("#dbList .item").forEach(b => b.classList.toggle("active", b.dataset.db === id));
  const data = await fetch(`/api/sqlite/schema?db=${encodeURIComponent(id)}`).then(r => r.json());
  state.note = data.note || "";
  const el = document.getElementById("tableList");
  if (data.error) { el.innerHTML = `<div class="err">${esc(data.error)}</div>`; return; }
  if (!data.objects.length) { el.innerHTML = `<div class="muted">Empty database</div>`; return; }
  el.innerHTML = data.objects.map(o =>
    `<button class="item" data-table="${esc(o.name)}">` +
    `<span class="t">${esc(o.name)}</span>` +
    `<span class="m">${o.type}${o.approx_rows !== null ? " · ~"+o.approx_rows.toLocaleString()+" rows" : ""} · ${o.columns.length} cols</span></button>`
  ).join("");
  el.querySelectorAll(".item").forEach(btn => btn.onclick = () => selectTable(btn.dataset.table, data.objects));
  selectTable(data.objects[0].name, data.objects);
}

async function selectTable(name, objects) {
  state.table = name; state.offset = 0;
  document.querySelectorAll("#tableList .item").forEach(b => b.classList.toggle("active", b.dataset.table === name));
  const obj = objects.find(o => o.name === name);
  if (obj) {
    const cols = obj.columns.map(c => `${esc(c.name)} <span class="muted">${esc(c.type)}${c.pk ? " PK" : ""}</span>`).join(", ");
    document.getElementById("schemaInfo").innerHTML =
      `<strong>${esc(obj.name)}</strong> <span class="muted">(${obj.type}${obj.approx_rows !== null ? " · ~"+obj.approx_rows.toLocaleString()+" rows" : ""})</span>` +
      `<div class="cols" style="margin-top:6px;">${cols}</div>` +
      (state.note ? `<div class="muted" style="margin-top:4px;">${esc(state.note)}</div>` : "");
  }
  document.getElementById("sqlInput").value = `SELECT * FROM "${name.replace(/"/g, '""')}" LIMIT ${state.limit} OFFSET 0`;
  await loadRows();
}

async function loadRows() {
  document.getElementById("errBox").textContent = "";
  const url = `/api/sqlite/rows?db=${encodeURIComponent(state.db)}&table=${encodeURIComponent(state.table)}&limit=${state.limit}&offset=${state.offset}`;
  const data = await fetch(url).then(r => r.json());
  if (data.error) { document.getElementById("errBox").textContent = data.error; return; }
  state.more = data.more;
  renderTable(data.columns, data.rows);
  document.getElementById("prevBtn").disabled = state.offset <= 0;
  document.getElementById("nextBtn").disabled = !state.more;
  document.getElementById("status").textContent = `${data.table}: rows ${state.offset}–${state.offset + data.rows.length - 1}${state.more ? "+" : ""}`;
}

async function runQuery() {
  document.getElementById("errBox").textContent = "";
  const sql = document.getElementById("sqlInput").value.trim();
  if (!sql || !state.db) return;
  const btn = document.getElementById("runBtn");
  btn.classList.add("busy");
  let r, data;
  try {
    r = await fetch("/api/sqlite/query", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ db: state.db, sql, max_rows: 200 }),
    });
    data = await r.json();
  } catch (e) { data = {error: String(e)}; r = {ok: false}; }
  finally { btn.classList.remove("busy"); }
  if (!r.ok || data.error) { document.getElementById("errBox").textContent = data.error || "query failed"; return; }
  renderTable(data.columns, data.rows);
  document.getElementById("prevBtn").disabled = true;
  document.getElementById("nextBtn").disabled = true;
  document.getElementById("status").textContent = `${data.count} row(s)${data.more ? " (capped at 200)" : ""}`;
}

document.getElementById("runBtn").onclick = runQuery;
const cell = v => v === null ? "" : String(v);
const flash = (btn, text) => { const old = btn.innerHTML; btn.classList.add("ok"); btn.textContent = text;
  setTimeout(() => { btn.innerHTML = old; btn.classList.remove("ok"); }, 1200); };
document.getElementById("copyBtn").onclick = async (e) => {
  if (!state.shown) return;
  const tsv = [state.shown.cols].concat(state.shown.rows).map(r => r.map(v => cell(v).replace(/[\t\r\n]/g, " ")).join("\t")).join("\n");
  try { await navigator.clipboard.writeText(tsv); flash(e.currentTarget, "✓ Copied"); } catch (_) { flash(e.currentTarget, "Copy failed"); }
};
document.getElementById("csvBtn").onclick = () => {
  if (!state.shown) return;
  const q = v => /[",\r\n]/.test(cell(v)) ? '"' + cell(v).replace(/"/g, '""') + '"' : cell(v);
  const csv = [state.shown.cols].concat(state.shown.rows).map(r => r.map(q).join(",")).join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], {type: "text/csv"}));
  a.download = (state.table || "query") + ".csv"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);  // revoked at once, some browsers drop the download
};
document.getElementById("prevBtn").onclick = () => { state.offset = Math.max(0, state.offset - state.limit); loadRows(); };
document.getElementById("nextBtn").onclick = () => { state.offset += state.limit; loadRows(); };
document.getElementById("sqlInput").addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); runQuery(); }
});
loadDbs();
let lastSeq = 0;
setInterval(async () => {
  try {
    const st = await fetch(`/api/sqlite/state?since=${lastSeq}`).then(r => r.json());
    if (!st.changed) return;
    lastSeq = st.seq;
    if (st.db && st.db !== state.db) {
      await loadDbs();
      if (state.db !== st.db) await selectDb(st.db);
    }
    if (st.sql) document.getElementById("sqlInput").value = st.sql;
    document.getElementById("errBox").textContent = st.error || "";
    if (st.result && st.result.columns) {
      renderTable(st.result.columns, st.result.rows);
      const count = st.result.count ?? st.result.rows.length;
      const prefix = st.note ? `[SOPHIE] ${st.note} · ` : "[SOPHIE] ";
      document.getElementById("status").textContent = `${prefix}${count} row(s)${st.result.more ? "+" : ""}`;
    }
  } catch (_) {}
}, 1000);
</script>
</body>
</html>
"""

_SQLITE_HTML = tab_html("Data", _DATA_BODY, active="/sqlite")

_RUNS_BODY = r"""<div class="layout">
  <aside>
    <div class="label">Backtest runs</div>
    <input id="filter" class="input full" placeholder="Filter by name, engine, data" style="margin-bottom:8px">
    <label class="check" style="margin-bottom:10px"><input type="checkbox" id="trials"> show sweep trials</label>
    <div id="runList" class="muted">Loading…</div>
  </aside>
  <main id="detail"><div class="card muted">Pick a run on the left. Runs come from SOPHIE's <code>backtest</code> and <code>sweep</code> tools.</div></main>
</div>
<script>
__COMMON_JS__
const PCT = /return|drawdown|cagr|ann_vol|win_rate/;
function fmt(k, v) {
  if (v === null || v === undefined) return "-";
  if (typeof v === "number") {
    if (PCT.test(k)) return (v * 100).toFixed(1) + "%";
    if (Number.isInteger(v) && (k === "trades" || Math.abs(v) >= 100)) return v.toLocaleString();
    return Math.abs(v) >= 100 ? v.toLocaleString(undefined, {maximumFractionDigits: 2}) : v.toFixed(3);
  }
  if (typeof v === "object") return Object.entries(v).slice(0, 12).map(([a, b]) => `${a}: ${typeof b === "number" ? b.toFixed(3) : b}`).join(", ");
  return String(v);
}
let RUNS = [];
async function loadRuns() {
  const proj = new URLSearchParams(location.search).get("project") || "";
  RUNS = (await fetch("/api/runs" + (proj ? "?project=" + encodeURIComponent(proj) : "")).then(r => r.json())).runs || [];
  if (proj) document.querySelector("aside .label").innerHTML = `Runs of project <a class="link" href="/projects?slug=${encodeURIComponent(proj)}">${esc(proj)}</a>`;
  renderList();
  const want = new URLSearchParams(location.search).get("id");
  const first = document.querySelector("#runList .item");  // the first run the list shows
  if (want && RUNS.find(r => r.id === want)) show(want); else if (first) show(first.dataset.id);
}
function renderList() {
  const q = document.getElementById("filter").value.toLowerCase();
  const el = document.getElementById("runList");
  const trials = document.getElementById("trials").checked;
  const isTrial = r => /#\d+$/.test(r.name || "");  // sweep trials are named <study>#<n>
  const rows = RUNS.filter(r => (trials || !isTrial(r)) && (!q || `${r.name} ${r.engine} ${r.data}`.toLowerCase().includes(q)));
  if (!rows.length) { el.innerHTML = `<div class="muted">No runs${q ? " match" : " yet"}.</div>`; return; }
  el.innerHTML = rows.map(r => `<button class="item" data-id="${esc(r.id)}">` +
    `<span class="t">${esc(r.name || r.id)}</span>` +
    `<span class="m">${esc(r.engine)} · ${esc(r.data)} · ${esc(r.start)}→${esc(r.end)}</span>` +
    `<span class="m">sharpe ${fmt("sharpe", r.sharpe)} · ${fmt("total_return", r.total_return)}${r.trades != null ? " · " + r.trades + " trades" : ""}${r.oos ? " · OOS" : ""}${r.warnings ? " · ⚠" + r.warnings : ""}</span></button>`).join("");
  el.querySelectorAll(".item").forEach(b => b.onclick = () => show(b.dataset.id));
}
document.getElementById("filter").oninput = renderList;
document.getElementById("trials").onchange = renderList;

const KEYS = ["total_return","cagr","sharpe","psr","max_drawdown","ann_vol","trades","win_rate","profit_factor","avg_win","avg_loss","worst_trade","ic","rank_ic","icir","excess_return_with_cost","information_ratio"];
function metricsTable(m) {
  const isM = m.in_sample, oos = m.out_of_sample;
  const keys = KEYS.filter(k => m[k] !== undefined && m[k] !== null);
  if (isM && oos) {
    return `<table><thead><tr><th>metric</th><th>whole</th><th>in-sample</th><th>out-of-sample</th></tr></thead><tbody>` +
      keys.map(k => `<tr><td>${k}</td><td>${fmt(k, m[k])}</td><td>${fmt(k, isM[k])}</td><td>${fmt(k, oos[k])}</td></tr>`).join("") + `</tbody></table>`;
  }
  const extra = Object.keys(m).filter(k => !KEYS.includes(k) && !["start","end","days","in_sample","out_of_sample"].includes(k));
  return `<table><tbody>` + keys.concat(extra).map(k => `<tr><td>${esc(k)}</td><td>${esc(fmt(k, m[k]))}</td></tr>`).join("") + `</tbody></table>`;
}
async function show(id) {
  document.querySelectorAll("#runList .item").forEach(b => b.classList.toggle("active", b.dataset.id === id));
  const pj = new URLSearchParams(location.search).get("project");
  history.replaceState(null, "", "/runs?id=" + encodeURIComponent(id) + (pj ? "&project=" + encodeURIComponent(pj) : ""));
  const r = await fetch(`/api/run?id=${encodeURIComponent(id)}`).then(x => x.json());
  const el = document.getElementById("detail");
  if (r.error) { el.innerHTML = `<div class="card err">${esc(r.error)}</div>`; return; }
  const sp = r.spec || {};
  const basis = r.equity_basis === "closed_trades"
    ? `<span class="pill warn">closed-trade equity</span>`
    : `<span class="pill">daily equity</span>`;
  const warn = (r.warnings || []).length ? `<div class="card"><div class="label">Warnings</div>${r.warnings.map(w => `<div class="err">• ${esc(w)}</div>`).join("")}</div>` : "";
  const notes = (r.notes || []).length ? `<div class="muted">${r.notes.map(esc).join(" · ")}</div>` : "";
  const ts = r.tearsheet ? `<a class="btn sm" href="/runs/tearsheet?id=${esc(r.id)}" target="_blank"><span class="ico">📊</span> Open tearsheet ↗</a>`
                         : `<span class="muted">no tearsheet yet (ask SOPHIE, or <code>/quant tearsheet ${esc(r.id)}</code>)</span>`;
  let trades = "";
  if (r.trades && r.trades.rows.length) {
    trades = `<div class="card"><div class="label">Trades (${r.trades.rows.length} of ${r.trades.total})</div><div class="table-wrap"><table><thead><tr>` +
      r.trades.columns.map(c => `<th>${esc(c)}</th>`).join("") + `</tr></thead><tbody>` +
      r.trades.rows.map(row => `<tr>${row.map((v, i) => `<td>${esc(r.trades.columns[i] === "pnl" && typeof v === "number" ? v.toFixed(2) : v)}</td>`).join("")}</tr>`).join("") +
      `</tbody></table></div></div>`;
  }
  el.innerHTML =
    `<div class="card"><div class="head"><strong style="font-size:16px">${esc(sp.name || r.id)}</strong>${basis}<span class="end">${ts}</span></div>` +
    `<div class="muted" style="margin-top:4px">${esc(r.engine)} on ${esc(r.data)} · run ${esc(r.id)} · ${esc(r.created)}</div>${notes}</div>` +
    `<div class="card">${chartHtml({title: "Account value", series: [{name: "account value", points: r.equity}], cut: sp.oos_start})}</div>` + warn +
    `<div class="card"><div class="label">Metrics</div><div class="table-wrap">${metricsTable(r.metrics || {})}</div></div>` + trades +
    `<div class="card"><div class="label">Spec</div><pre class="cols" style="white-space:pre-wrap">${esc(JSON.stringify(sp, null, 1))}</pre></div>`;
}
loadRuns();
</script>
</body>
</html>
"""
_RUNS_HTML = tab_html("Runs", _RUNS_BODY, active="/runs")

_IDEAS_HTML = tab_html("Ideas", viewer_ideas.BODY, active="/ideas")
_PROJECTS_HTML = tab_html("Projects", viewer_projects.BODY, active="/projects",
                          pill='<span class="pill" title="Projects can be deleted here; everything else is read-only">local</span>')


def _dataset_path(home: Path, name: str) -> Path | None:
    """A registered quant dataset's file or folder (SQLite, Parquet, CSV), by dataset name (e.g. spx_chain)."""
    f = Path(home) / "quant" / "datasets.json"
    try:
        entry = json.loads(f.read_text(encoding="utf-8")).get(name.strip().lower()) if f.is_file() else None
    except (OSError, ValueError):
        return None
    p = Path(entry["path"]) if entry and entry.get("path") and entry.get("role") != "qlib" else None
    return p if p and data_kind(p) else None


def make_viewer_tools(home: Path, cwd: Path, wiki_dir: str | None = None) -> list:
    from langchain_core.tools import tool

    from sophie_code.extensions.wiki import resolve_wiki_root
    from sophie_code.tools.files import resolve_path

    @tool
    def viewer_sql(path: str, sql: str = "", table: str = "", note: str = "") -> str:
        """Show data in the user's browser (SOPHIE's local read-only viewer, Data tab) and push a
        read-only query result or a table preview into it. `path`: a registered dataset name (e.g.
        spx_chain, spx_features), or a .sqlite/.db file, a .parquet file or folder, a .csv. A Parquet or
        CSV source is one table named after the dataset: `SELECT ... FROM spx_chain WHERE ...` (DuckDB
        SQL). The first call opens the browser; later calls update the same tab."""
        p = resolve_path(path, cwd)
        if data_kind(p) is None:
            p = _dataset_path(home, path) or p
        if data_kind(p) is None:
            return f"error: no SQLite / Parquet / CSV file or dataset named {path}"
        wiki_root = resolve_wiki_root(wiki_dir, cwd)
        store = WikiStore(wiki_root) if wiki_root is not None else None
        server, reused, _ = start_viewer(home=home, cwd=cwd, store=store, open_browser=False, shared=False)   # a push needs its own
        try:
            st = server.push_sql(p, sql=sql, table=table, note=note)
        except Exception as exc:  # noqa: BLE001
            return f"error: {exc}"
        url = f"{server.url}/sqlite?db={st['db']}"
        entry = server.get_db(st["db"]) or {}
        where = (f" (a {entry.get('kind')} source, table `{entry.get('table')}`)" if entry.get("kind") != "sqlite" else "")
        if not reused:  # nobody is looking at a fresh server yet: open the tab the push goes to
            webbrowser.open(url)
        if st["error"]:
            return f"viewer updated ({url}), query error: {st['error']}"
        res = st.get("result") or {}
        count = res.get("count", len(res.get("rows", [])))
        return f"Updated the data viewer at {url}{where}: {count} row(s) shown."

    return [viewer_sql]


def load(ctx):
    from sophie_code.extensions.plugins import Plugin

    return Plugin(
        name="viewer",
        tools=make_viewer_tools(ctx.settings.home, ctx.cwd, getattr(ctx.settings, "wiki_dir", None)),
        prompt=(
            "## Local Viewer (`/viewer`)\n"
            "When the user wants to browse data or see a query result in the browser, call "
            "`viewer_sql(path, sql=..., table=..., note=...)`: path is a dataset name (Parquet, CSV or SQLite) "
            "or a file; a Parquet/CSV dataset is one table named after it. It updates the live Data tab. Stored backtests are on the viewer's Runs tab (`/viewer runs <id>`)."
        ),
    )


if __name__ == "__main__":
    # run the imported module, not this __main__ copy, so plugin tabs and the server share one set of classes
    from sophie_code.extensions.viewer import main as _main

    _main()
