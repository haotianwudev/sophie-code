import asyncio

from langchain_core.messages import AIMessage, HumanMessage

from sophie_code.core import titles
from sophie_code.core.agent import build_agent
from sophie_code.core.threads import checkpointer_for
from sophie_code.ui.app import SophieApp

from .conftest import scripted


def _conv(n):
    out = []
    for i in range(n):
        out += [HumanMessage(content=f"question {i}"), AIMessage(content=f"answer {i}")]
    return out


def test_due_first_turn_then_every_few_turns_and_manual_sticks(tmp_path):
    cp = checkpointer_for(tmp_path / "t.sqlite")
    assert titles.due(cp, "t", _conv(1))
    titles.set_title(cp, "t", "Fix mean in stats.py", 1)
    assert not titles.due(cp, "t", _conv(1 + titles.EVERY - 1))
    assert titles.due(cp, "t", _conv(1 + titles.EVERY))
    titles.set_title(cp, "t", "My name", 2, manual=True)
    assert not titles.due(cp, "t", _conv(50))
    assert titles.get(cp, "t") == ("My name", 2, True)


def test_clean_strips_wrappers():
    assert titles.clean('Title: "Fix median for even lists."\n') == "Fix median for even lists"
    assert titles.clean("**Add Parquet reader**") == "Add Parquet reader"


def test_tui_titles_the_conversation_after_the_first_turn(settings, workspace):
    cp = checkpointer_for(settings.home / "threads.sqlite")
    llm = scripted(AIMessage(content="Hello there."), AIMessage(content='"Greeting the user"'))
    agent = build_agent(settings, cwd=workspace, checkpointer=cp, llm=llm)
    app = SophieApp(agent, cp)

    async def go():
        async with app.run_test() as pilot:
            app.query_one("#prompt").value = "hi"
            await pilot.press("enter")
            for _ in range(100):
                await pilot.pause(0.05)
                if app.conv_title:
                    break
            return app.conv_title, app.thread_id, app.title

    title, tid, window = asyncio.run(go())
    assert title == "Greeting the user" and window == "SOPHIE · Greeting the user"
    assert titles.get(cp, tid)[0] == "Greeting the user"
