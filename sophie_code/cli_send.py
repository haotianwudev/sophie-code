"""`sophie send`: give a running SOPHIE a message from another agent (Claude Code, Antigravity) or a script.

She reads it at her next step, in the middle of a turn, like a message the user types while she works; when she is idle
it starts a turn. It is shown in her window with the sender's name, and never counts as the user's approval.

    sophie send --list                                        the SOPHIE windows and `-n` runs that are open, and what each is doing
    sophie send --from "Claude Code" "The data is rebuilt."   send and return at once
    sophie send --from antigravity --wait "Which file?"       wait for her reply (exit 3 when it takes longer than --timeout)
    sophie send --until-done "Run the tests again."           wait until her whole turn has ended
    sophie send --read <id>                                   what became of a message, and her reply
    sophie send --to <window id or project> -  < note.md      choose the window; - reads the text from stdin

Exit code: 0 sent / replied, 1 not delivered (no window, interrupted, failed, closed), 2 say which window, 3 no reply yet.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sophie_code.core import mailbox

SAYS = {
    "sent": "not picked up yet (she may be waiting for the user's answer or approval: `sophie send --list` shows it)",
    "received": "waiting for her next step",
    "read": "she has read it and is working",
    "replied": "she replied and is still working",
    "done": "her turn has ended",
    "interrupted": "the user interrupted her; the message goes no further",
    "failed": "her turn stopped on an error",
    "closed": "that SOPHIE closed before she finished with it",
}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sophie send", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("text", nargs="?", help="the message, or - for stdin")
    p.add_argument("--from", dest="sender", default="", metavar="NAME", help="who is sending (default: Claude Code when it runs this)")
    p.add_argument("--to", default="", metavar="WINDOW", help="a window's id or project (needed only when several could be meant)")
    p.add_argument("--wait", action="store_true", help="wait for her reply")
    p.add_argument("--until-done", action="store_true", help="wait until her turn has ended, for the final answer")
    p.add_argument("--timeout", type=float, default=100, metavar="SECONDS", help="how long to wait (default 100)")
    p.add_argument("--list", action="store_true", help="the SOPHIE windows that are open")
    p.add_argument("--read", metavar="ID", help="what became of a message; with --wait or --until-done, wait for it")
    return p


def pick(found: list[dict], to: str, cwd: Path) -> list[dict]:
    """The windows a message could be for: named with `to`, else the only one, else the ones in this folder."""
    if to:
        return [w for w in found if to in (w["id"], w.get("project"))]
    if len(found) < 2:
        return found
    here = os.path.normcase(str(cwd.resolve()))
    return [w for w in found if os.path.normcase(w.get("cwd", "")) == here] or found


def listing(found: list[dict]) -> str:
    return "\n".join(f"{w['id']}  {w['kind']}  {w.get('project') or 'no project'}  {w.get('cwd', '')}\n      {w.get('now', '')}" for w in found)


def show(r: dict) -> tuple[int, str]:
    state = r["state"]
    text = f"{r['id']}: {SAYS[state]}."
    if words := r.get("answer") or r.get("reply"):
        text += f"\n\n{words}"
    elif state == "done":
        text += " She ended without an answer."
    if state not in mailbox.ENDED:
        text += f"\n\nNext: `sophie send --read {r['id']} --until-done` waits for her final answer."
    code = 0 if state in ("replied", "done") else 1 if state in mailbox.ENDED else 3
    return code, text


def run(argv, home: Path, cwd: Path) -> tuple[int, str]:
    p = parser()
    args = p.parse_args(argv)
    if args.read:
        try:
            r = mailbox.receipt(home, args.read)
        except ValueError as exc:
            return 1, f"Error: {exc}."
        if r is None:
            return 1, f"Error: no message {args.read} (receipts are kept for a week)."
        if args.wait or args.until_done:
            r = mailbox.wait(home, args.read, args.until_done, args.timeout)
        return show(r)
    found = mailbox.windows(home)
    none = 'No SOPHIE is running. Start `sophie`, or give her a task of her own: sophie -n "<task>".'
    if args.list:
        return 0, listing(found) + '\nNext: sophie send --to <id> --from "<you>" "<message>"' if found else none
    text = (sys.stdin.buffer.read().decode("utf-8", "replace") if args.text == "-" else args.text or "").strip()
    if not text:
        return 1, "Error: no message. Usage: sophie send --from <you> \"<message>\"  (sophie send -h)"
    if len(text) > mailbox.MAX_CHARS:
        return 1, f"Error: {len(text):,} characters is too long (at most {mailbox.MAX_CHARS:,}): save it to a file and send its path."
    if not found:
        return 1, f"Error: not sent. {none}"
    fits = pick(found, args.to, cwd)
    if len(fits) != 1:
        why = "several SOPHIE windows are open" if fits else f"no open window is {args.to!r}"
        return 2, f"Error: not sent, {why}. Add --to <id>:\n{listing(fits or found)}"
    sender = " ".join(args.sender.split())[:40] or ("Claude Code" if os.environ.get("CLAUDECODE") else "another agent")
    try:
        mid = mailbox.send(home, fits[0]["id"], sender, text)
    except LookupError:
        return 1, "Error: not sent, that SOPHIE has just closed. `sophie send --list` shows what is open."
    if args.wait or args.until_done:
        return show(mailbox.wait(home, mid, args.until_done, args.timeout))
    return 0, (f"Sent to {fits[0]['id']} as {sender}. She was: {fits[0].get('now', '')}\n"
               f"Next: `sophie send --read {mid} --wait` shows her reply.")


def main(argv) -> int:
    from sophie_code.config import init_home, resolve_home

    home = resolve_home()
    init_home(home)
    code, out = run(argv, Path(home), Path.cwd())
    print(out)
    return code
