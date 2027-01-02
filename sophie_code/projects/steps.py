"""The ten steps of a research project (SOPHIE's own wiki, `research/rules`), as one table: what each step does, and what
it leaves in the wiki before the next one starts. `project_update(step=...)` refuses to pass a step whose pages are missing,
and the prompt, `/project check` and the project's page read the same table. Every step but the last also writes its result,
decision and where the detail is on one page, `step-results` (`needs_of`), so a project can be followed step by step. Step 1 again starts a new study
(`next_study`), which writes its results on a page of its own, `step-results-2`: an earlier study's page does not count for it. A project with step 0 (every project from
before 2026-12-28, and work that is not research) is not held to it.

    unmet(pages, step, study)   what the steps before `step` should have left and did not: [(problem, fix), ...]
    study_gate(settings)    "" when the open project may set up a study, else why not (for the plugins' study tools)
"""

from __future__ import annotations

import re

from dataclasses import dataclass

from sophie_code.projects.research import METHODS_SECTIONS, PLAN_SECTIONS, RESULT_LINES, RESULT_STEPS, TEST_BAR, TEST_LINES

HELD_FROM = "2026-12-29"  # research projects created from this day on follow the steps; the check says so when one does not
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
    Step("Validation", "fair opponent, fresh data, where the profit comes from, how much known factors explain and what alpha is left, whether a mix of factors is better with it, a fresh session given only the plan, the code and the data tries to break it; open the reserved data once",
         "the grade, on the conclusions page", (("conclusions", ()),)),
    Step("Second opinion", "a model that did not do the work reads the pages: ideas, papers, machine learning, direction, and a check of the work (rules kept, verdicts, sources); open every link that would change a decision; it may send the work back to an earlier step, as a new study with its own pages, earlier verdicts kept",
         "the second-opinion page: its answer, what was repaired, the decision; its ideas not taken up go in the ideas register (idea_save)", (("opinion", ()),)),
    Step("AI as a helper", "optional: dated text into a narrow score, beside the same strategy without AI; only results after the model's cutoff count",
         "a forward record"),
    Step("Freeze and follow forward", "size, worst loss and stop rule in writing; the Monitor card; result line and state",
         "an empty /project check"),
)


def title(step: int) -> str:
    return f"step {step} of {len(STEPS)}: {STEPS[step - 1].name}"


def needs_of(step: int) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """What step `step` leaves: its own pages, and its section on the step-results page."""
    return STEPS[step - 1].needs + ((("results", (RESULT_STEPS[step - 1],)),) if step <= len(RESULT_STEPS) else ())


def results_topic(study: int) -> str:
    return "step-results" + (f"-{study}" if study > 1 else "")


def of_study(pages: list[dict], study: int) -> list[dict]:
    """The pages without the step-results pages of other studies. Study 1 takes any: before studies were counted, a project
    may have numbered its pages by hand."""
    return [x for x in pages if x["role"] != "results" or study <= 1 or x.get("study", 1) == study]


def next_study(p, pages: list[dict]) -> int:
    """The study that `project_update(step=1)` starts: a new one once the current one is past step 1, or was closed there with its result written."""
    ended = p.state != "active" and any(x.get("results") for x in of_study(pages, p.study) if x["role"] == "results")
    if not (p.step > 1 or p.step == 1 and ended):
        return p.study
    return max([p.study, *map(int, getattr(p, "other_studies", None) or {}), *(x.get("study", 1) for x in pages if x["role"] == "results")]) + 1  # never one that is there already


def lacking(pages: list[dict], step: int, study: int = 1) -> list[tuple[str, str]]:
    """What step `step` of study `study` should leave and has not: [(problem, how to fix it), ...]."""
    pages = of_study(pages, study)
    out = []
    for role, parts in needs_of(step):
        have = [x for x in pages if x["role"] == role]
        topic = {"test": "simple-test", "results": results_topic(study), "opinion": "second-opinion"}.get(role, role)
        if not have:
            out.append((f"no {topic} page in the wiki", f"project_research_save(topic='{topic}')" + (f" with {', '.join(parts)}" if parts else "")))
            continue
        best = min(have, key=lambda x: len(set(parts) & set(x["missing"])))  # one page that has the parts is enough
        if gone := [s for s in parts if s in best["missing"]]:
            out.append((f"its {topic} page lacks: {', '.join(gone)}", f"fill them in on {best['path']}"))
    return out


def unmet(pages: list[dict], step: int, study: int = 1) -> list[tuple[str, str]]:
    return list(dict.fromkeys(x for n in range(1, step) for x in lacking(pages, n, study)))


TEMPLATES = {
    1: "## Question\n<what we want to know, why it might work, what would prove it wrong, is it worth it if true>\n\n"
       "## How others did it\n| Source | Data | Method | Workflow | Validation | Result | Weak points |\n|---|---|---|---|---|---|---|\n\n"
       "## Comparison and choice\n- **They agree on:**\n- **Our data can copy:**\n- **Nobody tested:**\n- **We choose:**",
    4: "\n\n".join(f"## {s}" for s in METHODS_SECTIONS),
    5: "\n".join(f"- **{s}:**" for s in TEST_BAR) + "\n- **Result and decision:** (filled in afterwards)",
}


def template(step: int, study: int = 1) -> str:
    """The page a step fills, with exactly the headings and labels the checks look for; and the step's section for step-results."""
    page = {1: "plan", 4: "methods", 5: "simple-test"}.get(step)
    out = f"\n\nTemplate for topic '{page}':\n\n{TEMPLATES[step]}" if page else ""
    if step <= len(RESULT_STEPS):
        out += (f"\n\nWhen the step is done, its section on topic '{results_topic(study)}' (one page for all steps{' of this study' if study > 1 else ''}: keep the earlier sections):\n\n## {RESULT_STEPS[step - 1]}: {STEPS[step - 1].name}\n"
                + "\n".join(f"- **{s}:** {h}" for s, h in zip(RESULT_LINES, ("<what came out, with its numbers, failures included>", "<go on, change or stop, and why>", "<pages, run ids, files>"))))
    return out


def early_runs(home, p) -> int:
    """Designs run for this study before its stop-or-go rule was saved (from the trial ledger). They cannot be undone, so
    this is said on the project's page and in the prompt, and is not a gap to fix. Checks of another run do not count."""
    start = p.reached.get("1")
    if not p.step or not start:
        return 0
    try:
        from pathlib import Path

        from sophie_code.quant.home import QuantHome
        from sophie_code.quant.trials import TrialLedger

        root = Path(home) / "quant"
        ledger = TrialLedger(QuantHome(root=root, data_dir=root, qlib_python=root))
        if not ledger.path.is_file():
            return 0
        saved = [b["at"] for b in p.bars.values() if b["at"] >= start]  # a rule kept in SOPHIE's own wiki has no such record: the step counts
        end = min(saved or [at for n, at in p.reached.items() if int(n) >= STUDY_STEP] or ["9999"])
        return ledger.count_between(p.slug, start, end)
    except ImportError:
        return 0


def early_note(home, p) -> str:
    n = early_runs(home, p)
    return f"{n} design(s) were run before the stop-or-go rule was saved: say so in the conclusions." if n else ""


def run_note(home, slug: str | None) -> str:
    """For the reply of a backtest or sweep: the note above, while the project is not past its simple test."""
    from sophie_code.projects.store import ProjectStore

    p = ProjectStore(home).get(slug) if slug else None
    note = early_note(home, p) if p and 0 < p.step <= STUDY_STEP else ""
    return f"\n\n**The project is at {title(p.step)}.** {note} Write the rule first (project_research_save topic 'simple-test')." if note else ""


def study_gate(settings) -> str:
    slug = getattr(settings, "project", None)
    if not slug:
        return ""
    from sophie_code.projects.store import ProjectStore

    p = ProjectStore(settings.home).get(slug)
    if p is None or not 0 < p.step <= STUDY_STEP:
        return ""
    if p.step == STUDY_STEP:
        from pathlib import Path

        from sophie_code.projects.research import pages_by_project, wikis

        stores = wikis(settings, Path.cwd())
        if stores[""] is None:
            return ""
        tests = [x for x in pages_by_project(stores, slug).get(slug, []) if x["role"] == "test"]
        if any(not set(TEST_BAR) & set(x["missing"]) for x in tests):
            return ""
        return ("Error: write the stop-or-go rule before anything runs: project_research_save(topic='simple-test') with "
                + ", ".join(TEST_BAR) + ".")
    return (f"Error: this project is at {title(p.step)}. A study is set up from step {STUDY_STEP} (Simple test) on: finish the earlier steps, "
            f"then project_update(step={p.step + 1}).")


def section(p, pages: list[dict], home=None) -> dict | None:
    """The steps as a section of the project's page (extensions/viewer.py: sections). A row is [number, name,
    {"state": done | now | later | missing}, its result as Markdown, or what the step leaves]."""
    if not p.step:
        return None
    done, pages = p.state != "active", of_study(pages, p.study)
    # its own page's results win: study 1 also takes a page numbered by hand, but never over its own
    rows, found = [], {k: v for x in sorted(reversed(pages), key=lambda x: x.get("study", 1) == p.study) for k, v in x.get("results", {}).items()}
    for n, s in enumerate(STEPS, 1):
        gone = lacking(pages, n, p.study) if n <= p.step else []
        state = "now" if n == p.step and not done else "later" if n > p.step else "missing" if gone else "done"
        says = "; ".join(a for a, _ in gone) if state == "missing" else found.get(f"Step {n}", s.leaves) if n <= p.step else s.leaves
        if n == STUDY_STEP and home is not None and (note := early_note(home, p)):
            says += ". " + note
        rows.append([str(n), s.name, {"state": state}, says])
    return {"id": "steps", "title": "Research steps" + (f" (study {p.study})" if p.study > 1 else ""), "kind": "steps", "rows": rows}


def done_study(rec: dict) -> bool:
    """A parked study that reached the last step: it is finished, not waiting."""
    return rec.get("step", 0) >= len(STEPS)


def open_studies(p) -> dict[int, dict]:
    """The studies besides the one in focus that are still under way: {number: its record}."""
    return {int(k): v for k, v in (getattr(p, "other_studies", None) or {}).items() if v.get("step") and not done_study(v)}


def _said(pages: list[dict]) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for x in pages:
        if x["role"] == "results":
            out.setdefault(x.get("study", 1), {"path": x["path"], "results": {}})["results"].update(x.get("results") or {})
    return out


def studies_section(p, pages: list[dict], home=None) -> dict | None:
    """One line per study of a project with more than one, oldest first, above the steps: in focus, open or done, how far
    it got, when, its result and its step-results page. Studies run side by side; none hides another."""
    said, kept = _said(pages), p.other_studies or {}
    numbers = sorted({p.study, *map(int, kept), *said})
    if not p.step or len(numbers) <= 1:
        return None
    from sophie_code.core.text import clip

    rows = []
    for st in numbers:
        focus, rec = st == p.study, kept.get(str(st), {})
        got = said.get(st, {"path": "", "results": {}})
        done = sorted(int(k.split()[1]) for k in got["results"] if k.split()[-1].isdigit())
        step = p.step if focus else rec.get("step") or (done[-1] if done else 0)
        state = "in focus" if focus else "done" if step >= len(STEPS) or (not rec and done) else "open"
        when = sorted((p.reached if focus else rec.get("reached") or {}).values())
        # a finished study's verdict is its second opinion or validation (step 9 is mostly "not used"); an open one's is its newest step
        pick = ([n for n in (8, 7) if n in done] if state == "done" else []) or done[::-1]
        last = re.sub(r"\*\*|`", "", got["results"].get(f"Step {pick[0]}", "")) if pick else ""
        result = (rec.get("outcome") if state == "done" else "") or clip(" ".join(last.split()), 300) or "–"
        rows.append([f"Study {st}", state, f"step {step} of {len(STEPS)}" if step else "–",
                     f"{when[0][:10]} to {when[-1][:10]}" if when else "–", result,
                     {"href": f"/?page={got['path']}", "text": "step results"} if got["path"] else "–"])
    return {"id": "studies", "title": f"Studies ({len(numbers)})", "kind": "table",
            "columns": ["Study", "State", "Reached", "When", "Result", "Pages"], "rows": rows}


def earlier_sections(p, pages: list[dict], home=None) -> list[dict]:
    """The other studies' steps, below the one in focus, newest first: an open study's steps as they stand, a finished one's
    results collapsed."""
    if not p.step:
        return []
    from types import SimpleNamespace

    said, kept = _said(pages), p.other_studies or {}
    out = []
    for st in sorted({*map(int, kept), *said} - {p.study}, reverse=True):
        rec = kept.get(str(st), {})
        if rec.get("step") and not done_study(rec):
            sec = section(SimpleNamespace(step=rec["step"], study=st, state="active"), pages)
            out.append({**sec, "id": f"steps-study-{st}", "title": f"Research steps (study {st}, open; project_update(study={st}) works on it)"})
            continue
        found = said.get(st, {}).get("results", {})
        rows = [[str(n), s.name, {"state": "done"}, found[f"Step {n}"]] for n, s in enumerate(STEPS, 1) if f"Step {n}" in found]
        if rows:
            out.append({"id": f"steps-study-{st}", "title": f"Earlier research steps (study {st})", "kind": "steps", "collapsed": True, "rows": rows})
    return out
