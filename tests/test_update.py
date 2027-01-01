"""New code for a running SOPHIE: git's answer (core/update.py), the restart (launch.py), the window (ui/update.py)."""

import asyncio
import json
import subprocess
import sys
import time

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code import launch
from sophie_code.core import update
from sophie_code.core.agent import build_agent
from sophie_code.ui.app import SophieApp

from .conftest import scripted
from .test_midturn import _wait


def _git(repo, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                          cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def _commit(repo, name, text, message):
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path):
    """(the checkout SOPHIE runs from, another clone that pushes): both follow one origin."""
    origin, mine, other = (tmp_path / n for n in ("origin.git", "mine", "other"))
    _git(tmp_path, "init", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", str(origin), str(other))
    _git(other, "checkout", "-B", "main")
    _commit(other, "sophie_code/a.py", "1", "first")
    _git(other, "push", "-u", "origin", "main")
    _git(tmp_path, "clone", str(origin), str(mine))
    return mine, other


def _push(other, name, text, message):
    sha = _commit(other, name, text, message)
    _git(other, "push")
    return sha


def test_look_finds_code_on_github_and_on_disk_but_not_docs(repos):
    mine, other = repos
    start = update.head(mine)
    _push(other, "docs/x.md", "words", "docs only")
    assert not update.look(start, mine).ready
    new = _push(other, "sophie_code/a.py", "2", "better a")
    news = update.look(start, mine)
    assert news.remote == ("better a",) and news.pull and news.target == new and not news.problem
    _git(mine, "pull", "--ff-only")          # another agent pulled: a restart is enough
    news = update.look(start, mine)
    assert news.local == ("better a",) and news.ready and not news.pull and news.target == new


def test_look_says_why_it_cannot_pull(repos):
    mine, other = repos
    start = update.head(mine)
    _push(other, "sophie_code/a.py", "2", "better a")
    (mine / "sophie_code/a.py").write_text("unfinished", encoding="utf-8")
    news = update.look(start, mine)
    assert not news.ready and "sophie_code/a.py has uncommitted changes" in news.problem
    _commit(mine, "sophie_code/b.py", "mine", "my own commit")
    news = update.look(start, mine)
    assert news.local == ("my own commit",) and "commits of its own" in news.problem and not news.pull
    assert "git checkout" in update.look("", mine).error


def test_prepare_pulls_and_goes_back_when_the_new_code_does_not_start(repos, monkeypatch):
    mine, other = repos
    start = update.head(mine)
    good = _push(other, "sophie_code/a.py", "2", "better a")
    monkeypatch.setattr(launch, "sync", lambda repo: (True, ""))
    monkeypatch.setattr(launch, "check", lambda repo: (True, ""))
    done = launch.prepare({"pull": True, "running": start}, mine)
    assert done == {"problems": [], "skip": "", "unsynced": False, "commits": ["better a"]} and update.head(mine) == good

    bad = _push(other, "sophie_code/a.py", "broken", "worse a")
    (mine / "notes.txt").write_text("unfinished work", encoding="utf-8")
    monkeypatch.setattr(launch, "check", lambda repo: (False, "Traceback\nSyntaxError: no"))
    done = launch.prepare({"pull": True, "running": good}, mine)
    assert update.head(mine) == good and done["skip"] == bad and done["commits"] == []
    assert "SyntaxError: no" in done["problems"][0] and "went back" in done["problems"][1]
    assert (mine / "notes.txt").exists()

    monkeypatch.setattr(launch, "sync", lambda repo: (False, "error: Access is denied. (os error 5)"))
    monkeypatch.setattr(launch, "check", lambda repo: (True, ""))
    done = launch.prepare({"pull": True, "running": good}, mine)   # a package in use: the code still updates
    assert update.head(mine) == bad and done["unsynced"] and "Access is denied" in done["problems"][0] and not done["skip"]


CHILD = """
import json, os, sys
path, log = os.environ["SOPHIE_RESTART_FILE"], sys.argv[1]
back = open(path, encoding="utf-8").read()
open(log, "a").write(back + "\\n")
if not back:
    open(path, "w").write(json.dumps({"restart": True, "draft": "half a question"}))
sys.exit(0 if not back else 7)
"""


def test_the_launcher_starts_a_new_child_with_what_the_old_one_left(tmp_path):
    script, log = tmp_path / "child.py", tmp_path / "log"
    script.write_text(CHILD, encoding="utf-8")
    code = f"import sys; from sophie_code import launch; sys.exit(launch.supervise([{str(log)!r}], [sys.executable, {str(script)!r}]))"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 7, r.stderr                       # the last child's own exit code
    assert [json.loads(ln) if ln else None for ln in log.read_text().splitlines()] == [None, {"draft": "half a question"}]


def test_the_launcher_loads_no_installed_package():
    # `before`: what a .pth file loads into every Python at startup (pywin32 on Windows) is not the launcher's
    code = ("import sys; before = set(sys.modules); import sophie_code.__main__; "
            "print([m for m, v in sys.modules.items() if m not in before and 'site-packages' in (getattr(v, '__file__', '') or '') and not m.startswith('_')])")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "[]", r.stdout + r.stderr


def test_one_shot_commands_do_not_go_through_the_launcher(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    for argv in (["send", "--list"], ["research", "status"], ["jobs", "start"], ["-n", "x"], ["--check"], ["--version"], ["-q", "--non-interactive=x"]):
        assert not launch.interactive(argv), argv
    assert launch.interactive([]) and launch.interactive(["-c", "--no-plugins"])


# ---------------------------------------------------------------- the window

def _app(settings, workspace, *replies, **kw):
    agent = build_agent(settings, cwd=workspace, checkpointer=kw.pop("checkpointer", InMemorySaver()), llm=scripted(*replies))
    return SophieApp(agent, agent.graph.checkpointer, **kw)


@pytest.fixture
def launched(tmp_path, monkeypatch):
    path = tmp_path / "restart.json"
    path.write_text("", encoding="utf-8")
    monkeypatch.setattr(launch, "request_file", path)
    monkeypatch.setattr(launch, "check", lambda repo: (True, ""))
    monkeypatch.setattr(update, "_running", "aaa")
    return path


NEWS = update.News(disk="aaa", upstream="bbb", branch="main", remote=("better a",))


def test_update_leaves_and_comes_back_to_the_same_conversation(settings, workspace, launched, monkeypatch):
    monkeypatch.setattr(update, "look", lambda running, want="": NEWS)
    app = _app(settings, workspace, AIMessage(content="Hello."))

    async def leave():
        async with app.run_test() as pilot:
            app.submit("hi")
            await _wait(pilot, lambda: not app.running)
            app.set_mode("plan")
            app.slash("/upgrade")
            app.query_one("#prompt").value = "half a question"
            await _wait(pilot, lambda: app._exit)

    asyncio.run(leave())
    asked = json.loads(launched.read_text(encoding="utf-8"))
    assert asked["restart"] and asked["update"] and asked["pull"] and asked["target"] == "bbb"
    launched.write_text(json.dumps({**asked, "restart": None, "commits": ["better a"], "problems": ["<a problem>"], "version": "0.1.0"}))
    back = launch.came_back()
    assert launch.came_back() == {}   # read once
    again = _app(settings, workspace, checkpointer=app.checkpointer, resume=back["thread"], back=back)

    async def come_back():
        async with again.run_test() as pilot:
            await _wait(pilot, lambda: again.came_back.get("told"))
            assert again.thread_id == app.thread_id and again.mode == "plan"
            assert again.query_one("#prompt").value == "half a question"
            assert [m.content for m in again.history(again.thread_id) if isinstance(m, AIMessage)] == ["Hello."]
            return again.model_notes[-1]

    note = asyncio.run(come_back())
    assert "v0.1.0 →" in note and "better a" in note and "<a problem>" in note


def test_update_waits_for_the_turn_and_stays_when_the_code_is_broken(settings, workspace, launched, monkeypatch):
    app = _app(settings, workspace)
    said = []

    async def go():
        async with app.run_test() as pilot:
            info = app.info
            app.info = lambda text, cls="info": (said.append(text), info(text, cls))
            app.running = True
            app.restart_now()
            await pilot.pause(0.5)
            assert app._update_due == "restart" and not app._exit and "as soon as" in said[-1]
            monkeypatch.setattr(launch, "check", lambda repo: (False, "SyntaxError: no"))
            app.running = False
            app._update_tick()
            await _wait(pilot, lambda: not app._update_due)
            assert not app._exit and "SyntaxError: no" in said[-1]

    asyncio.run(go())
    assert launched.read_text() == ""


def test_auto_restarts_only_an_idle_window_and_never_a_commit_that_failed(settings, workspace, launched):
    def app_(**back):
        return _app(settings.with_(update="auto"), workspace, back=back or None)

    async def go(app, draft="", idle=10_000):
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = app._draft_seen = draft
            app._next_look = time.time() + 999
            app.news, app._quiet_since = NEWS, time.time() - idle
            app._update_tick()
            await pilot.pause(0.3)
            return bool(app._exit)

    assert asyncio.run(go(app_()))
    assert not asyncio.run(go(app_(), draft="typing"))
    assert not asyncio.run(go(app_(), idle=10))
    assert not asyncio.run(go(app_(skip="bbb")))


def test_notify_says_it_once_and_without_the_launcher_it_says_how(settings, workspace, monkeypatch):
    app = _app(settings, workspace)
    said = []

    async def go():
        async with app.run_test():
            app.info = lambda text, cls="info": said.append(text)
            app._update_found(NEWS)
            app._update_found(NEWS)
            assert len(said) == 1 and "/upgrade" in said[0] and "/upgrade" in app.update_status()
            app.restart_now()
            assert "launcher" in said[-1] and not app._update_due

    asyncio.run(go())


def test_the_phone_gets_the_answer(settings, workspace, monkeypatch):
    monkeypatch.setattr(update, "look", lambda running, want="": update.News(disk="aaa", upstream="aaa", branch="main"))
    app = _app(settings, workspace)
    sent = []

    async def go():
        async with app.run_test() as pilot:
            app._remote_notice = sent.append
            app.update_now(phone=True)
            await _wait(pilot, lambda: sent)

    asyncio.run(go())
    assert "no new code" in sent[0]


def test_a_branch_is_picked_up_and_main_comes_back(repos, monkeypatch):
    mine, other = repos
    monkeypatch.setattr(launch, "sync", lambda repo: (True, ""))
    monkeypatch.setattr(launch, "check", lambda repo: (True, ""))
    on = lambda: _git(mine, "branch", "--show-current")  # noqa: E731
    start = update.head(mine)
    _git(other, "switch", "-c", "claude/new-thing")
    tip = _commit(other, "sophie_code/a.py", "branch", "new thing")
    _git(other, "push", "-u", "origin", "claude/new-thing")

    def upgrade(want):
        news = update.look(update.head(mine), mine, want)
        assert news.ready and news.switch == want, news
        return news, launch.prepare({"pull": news.pull, "switch": news.switch, "target": news.target, "running": update.head(mine)}, mine)

    news, done = upgrade("claude/new-thing")
    assert news.remote == ("new thing",) and news.target == tip == update.head(mine) and on() == "claude/new-thing"
    assert done["problems"] == [] and done["commits"] == ["new thing"]
    tip2 = _push(other, "sophie_code/a.py", "branch 2", "more")
    assert update.look(tip, mine).target == tip2                     # she follows the branch she is on
    news, done = upgrade("main")
    assert on() == "main" and update.head(mine) == start and not done["problems"]

    monkeypatch.setattr(launch, "check", lambda repo: (False, "SyntaxError: no"))
    _, done = upgrade("claude/new-thing")                             # broken: back on main as it was
    assert on() == "main" and update.head(mine) == start and "went back" in done["problems"][1] and done["skip"] == tip2

    assert "no branch nope" in update.look(start, mine, "nope").error
    assert not update.look(start, mine, "--force").ready
    (mine / "sophie_code/a.py").write_text("unfinished", encoding="utf-8")
    news = update.look(start, mine, "claude/new-thing")
    assert not news.ready and "uncommitted changes" in news.problem


def test_upgrade_goes_to_main_unless_a_branch_is_named(settings, workspace, launched, monkeypatch):
    asked = []
    monkeypatch.setattr(update, "look", lambda running, want="": asked.append(want) or update.News(error="offline"))
    app = _app(settings, workspace)

    async def go():
        async with app.run_test() as pilot:
            for line in ("/upgrade", "/upgrade main", "/upgrade claude/Thing"):
                n = len(asked)
                app.slash(line)
                await _wait(pilot, lambda: len(asked) > n)

    asyncio.run(go())
    assert asked == ["main", "main", "claude/Thing"]


# ---------------------------------------------------------------- her own checkout: where it is, what blocks an upgrade

def test_the_env_names_her_code_and_keeps_the_users_choice(tmp_path, monkeypatch, workspace):
    from sophie_code.config import init_home
    from sophie_code.tools.code import code_prompt

    repo = tmp_path / "her code"
    (repo / ".git").mkdir(parents=True)
    (repo / "sophie_code").mkdir()
    monkeypatch.delenv("SOPHIE_CODE_DIR", raising=False)
    monkeypatch.setattr(update, "REPO", repo)
    home = tmp_path / "h"
    home.mkdir()
    (home / ".env").write_text("SOPHIE_MODEL=mine\n", encoding="utf-8")      # an .env from before the setting
    init_home(home)
    assert update.code_dir() == repo.resolve() and f"'{repo}'" in (home / ".env").read_text(encoding="utf-8")
    text = (home / ".env").read_text(encoding="utf-8")
    init_home(home)
    assert (home / ".env").read_text(encoding="utf-8") == text
    assert "under `/her code/`" in code_prompt(tmp_path) and "`execute`" in code_prompt(workspace)
    monkeypatch.setenv("SOPHIE_CODE_DIR", str(tmp_path / "gone"))
    assert update.code_dir() == repo.resolve()                               # a folder that is not there: the one she runs from


def test_status_says_what_is_in_the_way_and_the_choices(repos, monkeypatch):
    mine, other = repos
    monkeypatch.setattr(update, "_running", update.head(mine))
    assert "nothing new" in update.status(mine)
    _push(other, "sophie_code/a.py", "2", "better a")
    assert "/upgrade works now" in update.status(mine)
    (mine / "sophie_code/a.py").write_text("unfinished", encoding="utf-8")
    (mine / "new.txt").write_text("x", encoding="utf-8")
    text = update.status(mine)
    assert "BLOCKED" in text and "sophie_code/a.py  (0 min ago)" in text and "new.txt" in text and "stash push -u -m sophie-upgrade" in text
    (mine / "sophie_code/a.py").write_text("2", encoding="utf-8")
    text = update.status(mine)
    assert "already the same as the new code" in text and "What to do" not in text

    (mine / "sophie_code/a.py").write_text("unfinished", encoding="utf-8")   # set aside, upgrade, and the reminder
    _git(mine, "stash", "push", "-u", "-m", update.STASH, "--", "sophie_code/a.py")
    monkeypatch.setattr(launch, "sync", lambda repo: (True, ""))
    monkeypatch.setattr(launch, "check", lambda repo: (True, ""))
    done = launch.prepare({"pull": True, "running": update.head(mine)}, mine)
    assert done["commits"] == ["better a"] and "stash pop" in done["problems"][0] and not done["skip"]

    _push(other, "sophie_code/a.py", "3", "a again")
    _commit(mine, "sophie_code/b.py", "b", "my own b")
    text = update.status(mine)
    assert "commits not on GitHub: 1" in text and "my own b" in text and "different commits" in text


def test_a_blocked_upgrade_is_handed_to_sophie_once(settings, workspace, launched, monkeypatch):
    blocked = update.News(disk="aaa", upstream="bbb", branch="main", remote=("better a",), problem="a.py has uncommitted changes")
    monkeypatch.setattr(update, "look", lambda running, want="": blocked)
    again = AIMessage(content="", tool_calls=[{"name": "command_run", "id": "r1", "args": {"command": "/upgrade"}}])
    app = _app(settings, workspace, again, AIMessage(content="a.py is in the way."), auto_approve=True)
    looks = []

    async def go():
        async with app.run_test() as pilot:
            show = app._update_show
            app._update_show = lambda *a: (looks.append(1), show(*a))
            app.slash("/upgrade")
            await _wait(pilot, lambda: len(looks) == 2 and not app.running)
            await pilot.pause(0.6)
            return app.history(app.thread_id), bool(app._exit)

    msgs, left = asyncio.run(go())
    asked = [m.content for m in msgs if m.type == "human"]
    assert len(asked) == 1 and "not the user" in asked[0] and "a.py has uncommitted changes" in asked[0]
    assert not left and not app._update_due
