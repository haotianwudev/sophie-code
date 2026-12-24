"""Reading documents and data files the plain-text file tools cannot: PDF, Word, Excel, CSV, Parquet,
PowerPoint, JSON, notebooks.

A reader is `fn(path, opts) -> str`, registered by extension with @reader(".ext", ...). `read(path,
**opts)` picks one; the agent reaches it through the `read_document` tool (tools.make_read_document)
and `@path` attachments in the UI. Readers return text sized for a model's context: tables are
summarised (shape, columns, types, first rows), long text is cut at `max_chars` with a note saying
how to read further.

The libraries are the optional `docs` extra; a reader whose library is missing says how to install it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass
class Options:
    pages: str | None = None    # PDF: "3" or "2-5" (1-based)
    sheet: str | None = None    # Excel: sheet name or 0-based index; default: every sheet
    rows: int = 30              # tables: rows to show
    offset: int = 0             # tables: first row to show
    max_chars: int = 30000


READERS: dict[str, Callable[[Path, Options], str]] = {}


def reader(*exts: str):
    def deco(fn):
        for ext in exts:
            READERS[ext.lower()] = fn
        return fn

    return deco


class MissingLibrary(RuntimeError):
    pass


def _need(module: str, package: str):
    import importlib

    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise MissingLibrary(f"reading this needs `{package}`: uv add {package} (or install sophie-code[docs])") from exc


def _cut(text: str, max_chars: int, hint: str) -> str:
    if len(text) <= max_chars:
        return text
    return f"{text[:max_chars]}\n\n[cut at {max_chars} of {len(text)} chars; {hint}]"


def _page_range(spec: str | None, total: int) -> range:
    if not spec:
        return range(total)
    first, _, last = spec.partition("-")
    lo = max(1, int(first))
    hi = min(total, int(last) if last else lo)
    return range(lo - 1, hi)


# ---------------------------------------------------------------------------- text-like documents

@reader(".pdf")
def _pdf(path: Path, o: Options) -> str:
    pypdf = _need("pypdf", "pypdf")
    pdf = pypdf.PdfReader(str(path))
    total = len(pdf.pages)
    parts = [f"PDF, {total} pages"]
    for i in _page_range(o.pages, total):
        parts.append(f"\n--- page {i + 1} ---\n{(pdf.pages[i].extract_text() or '').strip()}")
    return _cut("\n".join(parts), o.max_chars, "pass pages='a-b' to read a range")


@reader(".docx")
def _docx(path: Path, o: Options) -> str:
    docx = _need("docx", "python-docx")
    doc = docx.Document(str(path))
    lines = []
    for p in doc.paragraphs:
        if not p.text.strip():
            continue
        style = (p.style.name or "").lower() if p.style is not None else ""
        level = next((int(c) for c in style if c.isdigit()), 1) if style.startswith("heading") else 0
        lines.append(f"{'#' * level} {p.text}" if level else p.text)
    for n, table in enumerate(doc.tables, 1):
        lines.append(f"\n[table {n}]")
        for row in table.rows:
            lines.append(" | ".join(cell.text.strip() for cell in row.cells))
    return _cut("\n".join(lines), o.max_chars, "the rest of the document is longer")


@reader(".pptx")
def _pptx(path: Path, o: Options) -> str:
    pptx = _need("pptx", "python-pptx")
    deck = pptx.Presentation(str(path))
    parts = [f"PowerPoint, {len(deck.slides)} slides"]
    for i, slide in enumerate(deck.slides, 1):
        texts = [s.text_frame.text.strip() for s in slide.shapes if getattr(s, "has_text_frame", False)]
        parts.append(f"\n--- slide {i} ---\n" + "\n".join(t for t in texts if t))
    return _cut("\n".join(parts), o.max_chars, "later slides are cut")


@reader(".ipynb")
def _notebook(path: Path, o: Options) -> str:
    nb = json.loads(path.read_text(encoding="utf-8"))
    parts = []
    for i, cell in enumerate(nb.get("cells", []), 1):
        src = "".join(cell.get("source", []))
        parts.append(f"--- cell {i} [{cell.get('cell_type')}] ---\n{src}")
        for out in cell.get("outputs", []):
            text = "".join(out.get("text", []) or out.get("data", {}).get("text/plain", []))
            if text:
                parts.append(f"[output]\n{text[:2000]}")
    return _cut("\n".join(parts), o.max_chars, "later cells are cut")


@reader(".json")
def _json(path: Path, o: Options) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    summary = f"JSON {type(data).__name__}" + (f", {len(data)} items" if isinstance(data, (list, dict)) else "")
    return _cut(f"{summary}\n{json.dumps(data, indent=2, ensure_ascii=False)}", o.max_chars, "the rest is cut")


# ---------------------------------------------------------------------------- tables

def _describe_frame(df, o: Options, title: str) -> str:
    pd = _need("pandas", "pandas")
    with pd.option_context("display.max_columns", 50, "display.width", 200, "display.max_colwidth", 60):
        rows = df.iloc[o.offset: o.offset + o.rows]
        dtypes = ", ".join(f"{c}: {t}" for c, t in df.dtypes.astype(str).items())
        shown = f"rows {o.offset}-{o.offset + len(rows) - 1}" if len(rows) else "no rows in range"
        return (f"{title}: {df.shape[0]:,} rows x {df.shape[1]} columns\n"
                f"columns: {dtypes}\n\n{shown}:\n{rows.to_string()}")


def _describe_window(window, total_rows: int, o: Options, title: str) -> str:
    """Like _describe_frame for a table read only partly: `window` holds rows offset..offset+rows."""
    pd = _need("pandas", "pandas")
    with pd.option_context("display.max_columns", 50, "display.width", 200, "display.max_colwidth", 60):
        dtypes = ", ".join(f"{c}: {t}" for c, t in window.dtypes.astype(str).items())
        shown = (f"rows {o.offset}-{o.offset + len(window) - 1}" if len(window) else "no rows in range")
        window = window.set_axis(range(o.offset, o.offset + len(window)))
        return (f"{title}: {total_rows:,} rows x {window.shape[1]} columns\n"
                f"columns: {dtypes}\n\n{shown}:\n{window.to_string()}")


@reader(".csv", ".tsv")
def _csv(path: Path, o: Options) -> str:
    """Reads only the rows it shows; the row count comes from counting lines, so a multi-GB file
    is never held in memory."""
    pd = _need("pandas", "pandas")
    with path.open("rb") as f:
        total = max(0, sum(chunk.count(b"\n") for chunk in iter(lambda: f.read(1 << 20), b"")) - 1)
    window = pd.read_csv(path, sep="\t" if path.suffix.lower() == ".tsv" else ",",
                         skiprows=range(1, o.offset + 1), nrows=o.rows)
    return _cut(_describe_window(window, total, o, "CSV"), o.max_chars, "pass fewer rows")


@reader(".parquet", ".pq")
def _parquet(path: Path, o: Options) -> str:
    """Row count and schema from the file's metadata; only the batches covering the requested rows
    are read, so a multi-GB option-chain archive is never loaded whole."""
    _need("pandas", "pandas")
    pq = _need("pyarrow.parquet", "pyarrow")
    pa = _need("pyarrow", "pyarrow")
    pf = pq.ParquetFile(path)
    total = pf.metadata.num_rows
    # Skip whole row groups before the offset using their row counts in the metadata.
    first, seen = 0, 0
    while first < pf.num_row_groups and seen + pf.metadata.row_group(first).num_rows <= o.offset:
        seen += pf.metadata.row_group(first).num_rows
        first += 1
    batches = []
    for batch in pf.iter_batches(batch_size=max(1024, o.rows), row_groups=range(first, pf.num_row_groups)):
        end = seen + batch.num_rows
        if end > o.offset:
            batches.append(batch.slice(max(0, o.offset - seen)))
            if sum(b.num_rows for b in batches) >= o.rows:
                break
        seen = end
    table = pa.Table.from_batches(batches, schema=pf.schema_arrow) if batches else pf.schema_arrow.empty_table()
    window = table.slice(0, o.rows).to_pandas()
    return _cut(_describe_window(window, total, o, "Parquet"), o.max_chars, "pass fewer rows")


@reader(".xlsx", ".xlsm", ".xls")
def _excel(path: Path, o: Options) -> str:
    """Sheet names and sizes from the workbook's metadata; then only the requested rows of the
    requested sheets are read (old .xls files, which openpyxl cannot open, are read by pandas)."""
    pd = _need("pandas", "pandas")
    if path.suffix.lower() == ".xls":
        sheets = pd.read_excel(path, sheet_name=None)
        sizes = {n: len(df) for n, df in sheets.items()}
        windows = {n: df.iloc[o.offset: o.offset + o.rows] for n, df in sheets.items()}
    else:
        openpyxl = _need("openpyxl", "openpyxl")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            sizes = {ws.title: max(0, (ws.max_row or 1) - 1) for ws in wb.worksheets}
        finally:
            wb.close()
        windows = None
    names = list(sizes)
    chosen = names
    if o.sheet is not None:
        key = names[int(o.sheet)] if str(o.sheet).isdigit() and int(o.sheet) < len(names) else o.sheet
        if key not in sizes:
            return f"no sheet {o.sheet!r}; sheets: {', '.join(names)}"
        chosen = [key]
    parts = [f"Excel, sheets: {', '.join(names)}"]
    book = pd.ExcelFile(path) if windows is None else None  # opened once for every sheet read
    try:
        for name in chosen:
            if windows is not None:
                window = windows[name]
            else:
                window = pd.read_excel(book, sheet_name=name, skiprows=range(1, o.offset + 1), nrows=o.rows)
            parts.append(_describe_window(window, sizes[name], o, f"sheet '{name}'"))
    finally:
        if book is not None:
            book.close()
    return _cut("\n\n".join(parts), o.max_chars, "pass sheet= to read one sheet")


# ---------------------------------------------------------------------------- databases

@reader(".db", ".sqlite", ".sqlite3", ".db3")
def _sqlite(path: Path, o: Options) -> str:
    """Tables, columns, indexes and a sample row; query it with sql_query (tools/sql.py)."""
    from sophie_code.tools.sql import describe

    with path.open("rb") as f:
        head = f.read(16)
    if not head.startswith(b"SQLite format 3"):
        return f"{path.name} is not a SQLite database"
    return _cut(describe(path) + "\n\nQuery it with sql_query.", o.max_chars, "fewer tables shown")


# ---------------------------------------------------------------------------- entry point

def supported(path: Path) -> bool:
    return path.suffix.lower() in READERS


def read(path: Path, **opts) -> str:
    fn = READERS.get(path.suffix.lower())
    if fn is None:
        return f"no reader for {path.suffix or 'files without an extension'}; supported: {', '.join(sorted(READERS))}"
    try:
        return fn(path, Options(**{k: v for k, v in opts.items() if v is not None}))
    except MissingLibrary as exc:
        return f"error: {exc}"
    except Exception as exc:  # noqa: BLE001 - a corrupt file should not end the turn
        return f"error reading {path.name}: {type(exc).__name__}: {exc}"
