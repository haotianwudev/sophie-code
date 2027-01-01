"""The board (one row per job), a job's card and its log: the same everywhere, from the record."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sophie_code.jobs import calendars, spec
from sophie_code.jobs.desk import running_somewhere
from sophie_code.jobs.store import Store, command, moment

WORST = ("failed", "missed", "running", "waiting", "stopped", "held", "skipped", "ok", "")   # the order on the board
HISTORY = 20


def clock(text: str | None) -> str:
    """A stored UTC time on this computer's clock."""
    return moment(text).astimezone().strftime("%Y-%m-%d %H:%M") if text else ""


def took(run: dict | None) -> str:
    if not run or not run["ended"]:
        return ""
    s = int((moment(run["ended"]) - moment(run["started"])).total_seconds())
    return f"{s} s" if s < 120 else f"{s // 60} min"


def board(home: Path, now: datetime | None = None) -> dict:
    """{"jobs": [row], "desk": bool, "error": why jobs.json cannot be read}"""
    now, store = now or datetime.now(timezone.utc), Store(home)
    try:
        jobs, error = spec.load(home), ""
    except (spec.JobError, TypeError, OSError) as exc:
        jobs, error = {}, str(exc)
    last = {d["job"]: d for d in store.read("SELECT * FROM due WHERE id IN (SELECT max(id) FROM due GROUP BY job)")}
    runs = {r["due"]: r for r in store.read("SELECT * FROM runs WHERE id IN (SELECT max(id) FROM runs GROUP BY due)")}
    rows = []
    for job in jobs.values():
        d = last.get(job.name)
        following = calendars.next_fire(job, now) if job.scheduled and not job.hold else None
        rows.append({
            "name": job.name, "about": job.about, "when": job.when(), "hold": job.hold, "after": job.after, "due_by": job.due_by,
            "status": d["status"] if d else "", "asof": d["asof"] if d else "", "reason": d["reason"] if d else "", "late": bool(d and d["late"]),
            "ended": clock(d["ended"]) if d else "", "took": took(runs.get(d["id"])) if d else "", "tries": d["attempts"] if d else 0,
            "next": following[0].astimezone().strftime("%Y-%m-%d %H:%M") if following else "",
            "next_day": following[1].isoformat() if following else "", "command": " ".join(job.run), "cwd": job.cwd})
    rows.sort(key=lambda r: (not r["late"] or r["status"] == "ok", WORST.index(r["status"]), r["name"]))
    return {"jobs": rows, "desk": running_somewhere(home), "error": error}


def line(r: dict) -> str:
    parts = [r["name"], (r["status"] or "not run yet").upper() if r["status"] in ("failed", "missed") else r["status"] or "not run yet"]
    if r["asof"]:
        parts[1] += f" for {r['asof']}"
    if r["late"]:
        parts.append("LATE" if r["status"] != "ok" else "was late")
    if r["reason"]:
        parts.append(r["reason"])
    if r["hold"]:
        parts.append("on hold")
    parts.append(f"next {r['next']}" if r["next"] else r["when"])
    return " · ".join(parts)


def desk_line(b: dict) -> str:
    if b["error"]:
        return f"jobs.json cannot be used: {b['error']}"
    return "" if b["desk"] else "Nothing starts now: no SOPHIE runs the desk (open a SOPHIE window, or run `sophie jobs start`)."


def board_text(home: Path) -> str:
    b = board(home)
    lines = [line(r) for r in b["jobs"]] or ([] if b["error"] else ["No jobs yet. Ask SOPHIE to schedule one, in plain words."])
    return "\n".join([x for x in (desk_line(b),) if x] + lines)


def history(home: Path, name: str, limit: int = HISTORY) -> list[dict]:
    store = Store(home)
    rows = store.read("SELECT * FROM due WHERE job = ? ORDER BY id DESC LIMIT ?", (name, limit))
    runs = {r["due"]: r for r in store.read("SELECT * FROM runs WHERE id IN (SELECT max(id) FROM runs WHERE job = ? GROUP BY due)", (name,))}
    return [{"asof": d["asof"], "due": clock(d["fire"]), "how": d["how"], "status": d["status"], "late": bool(d["late"]), "tries": d["attempts"],
             "ended": clock(d["ended"]), "took": took(runs.get(d["id"])), "reason": d["reason"]} for d in rows]


def events(home: Path, name: str = "", limit: int = 50) -> list[dict]:
    where, args = ("WHERE job = ? ", (name, limit)) if name else ("", (limit,))
    return [{**e, "at": clock(e["at"])} for e in Store(home).read(f"SELECT at, job, kind, who, text FROM events {where}ORDER BY id DESC LIMIT ?", args)]


def log(home: Path, name: str, lines: int = 40) -> str:
    """The end of the log of the job's newest attempt."""
    store = Store(home)
    run = next(iter(store.read("SELECT * FROM runs WHERE job = ? ORDER BY id DESC LIMIT 1", (name,))), None)
    if run is None:
        return f"{name} has not run yet."
    path = store.file(run["id"], "log")
    try:
        with path.open("rb") as fh:
            fh.seek(max(0, path.stat().st_size - 200_000))
            text = fh.read().decode("utf-8", errors="replace")
    except OSError:
        text = "(no log)"
    return f"run {run['id']} ({run['result']}), {command(run)}\n{path}\n" + "\n".join(text.splitlines()[-max(1, min(lines, 400)):])


def card(home: Path, name: str) -> str:
    """One job as Markdown."""
    b = board(home)
    r = next((x for x in b["jobs"] if x["name"] == name), None)
    if r is None:
        return desk_line(b) if b["error"] else f"No job {name}."
    out = [f"**{name}**" + (f": {r['about']}" if r["about"] else ""), "", f"- Now: {line(r)}", f"- Schedule: {r['when']}"]
    out += [f"- Deadline: {r['due_by']}"] if r["due_by"] else []
    out += [f"- Runs: `{r['command']}` in `{r['cwd']}`", "", "| For | Due | How | Result | Tries | Ended | Took | Note |", "|---|---|---|---|---|---|---|---|"]
    out += ["| " + " | ".join(str(x).replace("|", "\\|") for x in (h["asof"], h["due"], h["how"], h["status"] + (", late" if h["late"] else ""), h["tries"],
                                                               h["ended"], h["took"], h["reason"])) + " |" for h in history(home, name, 10)]
    return "\n".join(out + ["", f"`/jobs log {name}` shows its last output."])
