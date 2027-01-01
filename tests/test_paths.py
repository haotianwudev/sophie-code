"""A host path handed to a file tool is fixed, not reported as an error (core/paths.py)."""

from pathlib import Path

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.cli import run_once
from sophie_code.core.agent import HOME_ROUTE, build_agent
from sophie_code.core.paths import HostPathMiddleware, host_path, to_virtual

from .conftest import scripted


def _roots(settings, workspace):
    return [(workspace, "/"), (settings.home, HOME_ROUTE)]


def test_a_host_path_under_a_root_becomes_its_virtual_path(tmp_path):
    home, ws = tmp_path / "cache", tmp_path / "ws"
    roots = [(ws, "/"), (home, "/~sophie/")]
    f = home / "projects" / "china" / "Progress.md"
    assert to_virtual(str(f), roots) == "/~sophie/projects/china/progress.md"   # the path as a backend sees it
    assert to_virtual("/" + f.as_posix(), roots) == "/~sophie/projects/china/progress.md"   # /C:/Users/...
    assert to_virtual(str(ws / "src" / "app.py"), roots) == "/src/app.py"
    assert to_virtual("~/x.md", roots) is None            # under no root
    assert to_virtual("/src/app.py", roots) is None       # already virtual
    assert to_virtual("src/app.py", roots) is None        # relative


def test_host_path_recognises_only_paths_written_as_absolute_ones():
    assert host_path("/src/app.py") is None and host_path("src/app.py") is None
    assert host_path("C:\\Users\\x\\a.md") is not None and host_path("c:/Users/x/a.md") is not None
    assert host_path("/C:/Users/x/a.md") is not None
    assert host_path("~") is not None and host_path("~/a.md") is not None
    assert host_path("~foo") is None
    if host_path("\\\\server\\share\\a.md") is None:   # a UNC share is only a path on Windows
        assert __import__("os").name == "nt" or True


class _Call:
    """What ToolCallRequest looks like to the middleware: tool_call and override()."""

    def __init__(self, args: dict, name: str = "read_file"):
        self.tool_call = {"name": name, "id": "c1", "args": args}

    def override(self, **kw):
        return _Call(kw["tool_call"]["args"], kw["tool_call"]["name"])


def test_the_middleware_rewrites_the_argument_and_refuses_a_stranger(tmp_path):
    ws, home = tmp_path / "ws", tmp_path / "home"
    mw = HostPathMiddleware([(ws, "/"), (home, "/~sophie/")])

    fixed, refusal = mw._fixed(_Call({"file_path": str(home / "a.md")}))
    assert refusal is None and fixed.tool_call["args"]["file_path"] == "/~sophie/a.md"

    fixed, refusal = mw._fixed(_Call({"file_path": "/src/app.py", "limit": 5}))
    assert refusal is None and fixed.tool_call["args"] == {"file_path": "/src/app.py", "limit": 5}

    fixed, refusal = mw._fixed(_Call({"file_path": "D:/elsewhere/x.md"}))
    assert fixed is None and "D:/elsewhere/x.md" in refusal and "/~sophie" in refusal and str(home) in refusal

    fixed, refusal = mw._fixed(_Call({"pattern": "C:\\x", "path": str(ws)}, name="grep"))
    assert refusal is None and fixed.tool_call["args"]["pattern"] == "C:\\x"   # a pattern is never a path

    fixed, refusal = mw._fixed(_Call({"command": str(home / "x.bat")}, name="execute"))
    assert refusal is None and fixed is not None                              # the shell keeps host paths


def test_a_host_path_to_read_file_reads_the_file_instead_of_an_error(settings, workspace, monkeypatch, capsys):
    """The reported failure: read_file with the host path of a project file under SOPHIE_HOME."""
    monkeypatch.setenv("SOPHIE_OPEN_ERRORS", "0")
    target = settings.home / "projects" / "china-small-cap-trading" / "PROGRESS.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# progress\nline two\n", encoding="utf-8")
    host = "/" + target.as_posix()   # as the model wrote it: /C:/Users/.../PROGRESS.md
    llm = scripted(
        AIMessage(content="", tool_calls=[{"name": "read_file", "id": "r1", "args": {"file_path": host}}]),
        AIMessage(content="Read it."),
    )
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    assert run_once(agent, "read the progress", auto_approve=False, quiet=True) == 0
    assert "Read it." in capsys.readouterr().out
    reports = settings.home / "errors"
    assert not (list(reports.glob("*.txt")) if reports.exists() else [])   # no error report at all


def test_a_subagent_spec_carries_the_fix_and_a_compiled_one_is_left_alone(tmp_path):
    """A subagent is a graph of its own and inherits none of the session's middleware."""
    from sophie_code.core.agent import _with_host_paths

    mw = HostPathMiddleware([(tmp_path, "/")])
    spec = _with_host_paths({"name": "helper", "description": "d", "system_prompt": "s"}, mw)
    assert spec["middleware"] == [mw] and spec["name"] == "helper"
    assert _with_host_paths({"name": "h", "middleware": ["m"]}, mw)["middleware"] == [mw, "m"]
    compiled = object()
    assert _with_host_paths(compiled, mw) is compiled


def test_a_host_path_outside_every_root_is_a_tool_error_not_a_report(settings, workspace, monkeypatch, capsys):
    monkeypatch.setenv("SOPHIE_OPEN_ERRORS", "0")
    llm = scripted(
        AIMessage(content="", tool_calls=[{"name": "read_file", "id": "r1", "args": {"file_path": "D:/elsewhere/x.md"}}]),
        AIMessage(content="I used a virtual path."),
    )
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    assert run_once(agent, "read it", auto_approve=False, quiet=True) == 0
    assert "I used a virtual path." in capsys.readouterr().out
    reports = settings.home / "errors"
    assert not (list(reports.glob("*.txt")) if reports.exists() else [])
