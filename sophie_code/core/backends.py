"""SOPHIE's file backends: deepagents' own, with Windows' long-path form stripped.

deepagents resolves a virtual path with `Path.resolve()` and then requires the result to be under the
root (`full.relative_to(self.cwd)`). On Windows `Path.resolve()` (non-strict) can hand back a
`\\\\?\\C:\\...` path: `ntpath.realpath` strips that prefix only when its second Win32 call fails with the
*same* error code as the first, and while another process is making or removing the folder at that moment
the two calls fail differently (ERROR_FILE_NOT_FOUND 2 against ERROR_PATH_NOT_FOUND 3). A prefixed path is
never `relative_to` the plain root, so deepagents raises

    ValueError: Path:\\\\?\\C:\\...\\x.txt outside root directory: C:\\...

for an ordinary file — an error report and a lost step (seen 2027-01-01, a brand new project folder
written from two windows, `/~sophie/projects/china-lottery-veto/audio-summary/script_zh.txt`).

`PlainFilesystemBackend` and `PlainShellBackend` are deepagents' backends with `_resolve_path` and
`_to_virtual_path` doing the same check on the path with the prefix removed, so two processes in one folder
no longer get a refusal. Everything else is deepagents' code, untouched.
"""

from __future__ import annotations

import errno
from pathlib import Path

from deepagents.backends import FilesystemBackend, LocalShellBackend

_LONG = "\\\\?\\"            # \\?\C:\...
_LONG_UNC = "\\\\?\\UNC\\"   # \\?\UNC\server\share -> \\server\share
_WINERROR_CANT_RESOLVE = 1921   # a symlink loop on Windows; errno.ELOOP elsewhere


def strip_long(path: str) -> str:
    """The path without Windows' `\\\\?\\` (or `\\\\?\\UNC\\`) prefix; unchanged when it has none."""
    if path.startswith(_LONG_UNC):
        return "\\\\" + path[len(_LONG_UNC):]
    if path.startswith(_LONG):
        return path[len(_LONG):]
    return path


def resolve_plain(path: Path | str) -> Path:
    """`Path.resolve()` with the long-path prefix removed. Only the prefix goes: the filesystem's own
    casing and separators are kept (a resolved path has no `..` left to hide behind the prefix)."""
    return Path(strip_long(str(Path(path).resolve())))


def _is_loop(exc: OSError) -> bool:
    return exc.errno == errno.ELOOP or getattr(exc, "winerror", 0) == _WINERROR_CANT_RESOLVE


class PlainResolve:
    """deepagents' virtual-path resolution, on the path without the long-path prefix.

    A mixin listed before the backend class, so every other method is deepagents' own."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.cwd = Path(strip_long(str(self.cwd)))   # the root itself, should it have come in the long form

    def _resolve_path(self, key: str) -> Path:
        if not self.virtual_mode:     # a host path is used as it is (deepagents' own rule)
            return super()._resolve_path(key)
        vpath = key if key.startswith("/") else "/" + key
        if ".." in vpath or vpath.startswith("~"):
            raise ValueError("Path traversal not allowed")
        full = resolve_plain(self.cwd / vpath.lstrip("/"))
        try:
            full.relative_to(self.cwd)
        except ValueError:
            raise ValueError(f"Path:{full} outside root directory: {self.cwd}") from None
        if full.is_symlink():     # a loop surfaces as OSError(ELOOP / 1921), as deepagents expects
            try:
                full.stat()
            except OSError as e:
                if _is_loop(e):
                    raise
        return full

    def _to_virtual_path(self, path: Path) -> str:
        """deepagents' version (`path.resolve().relative_to(self.cwd)`), without the prefix race."""
        resolve_plain(path).relative_to(self.cwd)
        return "/" + path.relative_to(self.cwd).as_posix()


class PlainFilesystemBackend(PlainResolve, FilesystemBackend):
    """deepagents' FilesystemBackend: SOPHIE_HOME, the skill folders, and the workspace without a shell."""


class PlainShellBackend(PlainResolve, LocalShellBackend):
    """deepagents' LocalShellBackend: the workspace with the shell."""
