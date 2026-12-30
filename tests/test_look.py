"""The spinner, the doodle and the startup splash."""

import asyncio
import time

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent
from sophie_code.ui.app import SophieApp
from sophie_code.ui.widgets import (ACTIVITY_VERBS, BRAND_COLOR, DOODLE_WIDTH, SHIMMER, VERBS, activity_verbs,
                                    doodle, logo_text, spinner_text, splash_text)

from .conftest import scripted


def test_verbs_follow_the_activity():
    assert activity_verbs(None, True) == ACTIVITY_VERBS["thinking"]
    assert activity_verbs("sql_query", False) == ACTIVITY_VERBS["sql_query"]
    assert activity_verbs("mcp__files__read", False) == ACTIVITY_VERBS["mcp__"]
    assert activity_verbs("some_plugin_tool", False) == VERBS


def test_doodle_keeps_a_fixed_width_and_moves():
    frames = [doodle(t).plain for t in range(40)]
    assert all(len(f) == DOODLE_WIDTH + 1 for f in frames)
    assert len(set(frames)) > 10 and any("✎" in f for f in frames)


def test_spinner_text_shows_verb_tool_tokens_and_a_tip():
    text = spinner_text(elapsed=12.4, verb="Querying", tool="sql_query", tokens=2400, tip="a tip").plain
    first, second = text.split("\n")
    assert "Querying…" in first and "12s" in first and "2.4k tokens" in first and "sql_query" in first
    assert "esc to interrupt" in first and second.strip() == "⎿ Tip: a tip"


def test_splash_marks_each_step():
    text = splash_text(3, [("ok", "model up"), ("run", "loading tools"), ("warn", "mcp: broken failed")]).plain
    assert "✔ model up" in text and "loading tools…" in text and "! mcp: broken failed" in text


def test_banner_title_matches_cartoon_palette(settings, workspace):
    title = logo_text()
    logo_styles = {str(span.style) for span in title.spans if span.style}
    assert logo_styles and all(any(c in s for c in SHIMMER) for s in logo_styles)
    assert f"color: {BRAND_COLOR}" in SophieApp.CSS
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))
    banner = SophieApp(agent, agent.graph.checkpointer)._banner()
    banner_styles = {str(span.style) for span in banner.spans if span.style}
    assert any(BRAND_COLOR in s for s in banner_styles) and "cwd" in banner.plain


def _builder_app(settings, workspace, builder):
    return SophieApp(None, InMemorySaver(), builder=builder)


def test_startup_splash_then_ready(settings, workspace):
    def builder(step):
        step("model llamacpp/qwen4")
        time.sleep(0.3)
        step("model llamacpp/qwen4", "ok")
        return build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))

    app = _builder_app(settings, workspace, builder)

    async def go():
        async with app.run_test() as pilot:
            await pilot.pause(0.1)
            during = (app.ready, app.query_one("#prompt").disabled, bool(app.query("#splash")), list(app.steps))
            for _ in range(60):
                await pilot.pause(0.05)
                if app.ready and app.query(".banner"):
                    break
            return during, (app.ready, app.query_one("#prompt").disabled, bool(app.query(".banner")), app.steps)

    during, after = asyncio.run(go())
    assert during[:3] == (False, True, True) and during[3] == [("run", "model llamacpp/qwen4")]
    assert after[:3] == (True, False, True) and after[3] == [("ok", "model llamacpp/qwen4")]


def test_startup_failure_stays_on_screen(settings, workspace, monkeypatch, tmp_path):
    monkeypatch.setenv("SOPHIE_OPEN_ERRORS", "0")
    monkeypatch.setenv("SOPHIE_HOME", str(tmp_path / "home"))

    def builder(step):
        step("model")
        raise RuntimeError("no GPU memory")

    app = _builder_app(settings, workspace, builder)

    async def go():
        async with app.run_test() as pilot:
            for _ in range(40):
                await pilot.pause(0.05)
                if any("could not start" in lab for _, lab in app.steps):
                    break
            return app.is_running, app.ready, [lab for _, lab in app.steps]

    alive, ready, labels = asyncio.run(go())
    assert alive and not ready and any("RuntimeError: no GPU memory" in lab for lab in labels)


def test_context_meter_colours_by_fill():
    from sophie_code.ui.widgets import context_meter

    assert context_meter(0, 32768) == "[dim]ctx —[/]"
    assert "[green]" in context_meter(8_000, 32768) and "8.0k/32k 24%" in context_meter(8_000, 32768)
    assert "[yellow]" in context_meter(24_000, 32768) and "[red]" in context_meter(30_000, 32768)
    assert context_meter(5_000, None) == "[dim]ctx[/] 5.0k"


def test_status_bar_shows_the_context_meter(settings, workspace):
    reply = AIMessage(content="hi", usage_metadata={"input_tokens": 6000, "output_tokens": 500, "total_tokens": 6500})
    llm = scripted(reply)
    llm.profile = {"max_input_tokens": 32768}
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    app = SophieApp(agent, agent.graph.checkpointer)

    async def go():
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = "hello"
            await pilot.press("enter")
            for _ in range(60):
                await pilot.pause(0.05)
                if app.context_used:
                    break
            await pilot.pause(0.1)
            return app.context_used, agent.context_window, str(app.query_one("#status").render())

    used, window, status = asyncio.run(go())
    assert used == 6500 and window == 32768 and "6.5k/32k 20%" in status
