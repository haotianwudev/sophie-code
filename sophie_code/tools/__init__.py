"""Tools SOPHIE has on top of deepagents' built-ins.

deepagents already gives: ls, read_file, write_file, edit_file, glob, grep, execute (shell),
write_todos, and task (subagents). SOPHIE adds:

    web.py        web_search (backend registry), web_fetch
    plan.py       exit_plan_mode
    files.py      read_document, view_image  (per session: need the workspace and model)
    sql.py        sql_query, read-only SQL on SQLite files  (per session)
    documents.py  the reader registry behind read_document

Add a session-independent tool to DEFAULT_TOOLS, a session tool to make_workspace_tools; plugins add
more through Plugin.tools.
"""

from sophie_code.tools.files import IMAGE_TYPES, make_file_tools, resolve_path
from sophie_code.tools.plan import exit_plan_mode
from sophie_code.tools.web import web_fetch, web_search

DEFAULT_TOOLS = [web_search, web_fetch, exit_plan_mode]


def make_workspace_tools(cwd, llm) -> list:
    """Tools bound to this session's workspace and model."""
    from sophie_code.tools.sql import make_sql_tools

    return [*make_file_tools(cwd, llm), *make_sql_tools(cwd)]


__all__ = ["DEFAULT_TOOLS", "IMAGE_TYPES", "make_workspace_tools", "resolve_path", "web_fetch", "web_search"]
