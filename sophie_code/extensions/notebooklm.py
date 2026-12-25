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


# `notebooklm download <kind>` subcommands, matched against an artifact's type name
DOWNLOAD_KINDS = ("audio", "cinematic-video", "video", "data-table", "flashcards", "infographic", "mind-map",
                  "quiz", "report", "slide-deck")
DONE = ("completed", "complete", "ready", "done", "succeeded")


def current_notebook() -> tuple[str, str]:
    """(id, title) of the CLI's active notebook, or ("", "")."""
    ok, out = _run_cli(["status", "--json"], timeout=30)
    try:
        nb = (json.loads(out).get("notebook") or {}) if ok else {}
    except (ValueError, AttributeError):
        nb = {}
    return str(nb.get("id") or ""), str(nb.get("title") or "")


def delete_notebook(notebook_id: str) -> tuple[bool, str]:
    """Delete a NotebookLM notebook (its sources and generated content go with it) and forget it in projects."""
    ok, out = _run_cli(["delete", "-n", notebook_id, "-y"], timeout=60)
    return ok, out


# ---- the kit: plain functions a plugin calls (the CLI's active notebook is never changed by them) ----------

def available() -> bool:
    """True when the notebooklm CLI is installed (signed in or not)."""
    return _cli_path() is not None


def _json(out: str) -> dict:
    """The JSON object the CLI printed (with a partial id it prints a `Matched: ...` line first)."""
    i = out.find("{")
    try:
        data = json.loads(out[i:]) if i >= 0 else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _failed(ok: bool, out: str, data: dict) -> str | None:
    if not ok:
        return out
    if data.get("error"):
        msg = str(data.get("message") or data.get("code") or "error")
        return msg + ("\n" + LOGIN_HINT if "auth" in str(data.get("code", "")).lower() else "")
    return None


def create(title: str) -> tuple[bool, str]:
    """Create a notebook: (True, its full id) or (False, the error)."""
    ok, out = _run_cli(["create", title, "--json"], timeout=60)
    data = _json(out)
    err = _failed(ok, out, data)
    nid = str((data.get("notebook") or {}).get("id") or "")
    return (False, err or f"no notebook id in: {out[:300]}") if err or not nid else (True, nid)


def add_file(notebook_id: str, path: Path | str, title: str = "", wait: int = 600) -> tuple[bool, str]:
    """Upload a file as a source of `notebook_id` and wait until NotebookLM has read it: (True, the source's
    full id) or (False, the error). Check the source list before retrying a failed upload: an upload whose
    answer was lost may still have landed."""
    args = ["source", "add", "-n", notebook_id, str(path), "--json"] + (["--title", title] if title else [])
    ok, out = _run_cli(args, timeout=300)
    data = _json(out)
    err = _failed(ok, out, data)
    sid = str((data.get("source") or {}).get("id") or "")
    if err or not sid:
        return False, err or f"no source id in: {out[:300]}"
    ok, out = _run_cli(["source", "wait", "-n", notebook_id, sid], timeout=wait)
    return (True, sid) if ok else (False, f"source {sid} was added but is not ready: {out}")


def ask(question: str, notebook_id: str, sources: list[str] | tuple = (), new: bool = False,
        timeout: int = 300) -> tuple[bool, str]:
    """A grounded answer from one notebook, from only `sources` when given (source ids). The answer keeps
    NotebookLM's citation marks ([1], [2]). new=True starts a fresh conversation (the notebook's previous one
    is deleted), so earlier questions do not colour the answer."""
    args = ["ask", "-n", notebook_id, "--json"] + [a for s in sources for a in ("-s", s)]
    args += (["--new", "-y"] if new else []) + [question]
    ok, out = _run_cli(args, timeout=timeout)
    data = _json(out)
    err = _failed(ok, out, data)
    if err:
        return False, err
    answer = str(data.get("answer") or "").strip()
    return (True, answer) if answer else (False, f"no answer in: {out[:300]}")


def _kind_of(artifact: dict) -> str | None:
    name = str(artifact.get("type") or artifact.get("type_id") or artifact.get("kind") or "").lower().replace("_", "-")
    return next((k for k in DOWNLOAD_KINDS if k in name), None)


def _done(artifact: dict) -> bool:
    return str(artifact.get("status") or "").lower() in DONE


def make_tools(cwd: Path, settings=None) -> tuple[list, list[str]]:
    """The nlm_* tools. With a project open (`settings.project`), the notebooks used are linked to it and
    generated files are copied into its cache folder (projects/<slug>/notebooklm/<notebook>/<kind>/)."""
    project = getattr(settings, "project", None)
    home = getattr(settings, "home", None)

    def store():
        from sophie_code.projects.store import ProjectStore

        return ProjectStore(home)

    def link(source: str = "") -> tuple[str, str]:
        nid, title = current_notebook() if project else ("", "")
        if project and nid:
            store().link_notebook(project, nid, title, source)
        return nid, title

    def download(nid: str, title: str, kinds: list[str]) -> list[str]:
        """Copy the notebook's generated files of these kinds into the project's cache (or SOPHIE_HOME's
        notebooklm/ folder outside a project); files already there are skipped by the CLI."""
        base = store().notebooklm_dir(project) if project else (Path(home) / "notebooklm" if home else cwd / "notebooklm")
        folder = base / (nid[:8] or "notebook")
        lines = []
        for k in kinds:
            target = folder / k
            target.mkdir(parents=True, exist_ok=True)
            ok, out = _run_cli(["download", k, "--all", str(target), "-n", nid] if nid else ["download", k, "--all", str(target)],
                               timeout=300)
            got = sorted(str(f) for f in target.iterdir() if f.is_file())
            lines.append(f"- {k}: " + (", ".join(Path(g).name for g in got) if got else ("nothing to copy" if ok else f"error: {out[:200]}")))
            if not got and not any(target.iterdir()):
                target.rmdir()  # no empty folders for kinds that had nothing
        return [f"Copied into {folder}:" if lines else "Nothing to copy.", *lines]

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
        if ok:
            link()
        return out if ok else f"error: {out}"

    @tool
    def nlm_create(title: str) -> str:
        """Create a new NotebookLM notebook. Always check `nlm_list` first to avoid duplicates."""
        t = title.strip()
        if not t:
            return "error: title is required"
        ok, out = _run_cli(["create", t], timeout=45)
        if ok:
            link()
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
        if ok:
            link(source=title.strip() or (Path(src).name if len(src) < 300 else src[:60] + "…"))
        return out if ok else f"error: {out}"

    @tool
    def nlm_ask(question: str, notebook_id: str = "", sources: list[str] | None = None) -> str:
        """Ask a grounded question against the active NotebookLM notebook (or pass a full
        `notebook_id` from `nlm_list` to switch first). sources: source ids (from nlm_sources) to answer
        from only those, e.g. one paper of a notebook that holds many."""
        q = question.strip()
        if not q:
            return "error: question is required"
        if notebook_id.strip():
            ok, err = _run_cli(["use", notebook_id.strip()], timeout=30)
            if not ok:
                return f"error selecting notebook: {err}"
        only = [a for s in sources or [] if s.strip() for a in ("-s", s.strip())]
        ok, out = _run_cli(["ask", *only, q], timeout=180)
        if ok:
            link()
        return out if ok else f"error: {out}"

    @tool
    def nlm_artifacts() -> str:
        """List generated artifacts (audio, video, reports, quizzes) in the active notebook with
        their status and ID."""
        ok, out = _run_cli(["artifact", "list", "--json"], timeout=45)
        if not ok:
            return f"error: {out}"
        text = _fmt_json_list(out, "artifacts")
        try:
            data = json.loads(out)
        except ValueError:
            return text
        items = data.get("artifacts", []) if isinstance(data, dict) else data
        kinds = sorted({k for a in items if isinstance(a, dict) and _done(a) and (k := _kind_of(a))})
        if kinds:  # finished files are copied into the cache right away: visible locally, deleted with the project
            nid = str(data.get("notebook_id") or "") if isinstance(data, dict) else ""
            title = str(data.get("notebook_title") or "") if isinstance(data, dict) else ""
            if project and nid:
                store().link_notebook(project, nid, title)
            text += "\n\n" + "\n".join(download(nid, title, kinds))
        return text

    @tool
    def nlm_download(kind: str = "all") -> str:
        """Copy the active notebook's generated files (audio, video, reports, quizzes, slide decks, ...)
        into SOPHIE's cache: the open project's notebooklm/ folder, or SOPHIE_HOME/notebooklm/. kind: one
        of DOWNLOAD_KINDS or "all". nlm_artifacts already does this for finished artifacts."""
        k = kind.strip().lower()
        if k != "all" and k not in DOWNLOAD_KINDS:
            return f"error: kind must be all or one of {', '.join(DOWNLOAD_KINDS)}"
        nid, title = link() if project else current_notebook()
        return "\n".join(download(nid, title, list(DOWNLOAD_KINDS) if k == "all" else [k]))

    @tool
    def nlm_delete(notebook_id: str) -> str:
        """Delete a NotebookLM notebook for good, with its sources and generated content (in the user's
        Google account; cannot be undone). Only when the user asked, e.g. after deleting the project it
        belonged to. Use the full id from nlm_list or the project's linked notebooks."""
        nid = notebook_id.strip()
        if not nid:
            return "error: notebook_id is required"
        ok, out = delete_notebook(nid)
        if not ok:
            return f"error: {out}"
        if home:
            store().unlink_notebook(nid)
        return f"Deleted NotebookLM notebook {nid}. {out}".strip()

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
        if not ok:
            return f"error: {out}"
        link()
        return (f"{out}\nStarted; it runs in NotebookLM. Check with nlm_artifacts: finished files are then copied "
                "into " + ("the project's cache (notebooklm/ folder)" if project else "SOPHIE_HOME/notebooklm/") + ".")

    read_tools = [nlm_status, nlm_list, nlm_sources, nlm_ask, nlm_artifacts, nlm_download]
    write_tools = [nlm_use, nlm_create, nlm_add_source, nlm_generate, nlm_delete]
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
    tools, ask_before = make_tools(ctx.cwd, ctx.settings)
    authed = AUTH_STATE.is_file()
    prompt = (
        "## Google NotebookLM (`notebooklm-py`)\n"
        "- Always call `nlm_list` first to find an existing notebook by title and get its FULL ID "
        "before switching (`nlm_use`) or creating (`nlm_create`).\n"
        "- Ask grounded questions against a notebook's sources with `nlm_ask`.\n"
        "- Never wait synchronously for audio/video generation: `nlm_generate` submits async jobs "
        "and you check progress with `nlm_artifacts`, which copies finished files into SOPHIE's cache "
        "(the open project's notebooklm/ folder; `nlm_download` for more).\n"
        "- Notebooks used while a project is open are linked to it. `nlm_delete` deletes a notebook for good "
        "(asks first): only when the user wants it, e.g. after deleting its project.\n"
        f"- {LOGIN_HINT if not authed else 'If a call fails on auth: ' + LOGIN_HINT}"
    )
    return Plugin(
        name="notebooklm",
        tools=tools,
        ask_before=ask_before,
        prompt=prompt,
        commands=[_command({t.name: t for t in tools})],
        banner=f"notebooklm ({'ready' if authed else 'not signed in: /nlm login'}; /nlm)",
        badge="ready" if authed else "",
        attention="" if authed else "not signed in: /nlm login",
    )
