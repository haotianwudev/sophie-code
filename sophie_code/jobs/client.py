"""SOPHIE's side of the job desk: a client of its service. The desk itself (schedules, runs, the record) is sophie-pipeline's
`jobdesk`, a service of its own started at logon; SOPHIE shows it and acts on it through its local API.

    get(path, **query) -> JSON      post(path, body) -> JSON      DeskDown when the service does not answer
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

START = ('the job desk service is not running. It starts at logon (Windows task "SOPHIE job desk"); by hand, in sophie-pipeline: '
         "`.venv\\Scripts\\pythonw.exe jobdesk\\service.pyw`")


class DeskDown(RuntimeError):
    """The desk service did not answer."""


class DeskRefused(RuntimeError):
    """The desk answered with an error (a job that does not exist, a wrong field...)."""


def url() -> str:
    return (os.environ.get("SOPHIE_DESK_URL") or f"http://127.0.0.1:{os.environ.get('SOPHIE_DESK_PORT') or 8765}").rstrip("/")


def _call(req: urllib.request.Request, timeout: float):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        try:
            why = json.load(exc).get("error") or str(exc)
        except Exception:  # noqa: BLE001
            why = str(exc)
        raise DeskRefused(why) from None
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise DeskDown(START) from exc


def get(path: str, timeout: float = 10, **query) -> dict:
    q = urllib.parse.urlencode({k: v for k, v in query.items() if v not in (None, "")})
    return _call(urllib.request.Request(f"{url()}{path}" + (f"?{q}" if q else "")), timeout)


def post(path: str, body: dict, timeout: float = 30) -> dict:
    req = urllib.request.Request(f"{url()}{path}", data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json"})
    return _call(req, timeout)


def pipeline_dir():
    """The sophie-pipeline checkout: SOPHIE_PIPELINE_DIR, else beside sophie-code's."""
    from pathlib import Path

    here = os.environ.get("SOPHIE_PIPELINE_DIR")
    return Path(here) if here else Path(__file__).resolve().parents[2].parent / "sophie-pipeline"


def command_line(argv: list[str]) -> int:
    """`sophie jobs ...` runs the desk's own `python -m jobdesk ...` in sophie-pipeline, with its python."""
    import subprocess

    root = pipeline_dir()
    py = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not (root / "jobdesk").is_dir() or not py.is_file():
        print(f"Error: no job desk at {root} (set SOPHIE_PIPELINE_DIR to the sophie-pipeline checkout)")
        return 1
    return subprocess.run([str(py), "-m", "jobdesk", *argv], cwd=root).returncode
