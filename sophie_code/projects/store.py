"""ProjectStore: projects on disk under SOPHIE_HOME/projects. Writes are locked and atomic."""

from __future__ import annotations

import json
import re
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

RESERVED = {"list", "off", "close", "leave", "stop", "viewer", "view", "resume", "save", "status", "new", "bundle",
            "archive", "unarchive", "delete", "all", "check", "tools"}
SLUG_RE = re.compile(r"[^a-z0-9]+")
STATES = ("active", "paper", "closed")   # being worked on | rules frozen and followed forward | finished
VALID_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
# "## 2026-12-24 07:52 — summary"; hand edits with "-" or "–", or a date without a time, count too.
ENTRY_RE = re.compile(r"^## (\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2})?) +[—–-] +(.*)$", re.M)
MAX_THREADS = 200
LAST_STEP = 10  # projects/steps.py STEPS
STEPS_VERSION = 2  # 2: ten steps, a second opinion at 8 (2026-12-29); 1: nine steps, AI at 8 and freeze at 9
_LOCK = threading.Lock()


class ProjectError(ValueError):
    pass


def slugify(name: str) -> str:
    slug = SLUG_RE.sub("-", name.strip().lower()).strip("-")[:48]
    if not slug:
        raise ProjectError("a project name needs letters or digits")
    if slug in RESERVED:
        raise ProjectError(f"{slug!r} is a /project subcommand; pick another name")
    return slug


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def renumber(data: dict) -> dict:
    """A project saved with the nine steps (no `steps_version`): steps 8 and 9 became 9 and 10 when the second opinion became step 8."""
    if data.get("steps_version", 1) >= STEPS_VERSION:
        return data
    move = lambda n: n + 1 if n >= 8 else n  # noqa: E731
    step = data.get("step", 0)
    return {**data, "step": move(step) if isinstance(step, int) else step, "steps_version": STEPS_VERSION,
            "reached": {str(move(int(k))) if str(k).isdigit() else k: v for k, v in (data.get("reached") or {}).items()}}


@dataclass
class Project:
    slug: str
    name: str
    folder: str = ""                 # the workspace SOPHIE opens in for this project
    description: str = ""
    skills: list[str] = field(default_factory=list)       # default skills, by name, read on start
    threads: list[dict] = field(default_factory=list)     # {"id", "started", "last"}, newest last
    archived: bool = False                                 # hidden from /project list (list all shows it)
    # NotebookLM notebooks used while the project was open: {"id", "title", "linked", "sources": [{"title",
    # "added"}]} (extensions/notebooklm.py records them; deleting the project offers to delete them)
    notebooks: list[dict] = field(default_factory=list)
    created: str = field(default_factory=now)
    updated: str = field(default_factory=now)
    # A research project's area ("options", "factors", ...): the viewer tab with the same `kind` shows its results its
    # own way, and lists group by it. "" is an ordinary project.
    kind: str = ""
    state: str = "active"            # STATES
    outcome: str = ""                # one line: what came out of it so far
    monitors: list[str] = field(default_factory=list)     # its strategies on the Monitor tab, by card id
    step: int = 0                    # where the research is, 1..10 (projects/steps.py); 0: not held to the steps
    steps_version: int = STEPS_VERSION  # how `step` and `reached` are numbered; older files are renumbered when read
    study: int = 1                   # which study of the project the steps are at; each has its own step-results page (steps.next_study)
    reached: dict = field(default_factory=dict)           # {"5": when that step was reached}; starts over with step 1
    # every study but the one in focus (`study`, `step`, `reached`), as it was left: {"1": {"step", "reached", "outcome", "left"}}.
    # Studies run side by side: project_update(study=n) brings one into focus, step=1 starts a new one (steps.studies_section)
    other_studies: dict = field(default_factory=dict)
    bars: dict = field(default_factory=dict)              # {wiki path of a stop-or-go page: {"at", "sha"}}: its rule, as saved before the result
    tools: list[str] = field(default_factory=list)        # plugins for other areas whose tools it loads too; "all" (plugins.fit)
    views: list[str] = field(default_factory=list)        # optional parts of its area's tab this project uses


@dataclass
class ProgressEntry:
    when: str
    summary: str
    body: str


class ProjectStore:
    def __init__(self, home: Path):
        self.root = Path(home) / "projects"

    @contextmanager
    def _lock(self):
        """This process's lock plus one shared by every SOPHIE window (on the projects folder): two windows
        stamping the same project.json or PROGRESS.md never lose each other's change."""
        from sophie_code.core.files import file_lock

        with _LOCK, file_lock(self.root):
            yield

    # ---- paths -----------------------------------------------------------------------------
    def dir(self, slug: str) -> Path:
        """The project's folder. Only a valid slug: a name from the browser or the model can never
        point outside SOPHIE_HOME/projects (`../x` is refused, not looked up)."""
        if not isinstance(slug, str) or not VALID_SLUG.match(slug):
            raise ProjectError(f"not a project name: {slug!r}")
        return self.root / slug

    def skills_dir(self, slug: str) -> Path:
        return self.dir(slug) / "skills"

    def progress_file(self, slug: str) -> Path:
        return self.dir(slug) / "PROGRESS.md"

    # ---- projects --------------------------------------------------------------------------
    def list(self) -> list[Project]:
        if not self.root.is_dir():
            return []
        out = [p for p in (self._read(d.name) for d in self.root.iterdir()
                           if d.is_dir() and VALID_SLUG.match(d.name)) if p]
        return sorted(out, key=lambda p: p.updated, reverse=True)

    def get(self, slug: str) -> Project | None:
        return self._read(slug) if slug else None

    def find(self, name: str) -> Project | None:
        """By slug or display name, case-insensitive."""
        try:
            hit = self.get(slugify(name))
        except ProjectError:
            hit = None
        return hit or next((p for p in self.list() if p.name.lower() == name.strip().lower()), None)

    def create(self, name: str, folder: Path | str = "", description: str = "") -> Project:
        slug = slugify(name)
        if slug.isdigit():
            raise ProjectError(f"{slug!r} would read as a number in /project's list; add a letter")
        with self._lock():
            if self._read(slug):
                raise ProjectError(f"project {slug!r} already exists")
            p = Project(slug=slug, name=name.strip(), folder=str(Path(folder).resolve()) if folder else "",
                        description=description.strip())
            self.skills_dir(slug).mkdir(parents=True, exist_ok=True)
            self.progress_file(slug).write_text(
                f"# {p.name} — progress\n\nNewest last. Each entry: what was done, decisions, what is next.\n",
                encoding="utf-8")
            self._write(p)
        return p

    def update(self, slug: str, **changes) -> Project:
        with self._lock():
            return self._update_locked(slug, **changes)

    def _update_locked(self, slug: str, **changes) -> Project:
        p = self._read(slug)
        if p is None:
            raise ProjectError(f"no project {slug!r}")
        if changes.get("state") not in (None, *STATES):
            raise ProjectError(f"state is one of {', '.join(STATES)}")
        if changes.get("kind") and not VALID_SLUG.match(changes["kind"]):
            raise ProjectError("kind is an area's name in lowercase, e.g. options")
        fresh = False  # a study that starts now: its times start over
        if (to := changes.get("study")) not in (None, p.study):  # another study into focus: park this one as it is, pick that one up
            kept = dict(p.other_studies)
            kept[str(p.study)] = {"step": p.step, "reached": p.reached, "outcome": p.outcome, "left": now()}
            back = kept.pop(str(to), None)
            fresh = back is None
            p.other_studies, p.step, p.reached = kept, (back or {}).get("step", 0), (back or {}).get("reached", {})
        elif changes.get("step") == 1 and p.step != 1:
            fresh = True  # step 1 again in the same study (a project that had no studies yet)
        if (step := changes.get("step")) is not None:
            if type(step) is not int or not 0 <= step <= LAST_STEP:
                raise ProjectError(f"step is 1 to {LAST_STEP} (0: not held to the steps)")
            p.reached = {"1": now()} if step == 1 and fresh else {**(p.reached or ({"1": now()} if step else {})), **({str(step): now()} if step and str(step) not in p.reached else {})}
        if changes.get("monitors"):
            changes["monitors"] = list(dict.fromkeys(m.strip() for m in changes["monitors"] if m.strip()))
        for k, v in changes.items():
            if v is not None:
                setattr(p, k, v)
        p.updated = now()
        self._write(p)
        return p

    def delete(self, slug: str) -> Path:
        """Move the project's folder to projects/.trash/<slug>-<time> (recoverable; delete that folder
        to free the space). Its quant runs stay in the run store."""
        import shutil
        from datetime import datetime as _dt

        with self._lock():
            src = self.dir(slug)
            if not (src / "project.json").is_file():
                raise ProjectError(f"no project {slug!r}")
            dest = self.root / ".trash" / f"{slug}-{_dt.now():%Y%m%d-%H%M%S}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
        return dest

    def notebooklm_dir(self, slug: str) -> Path:
        """Where NotebookLM's generated files for this project are copied (audio, reports, quizzes ...)."""
        return self.dir(slug) / "notebooklm"

    def link_notebook(self, slug: str, notebook_id: str, title: str = "", source: str = "") -> None:
        """Record that this project used NotebookLM notebook `notebook_id` (and, with `source`, what was
        added to it). Quietly does nothing for an unknown project or an empty id."""
        if not notebook_id:
            return
        with self._lock():
            p = self._read(slug)
            if p is None:
                return
            nb = next((n for n in p.notebooks if n.get("id") == notebook_id), None)
            if nb is None:
                nb = {"id": notebook_id, "title": title, "linked": now(), "sources": []}
                p.notebooks.append(nb)
            if title:
                nb["title"] = title
            if source:
                nb.setdefault("sources", []).append({"title": source, "added": now()})
            self._update_locked(slug, notebooks=p.notebooks)

    def unlink_notebook(self, notebook_id: str) -> list[str]:
        """Forget a deleted notebook in every project; the slugs it was linked to."""
        hit = []
        with self._lock():
            for p in self.list():
                if any(n.get("id") == notebook_id for n in p.notebooks):
                    self._update_locked(p.slug, notebooks=[n for n in p.notebooks if n.get("id") != notebook_id])
                    hit.append(p.slug)
        return hit

    def touch_thread(self, slug: str, thread_id: str) -> None:
        """Record that a conversation of this project had a turn now."""
        with self._lock():
            p = self._read(slug)
            if p is None:
                return
            stamp = now()
            hit = next((t for t in p.threads if t["id"] == thread_id), None)
            if hit:
                hit["last"] = stamp
                p.threads.remove(hit)
                p.threads.append(hit)
            else:
                p.threads.append({"id": thread_id, "started": stamp, "last": stamp})
            p.threads = p.threads[-MAX_THREADS:]
            p.updated = stamp
            self._write(p)

    # ---- progress --------------------------------------------------------------------------
    @staticmethod
    def auto_mark(thread_id: str) -> str:
        return f"_thread {thread_id} · auto-saved_" if thread_id else "_auto-saved_"

    def is_auto(self, entry: ProgressEntry, thread_id: str) -> bool:
        """An auto-saved entry of this conversation (projects/autosave.py)."""
        return entry.body.rstrip().endswith(self.auto_mark(thread_id))

    def add_progress(self, slug: str, summary: str, done: list[str] | None = None, next_steps: list[str] | None = None,
                     notes: str = "", thread_id: str = "", auto: bool = False) -> ProgressEntry:
        """Append an entry. auto=True marks it auto-saved, and replaces the latest entry instead
        when that is this conversation's previous auto entry (one auto entry per conversation)."""
        if not summary.strip():
            raise ProjectError("summary is required: one line on where the work stands")
        when = datetime.now().strftime("%Y-%m-%d %H:%M")
        parts = []
        if done:
            parts.append("**Done**\n" + "\n".join(f"- {d.strip()}" for d in done if d.strip()))
        if next_steps:
            parts.append("**Next**\n" + "\n".join(f"- {n.strip()}" for n in next_steps if n.strip()))
        if notes.strip():
            parts.append("**Notes**\n" + notes.strip())
        if auto:
            parts.append(self.auto_mark(thread_id))
        elif thread_id:
            parts.append(f"_thread {thread_id}_")
        body = "\n\n".join(parts)
        text = f"\n## {when} — {' '.join(summary.split())}\n\n{body}\n"
        with self._lock():  # append (or replace) and stamp `updated` under one lock
            if self._read(slug) is None:
                raise ProjectError(f"no project {slug!r}")
            f = self.progress_file(slug)
            old = f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""
            heads = list(ENTRY_RE.finditer(old))
            if auto and heads and old[heads[-1].end():].rstrip().endswith(self.auto_mark(thread_id)):
                from sophie_code.tools.config import _atomic_write

                _atomic_write(f, old[:heads[-1].start()].rstrip("\n") + "\n" + text)
            else:
                with f.open("a", encoding="utf-8") as fh:
                    fh.write(text)
            self._update_locked(slug)
        return ProgressEntry(when, summary.strip(), body)

    def progress(self, slug: str) -> list[ProgressEntry]:
        f = self.progress_file(slug)
        if not f.is_file():
            return []
        text = f.read_text(encoding="utf-8", errors="replace")
        heads = list(ENTRY_RE.finditer(text))
        out = []
        for i, m in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            out.append(ProgressEntry(m.group(1), m.group(2).strip(), text[m.end():end].strip()))
        return out

    # ---- io ----------------------------------------------------------------------------------
    def _read(self, slug: str) -> Project | None:
        if not isinstance(slug, str) or not VALID_SLUG.match(slug):
            return None
        f = self.dir(slug) / "project.json"
        if not f.is_file():
            return None
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        known = set(Project.__dataclass_fields__)
        return Project(**{k: v for k, v in renumber(data).items() if k in known})

    def _write(self, p: Project) -> None:
        from sophie_code.tools.config import _atomic_write

        self.dir(p.slug).mkdir(parents=True, exist_ok=True)
        _atomic_write(self.dir(p.slug) / "project.json", json.dumps(asdict(p), indent=2, ensure_ascii=False) + "\n")
