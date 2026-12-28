"""The nine steps of a research project (SOPHIE's own wiki, `research/rules`), as one table: what each step does, and what
it leaves in the wiki before the next one starts. `project_update(step=...)` refuses to pass a step whose pages are missing,
and the prompt, `/project check` and the project's page read the same table. A project with step 0 (every project from
before 2026-12-28, and work that is not research) is not held to it.

    unmet(pages, step)      what the steps before `step` should have left and did not: [(problem, fix), ...]
    study_gate(settings)    "" when the open project may set up a study, else why not (for the plugins' study tools)
"""

from __future__ import annotations

from dataclasses import dataclass

from sophie_code.projects.research import METHODS_SECTIONS, PLAN_SECTIONS, TEST_LINES

STUDY_STEP = 5  # the first step that runs anything on the question


@dataclass(frozen=True)
class Step:
    name: str
    do: str
    leaves: str
    needs: tuple[tuple[str, tuple[str, ...]], ...] = ()   # (page role, the parts it must have by now; none: the page itself)


STEPS = (
    Step("Question", "read the conclusions of earlier work first; why it might work, what would prove it wrong, is it worth it if true",
         "the plan page: Question", (("plan", PLAN_SECTIONS[:1]),)),
    Step("See how others did it", "papers, books, videos, web pages, posts, code: their data, method, workflow, validation, result, weak points",
         "the plan page: How others did it, one row per source", (("plan", PLAN_SECTIONS[1:2]),)),
    Step("Compare and choose", "where they agree, what our data can copy, what nobody tested; choose one direction",
         "the plan page: Comparison and choice", (("plan", PLAN_SECTIONS[2:3]),)),
    Step("Data check", "dead companies, publish dates, gaps; set the final test data aside; the smallest edge this data can show",
         "the methods page: Data and Cleaning", (("methods", METHODS_SECTIONS[:2]),)),
    Step("Simple test", "write the stop-or-go rule first; reproduce one known result, then the plainest version of the idea, with costs",
         "the simple-test page with its result and decision", (("test", TEST_LINES),)),
    Step("Detailed research", "commit the full plan first; then sweep settings, combine signals, try ML; count every try",
         "the study records and a complete methods page", (("methods", METHODS_SECTIONS),)),
    Step("Validation", "fair opponent, fresh data, where the profit comes from, someone else tries to break it; open the reserved data once",
         "the grade, on the conclusions page", (("conclusions", ()),)),
    Step("AI as a helper", "optional: dated text into a narrow score, beside the same strategy without AI; only results after the model's cutoff count",
         "a forward record"),
    Step("Freeze and follow forward", "size, worst loss and stop rule in writing; the Monitor card; result line and state",
         "an empty /project check"),
)


def title(step: int) -> str:
    return f"step {step} of {len(STEPS)}: {STEPS[step - 1].name}"


def lacking(pages: list[dict], step: int) -> list[tuple[str, str]]:
    """What step `step` should leave and has not: [(problem, how to fix it), ...]."""
    out = []
    for role, parts in STEPS[step - 1].needs:
        have = [x for x in pages if x["role"] == role]
        topic = "simple-test" if role == "test" else role
        if not have:
            out.append((f"no {topic} page in the wiki", f"project_research_save(topic='{topic}')" + (f" with {', '.join(parts)}" if parts else "")))
            continue
        best = min(have, key=lambda x: len(set(parts) & set(x["missing"])))  # one page that has the parts is enough
        if gone := [s for s in parts if s in best["missing"]]:
            out.append((f"its {topic} page lacks: {', '.join(gone)}", f"fill them in on {best['path']}"))
    return out


def unmet(pages: list[dict], step: int) -> list[tuple[str, str]]:
    return list(dict.fromkeys(x for n in range(1, step) for x in lacking(pages, n)))


def study_gate(settings) -> str:
    slug = getattr(settings, "project", None)
    if not slug:
        return ""
    from sophie_code.projects.store import ProjectStore

    p = ProjectStore(settings.home).get(slug)
    if p is None or not 0 < p.step < STUDY_STEP:
        return ""
    return (f"Error: this project is at {title(p.step)}. A study is set up from step {STUDY_STEP} (Simple test) on: finish the earlier steps, "
            f"then project_update(step={p.step + 1}).")


def section(p, pages: list[dict]) -> dict | None:
    """The steps as a section of the project's page (extensions/viewer.py: sections)."""
    if not p.step:
        return None
    done = p.state != "active"
    rows = []
    for n, s in enumerate(STEPS, 1):
        gone = lacking(pages, n) if n <= p.step else []
        state = "now" if n == p.step and not done else "later" if n > p.step else "missing" if gone else "done"
        rows.append([str(n), s.name, {"state": state}, "; ".join(a for a, _ in gone) if state == "missing" else s.leaves])
    return {"id": "steps", "title": "Research steps", "kind": "table", "columns": ["", "step", "state", "what it leaves"], "rows": rows}
