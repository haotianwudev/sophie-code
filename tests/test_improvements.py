"""sophie_propose: proposals written like error reports, opened once, the same gap again added to the open one."""

from sophie_code.core import errors, improvements
from sophie_code.tools.improve import make_improve_tools


def test_propose_writes_opens_and_merges(settings, workspace, monkeypatch):
    opened = []
    monkeypatch.setattr(errors, "open_report", lambda path: opened.append(path) or True)
    tool = {t.name: t for t in make_improve_tools(settings, workspace)}["sophie_propose"]
    out = tool.invoke({"title": "options_roll has fixed size", "problem": "VIX-rank sizing could only be tested as a filter",
                       "proposal": "a quantity_expr param over spx_features", "evidence": "study vix-level-2010", "area": "engine"})
    assert "opened for the user" in out and len(opened) == 1
    text = opened[0].read_text(encoding="utf-8")
    assert "status:    open" in text and "area:      engine" in text and "a quantity_expr param" in text
    assert "study vix-level-2010" in text and opened[0].parent == settings.home / "improvements"
    out = tool.invoke({"title": "options_roll has fixed size!", "problem": "again in another study", "proposal": "same"})
    assert out.startswith("Already proposed") and len(opened) == 1          # merged, not opened again
    [(path, title, status, seen)] = improvements.proposals(settings.home)
    assert path == opened[0] and status == "open" and seen == 2 and "again in another study" in path.read_text(encoding="utf-8")
    path.write_text(path.read_text(encoding="utf-8").replace("status:    open", "status:    done"), encoding="utf-8")
    assert improvements.proposals(settings.home) == [] and len(improvements.proposals(settings.home, status="")) == 1
    tool.invoke({"title": "options_roll has fixed size", "problem": "p", "proposal": "q"})
    assert len(opened) == 2                                                  # a handled one does not swallow a new one
    assert tool.invoke({"title": "", "problem": "p", "proposal": "q"}).startswith("Error")


def test_tool_and_prompt_are_wired(settings, workspace):
    from sophie_code.core.prompts import CODING
    from sophie_code.tools import make_workspace_tools

    names = {t.name for t in make_workspace_tools(workspace, None, settings)}
    assert "sophie_propose" in names and "sophie_propose" in CODING
