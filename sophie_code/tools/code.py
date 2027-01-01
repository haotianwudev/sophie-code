"""sophie_code_status: SOPHIE looks at her own checkout (core/update.py), e.g. when an upgrade is blocked. Read-only."""

from __future__ import annotations

from langchain_core.tools import tool

from sophie_code.core import update


@tool
def sophie_code_status(branch: str = "") -> str:
    """The state of your own code (the sophie-code git repository): folder, branch, commits not on GitHub, uncommitted and
    untracked files, stashes, and whether /upgrade to `branch` (default main) can go through; if not, what is in the way
    and the choices. Use it when an upgrade is blocked and before you change your own code. It changes nothing."""
    repo = update.code_dir()
    return update.status(repo, branch.strip()) if repo else "SOPHIE does not run from a git checkout and SOPHIE_CODE_DIR names none (config_set sets it)"


def code_prompt(cwd) -> str:
    """The prompt's section on where her code is; empty without a checkout."""
    repo = update.code_dir()
    if repo is None:
        return ""
    if repo.is_relative_to(cwd):
        inside = repo.relative_to(cwd).as_posix()
        edit = f"with the file tools under `/{'' if inside == '.' else inside + '/'}`"
    else:
        edit = "with `execute` (the file tools only reach the working directory)"
    return f"""## Your own code
Your code is the git repository `{repo}` (`SOPHIE_CODE_DIR` in your .env). `/upgrade [branch]` gets newer code. `sophie_code_status` shows the branch, uncommitted and stashed work, and what blocks an upgrade. If one is blocked, look there and at the diff, say what is in the way, and ask the user what to do; never discard or overwrite a change.
When the user asks you to change your own code: check the status first (other agents work there too), read its `AGENTS.md`, edit {edit}, run its tests, then `/restart` runs it."""
