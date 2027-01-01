"""Scheduled jobs, run like a fund's batch desk: on exchange calendars, in order, with deadlines and a record of everything.

    spec.py       what a job is; `SOPHIE_HOME/jobs/jobs.json`, read, checked and written
    calendars.py  when a job is due: trading days, month ends, T+1, half days, plain days, cron
    store.py      `SOPHIE_HOME/jobs/jobs.sqlite`: what was due, every attempt, and an event log that only grows
    desk.py       the scheduler (APScheduler): one SOPHIE per home runs it; starts, retries, orders, alerts
    worker.py     runs one attempt in its own process, so closing or updating SOPHIE never ends a job
    control.py    save, run, stop, hold, release, remove: shared by the tools, `/jobs` and `sophie jobs`
    report.py     the board and a job's card, shared by every place that shows them
    plugin.py     SOPHIE's tools and the `/jobs` command (a built-in plugin)
    cli.py        `sophie jobs`, also the desk without a window (`sophie jobs start`)

No job lives in this repo: they are the user's, in their own jobs.json."""
