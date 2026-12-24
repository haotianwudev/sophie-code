"""Google NotebookLM built-in plugin (wraps the `notebooklm` CLI from `notebooklm-py`).

Quietly stays off when `notebooklm` is not on PATH. Always runs with `PYTHONUTF8=1` (Windows GBK
safety), uses `--json` for full non-truncated IDs, and never passes `--wait` on slow audio/video
generation jobs.

Mutating tools (`nlm_create`, `nlm_add_source`, `nlm_generate`, `nlm_use`) ask for approval in
ask/plan modes via `Plugin.ask_before`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from sophie_code.extensions.plugins import Plugin, PluginContext, SlashCommand

DEFAULT_TIMEOUT = 120
# What SOPHIE does when NotebookLM is not signed in: the sign-in is interactive (a browser opens for the
# user), so it goes in a terminal window of its own (tools/terminal.py), never in her shell.
LOGIN_HINT = ("Not signed in to NotebookLM. Sign-in is interactive: call open_terminal(command=\"notebooklm login\") "
              "so a window opens where the user signs in with Google in the browser that appears (then presses "
              "Enter in that window if it asks); ask them to say when done, then check with nlm_status.")
AUTH_STATE = Path.home() / ".notebooklm" / "storage_state.json"


def _cli_path() -> str | None:
    return shutil.which("notebooklm")


def _run_cli(args: list[str], *, timeout: int = DEFAULT_TIMEOUT, cwd: Path | None = None) -> tuple[bool, str]:
    exe = _cli_path()
    if not exe:
        return False, "notebooklm CLI not found on PATH (install notebooklm-py)"
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        r = subprocess.run(
            [exe, *args],
            env=env,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return False, f"notebooklm command timed out after {timeout}s"
    except OSError as exc:
        return False, f"could not run notebooklm: {exc}"
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if r.returncode != 0:
        msg = err or out or f"exit {r.returncode}"
        if any(k in msg.lower() for k in ("auth", "login", "cookie", "storage_state", "unauthorized")):
            msg += "\n" + LOGIN_HINT
        return False, msg
    return True, out or err or "(ok)"


def _fmt_json_list(raw: str, kind: str) -> str:
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    items = data if isinstance(data, list) else data.get(kind, data.get("items", []))
    if not isinstance(items, list):
        return json.dumps(data, indent=2, ensure_ascii=False)[:6000]
    if not items:
        return f"No {kind} found."
    lines = []
    for it in items:
        if not isinstance(it, dict):
            lines.append(f"- {it}")
            continue
        title = it.get("title") or it.get("name") or "(untitled)"
        iid = it.get("id") or it.get("notebook_id") or ""
        status = it.get("status") or ""
        typ = it.get("type_id") or it.get("type") or ""
        extra = " · ".join(x for x in (typ, status) if x)
        lines.append(f"- **{title}**" + (f" ({extra})" if extra else "") + (f" — `{iid}`" if iid else ""))
    return "\n".join(lines)


def make_tools(cwd: Path) -> tuple[list, list[str]]:
    @tool
    def nlm_status() -> str:
        """Show Google NotebookLM authentication status and the currently active notebook."""
        ok, out = _run_cli(["status"], timeout=30)
        return out if ok else f"error: {out}"

    @tool
    def nlm_list() -> str:
        """List all NotebookLM notebooks with their FULL (non-truncated) IDs. Always call this
        first before creating a new notebook or switching notebooks."""
        ok, out = _run_cli(["list", "--json"], timeout=45)
        return _fmt_json_list(out, "notebooks") if ok else f"error: {out}"

    @tool
    def nlm_use(notebook_id: str) -> str:
        """Switch the active NotebookLM notebook using its FULL ID from `nlm_list`."""
        nid = notebook_id.strip()
        if not nid:
            return "error: notebook_id is required"
        ok, out = _run_cli(["use", nid], timeout=30)
        return out if ok else f"error: {out}"

    @tool
    def nlm_create(title: str) -> str:
        """Create a new NotebookLM notebook. Always check `nlm_list` first to avoid duplicates."""
        t = title.strip()
        if not t:
            return "error: title is required"
        ok, out = _run_cli(["create", t], timeout=45)
        return out if ok else f"error: {out}"

    @tool
    def nlm_sources() -> str:
        """List sources in the currently active NotebookLM notebook."""
        ok, out = _run_cli(["source", "list", "--json"], timeout=45)
        return _fmt_json_list(out, "sources") if ok else f"error: {out}"

    @tool
    def nlm_add_source(source: str, title: str = "") -> str:
        """Add a source (URL, YouTube link, local file path, or inline text) to the active
        NotebookLM notebook."""
        src = source.strip()
        if not src:
            return "error: source is required"
        args = ["source", "add", src]
        if title.strip():
            args += ["--title", title.strip()]
        ok, out = _run_cli(args, timeout=180, cwd=cwd)
        return out if ok else f"error: {out}"

    @tool
    def nlm_ask(question: str, notebook_id: str = "") -> str:
        """Ask a grounded question against the active NotebookLM notebook (or pass a full
        `notebook_id` from `nlm_list` to switch first)."""
        q = question.strip()
        if not q:
            return "error: question is required"
        if notebook_id.strip():
            ok, err = _run_cli(["use", notebook_id.strip()], timeout=30)
            if not ok:
                return f"error selecting notebook: {err}"
        ok, out = _run_cli(["ask", q], timeout=180)
        return out if ok else f"error: {out}"

    @tool
    def nlm_artifacts() -> str:
        """List generated artifacts (audio, video, reports, quizzes) in the active notebook with
        their status and ID."""
        ok, out = _run_cli(["artifact", "list", "--json"], timeout=45)
        return _fmt_json_list(out, "artifacts") if ok else f"error: {out}"

    @tool
    def nlm_generate(
        kind: str,
        prompt: str = "",
        format: str = "",
        length: str = "",
        style: str = "",
    ) -> str:
        """Submit a NotebookLM generation job WITHOUT waiting (poll with `nlm_artifacts`).
        kind: audio | video | quiz | flashcards | study-guide | report."""
        k = kind.strip().lower()
        allowed = ("audio", "video", "quiz", "flashcards", "study-guide", "report")
        if k not in allowed:
            return f"error: kind must be one of {', '.join(allowed)}"
        args = ["generate", k]
        if prompt.strip():
            args.append(prompt.strip())
        if format.strip():
            args += ["--format", format.strip()]
        if length.strip():
            args += ["--length", length.strip()]
        if style.strip():
            args += ["--style", style.strip()]
        if k in ("audio", "video"):
            args.append("--no-wait")
        ok, out = _run_cli(args, timeout=90)
        return out if ok else f"error: {out}"

    read_tools = [nlm_status, nlm_list, nlm_sources, nlm_ask, nlm_artifacts]
    write_tools = [nlm_use, nlm_create, nlm_add_source, nlm_generate]
    return [*read_tools, *write_tools], [t.name for t in write_tools]


def _command(tools: dict[str, Any]) -> SlashCommand:
    def run(app, arg: str):
        sub, _, rest = arg.strip().partition(" ")
        sub = sub.lower()
        rest = rest.strip()
        if sub in ("", "status"):
            app.markdown(tools["nlm_status"].invoke({}))
        elif sub == "list":
            app.markdown(tools["nlm_list"].invoke({}))
        elif sub == "sources":
            app.markdown(tools["nlm_sources"].invoke({}))
        elif sub == "artifacts":
            app.markdown(tools["nlm_artifacts"].invoke({}))
        elif sub == "ask" and rest:
            app.markdown(tools["nlm_ask"].invoke({"question": rest}))
        elif sub == "use" and rest:
            app.info(tools["nlm_use"].invoke({"notebook_id": rest}))
        elif sub == "login":
            from sophie_code.tools.terminal import open_window

            try:
                where = open_window("notebooklm login", app.agent.cwd)
            except OSError as exc:
                app.info(f"could not open a terminal ({exc}); run `notebooklm login` yourself", "error")
                return
            app.info(f"opened {where} running `notebooklm login`: sign in with Google in the browser that "
                     "opens, then come back (`/nlm status` checks it)")
            if hasattr(app, "tell_model"):
                app.tell_model("/nlm login: the user opened `notebooklm login` in its own window to sign in to "
                               "NotebookLM. When they say it is done, check with nlm_status.")
        else:
            app.info("usage: /nlm [status | login | list | sources | artifacts | use <id> | ask <question>]")

    return SlashCommand(
        name="/nlm",
        usage="[status|login|list|sources|artifacts|use <id>|ask <q>]",
        help="Google NotebookLM via notebooklm-py",
        run=run,
        group="Extensions",
    )


def load(ctx: PluginContext) -> Plugin | None:
    """Built-in NotebookLM plugin; returns None quietly if `notebooklm` CLI is not installed."""
    if _cli_path() is None:
        return None
    tools, ask_before = make_tools(ctx.cwd)
    authed = AUTH_STATE.is_file()
    prompt = (
        "## Google NotebookLM (`notebooklm-py`)\n"
        "- Always call `nlm_list` first to find an existing notebook by title and get its FULL ID "
        "before switching (`nlm_use`) or creating (`nlm_create`).\n"
        "- Ask grounded questions against a notebook's sources with `nlm_ask`.\n"
        "- Never wait synchronously for audio/video generation: `nlm_generate` submits async jobs "
        "and you check progress with `nlm_artifacts`.\n"
        f"- {LOGIN_HINT if not authed else 'If a call fails on auth: ' + LOGIN_HINT}"
    )
    return Plugin(
        name="notebooklm",
        tools=tools,
        ask_before=ask_before,
        prompt=prompt,
        commands=[_command({t.name: t for t in tools})],
        banner=f"notebooklm ({'ready' if authed else 'not signed in: /nlm login'}; /nlm)",
    )
