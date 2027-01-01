"""SOPHIE's dashboard, with no console window: the viewer (Jobs tab first) on a fixed port, http://127.0.0.1:8766/jobs, for the
Windows task "SOPHIE dashboard" at logon. It restarts itself when sophie-code's code changes, as the job desk does.

    .venv\\Scripts\\pythonw.exe scripts\\dashboard.pyw        (SOPHIE_DASHBOARD_PORT changes the port)
"""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PORT = int(os.environ.get("SOPHIE_DASHBOARD_PORT") or 8766)
LOOK = 10   # seconds between looks at the code


def stamp() -> float:
    return max((p.stat().st_mtime for p in (ROOT / "sophie_code").rglob("*.py")), default=0.0)


def main() -> None:
    from sophie_code.config import Settings, init_home, resolve_home
    from sophie_code.extensions.viewer import WikiStore, start_viewer
    from sophie_code.extensions.wiki import resolve_wiki_root

    init_home(resolve_home())
    settings = Settings()
    root = resolve_wiki_root(settings.wiki_dir, Path.home())
    before = stamp()
    try:
        server, _, url = start_viewer(home=settings.home, cwd=Path.home(), store=WikiStore(root) if root else None, port=PORT, open_browser=False)
    except OSError:
        return   # the port is taken: a dashboard runs already
    log = settings.home / "jobs" / "dashboard.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} dashboard at {url}, pid {os.getpid()}\n")
    while stamp() == before:
        time.sleep(LOOK)
    with log.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} new code: restarting\n")
    server.stop()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([sys.executable, str(Path(__file__).resolve())], cwd=str(ROOT), creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    threading.excepthook = lambda a: None
    main()
