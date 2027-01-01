"""Errors never end SOPHIE: each layer writes a report and carries on."""

import asyncio
import sys
import types

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core import errors
from sophie_code.core.agent import build_agent
from sophie_code.cli import run_once
from sophie_code.ui.commands import COMMANDS, command
from sophie_code.extensions.plugins import Plugin
from sophie_code.ui.app import SophieApp

from .conftest import ScriptedModel, scripted


def _reports(settings):
    folder = settings.home / "errors"
    return sorted(folder.glob("*.txt")) if folder.exists() else []


def test_a_tool_that_raises_becomes_an_error_result_and_the_turn_goes_on(settings, workspace, monkeypatch, capsys):
    monkeypatch.setenv("SOPHIE_OPEN_ERRORS", "0")

    @tool
    def flaky(x: int) -> str:
        """A plugin tool that blows up."""
        raise RuntimeError("database is locked")

    mod = types.ModuleType("flaky_plugin")
    mod.load = lambda ctx: Plugin(name="flaky", tools=[flaky])
    monkeypatch.setitem(sys.modules, "flaky_plugin", mod)
    llm = scripted(
        AIMessage(content="", tool_calls=[{"name": "flaky", "id": "f1", "args": {"x": 1}}]),
        AIMessage(content="The flaky tool failed, so I used another way."),
    )
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm,
                        plugin_specs=("flaky_plugin:load",))
    assert run_once(agent, "go", auto_approve=False, quiet=True) == 0
    assert "another way" in capsys.readouterr().out
    report = _reports(settings)[0].read_text(encoding="utf-8")
    assert "RuntimeError: database is locked" in report and "phase:     tool flaky" in report
    assert "traceback:" in report and "packages:" in report


class FailsFirst(ScriptedModel):
    """Raises on the first model call, then replies normally."""

    calls: int = 0

    def _generate(self, messages, *a, **k):
        self.calls += 1
        if self.calls == 1:
            raise ValueError("malformed response from server")
        return super()._generate(messages, *a, **k)


def test_tui_reports_a_failed_turn_and_the_model_recovers(settings, workspace, monkeypatch):
    monkeypatch.setenv("SOPHIE_OPEN_ERRORS", "0")
    llm = FailsFirst(messages=iter([AIMessage(content="Recovered and finished.")]), disable_streaming=True)
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = "do it"
            await pilot.press("enter")
            for _ in range(100):
                await pilot.pause(0.05)
                msgs = app.history(app.thread_id)
                if not app.running and msgs and isinstance(msgs[-1], AIMessage) and "Recovered" in msgs[-1].content:
                    break
            return app.history(app.thread_id), app.recover_tries, app.is_running

    msgs, tries, alive = asyncio.run(go())
    assert alive and "Recovered and finished." == msgs[-1].content
    recovery = [m for m in msgs if isinstance(m, HumanMessage) and "previous step failed" in m.content]
    assert recovery and "ValueError: malformed response from server" in recovery[0].content
    assert "ValueError" in _reports(settings)[0].name
    assert tries == 0  # the clean finish ended the recovery streak


def test_a_command_that_raises_does_not_close_the_app(settings, workspace, monkeypatch):
    monkeypatch.setenv("SOPHIE_OPEN_ERRORS", "0")

    @command("/boom", "", "raise")
    def _boom(app, arg):
        raise KeyError("no such thing")

    try:
        agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
        app = SophieApp(agent, agent.graph.checkpointer)

        async def go():
            async with app.run_test() as pilot:
                app.query_one("#prompt").value = "/boom"
                await pilot.press("enter")
                await pilot.pause(0.2)
                return app.is_running

        assert asyncio.run(go())
        assert "phase:     command /boom" in _reports(settings)[0].read_text(encoding="utf-8")
    finally:
        COMMANDS.pop("/boom", None)


def test_startup_failure_writes_a_report_instead_of_a_traceback(tmp_path, monkeypatch, capsys):
    from sophie_code import cli

    monkeypatch.setenv("SOPHIE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SOPHIE_OPEN_ERRORS", "0")
    monkeypatch.setattr(cli, "ensure_server", lambda *a, **k: True)
    monkeypatch.setattr(cli, "build_agent", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    assert cli.main(["-n", "hi", "--cwd", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "SOPHIE could not start: OSError: disk full" in err and "report →" in err
    assert list((tmp_path / "home" / "errors").glob("*-OSError.txt"))


def test_connection_errors_are_recognised_through_the_cause_chain():
    try:
        try:
            raise ConnectionRefusedError("refused")
        except ConnectionRefusedError as inner:
            raise RuntimeError("model call failed") from inner
    except RuntimeError as exc:
        assert errors.is_connection_error(exc)
    assert not errors.is_connection_error(ValueError("x"))


def test_transient_errors_are_retried_by_the_model_retry_middleware(settings, workspace, monkeypatch, capsys):
    monkeypatch.setenv("SOPHIE_OPEN_ERRORS", "0")

    class Blip(ScriptedModel):
        calls: int = 0

        def _generate(self, messages, *a, **k):
            self.calls += 1
            if self.calls == 1:
                raise TimeoutError("read timed out")
            return super()._generate(messages, *a, **k)

    llm = Blip(messages=iter([AIMessage(content="Fine after a retry.")]), disable_streaming=True)
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    assert run_once(agent, "go", auto_approve=False, quiet=True) == 0
    assert capsys.readouterr().out.strip() == "Fine after a retry."
    assert llm.calls == 2 and not _reports(settings)  # retried in place: no report, no recovery turn


def test_transient_classification():
    assert errors.transient(TimeoutError()) and errors.transient(ConnectionResetError())
    assert not errors.transient(ValueError("bad request"))
