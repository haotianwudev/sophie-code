"""SOPHIE's proposals to improve herself, kept and shown like error reports: one text file each, opened for the user.

When her own tools, engines, data or instructions hold her back (a workaround, a proxy for something they cannot
do, a missing feature, a reply that misled her), she finishes the task as well as she can and proposes the fix with
`sophie_propose`. The user reads it, and a developer (or SOPHIE, asked to) builds it.

    propose(settings, title, problem, proposal, ...) -> (path, new)   SOPHIE_HOME/improvements/<time>-<slug>.txt
    proposals(home, status="open")                                -> [(path, title, status, seen)]

The same title again does not make a second file: the open one gets a "seen again" line and its count goes up, so
a recurring gap shows how often it bites. A file's `status:` line is the user's to change (open, done, rejected).
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

AREAS = ("tools", "engine", "data", "prompt", "docs", "plugin", "ui", "other")


def folder(home: Path) -> Path:
    return Path(home) / "improvements"


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "proposal"


def _field(text: str, name: str) -> str:
    m = re.search(rf"^{name}:\s*(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def proposals(home: Path, status: str = "open") -> list[tuple[Path, str, str, int]]:
    """(path, title, status, times seen) of each proposal, newest first; status "" for all."""
    out = []
    for f in sorted(folder(home).glob("*.txt"), reverse=True):
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        st = _field(text, "status") or "open"
        if status and st != status:
            continue
        seen = _field(text, "seen")
        out.append((f, _field(text, "title"), st, int(seen) if seen.isdigit() else 1))
    return out


def propose(settings, title: str, problem: str, proposal: str, evidence: str = "", area: str = "other",
            cwd: Path | None = None) -> tuple[Path, bool]:
    """Write (or add to) a proposal; (its path, True when it is new). Opening it is the caller's choice."""
    from sophie_code.core.files import file_lock

    home = Path(settings.home)
    d = folder(home)
    d.mkdir(parents=True, exist_ok=True)
    with file_lock(d):  # two windows proposing the same thing add to one file
        return _propose_locked(settings, d, title, problem, proposal, evidence, area, cwd)


def _propose_locked(settings, d: Path, title, problem, proposal, evidence, area, cwd) -> tuple[Path, bool]:
    from sophie_code.core.files import atomic_write

    home = Path(settings.home)
    slug = _slug(title)
    now = datetime.now()
    for f, _t, st, seen in proposals(home, status="open"):
        if f.stem.split("-", 2)[-1] == slug:
            text = f.read_text(encoding="utf-8")
            text = re.sub(r"^seen:.*$", f"seen:      {seen + 1}", text, count=1, flags=re.M)
            text += f"\n--- seen again {now.isoformat(timespec='seconds')}\n{problem.strip()}\n"
            if evidence.strip():
                text += f"evidence: {evidence.strip()}\n"
            atomic_write(f, text)
            return f, False
    path = d / f"{now:%Y%m%d-%H%M%S}-{slug}.txt"
    area = area if area in AREAS else "other"
    lines = [
        "SOPHIE improvement proposal",
        "",
        f"title:     {title.strip()}",
        f"status:    open",
        f"area:      {area}",
        f"seen:      1",
        f"date:      {now.isoformat(timespec='seconds')}",
        f"model:     {settings.provider}/{settings.model}",
        f"project:   {getattr(settings, 'project', None) or '-'}",
        f"cwd:       {cwd or '-'}",
        "",
        "What held SOPHIE back:",
        problem.strip(),
        "",
        "Proposed change:",
        proposal.strip(),
    ]
    if evidence.strip():
        lines += ["", "Evidence (where it happened):", evidence.strip()]
    lines += ["", "(Change `status:` to done or rejected once it is handled.)", ""]
    atomic_write(path, "\n".join(lines))
    return path, True
