"""SOPHIE's side of the scheduled jobs. The job desk itself (schedules on exchange calendars, chains, retries, deadlines,
the record and the runs) is its own service: sophie-pipeline's `jobdesk`, started at logon, with the jobs in
`SOPHIE_HOME/jobs/jobs.json` and their record and logs beside it.

    client.py     the desk's local API (127.0.0.1:8765), and `sophie jobs` passed on to `python -m jobdesk`
    plugin.py     SOPHIE's tools and the `/jobs` command (a built-in plugin)

The window shows the desk's trouble and alerts (ui/jobs.py); the viewer's Jobs tab shows the desk and its buttons act on it
(extensions/viewer_jobs.py)."""
