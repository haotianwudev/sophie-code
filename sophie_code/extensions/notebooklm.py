"""Google NotebookLM built-in plugin (wraps the `notebooklm` CLI from `notebooklm-py`).

Quietly stays off when `notebooklm` is not on PATH. Always runs with `PYTHONUTF8=1` (Windows GBK
safety), uses `--json` for full non-truncated IDs, and never passes `--wait` on slow audio/video
generation jobs.

Mutating tools (`nlm_create`, `nlm_add_source`, `nlm_generate`, `nlm_use`, `nlm_delete`) ask for approval in
ask/plan modes via `Plugin.ask_before`.

Keeping the account tidy: `nlm_purge` (read-only) lists notebooks worth deleting and how many must go to stay under
the cap (SOPHIE_NLM_MAX_NOTEBOOKS, default 80). First the notebooks SOPHIE created: every one she creates is recorded
in `SOPHIE_HOME/notebooklm/created.json`, and those from before the record are the ones linked to a project and a
plugin's working notebooks (`SOPHIE_HOME/<plugin>/notebooklm.json`, e.g. the paper library). Then no sources,
near-duplicate titles, and the least recently modified. At the cap, `create()` and `nlm_create` first delete the
oldest notebooks SOPHIE created (never the user's), and refuse only when none of hers is left to remove.
Deleting one (`forget`) also drops it from projects, plugin records and the created list, so a plugin makes a new one.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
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
NLM_DIR = Path.home() / ".notebooklm"
AUTH_STATE = NLM_DIR / "storage_state.json"  # before notebooklm-py's profiles (still read as a fallback)
# Windows "DLL initialization failed" (0xC0000142): the process could not start at all, nothing to do with sign-in.
DLL_INIT_FAILED = (3221225794, -1073741502)
DLL_HINT = ("notebooklm could not start (Windows 0xC0000142, DLL initialization failed). This is not a sign-in "
            "problem: it usually means the desktop heap ran out (too many windows or processes open) or SOPHIE runs "
            "where no desktop is attached. Close some windows or restart the terminal, then check with nlm_status. "
            "Meanwhile read the PDF with paper_read.")


def auth_state() -> Path | None:
    """The CLI's saved sign-in: ~/.notebooklm/profiles/<profile>/storage_state.json (profile from
    NOTEBOOKLM_PROFILE or config.json's default_profile), or the older ~/.notebooklm/storage_state.json."""
    profile = os.environ.get("NOTEBOOKLM_PROFILE") or ""
    if not profile:
        try:
            profile = json.loads((NLM_DIR / "config.json").read_text(encoding="utf-8")).get("default_profile") or ""
        except (OSError, ValueError, AttributeError):
            profile = ""
    for f in (NLM_DIR / "profiles" / (profile or "default") / "storage_state.json", NLM_DIR / "storage_state.json"):
        if f.is_file():
            return f
    return None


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
    if r.returncode in DLL_INIT_FAILED:
        return False, DLL_HINT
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
    if ok:
        forget(_home(), notebook_id)
    return ok, out


# ---- the kit: plain functions a plugin calls (the CLI's active notebook is never changed by them) ----------

def available() -> bool:
    """True when the notebooklm CLI is installed (signed in or not)."""
    return _cli_path() is not None


def ready() -> tuple[bool, str]:
    """(True, "") when NotebookLM can be used now: the CLI is installed, starts, and is signed in; else
    (False, what to do). Call it before anything that would ask the user to pick or create a notebook."""
    if not available():
        return False, "NotebookLM is not installed (the notebooklm CLI)."
    if auth_state() is None:
        return False, LOGIN_HINT
    ok, out = _run_cli(["status", "--json"], timeout=30)
    return (True, "") if ok else (False, out)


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


MAX_NOTEBOOKS = 80  # the user's cap (NotebookLM's free plan allows 100)
STALE_DAYS = 180    # a notebook not modified for this long is a candidate when the account is near the cap
_STOP = {"the", "a", "an", "of", "and", "for", "in", "to", "on", "with", "its", "your", "guide", "mastering",
         "understanding", "introduction"}


def max_notebooks() -> int:
    """The cap on notebooks in the account (SOPHIE_NLM_MAX_NOTEBOOKS, default MAX_NOTEBOOKS)."""
    try:
        return max(1, int(os.environ.get("SOPHIE_NLM_MAX_NOTEBOOKS") or MAX_NOTEBOOKS))
    except ValueError:
        return MAX_NOTEBOOKS


def notebooks() -> tuple[bool, list[dict] | str]:
    """(True, every notebook as the CLI lists it: id, title, created_at, modified_at, …) or (False, the error)."""
    ok, out = _run_cli(["list", "--json"], timeout=60)
    if not ok:
        return False, out
    data = _json(out)
    items = data.get("notebooks")
    return (True, items) if isinstance(items, list) else (False, f"no notebooks in: {out[:300]}")


def _room() -> str | None:
    """Why a new notebook would pass the cap, or None when there is room (or the count is unknown). At the cap the
    oldest notebooks SOPHIE created herself (created.json) are deleted first to make room; the user's own never."""
    ok, items = notebooks()
    if ok and len(items) >= max_notebooks():
        live = {str(n.get("id")) for n in items}
        try:
            made = json.loads(_created_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            made = {}
        oldest = sorted((v.get("created", ""), k) for k, v in made.items() if k in live and isinstance(v, dict))
        need = len(items) - max_notebooks() + 1
        for _, nid in oldest[:need]:
            if delete_notebook(nid)[0]:
                need -= 1
        if need <= 0:
            return None
    if ok and len(items) >= max_notebooks():
        return (f"NotebookLM has {len(items)} notebooks, at the cap of {max_notebooks()} (SOPHIE_NLM_MAX_NOTEBOOKS). "
                "Reuse an existing notebook, or clean up first: nlm_purge lists what can go, the user picks, "
                "nlm_delete removes them.")
    return None


def source_count(notebook_id: str) -> int | None:
    ok, out = _run_cli(["source", "list", "-n", notebook_id, "--json"], timeout=60)
    items = _json(out).get("sources") if ok else None
    return len(items) if isinstance(items, list) else None


def _home() -> Path:
    from sophie_code.config import resolve_home

    return Path(resolve_home())


def _created_file(home: Path | None = None) -> Path:
    return Path(home or _home()) / "notebooklm" / "created.json"


def record_created(notebook_id: str, title: str, home: Path | None = None) -> None:
    """Note that SOPHIE created this notebook (nlm_purge lists SOPHIE's notebooks first)."""
    from sophie_code.core.files import atomic_write, file_lock

    f = _created_file(home)
    try:
        with file_lock(f):  # another SOPHIE window may record one at the same time
            try:
                data = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
            except (OSError, ValueError):
                data = {}
            data[notebook_id] = {"title": title, "created": datetime.now().isoformat(timespec="seconds")}
            atomic_write(f, json.dumps(data, indent=1, ensure_ascii=False))
    except (OSError, TimeoutError):
        pass


def sophie_created(home: Path | None) -> dict[str, str]:
    """{notebook id: what SOPHIE made it for}: the created record, project links, plugins' working notebooks."""
    out: dict[str, str] = {}
    try:
        for nid in json.loads(_created_file(home).read_text(encoding="utf-8")) if home and _created_file(home).is_file() else {}:
            out[nid] = "created by SOPHIE"
    except (OSError, ValueError):
        pass
    for nid, slug in research_notebooks(home).items():
        out[nid] = f"SOPHIE research, project {slug}; its summary belongs in the wiki"
    for nid, why in in_use(home).items():
        out[nid] = f"SOPHIE's {why} notebook; deleting it means that plugin uploads its sources again when needed"
    return out


def forget(home: Path | None, notebook_id: str) -> None:
    """After a delete: drop the notebook from plugin records (their own `notebooklm.json`: the notebook and its
    sources) and from the created record. Projects are unlinked by the caller (ProjectStore.unlink_notebook)."""
    if not home:
        return
    from sophie_code.core.files import file_lock

    for f in [*Path(home).glob("*/notebooklm.json"), _created_file(home)]:
        with file_lock(f):  # a plugin in another window may be saving its record
            _forget_in(f, notebook_id)


def _forget_in(f: Path, notebook_id: str) -> None:
    from sophie_code.core.files import atomic_write

    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    changed = False
    if f.name == "created.json":
        changed = data.pop(notebook_id, None) is not None
    else:
        nbs = data.get("notebooks") or {}
        for k in [k for k, v in nbs.items() if v == notebook_id]:
            nbs.pop(k); changed = True
        srcs = data.get("sources") or {}
        for k in [k for k, v in srcs.items() if str(v).startswith(notebook_id + "/")]:
            srcs.pop(k); changed = True
    if changed:
        atomic_write(f, json.dumps(data, indent=1, ensure_ascii=False))


def research_notebooks(home: Path | None) -> dict[str, str]:
    """{notebook id: project slug}: SOPHIE's research notebooks, the ones linked to a project."""
    out: dict[str, str] = {}
    for f in sorted(Path(home).glob("projects/*/project.json")) if home else []:
        try:
            for nb in json.loads(f.read_text(encoding="utf-8")).get("notebooks") or []:
                out.setdefault(str(nb.get("id")), f.parent.name)
        except (OSError, ValueError, AttributeError):
            continue
    return out


def in_use(home: Path | None) -> dict[str, str]:
    """{notebook id: why it is kept}: a plugin's working notebooks, recorded in its
    `SOPHIE_HOME/<plugin>/notebooklm.json` ({"notebooks": {name: id}}), e.g. the paper library's."""
    keep: dict[str, str] = {}
    if not home:
        return keep
    home = Path(home)
    for f in sorted(home.glob("*/notebooklm.json")):
        try:
            for name, nid in (json.loads(f.read_text(encoding="utf-8")).get("notebooks") or {}).items():
                keep.setdefault(str(nid), f"{f.parent.name}: {name}")
        except (OSError, ValueError, AttributeError):
            continue
    return keep


def _words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in _STOP and len(w) > 1}


def similar(a: str, b: str) -> bool:
    """Titles about the same thing: most of their words shared (stars, case, filler words ignored)."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return False
    shared = len(wa & wb)
    return shared / len(wa | wb) >= 0.6 or (shared >= 3 and shared / min(len(wa), len(wb)) >= 0.8)


def _days_since(stamp: str) -> int:
    try:
        when = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return 0
    return (datetime.now(timezone.utc) - (when if when.tzinfo else when.replace(tzinfo=timezone.utc))).days


def purge_candidates(home: Path | None, cap: int | None = None, stale_days: int = STALE_DAYS,
              check_sources: bool = True) -> dict:
    """What can go: {"total", "cap", "must_delete", "candidates": [{id, title, modified, sources, reasons}],
    "kept": {id: why}}. Candidates in order: SOPHIE's research notebooks (linked to a project), no sources, an
    older near-duplicate of another notebook, then (only as many as the cap needs, or untouched for stale_days)
    the least recently modified. Deletes nothing."""
    ok, items = notebooks()
    if not ok:
        return {"error": items}
    cap = cap or max_notebooks()
    mine = sophie_created(home)
    counts = {}
    if check_sources:
        with ThreadPoolExecutor(max_workers=8) as pool:
            counts = dict(zip([n["id"] for n in items], pool.map(lambda n: source_count(n["id"]), items)))
    reasons: dict[str, list[str]] = {n["id"]: [] for n in items}
    by_new = sorted(items, key=lambda n: str(n.get("modified_at") or ""), reverse=True)
    for i, n in enumerate(by_new):
        if n["id"] in mine:
            reasons[n["id"]].append(f"made by SOPHIE ({mine[n['id']]})")
        if counts.get(n["id"]) == 0:
            reasons[n["id"]].append("no sources")
        if not (n.get("title") or "").strip() or (n.get("title") or "").strip().lower() == "untitled notebook":
            reasons[n["id"]].append("untitled")
        newer = next((m for m in by_new[:i] if similar(n.get("title") or "", m.get("title") or "")), None)
        if newer:
            reasons[n["id"]].append(f"near-duplicate of the newer “{newer.get('title')}”")
    must = max(0, len(items) - cap)
    flagged = [n for n in by_new if reasons[n["id"]]]
    for n in reversed(by_new):  # oldest first
        if reasons[n["id"]]:
            continue
        days = _days_since(n.get("modified_at") or "")
        if len(flagged) < must or days >= stale_days:
            reasons[n["id"]].append(f"not modified for {days} days")
            flagged.append(n)
    order = {"made by SOPHIE": 0, "no sources": 1, "untitled": 1, "near-duplicate": 2, "not modified": 3}
    rank = lambda n: (min(order[next(k for k in order if r.startswith(k))] for r in reasons[n["id"]]),  # noqa: E731
                      str(n.get("modified_at") or ""))
    cands = [{"id": n["id"], "title": n.get("title") or "(untitled)", "modified": str(n.get("modified_at") or "")[:10],
              "sources": counts.get(n["id"]), "reasons": reasons[n["id"]]} for n in sorted(flagged, key=rank)]
    return {"total": len(items), "cap": cap, "must_delete": must, "candidates": cands}


def purge_text(report: dict) -> str:
    """The report for the model and /nlm purge: totals, then one numbered line per candidate (full ids)."""
    if report.get("error"):
        return f"error: {report['error']}"
    head = (f"NotebookLM: {report['total']} notebooks, cap {report['cap']} (SOPHIE_NLM_MAX_NOTEBOOKS). "
            + (f"**{report['must_delete']} must go** to get under the cap. " if report["must_delete"] else
               f"{report['cap'] - report['total']} left before the cap. ")
            + "Notebooks SOPHIE made come first.")
    if not report["candidates"]:
        return head + "\nNothing redundant found."
    rows = [f"{i:>3}. {c['title']} — {'; '.join(c['reasons'])} · {c['sources'] if c['sources'] is not None else '?'} "
            f"sources · modified {c['modified']} · `{c['id']}`" for i, c in enumerate(report["candidates"], 1)]
    return "\n".join([head, "Candidates (most redundant first):", *rows,
                      "Show these to the user and delete only the ones they pick (nlm_delete takes several ids; "
                      "deleting is permanent, with the notebook's sources and generated content)."])


def create(title: str) -> tuple[bool, str]:
    """Create a notebook: (True, its full id) or (False, the error). Refused at the cap (max_notebooks)."""
    if full := _room():
        return False, full
    ok, out = _run_cli(["create", title, "--json"], timeout=60)
    data = _json(out)
    err = _failed(ok, out, data)
    nid = str((data.get("notebook") or {}).get("id") or "")
    if err or not nid:
        return False, err or f"no notebook id in: {out[:300]}"
    record_created(nid, title)
    return True, nid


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
        ok, nid = create(t)  # refused at the cap; recorded as made by SOPHIE
        if not ok:
            return f"error: {nid}"
        _run_cli(["use", nid], timeout=30)
        link()
        return f"Created notebook “{t}” — `{nid}` (now the active notebook)."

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
    def nlm_purge(stale_days: int = STALE_DAYS) -> str:
        """Find NotebookLM notebooks worth deleting, without deleting any: the ones SOPHIE made first (created
        by her, linked to a project, a plugin's working notebook), then no sources, untitled, an older
        near-duplicate of another notebook's title, and (as many as needed to stay under the cap, or untouched
        for stale_days) the least recently modified. Use it when the user wants to clean up NotebookLM, or when nlm_create says the account is
        at the cap; then show the list and delete only what the user picks, with nlm_delete."""
        return purge_text(purge_candidates(home, stale_days=max(1, int(stale_days))))

    @tool
    def nlm_delete(notebook_id: str) -> str:
        """Delete NotebookLM notebooks for good, with their sources and generated content (in the user's
        Google account; cannot be undone). Only the ones the user asked for, e.g. picked from nlm_purge or
        after deleting the project they belonged to. notebook_id: a full id from nlm_list / nlm_purge, or
        several separated by commas or spaces."""
        ids = [x for x in re.split(r"[\s,]+", notebook_id.strip()) if x]
        if not ids:
            return "error: notebook_id is required"
        lines = []
        for nid in ids:
            ok, out = delete_notebook(nid)
            if ok and home:
                store().unlink_notebook(nid)
            lines.append(f"Deleted {nid}." if ok else f"error deleting {nid}: {out}")
        return "\n".join(lines)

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

    read_tools = [nlm_status, nlm_list, nlm_sources, nlm_ask, nlm_artifacts, nlm_download, nlm_purge]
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
        elif sub == "purge":
            app.info("checking every notebook (sources, titles, dates)…")
            app.markdown(tools["nlm_purge"].invoke({}))
            if hasattr(app, "tell_model"):
                app.tell_model("/nlm purge listed redundant NotebookLM notebooks. Delete only the ones the user "
                               "picks, with nlm_delete (several ids at once).")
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
            app.info("usage: /nlm [status | login | list | purge | sources | artifacts | use <id> | ask <question>]")

    return SlashCommand(
        name="/nlm",
        usage="[status|login|list|purge|sources|artifacts|use <id>|ask <q>]",
        help="Google NotebookLM via notebooklm-py",
        run=run,
        group="Extensions",
    )


def load(ctx: PluginContext) -> Plugin | None:
    """Built-in NotebookLM plugin; returns None quietly if `notebooklm` CLI is not installed."""
    if _cli_path() is None:
        return None
    tools, ask_before = make_tools(ctx.cwd, ctx.settings)
    authed = auth_state() is not None
    prompt = (
        "## Google NotebookLM (`notebooklm-py`)\n"
        "- Always call `nlm_list` first to find an existing notebook by title and get its FULL ID "
        "before switching (`nlm_use`) or creating (`nlm_create`).\n"
        "- Ask grounded questions against a notebook's sources with `nlm_ask`.\n"
        "- Never wait synchronously for audio/video generation: `nlm_generate` submits async jobs "
        "and you check progress with `nlm_artifacts`, which copies finished files into SOPHIE's cache "
        "(the open project's notebooklm/ folder; `nlm_download` for more).\n"
        "- NotebookLM is one-time use (the user's call): for a question, `nlm_create` a temporary notebook, add the "
        "sources, `nlm_ask`, and use the answer in this turn; leave the notebook (at the cap your oldest are cleared). Never save NotebookLM's "
        "answers as pages or files: what holds goes into your own write-up, in your words.\n"
        "- Notebooks used while a project is open are linked to it. `nlm_delete` deletes notebooks for good "
        "(asks first): only when the user wants it.\n"
        f"- The account is kept under {max_notebooks()} notebooks: `nlm_create` refuses at the cap. To clean up, "
        "`nlm_purge` lists candidates (deletes nothing); the user picks, `nlm_delete` removes them.\n"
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
