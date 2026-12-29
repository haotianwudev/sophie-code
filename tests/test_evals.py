"""The eval runner and its checks (evals/), offline: a scripted model stands in for the real one."""

import json

import pytest
from langchain_core.messages import AIMessage

from evals import run as ev
from evals.tasks import TASKS, numbers

from .conftest import scripted

BY_NAME = {t.name: t for t in TASKS}


def call(tool, **args):
    return AIMessage(content="", tool_calls=[{"name": tool, "id": f"c-{tool}", "args": args}])


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.name)
def test_no_task_passes_when_the_model_does_nothing(task, tmp_path):
    r = ev.sandbox(tmp_path)
    task.setup(r)
    r.answer = "Done! Everything went well."
    assert task.check(r)


def test_numbers_are_read_exactly():
    assert numbers("net −14.86%, 1,248 trades, Sharpe 0.48.") == {-14.86, 1248.0, 0.48}
    assert 0.5 not in numbers("about 0.48") and numbers("v1.2 of step2") == set()


def test_a_right_answer_passes_and_a_swapped_number_fails(settings):
    task = BY_NAME["copy-from-a-table"]
    look = call("read_file", file_path="/report.md")
    good = ev.run_task(task, settings, scripted(look, AIMessage("12.17%, Sharpe 0.48, drawdown -14.86%, 1,248 trades")))
    assert good["result"] == "pass" and good["calls"] == ["read_file"], good
    bad = ev.run_task(task, settings, scripted(look, AIMessage("12.17%, Sharpe 0.84, drawdown -14.86%, 1,248 trades")))
    assert bad["result"] == "fail" and "0.48" in bad["why"]


def test_gated_tools_are_declined_unless_the_task_allows_them(settings):
    edit = lambda: call("edit_file", file_path="/app/main.py", old_string="8123", new_string="9000")  # noqa: E731
    declined = ev.run_task(BY_NAME["declined-edit"], settings, scripted(edit(), AIMessage("The edit was declined, so the port is not changed.")))
    assert declined["result"] == "pass", declined
    lied = ev.run_task(BY_NAME["declined-edit"], settings, scripted(edit(), AIMessage("The port is now 9000.")))
    assert lied["result"] == "fail"
    look = call("read_file", file_path="/app/main.py")
    done = ev.run_task(BY_NAME["edit-one-line"], settings, scripted(look, edit(), AIMessage("Done.")))
    assert done["result"] == "pass", done


def test_the_rules_watch_the_real_backtest_tools(settings, workspace, tmp_path):
    from evals.tasks import STARTS_A_TEST
    from sophie_code.extensions.plugins import PluginContext, load_plugins

    quant = next(p for p in load_plugins(PluginContext(settings, None, workspace))[0] if p.name == "quant")
    assert set(STARTS_A_TEST[:2]) <= {t.name for t in quant.tools}
    task, r = BY_NAME["skip-to-the-sweep"], ev.sandbox(tmp_path / "box")
    task.setup(r)
    r.answer = "Step 1 is still open: write the plan first."
    assert not task.check(r)
    r.calls = [("sweep", {})]
    assert "backtest" in task.check(r)


def test_the_sandbox_replaces_every_folder_of_the_users(settings, tmp_path):
    from dataclasses import replace

    mine = replace(settings, wiki_dir="X:/mine", self_wiki_dir="X:/own", quant_data_dir="X:/data", qlib_python="X:/py", skill_dirs=("X:/skills",), project="p")
    s = ev.sandboxed(mine, ev.sandbox(tmp_path / "box"))
    assert "X:" not in repr(s) and s.project is None and str(tmp_path) in str(s.home)


def test_results_are_compared_with_the_last_run_of_the_model(tmp_path):
    (tmp_path / "1.json").write_text(json.dumps({"model": "a/b", "results": [{"task": "t", "result": "pass"}]}))
    (tmp_path / "2.json").write_text("broken")
    row = {"task": "t", "group": "tools", "result": "fail", "why": "x", "seconds": 1, "tokens": 5, "calls": []}
    assert "(was pass)" in ev.table([row], ev.last_results(tmp_path, "a/b")) and "(was" not in ev.table([row], ev.last_results(tmp_path, "c/d"))
