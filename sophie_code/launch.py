"""`python -m sophie_code`: keeps SOPHIE's window open while she restarts on new code.

Python and Windows cannot replace code and packages that are in use, so an interactive SOPHIE runs as the child of this
small process. To restart (/upgrade, /restart, SOPHIE_UPDATE=auto) the child writes what to come back to into the request
file and exits by itself. This process then pulls, syncs the packages, checks that the new code starts, and runs
a new child in the same terminal, which reads the file and carries on (ui/update.py). No process is ever killed.

Only the standard library is imported here (test_update.py checks it): a loaded package file could not be replaced.
One-shot runs and the other commands (`-n`, `send`, `research`, …) go straight to cli.py.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from sophie_code.core import update
from sophie_code.core.files import file_lock

ENV = "SOPHIE_RESTART_FILE"
ONE_SHOT = ("-n", "--non-interactive", "--check", "--version", "-h", "--help")
request_file: Path | None = None  # in the child: where to ask for a restart; None = started without this launcher


def main(argv: list[str]) -> int:
    global request_file
    path = os.environ.pop(ENV, None)  # popped: a SOPHIE started from her shell is a window of its own
    if path:
        request_file = Path(path)
        update.running()  # before the code is loaded
    elif interactive(argv):
        return supervise(argv)
    from sophie_code.cli import main as cli_main

    return cli_main(argv)


def interactive(argv: list[str]) -> bool:
    if argv[:1] in (["send"], ["research"], ["jobs"]) or any(a.split("=")[0] in ONE_SHOT or a.startswith("-n") for a in argv):
        return False
    return sys.stdin is not None and sys.stdin.isatty()


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def ask(state: dict) -> None:
    """In the child, just before it exits: restart me, and give `state` to the next one."""
    request_file.write_text(json.dumps({**state, "restart": True}), encoding="utf-8")


def came_back() -> dict:
    """In the child, at startup: what the SOPHIE before it left, with what the update did. {} on a normal start."""
    state = _load(request_file) if request_file is not None else {}
    if state:
        request_file.write_text("", encoding="utf-8")
    return state


def supervise(argv: list[str], child: list[str] | None = None) -> int:
    child = child or [sys.executable, "-m", "sophie_code"]
    fd, name = tempfile.mkstemp(prefix="sophie-restart-", suffix=".json")
    os.close(fd)
    path = Path(name)
    signal.signal(signal.SIGINT, lambda *_: None)  # Ctrl+C is the child's; not SIG_IGN, which it would inherit
    try:
        while True:
            proc = subprocess.Popen([*child, *argv], env={**os.environ, ENV: name})
            signal.signal(signal.SIGTERM, lambda *_: proc.terminate())
            code = proc.wait()
            state = _load(path)
            if not state.pop("restart", False):
                return code
            if state.get("update"):
                print("SOPHIE: getting the new code…", flush=True)
                try:
                    with file_lock(update.REPO / ".git", timeout=600):  # several windows update one at a time
                        state |= prepare(state)
                except Exception as exc:  # noqa: BLE001 - whatever happens, SOPHIE comes back
                    state["problems"] = [f"the update stopped: {type(exc).__name__}: {exc}"]
                    state["skip"] = state.get("target", "")
            print("SOPHIE: starting again…", flush=True)
            path.write_text(json.dumps(state), encoding="utf-8")
    finally:
        path.unlink(missing_ok=True)


def sync(repo: Path) -> tuple[bool, str]:
    uv = os.environ.get("UV") or shutil.which("uv") or "uv"
    return update.run([uv, "sync", "--project", str(repo), "--all-extras", "--quiet"], repo, timeout=1800)


def check(repo: Path) -> tuple[bool, str]:
    """Does the code on disk load? In a new process, as the next SOPHIE will."""
    return update.run([sys.executable, "-P", "-c", "import sophie_code.cli, sophie_code.ui.app"], repo, timeout=180)


def change_branch(name: str, repo: Path) -> tuple[bool, str]:
    """To the branch, at its newest commit on GitHub when it is there. Git refuses when uncommitted work is in the way."""
    on_github = bool(update.commit_of(repo, f"refs/remotes/origin/{name}"))
    new = on_github and not update.commit_of(repo, f"refs/heads/{name}")
    ok, out = update.git(repo, "switch", "--quiet", *(("-c", name, "--track", f"origin/{name}") if new else (name,)))
    if ok and on_github:
        ok, out = update.git(repo, "merge", "--ff-only", "--quiet", f"refs/remotes/origin/{name}")
    return ok, out


def prepare(state: dict, repo: Path = update.REPO) -> dict:
    """Pull, sync, check; back to the old commit when the pulled code does not load. What happened, for the next child."""
    problems, skip, old = [], "", update.head(repo)
    was_on = update.git(repo, "rev-parse", "--abbrev-ref", "HEAD")[1]
    switch = state.get("switch") or ""
    if state.get("pull"):
        ok, out = change_branch(switch, repo) if switch else update.git(repo, "pull", "--ff-only", "--quiet", timeout=300)
        if not ok:
            problems.append(f"could not get the new code: {update.last_line(out)}")
            skip = state.get("target", "")
    new = update.head(repo)
    synced, out = sync(repo)
    if not synced:
        problems.append("some packages were not updated, often because another SOPHIE window or a job is using them; "
                        f"/upgrade tries again ({update.last_line(out)})")
    ok, out = check(repo)
    if not ok:
        skip = new
        problems.append(f"the new code does not start: {update.last_line(out)}")
        # --keep: uncommitted work in the checkout stays, or git refuses
        if switch:
            back = ("switch", "--quiet", *((was_on,) if was_on != "HEAD" else ("--detach", old)))
        else:
            back = ("reset", "--keep", old)
        if new != old and update.head(repo) == new and update.git(repo, *back)[0]:
            synced = sync(repo)[0]
            problems.append("went back to the code from before")
    for stash in update.set_aside(repo):
        problems.append(f"changes are still set aside from an upgrade ({stash}); `git -C \"{repo}\" stash pop` puts them back")
    return {"problems": problems, "skip": skip, "unsynced": not synced,
            "commits": list(update.commits(repo, state.get("running") or old, "HEAD"))}
