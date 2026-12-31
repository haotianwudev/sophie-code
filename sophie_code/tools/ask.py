"""ask_user: the model's question to the user. The run pauses on it (core/ask.py); the answer becomes the tool's
result, so this body only runs for a question that could not be shown."""

from __future__ import annotations

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from sophie_code.core.ask import in_subagent, problem


@tool
def ask_user(question: str, options: list[str], checked: str, default: int = 1, config: RunnableConfig = None) -> str:
    """Ask the user one question and wait for the answer. Look in the files, the wiki and the data first; ask only
    what they do not settle. Use it before choosing between two options that lead to different results, and when a
    fact only the user has is missing. Not for permission: tools that need approval ask by themselves.
    question: one plain question. options: two to four short answers (the user can also type their own).
    checked: one line on where you looked and what it did not settle. default: the number of the option you suggest,
    counted from 1; it is taken if nobody answers, so suggest one that is easy
    to change later, never one that spends money or changes a rule fixed beforehand."""
    if in_subagent(config):
        return "Error: a subagent cannot ask the user. Put the question and its options in your report; the main agent asks."
    args = {"question": question, "options": options, "checked": checked, "default": default}
    return f"Error: {problem(args) or 'there is nobody to ask in this run'}. The user saw nothing. Fix it and call ask_user again."
