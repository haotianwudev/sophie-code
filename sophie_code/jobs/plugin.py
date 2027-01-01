"""SOPHIE's tools for the scheduled jobs and the `/jobs` command (a built-in plugin, plugins.BUILTIN). The desk is its own
service (sophie-pipeline's jobdesk); these go through its API (client.py), and its words are the desk's own."""

from __future__ import annotations

from pathlib import Path

from sophie_code.jobs import client
from sophie_code.jobs.client import DeskDown, DeskRefused

ACTIONS = ("run", "stop", "hold", "release", "remove")
FIELDS = {"run": [], "cwd": "", "about": "", "on": "", "at": "", "calendar": "XNYS", "offset": 0, "tz": "", "cron": "", "after": [], "due_by": "",
          "retries": 0, "retry_wait": 5, "timeout": 60, "locks": [], "outputs": [], "catch_up": "latest"}

PROMPT = """## Scheduled jobs
The user's recurring jobs run from the job desk (its own service, sophie-pipeline's jobdesk, started at logon): `jobs_view` shows them, `job_save` adds or changes one, `job_action` runs,
stops, holds, releases or removes one. Use these, not Windows Task Scheduler or a loop in the shell. When a job failed, read its log
(`jobs_view(name, log_lines=60)`) before you say why."""


def make_tools(home: Path) -> list:
    from langchain_core.tools import tool

    @tool
    def jobs_view(name: str = "", log_lines: int = 0) -> str:
        """The scheduled jobs. No name: the board, one line per job (last result and its day, why it waits, next run). With a name: its
        schedule and last runs; with log_lines also the end of its newest log."""
        try:
            if not name:
                return client.get("/api/jobs/text", what="board")["text"] + "\nNext: jobs_view(name) for one job's history, log_lines=60 for its output."
            text = client.get("/api/jobs/text", what="card", name=name)["text"]
            return text + (f"\n\n{client.get('/api/jobs/text', what='log', name=name, lines=log_lines)['text']}" if log_lines > 0 else "")
        except (DeskDown, DeskRefused) as exc:
            return f"Error: {exc}"

    @tool
    def job_save(name: str, run: list[str] | None = None, cwd: str = "", about: str = "", on: str = "", at: str = "", calendar: str = "",
                 offset: int | None = None, tz: str = "", cron: str = "", after: list[str] | None = None, due_by: str = "",
                 retries: int | None = None, retry_wait: int | None = None, timeout: int | None = None, locks: list[str] | None = None,
                 outputs: list[str] | None = None, catch_up: str = "", clear: list[str] | None = None) -> str:
        """Schedule a job, or change one (give its name and only what changes). The user approves it once; then it runs unattended, so
        try the command first, and ask when the days or the time are not clear. Check that nothing else (Windows Task Scheduler) runs it too.
        run: program and arguments as a list, no shell; {date} (YYYY-MM-DD) and {yyyymmdd} become the day the numbers are for.
        cwd: full path of its folder. about: one line.
        on: session (every trading day), week_end, month_start, month_end (first or last trading day), daily, weekdays, or mon,thu.
        at: "17:30", or "close+30" / "open-15" in minutes around the exchange's real close or open, also right on half days.
        calendar: XNYS (default), XSHG, XHKG, ... offset: 1 = the trading day after (T+1), {date} stays the earlier day.
        tz: e.g. America/New_York; empty = the exchange's, or this computer's for plain days. cron: five fields instead of on and at.
        after: jobs that must be done for the same day first; with no on or cron it runs when they are done.
        due_by: its deadline, "19:00" or "+90" (minutes after it was due): the user is alerted when it is not done.
        retries, retry_wait (minutes), timeout (minutes, default 60). locks: words; jobs that share one never run together (same files).
        outputs: files the run must have written, or it counts as failed. catch_up, for days missed while SOPHIE was closed: latest
        (default), all (each day, for data with no gaps), none. clear: fields to set back to their default."""
        given = {"run": run, "cwd": cwd or None, "about": about or None, "on": on or None, "at": at or None, "calendar": calendar or None,
                 "offset": offset, "tz": tz or None, "cron": cron or None, "after": after, "due_by": due_by or None, "retries": retries,
                 "retry_wait": retry_wait, "timeout": timeout, "locks": locks, "outputs": outputs, "catch_up": catch_up or None}
        values = {k: v for k, v in given.items() if v is not None}
        if bad := [f for f in clear or [] if f not in FIELDS]:
            return f"Error: clear: no field {bad[0]!r}"
        try:
            got = client.post("/api/jobs/save", {"name": name, "values": values, "clear": list(clear or []), "who": "SOPHIE"})
        except (DeskDown, DeskRefused) as exc:
            return f"Error: {exc}"
        return (got["said"] + f" Tell the user when it runs next. job_action('{name}', 'run') tries it now; /jobs shows the board."
                + (f" {got['desk_line']}" if got.get("desk_line") else ""))

    @tool
    def job_action(name: str, action: str, date: str = "") -> str:
        """run a job now (date: the day it is for, YYYY-MM-DD; default the last one it was due for), stop its run, hold it (no runs until
        released), release it, or remove it from the schedule (its record stays)."""
        try:
            said = client.post("/api/jobs/action", {"name": name, "action": action, "day": date, "who": "SOPHIE"})["said"]
        except (DeskDown, DeskRefused) as exc:
            return f"Error: {exc}"
        return said + (" See it with jobs_view." if action == "run" else "")

    return [jobs_view, job_save, job_action]


USAGE = "[n|name|log <name>|events|run|stop|hold|release|remove <name>]"


def command(home: Path):
    from sophie_code.extensions.plugins import SlashCommand

    def run(app, arg: str) -> None:
        from rich.markup import escape

        from sophie_code.core.text import listed_item, numbered, show_list

        word, _, rest = arg.strip().partition(" ")
        rest = rest.strip()
        name = listed_item(app, "jobs_listing", arg)
        try:
            if word in ACTIONS:
                target, _, day = rest.partition(" ")
                target = listed_item(app, "jobs_listing", target) or target
                who = "SOPHIE" if getattr(app, "_model_pending", None) is not None else "user"
                app.info(escape(client.post("/api/jobs/action", {"name": target, "action": word, "day": day.strip(), "who": who})["said"]))
            elif word == "log" and rest:
                app.code(client.get("/api/jobs/text", what="log", name=listed_item(app, "jobs_listing", rest) or rest)["text"])
            elif word == "events":
                show_list(app, client.get("/api/jobs/text", what="events", name=rest, lines=50)["text"])
            elif name or word:
                app.markdown(client.get("/api/jobs/text", what="card", name=name or word)["text"])
            else:
                b = client.get("/api/jobs/text", what="board")
                if b["desk_line"]:
                    app.info(escape(b["desk_line"]), "error")
                app.jobs_listing = b["names"]
                app.pick_command = "/jobs" if b["names"] else None
                if b["names"]:
                    show_list(app, b["headline"] + "\n" + numbered(b["lines"], "type a number for its history · /jobs log <n> · /jobs run <n>"))
                elif not b["error"]:
                    app.info("no jobs yet: ask me to schedule one, in plain words")
        except (DeskDown, DeskRefused) as exc:
            app.info(escape(str(exc)), "error")

    return SlashCommand("/jobs", USAGE, "scheduled jobs: how each stands, its history and log; run, stop or hold one", run, group="Project & knowledge")


def load(ctx):
    from sophie_code.extensions.plugins import Plugin

    import json

    home = Path(ctx.settings.home)
    try:   # from the file, never the network: starting SOPHIE must not wait for the desk (the status bar asks it later)
        n = len(json.loads((home / "jobs" / "jobs.json").read_text(encoding="utf-8")).get("jobs") or {})
        badge, attention = (f"{n} scheduled" if n else ""), ""
    except FileNotFoundError:
        badge, attention = "", ""
    except (OSError, ValueError, AttributeError) as exc:
        badge, attention = "", f"jobs.json cannot be read: {exc}"
    return Plugin(name="jobs", tools=make_tools(home), prompt=PROMPT, commands=[command(home)], ask_before=["job_save", "job_action"],
                  badge=badge, attention=attention, banner="scheduled jobs: /jobs")
