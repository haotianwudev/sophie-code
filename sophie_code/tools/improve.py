"""sophie_propose: SOPHIE proposes a change to herself, written and opened for the user like an error report
(core/improvements.py)."""

from __future__ import annotations

from pathlib import Path

from langchain_core.tools import tool

from sophie_code.core import errors, improvements


def make_improve_tools(settings, cwd: Path) -> list:
    @tool
    def sophie_propose(title: str, problem: str, proposal: str, evidence: str = "", area: str = "other") -> str:
        """Propose an improvement to SOPHIE herself whenever her own tools, engines, data or instructions held you
        back: you needed a workaround, tested a proxy for something a tool cannot do, missed a feature or a
        dataset, or a tool's reply or the instructions misled you. Finish the task as well as you can first; this
        does not stop it. One call per distinct issue. title: a short name of the gap (the same title again adds
        to the open proposal instead of making a new one). problem: what you could not do and what it cost.
        proposal: the concrete change (which tool, engine, dataset or instruction, and what it should do).
        evidence: where it happened (the task, run ids, the tool reply). area: tools, engine, data, prompt, docs,
        plugin, ui or other. The proposal is saved in SOPHIE_HOME/improvements/ and opened for the user; say in
        your answer what you proposed."""
        if not title.strip() or not problem.strip() or not proposal.strip():
            return "Error: title, problem and proposal are all needed."
        path, new = improvements.propose(settings, title, problem, proposal, evidence, area.strip().lower(), cwd)
        if new:
            errors.open_report(path)
            return f"Proposal saved and opened for the user: {path}. Mention it in your answer, then go on with the task."
        return f"Already proposed (still open): {path}; this occurrence was added to it. Go on with the task."

    return [sophie_propose]
