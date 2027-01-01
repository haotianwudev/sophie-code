"""Text that streams in redraws only what changed: a full redraw many times a second makes a terminal flash."""

import asyncio
import re
import sys

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.core.agent import build_agent
from sophie_code.ui import widgets
from sophie_code.ui.app import SophieApp

from .conftest import scripted

SIZE = (110, 40)


def _app(settings, workspace, paints=None):
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=scripted(AIMessage(content="x")))

    class Watched(SophieApp):
        def _display(self, screen, renderable):  # what Textual would write: the rows, and where the transcript is
            if paints is not None and hasattr(renderable, "render_segments") and not self._batch_count:
                log = self.query_one("#log")
                rows = set(re.findall(r"\x1b\[(\d+);\d+H", renderable.render_segments(self.console)))
                paints.append((len(rows), log.scroll_y, log.max_scroll_y))
            super()._display(screen, renderable)

    return Watched(agent, agent.graph.checkpointer)


def _flush(app, piece):
    if app.thinking is not None:
        app.thinking.flushed = 0.0  # as if 80 ms had passed
    app._stream(piece, "")


def test_a_word_more_redraws_its_row_and_a_new_row_is_never_out_of_view(settings, workspace):
    paints: list = []
    app = _app(settings, workspace, paints)

    async def go():
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause(0.1)
            app.show_thinking = True
            app._stream("word " * 2000 + "\n", "")  # more than a screen
            await pilot.pause(0.1)
            _flush(app, "start")
            await pilot.pause(0.1)
            paints.clear()
            for _ in range(8):
                _flush(app, " more")
                await pilot.pause(0.02)
            same_row = [p for p in paints]
            paints.clear()
            for _ in range(5):
                _flush(app, "\nnext")
                await pilot.pause(0.02)
            lines = [app.thinking.body.render_line(y).text.strip() for y in range(app.thinking.body.size.height)]
            return same_row, list(paints), lines

    same_row, new_rows, lines = asyncio.run(go())
    assert same_row and max(rows for rows, _, _ in same_row) <= 3  # the row itself, and the status bar's
    assert lines[-6:] == ["start" + " more" * 8] + ["next"] * 5
    assert new_rows and all(y == end for _, y, end in new_rows)


def test_a_short_transcript_stays_at_the_top_and_scrolling_up_is_respected(settings, workspace):
    app = _app(settings, workspace)

    async def go():
        async with app.run_test(size=SIZE) as pilot:
            log = app.query_one("#log")
            await pilot.pause(0.1)
            app.show_thinking = True
            for _ in range(3):
                _flush(app, "a little ")
                await pilot.pause(0.02)
            short = log.scroll_y
            _flush(app, "line\n" * 100)
            await pilot.pause(0.05)
            _flush(app, "line\n")
            await pilot.pause(0.05)
            at_end = log.scroll_y == log.max_scroll_y > 0
            log.scroll_to(y=5, animate=False)
            await pilot.pause(0.05)
            for _ in range(3):
                _flush(app, "line\n")
                await pilot.pause(0.02)
            reading = log.scroll_y
            app._end_thinking()
            await pilot.pause(0.05)
            return short, at_end, reading, log.scroll_y, log.is_anchored

    assert asyncio.run(go()) == (0, True, 5, 5, False)


def test_a_long_thought_keeps_its_start_while_it_streams(settings, workspace, monkeypatch):
    monkeypatch.setattr(widgets, "THINK_LIVE", 1000)
    app = _app(settings, workspace)

    async def go():
        async with app.run_test(size=SIZE) as pilot:
            app.show_thinking = True
            starts, whole = [], ""
            for i in range(120):
                whole += f"thought {i}\n"
                _flush(app, f"thought {i}\n")
                starts.append(app.thinking.live_from)
            block = app.thinking
            await pilot.pause(0.05)
            live = block.body.shown.plain
            app._end_thinking()
            return starts, live, block.body.shown.plain, whole

    starts, live, done, whole = asyncio.run(go())
    assert len(set(starts)) <= 4  # cut now and then, not at every update
    assert live.startswith("thought ") and len(live) <= 1000 and whole.endswith(live)
    assert done == whole


def test_windows_is_asked_for_updates_in_one_go(settings, workspace, monkeypatch):
    app = _app(settings, workspace)
    sent = []

    class Driver:
        write = staticmethod(sent.append)
        flush = staticmethod(lambda: None)

    monkeypatch.setattr(SophieApp, "is_headless", False)
    app._driver = Driver()
    monkeypatch.setattr(sys, "platform", "linux")
    app._ask_for_sync()
    assert sent == []  # Textual's own Linux driver asks
    monkeypatch.setattr(sys, "platform", "win32")
    app._ask_for_sync()
    assert sent == ["\x1b[?2026$p"]
