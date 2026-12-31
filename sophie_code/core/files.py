"""Small file helpers every layer and plugin may use (no UI imports).

`atomic_write`: write a file so no reader ever sees half of it (a temp file in the same folder, then
`os.replace`). SOPHIE's state files, bundles and plugin records all go through it.

`file_lock`: a lock shared by every SOPHIE process of this user on this machine (several windows run at once). A
read-modify-write of a shared file (the dataset registry, `.env`, a project's record, the wiki's index) holds
it, so one window never overwrites what another just saved. A thread lock only covers one process.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

REPLACE_RETRIES = 50  # Windows refuses os.replace while another process has the target open: ~2.5 s of retries
LOCK_TIMEOUT = 60.0

_held = threading.local()  # lock files this thread holds: a nested file_lock on the same path does not wait on itself


def _replace(tmp: str, path: Path) -> None:
    for i in range(REPLACE_RETRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # a reader in another window has it open (Windows): wait a moment
            if i == REPLACE_RETRIES - 1:
                raise
            time.sleep(0.05)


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
        _replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return path


def _try_lock(fh) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fh) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def lock_path(path: Path | str) -> Path:
    """Where the lock for `path` lives: the user's temp folder (`sophie-locks/`), never beside the file, so a
    lock never shows up in a repo (the wiki, a project's .mcp.json) or a synced folder."""
    import hashlib

    full = os.path.normcase(os.path.abspath(str(path)))
    digest = hashlib.sha1(full.encode("utf-8")).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / "sophie-locks" / f"{Path(full).name or 'root'}-{digest}.lock"


def hold_lock(path: Path | str, lock: Path | None = None):
    """Take the lock for `path` without waiting and keep it until `drop_lock` or the end of the process (for a job
    one window does at a time, like Telegram). The open lock, or None when another holder has it. `lock`: the lock file itself, when processes with
    another temp folder (a sandboxed agent) must see it too."""
    lock = lock or lock_path(path)
    lock.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock, "a+b")
    if _try_lock(fh):
        return fh
    fh.close()
    return None


def drop_lock(fh) -> None:
    _unlock(fh)
    fh.close()


@contextmanager
def file_lock(path: Path | str, timeout: float = LOCK_TIMEOUT):
    """Hold the lock for `path` (see `lock_path`; the file itself is not touched) against every other SOPHIE
    process and thread (an OS lock: released when the process dies, so a crash never leaves it stuck).
    Re-entrant within one thread. Raises TimeoutError after `timeout`."""
    lock = lock_path(path)
    lock.parent.mkdir(parents=True, exist_ok=True)
    key = str(lock)
    held = _held.__dict__.setdefault("paths", {})
    if held.get(key):
        held[key] += 1
        try:
            yield lock
        finally:
            held[key] -= 1
        return
    fh = open(lock, "a+b")
    try:
        deadline = time.monotonic() + timeout
        delay = 0.01
        while not _try_lock(fh):
            if time.monotonic() > deadline:
                raise TimeoutError(f"{lock} is held by another SOPHIE window for over {timeout:.0f} s")
            time.sleep(delay)
            delay = min(delay * 2, 0.2)
        held[key] = 1
        try:
            yield lock
        finally:
            held.pop(key, None)
            _unlock(fh)
    finally:
        fh.close()
