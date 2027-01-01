"""New code for a running SOPHIE: notice it, restart on it, and carry on in the same conversation.

/upgrade [branch] gets the newest code of main, or of that branch, and restarts; /restart restarts on what is on disk. SOPHIE_UPDATE in .env: `notify` (default)
looks now and then and says so in the status bar, `auto` also restarts by herself once the window has been idle for a
while, `off` only looks on /upgrade. The restart itself is launch.py's job. core/update.py asks git.

A mixin of SophieApp (ui/app.py): it uses the app's state and methods directly."""

from __future__ import annotations

import time

from rich.markup import escape
from textual import work

from sophie_code import __version__, launch
from sophie_code.core import update
from sophie_code.ui.guard import guarded

FIRST_LOOK = 20       # seconds after the start
LOOK_EVERY = 30 * 60
LOOK_AGAIN = 5 * 60   # after a look that failed (no network yet when the computer has just started)
TICK = 5
IDLE = 5 * 60         # how long nothing happens in the window before an automatic restart
SHOWN = 8             # commits listed
BLOCKED = ("[automatic, not the user] The user wants to upgrade you with /upgrade{branch}, and it is blocked: {problem}. Look with "
           "`sophie_code_status` and read the diff or the commits it names. Tell the user in a few sentences what is in the way and whose work it "
           "looks like, and ask with `ask_user` what to do. Change nothing before they answer. Then do it, and run `/upgrade{branch}` with `command_run`.")
NO_LAUNCHER = ("I cannot restart myself here: start me with the `sophie` launcher or `python -m sophie_code`, and /upgrade works.")


class UpdateMixin:
    def _update_init(self, back: dict | None) -> None:
        self.came_back: dict = back or {}          # what the SOPHIE before this restart left
        self.news = update.News()
        self._update_due: str = ""                 # "update" | "restart": as soon as nothing is running
        self._by_model = False                     # the command running now is one SOPHIE asked for
        self._update_helped = False                # she was already asked to clear the way for this upgrade
        self._update_leaving = False               # checking the code, about to exit
        self._update_skip = self.came_back.get("skip", "")  # a commit that did not work: not tried again by herself
        self._update_told = ""
        self._quiet_since = time.time()
        self._draft_seen = ""
        self._booted_with: dict = {}

    def _model_choice(self) -> dict:
        s = self.agent.settings
        return {"model": s.model, "provider": s.provider, "think": s.think,
                **({"effort": s.effort} if s.effort else {})}   # only when chosen: older code does not know it

    def _update_start(self) -> None:
        self._booted_with = {} if self.came_back.get("settings") else self._model_choice()
        self._next_look = time.time() + FIRST_LOOK
        self.set_interval(TICK, self._update_tick)

    def _update_policy(self) -> str:
        return self.agent.settings.update

    # ------------------------------------------------------------------ looking

    @work(thread=True, group="update", exclusive=True, exit_on_error=False)
    def _update_look(self) -> None:
        news = update.look(update.running())
        self.call_from_thread(self._update_found, news)

    @guarded("ui")
    def _update_found(self, news: update.News) -> None:
        self.news = news
        self._next_look = time.time() + (LOOK_AGAIN if news.error else LOOK_EVERY)
        if self._update_waiting() and news.target != self._update_told:
            self._update_told = news.target
            auto = self._update_policy() == "auto" and launch.request_file is not None
            self.info(f"new code for SOPHIE ({self._commits(len(news.local + news.remote))}): "
                      + ("I restart on it when this window is idle, or now with /upgrade" if auto else "/upgrade restarts me on it"))
        self._status()

    def _update_waiting(self) -> bool:
        return self.news.ready and self.news.target != self._update_skip

    def update_status(self) -> str:
        return "[b yellow]new code: /upgrade[/]" if self._update_waiting() else ""

    @staticmethod
    def _commits(n: int) -> str:
        return f"{n} change{'' if n == 1 else 's'}"

    # ------------------------------------------------------------------ /upgrade and /restart

    def update_now(self, branch: str = "", phone: bool = False) -> None:
        """/upgrade [branch]: look, show what is new, and restart on it. phone: it was sent from Telegram, so the answer goes there too."""
        self.info("looking for new code…")
        if not self._by_model:
            self._update_helped = False
        self.background(lambda: update.look(update.running(), want=branch.strip() or update.MAIN),
                        lambda news: self._update_show(news, phone, branch.strip()))

    def _update_show(self, news: update.News, phone: bool = False, branch: str = "") -> None:
        self._update_found_quietly(news)
        what = news.local + news.remote
        said = [(f"changing from {news.branch} to {news.switch}", "info")] if news.switch and news.ready else []
        if what:
            said.append((f"new code ({self._commits(len(what))}):" + self._listed(what), "info"))
        if news.error:
            said.append((news.error, "error"))
        if news.problem:
            said.append((f"cannot get it by myself: {news.problem}", "error"))
        if news.problem and not self._update_helped:
            self._update_helped = True  # once: an upgrade that stays blocked is left to the user
            said.append(("I look at what is in the way and ask you what to do", "info"))
            ask = BLOCKED.format(branch=f" {branch}" if branch else "", problem=news.problem)
            self.set_timer(0.3, lambda: self.submit(ask, shown="(looking at what blocks the upgrade)"))
        elif news.ready or self.came_back.get("unsynced"):
            said.append(self._update_ask("update"))
        elif not what and not news.error:
            said.append((f"no new code: v{__version__} is the newest on {news.branch}  (/restart starts me again anyway)", "info"))
        for text, cls in said:
            self.info(escape(text), cls)
        if phone:
            self._remote_notice("\n".join(text for text, _ in said))

    @staticmethod
    def _listed(what) -> str:
        return "".join(f"\n- {c}" for c in what[:SHOWN]) + (f"\n- and {len(what) - SHOWN} more" if len(what) > SHOWN else "")

    def _update_found_quietly(self, news: update.News) -> None:
        self.news, self._update_told = news, news.target
        self._next_look = time.time() + LOOK_EVERY
        self._status()

    def restart_now(self) -> None:
        """/restart: the code on disk as it is, uncommitted changes too."""
        self.info(*self._update_ask("restart"))

    def _update_ask(self, kind: str) -> tuple[str, str]:
        """Restart as soon as nothing is running. (What to say, its style.)"""
        if launch.request_file is None:
            return NO_LAUNCHER, "error"
        self._update_due = kind
        self.set_timer(0.3, self._update_tick)  # after the command that asked has been saved
        return ("I restart as soon as the current work is done, and come back to this conversation" if self.running
                else "restarting; I come back to this conversation"), "info"

    # ------------------------------------------------------------------ leaving

    def _update_quiet(self) -> bool:
        """Nothing a restart would cut off: no turn, question, approval, queued message or background work."""
        return not (self.running or self.pending is not None or self.question is not None or self.queued
                    or self._cmd_out is not None or any(w.is_running and w.group != "update" for w in self.workers))

    @guarded("ui")
    def _update_tick(self) -> None:
        if self.agent is None or self._update_leaving or not self.query("#prompt"):
            return
        now, policy, draft = time.time(), self._update_policy(), self.query_one("#prompt").value
        quiet = self._update_quiet()
        if not quiet or draft != self._draft_seen:
            self._quiet_since, self._draft_seen = now, draft
        if policy != "off" and now >= self._next_look:
            self._next_look = now + LOOK_EVERY
            self._update_look()
        if (policy == "auto" and not self._update_due and self._update_waiting() and launch.request_file is not None
                and not draft and now - self._quiet_since >= IDLE):
            self._update_due = "update"
        if self._update_due and quiet:
            self._update_leaving = True
            self._update_go(self._update_due)

    @work(thread=True, group="update", exclusive=True, exit_on_error=False)
    def _update_go(self, kind: str) -> None:
        """Code that is already on disk is checked before she leaves; code still to pull is checked by launch.py."""
        ok, out = (True, "") if kind == "update" and (self.news.pull or not self.news.local) else launch.check(update.REPO)
        self.call_from_thread(self._update_leave, kind, ok, out)

    @guarded("ui")
    def _update_leave(self, kind: str, ok: bool, out: str) -> None:
        self._update_leaving = False
        if not ok:
            self._update_due, self._update_skip = "", self.news.target
            said = f"the code on disk does not start, so I stay on the one I run: {update.last_line(out)}"
            self.info(escape(said), "error")
            self.tell_model(f"/{'upgrade' if kind == 'update' else kind}: {said}")
            self._remote_notice(said)
            self._status()
            return
        if not self._update_quiet():  # something started meanwhile: the next tick tries again
            return
        launch.ask(self._update_state(kind))
        self.exit()

    def _update_state(self, kind: str) -> dict:
        from sophie_code.extensions import viewer

        chosen = self._model_choice()
        return {
            "update": kind == "update", "pull": self.news.pull, "switch": self.news.switch, "target": self.news.target,
            "running": update.running(), "version": __version__,
            "thread": self.thread_id if self.history(self.thread_id) else None,
            "cwd": str(self.agent.cwd), "project": self.agent.settings.project, "mode": self.mode,
            "settings": chosen if chosen != self._booted_with else {},  # /model and /think of this session
            "draft": self.query_one("#prompt").value, "remote": self.remote_active, "notes": self.model_notes,
            "viewer": viewer.active_port(self.agent.cwd),
        }

    # ------------------------------------------------------------------ coming back

    def _update_back(self) -> None:
        """The window as it was: mode, unsent text, phone, and the viewer on its old port (the browser tab stays valid)."""
        from sophie_code.extensions import viewer

        b = self.came_back
        self.set_mode(b.get("mode") or self.mode)
        self.query_one("#prompt").value = b.get("draft") or ""
        self.model_notes = list(b.get("notes") or [])
        if b.get("remote") and not self.remote_active:
            self._start_remote()
        if b.get("viewer"):
            try:
                viewer.open_viewer(self.agent.settings, self.agent.cwd, port=b["viewer"], open_browser=False)
            except Exception as exc:  # noqa: BLE001 - a convenience: never stops the startup
                self.info(f"could not start the viewer again: {escape(str(exc))}", "error")

    def _update_report(self) -> None:
        """Once, after the conversation is back on screen: what the restart did, for the user, the phone and the model."""
        if not self.came_back or self.came_back.get("told"):
            return
        b = self.came_back
        b["told"] = True
        new, problems = b.get("commits") or [], b.get("problems") or []
        old = b.get("version")
        said = (f"restarted on new code: v{old} → v{__version__}" if old != __version__ else "restarted on new code") if new else "restarted"
        if b.get("switch") and not problems:
            said += f", now on branch {b['switch']}" + ("" if b["switch"] == update.MAIN else "  (/upgrade goes back to main)")
        said += self._listed(new)
        self.info(escape(said))
        for p in problems:
            self.info(escape(p), "error")
        full = said + "".join(f"\nProblem: {p}" for p in problems)
        self.tell_model(f"SOPHIE {full}\nWhat each version changed is in docs/PROGRESS.md of her repo ({update.REPO}).")
        self._remote_notice(f"SOPHIE {full}")
