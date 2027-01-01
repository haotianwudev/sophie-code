"""Is there newer code than what this SOPHIE runs? Git on SOPHIE's own checkout (ui/update.py shows it, launch.py applies it).

Two places can hold newer code: the checkout itself (another agent committed or pulled there) and its upstream on
GitHub. Only commits that touch what she runs count, so a change to the docs alone never asks for a restart.
Standard library only: launch.py uses it before any package is loaded.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CODE = ("sophie_code", "pyproject.toml", "uv.lock")  # what makes a restart worth it
_running: str | None = None


def run(cmd: list[str], cwd: Path, timeout: float = 60) -> tuple[bool, str]:
    """(worked, output); never raises and never asks for a password."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return r.returncode == 0, (r.stdout if r.returncode == 0 else r.stderr or r.stdout).strip()


def git(repo: Path, *args: str, timeout: float = 60) -> tuple[bool, str]:
    return run(["git", *args], repo, timeout)


def head(repo: Path = REPO) -> str:
    """The commit on disk, or "" when SOPHIE does not run from a git checkout of her own."""
    if not (repo / ".git").exists():
        return ""
    ok, out = git(repo, "rev-parse", "HEAD")
    return out if ok else ""


def running() -> str:
    """The commit this process started from (launch.py asks first, before the code is loaded)."""
    global _running
    if _running is None:
        _running = head()
    return _running


def commits(repo: Path, old: str, new: str) -> tuple[str, ...]:
    """Subjects of the commits from `old` to `new` that change what SOPHIE runs, newest first."""
    ok, out = git(repo, "log", "--no-merges", "--format=%s", f"{old}..{new}", "--", *CODE)
    return tuple(out.splitlines()) if ok else ()


def last_line(text: str) -> str:
    return next((ln.strip() for ln in reversed(text.splitlines()) if ln.strip()), "no message")[:300]


@dataclass(frozen=True)
class News:
    disk: str = ""                   # the commit on disk
    upstream: str = ""               # the branch's commit on GitHub
    branch: str = ""
    local: tuple[str, ...] = ()      # on disk, not running yet
    remote: tuple[str, ...] = ()     # on GitHub, not on disk yet
    problem: str = ""                # why `remote` cannot be pulled by itself
    error: str = ""                  # GitHub could not be asked

    @property
    def pull(self) -> bool:
        return bool(self.remote) and not self.problem

    @property
    def ready(self) -> bool:
        return bool(self.local) or self.pull

    @property
    def target(self) -> str:
        """The commit an update would end at."""
        return self.upstream if self.pull else self.disk


def look(running: str, repo: Path = REPO) -> News:
    """Ask GitHub and the checkout. Slow (network): call it off the UI thread."""
    disk = head(repo)
    if not disk or not running:
        return News(error="SOPHIE does not run from a git checkout, so there is nothing to compare")
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")[1]
    local: tuple[str, ...] = ()
    if disk != running and not git(repo, "diff", "--quiet", running, disk, "--", *CODE)[0]:
        local = commits(repo, running, disk) or ("the checkout moved to another commit",)
    ok, out = git(repo, "fetch", "--quiet")
    error = "" if ok else f"could not ask GitHub: {last_line(out)}"
    ok, upstream = git(repo, "rev-parse", "--verify", "--quiet", "@{upstream}")
    if not ok:
        return News(disk, "", branch, local, error=error or f"branch {branch} follows no branch on GitHub")
    remote = commits(repo, disk, upstream)
    return News(disk, upstream, branch, local, remote, _problem(repo, disk, upstream) if remote else "", error)


def _problem(repo: Path, disk: str, upstream: str) -> str:
    if git(repo, "rev-list", "--count", f"{upstream}..{disk}")[1] != "0":
        return "the checkout has commits of its own that are not on GitHub; merge them first (git pull)"
    incoming = set(git(repo, "diff", "--name-only", disk, upstream)[1].splitlines())
    mine = set(git(repo, "diff", "--name-only", "HEAD")[1].splitlines())
    mine |= set(git(repo, "ls-files", "--others", "--exclude-standard")[1].splitlines())
    if both := sorted(incoming & mine):
        return f"{both[0]}{f' and {len(both) - 1} more' if len(both) > 1 else ''} has uncommitted changes that the new code also changes"
    return ""
