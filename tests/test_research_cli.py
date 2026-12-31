"""`sophie research`: another agent (Claude Code) goes through the same research step gates as SOPHIE, without a model."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sophie_code.projects import research, research_cli
from sophie_code.projects.store import ProjectStore


@pytest.fixture
def env(tmp_path):
    (tmp_path / "u" / "wiki").mkdir(parents=True)
    (tmp_path / "own" / "wiki" / "research").mkdir(parents=True)
    (tmp_path / "own" / "wiki" / "research" / "rules.md").write_text("# Rules\n", encoding="utf-8")
    home = tmp_path / "home"
    ProjectStore(home).create("idea")
    settings = SimpleNamespace(home=home, project=None, wiki_dir=str(tmp_path / "u"), self_wiki_dir=str(tmp_path / "own"), skill_dirs=())

    def sh(*argv):
        return research_cli.run(list(argv), settings, tmp_path)

    return sh, home, tmp_path


PLAN = "\n\n".join(f"## {s}\n\nEnough words to count as written, more than a template." for s in research.PLAN_SECTIONS)


def test_a_research_project_is_led_and_gated_from_the_shell(env, tmp_path):
    sh, home, _ = env
    code, out = sh("update", "idea", "--area", "options")
    assert code == 0 and ProjectStore(home).get("idea").step == 1
    code, out = sh("status", "idea")
    assert code == 0 and "step 1 of 10" in out and str(tmp_path / "own" / "wiki" / "research" / "rules.md") in out
    assert "sophie research step idea 2" not in out and "Never write the research pages" in out
    code, out = sh("step", "idea", "3")
    assert code == 1 and "Nothing was changed" in out and "`sophie research save idea plan`" in out
    assert ProjectStore(home).get("idea").step == 1
    (tmp_path / "plan.md").write_text(PLAN, encoding="utf-8")
    code, out = sh("save", "idea", "plan", "--title", "Plan", "--summary", "S.", "--body", str(tmp_path / "plan.md"))
    assert code == 0 and "Saved" in out and (tmp_path / "u" / "wiki" / "synthesis" / "idea-plan.md").is_file()
    code, out = sh("progress", "idea", "--summary", "Plan written.", "--next", "step-results")
    assert code == 0 and "Plan written." in ProjectStore(home).progress("idea")[-1].summary


def test_an_unknown_project_says_how_to_make_one(env):
    sh, _, _ = env
    code, out = sh("status", "nope")
    assert code == 1 and "idea" in out and "/project nope" in out


def test_sophie_research_is_dispatched_before_the_agent_starts(monkeypatch):
    from sophie_code import cli

    seen = []
    monkeypatch.setattr(research_cli, "main", lambda argv: seen.append(argv) or 0)
    assert cli.main(["research", "check"]) == 0 and seen == [["check"]]


def test_the_skill_and_agents_md_name_the_commands_that_exist():
    from pathlib import Path

    root = Path(__file__).parent.parent
    text = (root / ".claude" / "skills" / "sophie-research" / "SKILL.md").read_text(encoding="utf-8") + (root / "AGENTS.md").read_text(encoding="utf-8")
    cmds = set(research_cli.parser()._subparsers._group_actions[0].choices)
    import re

    named = set(re.findall(r"sophie research (\w+)", text))
    assert named and named <= cmds and {"status", "step", "save"} <= named
