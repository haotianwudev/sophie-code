"""Small file helpers every layer and plugin may use (no UI imports).

`atomic_write`: write a file so no reader ever sees half of it (a temp file in the same folder, then
`os.replace`). SOPHIE's state files, bundles and plugin records all go through it.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def atomic_write(path: Path | str, data: str | bytes) -> Path:
    """Write `data` (text as UTF-8, newlines unchanged; or bytes) to `path` atomically; make the folder."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        if isinstance(data, bytes):
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        else:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return path
