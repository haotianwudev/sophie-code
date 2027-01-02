"""Tools SOPHIE has on top of deepagents' built-ins.

deepagents already gives: ls, read_file, write_file, edit_file, glob, grep, execute (shell),
and task (subagents). `write_todos` comes from core/progress.py. SOPHIE adds:

    web.py        web_search (backend registry), web_fetch
    plan.py       exit_plan_mode, handoff_to_new_session
    ask.py        ask_user: a question to the user; the run pauses for the answer (added when there is a checkpointer)
    files.py      read_document, view_image  (per session: need the workspace and model)
    sql.py        sql_query, read-only SQL on SQLite files  (per session)
    config.py     config_get/config_set, mcp_add_server/mcp_remove_server: SOPHIE sets herself up
    terminal.py   open_terminal: a new window for interactive commands (sign-ins)  (per session)
    improve.py    sophie_propose: SOPHIE proposes a change to herself, opened like an error report
    documents.py  the reader registry behind read_document

Add a session-independent tool to DEFAULT_TOOLS, a session tool to make_workspace_tools; plugins add
more through Plugin.tools.
"""

from sophie_code.tools.ask import ask_user
from sophie_code.tools.files import IMAGE_TYPES, make_file_tools, resolve_path
from sophie_code.tools.plan import exit_plan_mode, handoff_to_new_session
from sophie_code.tools.web import web_fetch, web_search

DEFAULT_TOOLS = [web_search, web_fetch, exit_plan_mode, handoff_to_new_session]


def make_workspace_tools(cwd, llm, settings=None, local_model: bool = True) -> list:
    """Tools bound to this session's workspace, model and settings."""
    from sophie_code.tools.code import sophie_code_status
    from sophie_code.tools.commands import make_command_tools
    from sophie_code.tools.config import make_config_tools
    from sophie_code.tools.improve import make_improve_tools
    from sophie_code.tools.sql import make_sql_tools
    from sophie_code.tools.terminal import make_terminal_tools

    tools = [*make_file_tools(cwd, llm), *make_sql_tools(cwd), *make_terminal_tools(cwd), *make_command_tools(), sophie_code_status]
    if settings is not None:
        tools += make_config_tools(settings, cwd, local_model) + make_improve_tools(settings, cwd)
    return tools


__all__ = ["DEFAULT_TOOLS", "IMAGE_TYPES", "ask_user", "make_workspace_tools", "resolve_path", "web_fetch", "web_search"]
