"""Per-session tools bound to the workspace and model: read_document (documents.py readers) and
view_image (asks the session model about a picture). Both only read."""

from __future__ import annotations

from pathlib import Path

from langchain_core.tools import tool


IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
               ".webp": "image/webp", ".bmp": "image/bmp"}
MAX_IMAGE_BYTES = 20_000_000


def resolve_path(path: str, cwd: Path) -> Path:
    """A path as the agent writes it: virtual (`/src/a.pdf` = inside the workspace), relative, or a
    real absolute path (read-only tools may read outside the workspace, e.g. ~/Downloads)."""
    inside = (cwd / path.lstrip("/\\")).resolve()
    if inside.exists():
        return inside
    real = Path(path).expanduser()
    return real if real.is_absolute() and real.exists() else inside


def make_file_tools(cwd: Path, llm) -> list:
    """Tools bound to this session's workspace and model. Both only read."""
    from sophie_code.tools import documents

    @tool
    def read_document(path: str, pages: str | None = None, sheet: str | None = None,
                      rows: int = 30, offset: int = 0) -> str:
        """Read a document or data file that read_file cannot: PDF (pages="2-5"), Word .docx,
        PowerPoint .pptx, Excel .xlsx/.xls (sheet= name or index), CSV/TSV, Parquet, JSON, Jupyter
        .ipynb. Tables come back as shape, columns, types and `rows` rows from `offset`.
        `path` is a workspace path like /data/x.parquet, or an absolute path."""
        p = resolve_path(path, cwd)
        if not p.is_file():
            return f"error: no file at {path}"
        return documents.read(p, pages=pages, sheet=sheet, rows=rows, offset=offset)

    @tool
    def view_image(path: str, question: str = "Describe this image in detail, including any text in it.") -> str:
        """Look at an image (png, jpg, gif, webp, bmp): screenshots, charts, diagrams, photos.
        Ask a specific question to get a specific answer. `path` is a workspace path or absolute."""
        import base64

        from langchain_core.messages import HumanMessage

        p = resolve_path(path, cwd)
        mime = IMAGE_TYPES.get(p.suffix.lower())
        if not p.is_file():
            return f"error: no file at {path}"
        if mime is None:
            return f"error: not an image type I can view ({', '.join(IMAGE_TYPES)})"
        if p.stat().st_size > MAX_IMAGE_BYTES:
            return "error: image larger than 20 MB"
        data = base64.b64encode(p.read_bytes()).decode()
        msg = HumanMessage(content=[
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}},
        ])
        try:
            reply = llm.invoke([msg])
        except Exception as exc:  # noqa: BLE001 - e.g. a text-only model or server without --mmproj
            return (f"error: the model could not take the image ({exc}). A local llama-server needs "
                    "--mmproj for vision (see docs/MANUAL.md).")
        return getattr(reply, "text", None) or str(reply.content)

    return [read_document, view_image]
