"""Plan tools: `exit_plan_mode` (leave plan mode in the current session) and `handoff_to_new_session`
(save a plan and start a fresh session to carry it out with a light context)."""

from __future__ import annotations

import re
import time
from pathlib import Path

from langchain_core.tools import tool

from sophie_code.core import command_bridge as bridge

# Shared prompt text for the /handoff command (ui/commands.py).
HANDOFF_NEW_TASK = (
    "New task to plan and hand off to a fresh session: {task}\n\n"
    "Research only what you need (do not edit files in this session), write a concrete Markdown plan "
    "(goal, key files and facts found, step-by-step changes, and verification), and call "
    "`handoff_to_new_session` with that plan and a short title so work starts in a clean new session."
)
HANDOFF_CURRENT_TASK = (
    "Summarize the current task and what we have learned so far into a concrete Markdown plan "
    "(goal, key files and facts found, remaining steps, and verification), and call "
    "`handoff_to_new_session` with that plan and a short title so work continues in a fresh session "
    "with a light context."
)


def save_plan_file(
    plans_dir: Path,
    plan: str,
    *,
    thread_id: str = "",
    cwd: Path | None = None,
    title: str = "",
) -> Path:
    """Save a Markdown plan under `plans_dir` and return its path."""
    heading = title.strip() or next((ln.strip("# ").strip() for ln in plan.splitlines() if ln.strip()), "plan")
    slug = re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")[:50] or "plan"
    path = plans_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = " · ".join(p for p in (f"thread {thread_id}" if thread_id else "", f"cwd {cwd}" if cwd else "") if p)
    header = f"<!-- {meta} -->\n\n" if meta else ""
    path.write_text(f"{header}{plan.rstrip()}\n", encoding="utf-8")
    return path


def handoff_prompt(plan: str, plan_path: Path | None = None) -> str:
    """The first user message sent automatically in the fresh session."""
    saved = f" (saved to `{plan_path}`)" if plan_path is not None else ""
    return (
        f"Carry out this plan in a fresh session{saved}. "
        "Track the steps with `write_todos`, verify the result, and report what you did.\n\n"
        f"{plan.strip()}"
    )


@tool
def exit_plan_mode(plan: str) -> str:
    """Present your plan to the user for approval and leave plan mode. Call this only in plan mode,
    once you have researched enough to give a concrete plan: the files to change, the changes, and
    how you will verify them, as Markdown. The user approves it or asks you to keep planning."""
    return ("The user approved the plan. Plan mode is off: carry it out now, tracking the steps "
            "with write_todos, and verify the result.")


@tool
def handoff_to_new_session(plan: str, title: str = "") -> str:
    """Save a concrete Markdown plan and start a fresh session to carry it out with a light context.
    Use this when a new, distinct task arrives in a conversation that already has earlier work, or when
    the user asks to plan and start fresh (`/handoff`). Include the goal, key files and facts already
    found (so the new session does not re-discover them), concrete steps, and how to verify the result.
    After calling this, finish your answer briefly and stop: the new session starts as soon as this
    turn ends and receives the plan automatically."""
    host = bridge.HOST
    if host is None:
        return ("handoff_to_new_session needs the SOPHIE window (not available in `sophie -n` or Telegram): "
                "carry out the plan here instead.")
    path = host.queue_handoff(plan, title=title)
    return (f"Plan saved to {path}. A new session will start as soon as this turn ends and carry out "
            "the plan automatically. Finish your answer briefly now and stop — do not start editing here.")
