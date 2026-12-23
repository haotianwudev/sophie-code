"""exit_plan_mode: how plan mode ends (see PLAN_REMINDER in core/prompts.py and the plan-mode
policy in core/agent.py and ui/app.py)."""

from __future__ import annotations

from langchain_core.tools import tool


@tool
def exit_plan_mode(plan: str) -> str:
    """Present your plan to the user for approval and leave plan mode. Call this only in plan mode,
    once you have researched enough to give a concrete plan: the files to change, the changes, and
    how you will verify them, as Markdown. The user approves it or asks you to keep planning."""
    return ("The user approved the plan. Plan mode is off: carry it out now, tracking the steps "
            "with write_todos, and verify the result.")
