"""Several SOPHIE windows at once: shared files are changed under a lock every process honours (core/files.py
file_lock), so no window loses another's change. Each test starts real processes."""

from __future__ import annotations

import subprocess
import sys
import textwrap
import time
from pathlib import Path


WORKERS, EACH = 4, 15


def _race(tmp_path: Path, body: str) -> None:
    """Run `body` (Python; `i` is the worker number, `root` the shared folder) in WORKERS processes at once."""
    script = tmp_path / "worker.py"
    script.write_text("import sys\nfrom pathlib import Path\ni = int(sys.argv[1]); root = Path(sys.argv[2])\n"
                      + textwrap.dedent(body), encoding="utf-8")
    procs = [subprocess.Popen([sys.executable, str(script), str(i), str(tmp_path)],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for i in range(WORKERS)]
    for p in procs:
        out, _ = p.communicate(timeout=120)
        assert p.returncode == 0, out.decode(errors="replace")


def test_file_lock_serialises_read_modify_write_across_processes(tmp_path):
    _race(tmp_path, """
        import json
        from sophie_code.core.files import atomic_write, file_lock
        f = root / "counter.json"
        for _ in range(%d):
            with file_lock(f):
                n = json.loads(f.read_text()) if f.exists() else 0
                atomic_write(f, json.dumps(n + 1))
    """ % EACH)
    assert int((tmp_path / "counter.json").read_text()) == WORKERS * EACH


def test_file_lock_is_reentrant_times_out_and_lives_outside_the_folder(tmp_path):
    from sophie_code.core.files import file_lock, lock_path

    target = tmp_path / "state.json"
    with file_lock(target):
        with file_lock(target):  # the same thread again: no wait on itself
            pass
        holder = subprocess.run([sys.executable, "-c", textwrap.dedent(f"""
            from sophie_code.core.files import file_lock
            try:
                with file_lock({str(target)!r}, timeout=0.3):
                    print("got")
            except TimeoutError:
                print("timeout")
        """)], capture_output=True, text=True, timeout=60)
        assert holder.stdout.strip() == "timeout"
    assert not list(tmp_path.iterdir())          # nothing is written beside the file
    assert lock_path(target).parent.name == "sophie-locks"


def test_a_lock_dies_with_its_process(tmp_path):
    from sophie_code.core.files import file_lock

    target = tmp_path / "x"
    p = subprocess.Popen([sys.executable, "-c", textwrap.dedent(f"""
        import time
        from sophie_code.core.files import file_lock
        with file_lock({str(target)!r}):
            print("held", flush=True)
            time.sleep(60)
    """)], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "held"
    p.kill()
    p.wait(timeout=30)
    t0 = time.monotonic()
    with file_lock(target, timeout=10):
        pass
    assert time.monotonic() - t0 < 10


def test_parallel_project_progress_and_stamps_keep_every_entry(tmp_path):
    from sophie_code.projects.store import ProjectStore

    ProjectStore(tmp_path).create("Shared work")
    _race(tmp_path, """
        from sophie_code.projects.store import ProjectStore
        s = ProjectStore(root)
        for k in range(%d):
            s.add_progress("shared-work", f"w{i} step {k}")
            s.touch_thread("shared-work", f"thread-{i}-{k}")
    """ % EACH)
    s = ProjectStore(tmp_path)
    assert len(s.progress("shared-work")) == WORKERS * EACH
    assert {t["id"] for t in s.get("shared-work").threads} >= {f"thread-{i}-{EACH - 1}" for i in range(WORKERS)}


def test_parallel_wiki_pages_and_log_keep_every_line(tmp_path):
    (tmp_path / "wiki").mkdir()
    _race(tmp_path, """
        from sophie_code.extensions.wiki import WikiStore
        w = WikiStore(root)
        for k in range(%d):
            w.write_page(path=f"general/p{i}-{k}", title=f"P {i} {k}", body="## Overview\\nx", page_type="reference")
    """ % EACH)
    log = (tmp_path / "log.md").read_text(encoding="utf-8")
    index = (tmp_path / "index.md").read_text(encoding="utf-8")
    assert log.count("## [") == WORKERS * EACH
    assert all(f"general/p{i}-{EACH - 1}" in index for i in range(WORKERS))   # the last writer saw every page


def test_parallel_proposals_on_one_gap_share_one_file(tmp_path):
    _race(tmp_path, """
        from types import SimpleNamespace
        from sophie_code.core.improvements import propose
        st = SimpleNamespace(home=str(root), provider="p", model="m", project=None)
        for k in range(5):
            propose(st, "Same gap", f"w{i} {k}", "fix it")
    """)
    files = list((tmp_path / "improvements").glob("*.txt"))
    assert len(files) == 1
    assert "seen:      %d" % (WORKERS * 5) in files[0].read_text(encoding="utf-8")


def test_parallel_config_set_keeps_every_key(tmp_path):
    _race(tmp_path, """
        from sophie_code.tools.config import set_value
        for k in range(%d):
            set_value(root / ".env", f"KEY_{i}_{k}", "v")
    """ % EACH)
    text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert all(f"KEY_{i}_{k}=" in text for i in range(WORKERS) for k in range(EACH))


def test_error_reports_never_share_a_name(tmp_path):
    n = 3
    _race(tmp_path, """
        from types import SimpleNamespace
        from sophie_code.core.errors import Reporter
        r = Reporter(SimpleNamespace(provider="p", model="m", think=False, num_ctx=0, home=root, base_url=None), root)
        r._server = lambda: "-"
        for k in range(%d):
            r.report(RuntimeError(f"w{i} {k}"), "test")
    """ % n)
    assert len(list((tmp_path / "errors").glob("*.txt"))) == WORKERS * n
