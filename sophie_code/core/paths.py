"""Host paths in file-tool calls: a host path inside a known root is rewritten to its virtual path.

File tools (`read_file`, `write_file`, `edit_file`, `delete`, `ls`, `glob`, `grep`) take virtual paths: `/`
is the workspace, `/~sophie/` is SOPHIE_HOME, `/~skills/<label>/` an extra skill folder. The shell
(`execute`) takes host paths, and the prompt's "Shell paths vs. virtual paths" section spells the mapping
out — so a model sometimes hands the host path (`C:\\Users\\…\\sophie-code-cache\\projects\\x\\PROGRESS.md`,
or the same with a leading `/` or through `~`) to `read_file`. deepagents then raises ValueError ("outside
root directory"), costing an error report and a step a weaker model may not recover from.

`HostPathMiddleware` sits in the tool-call chain and fixes the argument before the tool sees it: a host
path under a root becomes its virtual path; a host path under no root is answered with a tool error that
names the folders the session can see, never an exception. A virtual path (`/src/app.py`) is left alone.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Sequence

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

FILE_TOOLS = frozenset({"read_file", "write_file", "edit_file", "delete", "ls", "glob", "grep"})
PATH_ARGS = ("file_path", "path")   # their path arguments (never `pattern`: that is a glob or a regex)
_DRIVE = re.compile(r"^[A-Za-z]:")      # C:\... or C:/...
_SLASH_DRIVE = re.compile(r"^/([A-Za-z]):")   # /C:/Users/...: a host path with a leading slash


def _full(path: Path | str) -> str:
    """The path made absolute (its own casing and separators: never lowercased, so a virtual path built
    from it keeps the names the user sees)."""
    p = Path(path).expanduser()
    try:
        return str(p.resolve())
    except OSError:
        return os.path.abspath(str(p))


def host_path(value: str) -> Path | None:
    """`value` as a host path when it is written as an absolute one — a drive (`C:\\x`, `C:/x`),
    the same with a leading slash (`/C:/x`), a UNC share (`\\\\server\\x`) or `~` — else None,
    which means a virtual path (a relative path is never taken for a host path here)."""
    s = str(value).strip().strip('"')
    if _SLASH_DRIVE.match(s):
        s = s.lstrip("/")
    if s.startswith("~"):
        return Path(s).expanduser() if s == "~" or s[1] in "/\\" else None
    if _DRIVE.match(s) or s.startswith("\\\\"):
        return Path(s)
    return None


def _tail(path: str, root: str) -> list[str] | None:
    """The parts of `path` below `root`, comparing part by part as Windows does (case-insensitively);
    None when `path` is not inside `root`. Taking the parts from `path` keeps its own casing, and never
    slices by a length the two paths need not share."""
    mine, theirs = Path(path).parts, Path(root).parts
    if len(mine) < len(theirs):
        return None
    if [os.path.normcase(p) for p in mine[:len(theirs)]] != [os.path.normcase(p) for p in theirs]:
        return None
    return list(mine[len(theirs):])


def to_virtual(value: str, roots: Sequence[tuple[Path, str]]) -> str | None:
    """The virtual path of a host path inside one of `roots` ((folder, virtual prefix) pairs), else None.
    Matching ignores case on Windows; the virtual path keeps the names the host path was written with."""
    p = host_path(value)
    if p is None:
        return None
    full = _full(p)
    for folder, prefix in roots:
        rest = _tail(full, _full(folder))
        if rest is None:
            continue
        if not rest:
            return prefix
        return prefix.rstrip("/") + "/" + Path(*rest).as_posix()
    return None


def _rewrite(args: dict, roots: Sequence[tuple[Path, str]]) -> tuple[dict, str | None]:
    """(args with virtual paths, the offending value when a host path lies under no root)."""
    out, problem = dict(args), None
    for name in PATH_ARGS:
        value = out.get(name)
        if not isinstance(value, str) or not value.strip() or host_path(value) is None:
            continue
        virtual = to_virtual(value, roots)
        if virtual is not None:
            out[name] = virtual
        elif problem is None:
            problem = value
    return out, problem


def no_root_message(problem: str, roots: Sequence[tuple[Path, str]]) -> str:
    """What the model reads back: the folders it may use, as `<virtual> = <folder>`."""
    allowed = ", ".join(f"{prefix.rstrip('/') or '/'} = {folder}" for folder, prefix in roots)
    return (f"Error: {problem} is a host path outside the folders this session can see. "
            f"Use a virtual path instead ({allowed}). Host paths are for the shell (`execute`) only.")


class HostPathMiddleware(AgentMiddleware):
    """Rewrites a host path handed to a file tool into its virtual path (see the module docstring)."""

    def __init__(self, roots: Sequence[tuple[Path, str]]) -> None:
        super().__init__()
        self.roots = list(roots)

    def _fixed(self, request):
        call = request.tool_call or {}
        if call.get("name") not in FILE_TOOLS:
            return request, None
        args, problem = _rewrite(call.get("args") or {}, self.roots)
        if problem:
            return None, no_root_message(problem, self.roots)
        if args != (call.get("args") or {}):
            return request.override(tool_call={**call, "args": args}), None
        return request, None

    @staticmethod
    def _refusal(request, text: str) -> ToolMessage:
        call = request.tool_call or {}
        return ToolMessage(content=text, tool_call_id=call.get("id", ""), name=call.get("name"), status="error")

    def wrap_tool_call(self, request, handler):
        fixed, refusal = self._fixed(request)
        return self._refusal(request, refusal) if refusal else handler(fixed)

    async def awrap_tool_call(self, request, handler):
        fixed, refusal = self._fixed(request)
        return self._refusal(request, refusal) if refusal else await handler(fixed)
