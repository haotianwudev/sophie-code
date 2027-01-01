"""Is there newer code than what this SOPHIE runs? Git on SOPHIE's own checkout (ui/update.py shows it, launch.py applies it).

Two places can hold newer code: the checkout itself (another agent committed or pulled there) and its upstream on
GitHub. Only commits that touch what she runs count, so a change to the docs alone never asks for a restart.
Standard library only: launch.py uses it before any package is loaded.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MAIN = "main"                    # where /upgrade goes when no branch is named
CODE = ("sophie_code", "pyproject.toml", "uv.lock")  # what makes a restart worth it
STASH = "sophie-upgrade"         # the name of a stash made to get an upgrade through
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


def code_dir() -> Path | None:
    """Where SOPHIE's code is kept: SOPHIE_CODE_DIR (.env), else the checkout she runs from. None when there is no checkout."""
    raw = os.environ.get("SOPHIE_CODE_DIR", "").strip()
    for folder in ([Path(raw).expanduser()] if raw else []) + [REPO]:
        if (folder / ".git").exists() and (folder / "sophie_code").is_dir():
            return folder.resolve()
    return None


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


def uncommitted(repo: Path) -> tuple[list[str], list[str]]:
    """(changed files git follows, files it does not follow yet)."""
    return (git(repo, "-c", "core.quotepath=off", "diff", "--name-only", "HEAD")[1].splitlines(),
            git(repo, "-c", "core.quotepath=off", "ls-files", "--others", "--exclude-standard")[1].splitlines())


def blocking(repo: Path, disk: str, target: str) -> list[str]:
    """Uncommitted files that the code of `target` also changes: git will not write over them."""
    incoming = set(git(repo, "-c", "core.quotepath=off", "diff", "--name-only", disk, target)[1].splitlines())
    changed, untracked = uncommitted(repo)
    return sorted(incoming & {*changed, *untracked})


def set_aside(repo: Path) -> list[str]:
    """The stashes made to get an upgrade through (named STASH), still waiting to be put back."""
    return [ln for ln in git(repo, "stash", "list")[1].splitlines() if STASH in ln]


def status(repo: Path, branch: str = "") -> str:
    """For SOPHIE: the state of her checkout, what blocks an upgrade to `branch`, and what can be done about it. Changes nothing."""
    news = look(running(), repo, branch or MAIN)
    if not news.disk:
        return news.error
    g = f'git -C "{repo}"'
    changed, untracked = uncommitted(repo)
    stashes = git(repo, "stash", "list")[1].splitlines()
    here = git(repo, "log", "-1", "--format=%h %s")[1]
    lines = [f"SOPHIE's code: {repo}", f"branch {news.branch} at {here}",
             "running this commit" if news.disk == running() else f"running an older start: {running()[:9]} (/restart or /upgrade runs what is on disk)"]
    if repo != REPO:
        lines.append(f"note: this SOPHIE runs from {REPO}, and /upgrade works there; SOPHIE_CODE_DIR names another checkout")
    if (repo / ".git").is_dir():
        lines += [f"UNFINISHED {name}: finish or abort it first" for f, name in
                  (("MERGE_HEAD", "merge"), ("rebase-merge", "rebase"), ("rebase-apply", "rebase"), ("CHERRY_PICK_HEAD", "cherry-pick"))
                  if (repo / ".git" / f).exists()]
    if git(repo, "rev-parse", "--verify", "--quiet", "@{upstream}")[0]:
        own = git(repo, "log", "--format=%h %s", "@{upstream}..HEAD")[1].splitlines()
        lines.append(f"commits not on GitHub: {len(own)}" + "".join(f"\n  {c}" for c in own[:10]))
    else:
        lines.append(f"branch {news.branch} follows no branch on GitHub")

    def listed(title: str, files: list[str]) -> str:
        def age(f: str) -> str:
            try:
                return f"{max(0, time.time() - (repo / f).stat().st_mtime) / 60:.0f} min ago"
            except OSError:
                return "deleted"
        return f"{title}: {len(files)}" + "".join(f"\n  {f}  ({age(f)})" for f in files[:20]) + (f"\n  and {len(files) - 20} more" if len(files) > 20 else "")

    lines += [listed("uncommitted changes", changed), listed("files not in git yet", untracked),
              f"stashes: {len(stashes)}" + "".join(f"\n  {s}" for s in stashes[:10])]
    want = branch or MAIN
    if news.error:
        lines.append(f"upgrade to {want}: {news.error}")
    elif not news.problem:
        lines.append(f"upgrade to {want}: " + ("/upgrade works now" if news.ready else "nothing new"))
    else:
        lines.append(f"UPGRADE TO {want} IS BLOCKED: {news.problem}")
        files = blocking(repo, news.disk, news.upstream)
        same = [f for f in files if f in changed and git(repo, "diff", "--quiet", news.upstream, "--", f)[0]]
        names = " ".join(f'"{f}"' for f in files)
        if same:
            lines.append(f"already the same as the new code, so nothing is lost by `{g} checkout -- <file>`: {', '.join(same)}")
        if [f for f in files if f not in same]:
            lines.append(f"""What to do: read the change first (`{g} diff -- {names}`). It can be another agent's unfinished work: a file changed minutes ago
probably is, so then wait or ask. Then ask the user which one, and never throw a change away:
- keep it on a branch: `{g} switch -c wip/<topic>`, `{g} add {names}`, `{g} commit -m "..."`; then /upgrade goes to main without it
- set it aside: `{g} stash push -u -m {STASH} -- {names}`; /upgrade; after the restart `{g} stash pop`""")
        elif not files:
            lines.append(f"""What to do: the two sides have different commits. Read them (`{g} log --oneline --left-right HEAD...{news.upstream[:9]}`), then ask the user:
merge (`{g} merge {news.upstream[:9]}`, and push if they want it), or leave the commits on a branch of their own and /upgrade to main.""")
    return "\n".join(lines)


def last_line(text: str) -> str:
    return next((ln.strip() for ln in reversed(text.splitlines()) if ln.strip()), "no message")[:300]


@dataclass(frozen=True)
class News:
    disk: str = ""                   # the commit on disk
    upstream: str = ""               # the branch's commit on GitHub
    branch: str = ""
    switch: str = ""                 # the branch to change to, when another one was asked for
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


def look(running: str, repo: Path = REPO, want: str = "") -> News:
    """Ask GitHub and the checkout. `want`: the branch to run; "" = the one the checkout is on. Slow (network): call it
    off the UI thread."""
    disk = head(repo)
    if not disk or not running:
        return News(error="SOPHIE does not run from a git checkout, so there is nothing to compare")
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")[1]
    local: tuple[str, ...] = ()
    if disk != running and not git(repo, "diff", "--quiet", running, disk, "--", *CODE)[0]:
        local = commits(repo, running, disk) or ("the checkout moved to another commit",)
    ok, out = git(repo, "fetch", "--quiet")
    error = "" if ok else f"could not ask GitHub: {last_line(out)}"
    if want and want != branch:
        return _switch(repo, disk, branch, want, local, error)
    ok, upstream = git(repo, "rev-parse", "--verify", "--quiet", "@{upstream}")
    if not ok:
        return News(disk, "", branch, local=local, error=error or f"branch {branch} follows no branch on GitHub")
    remote = commits(repo, disk, upstream)
    return News(disk, upstream, branch, "", local, remote, _problem(repo, disk, upstream) if remote else "", error)


def commit_of(repo: Path, ref: str) -> str:
    ok, out = git(repo, "rev-parse", "--verify", "--quiet", ref)
    return out if ok else ""


def _switch(repo: Path, disk: str, branch: str, want: str, local: tuple[str, ...], error: str) -> News:
    """What changing to the branch `want` brings: the one on GitHub, or a local one that is not there."""
    theirs, mine = commit_of(repo, f"refs/remotes/origin/{want}"), commit_of(repo, f"refs/heads/{want}")
    if not theirs and not mine:
        return News(disk, "", branch, error=error or f"no branch {want} on GitHub or on this computer")
    target = theirs or mine
    problem = ""
    if theirs and mine and not git(repo, "merge-base", "--is-ancestor", mine, theirs)[0]:
        target = mine   # commits that are not pushed yet: run them, unless GitHub has others
        if not git(repo, "merge-base", "--is-ancestor", theirs, mine)[0]:
            problem = f"{want} on this computer and on GitHub have different commits; merge them first"
    new = commits(repo, disk, target) or (f"the code of {want}",)
    problem = problem or _in_the_way(repo, disk, target)
    return News(disk, target, branch, want, () if problem else local, new, problem, error)  # asked for a branch: that or nothing


def _problem(repo: Path, disk: str, upstream: str) -> str:
    if git(repo, "rev-list", "--count", f"{upstream}..{disk}")[1] != "0":
        return "the checkout has commits of its own that are not on GitHub; merge them first (git pull)"
    return _in_the_way(repo, disk, upstream)


def _in_the_way(repo: Path, disk: str, upstream: str) -> str:
    if both := blocking(repo, disk, upstream):
        return f"{both[0]}{f' and {len(both) - 1} more' if len(both) > 1 else ''} has uncommitted changes that the new code also changes"
    return ""
