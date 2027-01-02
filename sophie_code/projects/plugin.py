"""The built-in project plugin: active only when Settings.project names a project.

Adds a prompt section (what the project is, which skills to read first, where the work stands,
how to save progress, the NotebookLM bundle's state) and four tools:

    project_progress    append an entry to PROGRESS.md (summary, done, next, notes; thread id added)
    project_update      change the description, the default skills, or a research project's area, step, state and result
    project_skill_save  write a skill into the project's skills/ folder (asks first)
    project_bundle      compile bundle.md for NotebookLM; its reply says what to do next (summarize there)
    project_research_save  write a research summary as a page in the user's wiki (the only copy; research.py)
"""

from __future__ import annotations

import re
from typing import Annotated

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from sophie_code.core.ask import with_assumptions
from sophie_code.extensions.plugins import Plugin, PluginContext
from sophie_code.projects import steps
from sophie_code.projects.research import PAPERS_SECTION
from sophie_code.projects.store import ProjectError, ProjectStore, now

PROGRESS_IN_PROMPT = 2500   # characters of the latest progress entry shown in the prompt
EARLIER_IN_PROMPT = 6       # earlier entries listed by headline
SKILL_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def _skills(settings, cwd) -> dict:
    from sophie_code.core.agent import skill_sources
    from sophie_code.extensions.skills import discover

    return {s.name: s for s in discover(skill_sources(settings, cwd))}


def user_wiki(settings, cwd):
    """The user's wiki (SOPHIE_WIKI_DIR, or wiki/ in cwd), where research summaries go; None without one."""
    from sophie_code.extensions.wiki import WikiStore, resolve_wiki_root

    root = resolve_wiki_root(getattr(settings, "wiki_dir", None), cwd)
    return WikiStore(root) if root else None


RULES_PAGE = "research/rules"  # in SOPHIE's own wiki
RESEARCH_START = (f"Next: read `{RULES_PAGE}` in your own wiki (sophie_wiki_read) and follow its ten steps, starting at step 1: the "
                  "question, how others did it (data, method, workflow, validation), compare and choose, data check, a simple stop-or-go test, "
                  "then the detailed research.")


STOP = (" If the answer is no, stop here: write why on the conclusions page, with a section 'Why it differs from the papers' (what they report, "
        "what we found, why they differ), then project_update(state='closed', outcome=...).")
NO_WIKI = "there is no wiki to keep the research pages in: set SOPHIE_WIKI_DIR in SOPHIE's .env (ask the user), then /reload"


def step_text(p, pages: list[dict], has_wiki: bool = True) -> str:
    """Where the research is and what the step still has to leave, for the prompt and project_update's reply."""
    s, gone = steps.STEPS[p.step - 1], steps.lacking(pages, p.step, p.study)
    if not has_wiki:
        return f"Research {steps.title(p.step)}. First: {NO_WIKI}."
    again = f" This is study {p.study} of the project: its step results go on topic `{steps.results_topic(p.study)}`, not on another study's page." if p.study > 1 else ""
    if waiting := steps.open_studies(p):
        again += (" Other studies wait, side by side: " + ", ".join(f"study {n} at step {r['step']}" for n, r in sorted(waiting.items()))
                  + f"; project_update(study=n) brings one into focus.")
    return (f"Research {steps.title(p.step)}.{again} Do: {s.do}. It leaves: {s.leaves}."
            + (" Still to write: " + "; ".join(f"{a} → {b}" for a, b in gone) + "." if gone else "")
            + (f" Its page is written: next, project_update(step={p.step + 1})." if not gone and steps.needs_of(p.step) else
               f" When it is done: project_update(step={p.step + 1})." if not gone and p.step < len(steps.STEPS) else "")
            + (STOP if p.step <= 7 else "") + f" How, with templates: `{RULES_PAGE}` in your own wiki.")


def build_prompt(store: ProjectStore, slug: str, settings, cwd) -> str:
    p = store.get(slug)
    found = _skills(settings, cwd)
    lines = [f"## Project: {p.name}"]
    if p.description:
        lines.append(p.description)
    if p.kind:
        lines.append(f"A research project in the area `{p.kind}` (state: {p.state}). Result so far: {p.outcome or 'not written yet'}."
                     + (f" Followed on the viewer's Monitor tab: {', '.join(p.monitors)}." if p.monitors else ""))
    elif not store.progress(slug):
        lines.append("If this project is research (factors, options, portfolio), set its area first: project_update(area=...). " + RESEARCH_START)
    lines.append(f"Folder: {p.folder or cwd}. Project files (progress, skills): `/~sophie/projects/{slug}/`.")
    if p.skills:
        lines.append("\n**Default skills: read each SKILL.md before you start working on this project.**")
        for name in p.skills:
            s = found.get(name)
            lines.append(f"- `{name}`: {s.virtual_path} — {s.description}" if s else f"- `{name}`: (not found; tell the user)")
    entries = store.progress(slug)
    if entries:
        last = entries[-1]
        body = last.body if len(last.body) <= PROGRESS_IN_PROMPT else last.body[:PROGRESS_IN_PROMPT] + "\n…(see PROGRESS.md)"
        lines += ["", f"**Where the work stands** (latest progress, {last.when}): {last.summary}", body]
        earlier = entries[-1 - EARLIER_IN_PROMPT:-1]
        if earlier:
            lines.append("Earlier: " + "; ".join(f"{e.when[:10]} {e.summary}" for e in reversed(earlier)))
    else:
        lines.append("\nNo progress saved yet: this is the project's first session.")
    from sophie_code.projects.research import METHODS_SECTIONS, pages_by_project, wikis

    stores = wikis(settings, cwd)
    has_wiki, pages = stores[""] is not None, pages_by_project(stores, slug).get(slug, [])
    lines.append("\n**Research summaries go in the wiki, one copy each**: findings, NotebookLM's explanation, a "
                 "study's write-up are saved with project_research_save (a `synthesis` page), never as a file in "
                 "the project folder; the viewer's Projects tab shows the wiki page.")
    if p.kind:
        lines.append(f"**{step_text(p, pages, has_wiki)}**" if p.step and p.state == "active" else
                     f"A new study here starts at step 1 of the ten steps (`{RULES_PAGE}`): project_update(step=1, state='active').")
        lines.append("A research project keeps two pages current: topic `conclusions` (what we know now) and topic `methods`, the "
                     f"technical record, with the sections {', '.join(METHODS_SECTIONS)}. Topic `{steps.results_topic(p.study)}` holds the result of every step of this study, written when the step ends. After a study: rewrite both where they "
                     "changed, then project_update(outcome=..., state=...). The rules and page templates: "
                     f"`{RULES_PAGE}` in your own wiki.")
        from sophie_code.projects.check import project_gaps

        if note := steps.early_note(settings.home, p):
            lines.append(note)
        if gaps := project_gaps(p, pages, has_wiki=has_wiki):
            lines.append("**Still missing in this project** (`/project check`): " + "; ".join(f"{a} → {b}" for a, b in gaps))
    if pages:
        lines.append("This project's research pages: " + "; ".join(f"`{x['path']}` ({x['title']}{', in your own wiki' if x['wiki'] else ''})" for x in pages[:12]))
    from sophie_code.projects.bundle import bundle_status

    b = bundle_status(settings.home, slug)
    if b:
        lines.append(f"\nResearch bundle (for Google NotebookLM): `/~sophie/projects/{slug}/bundle.md`, compiled {b['compiled']}"
                     + (" — out of date (newer progress or runs): refresh it with `project_bundle` before uploading."
                        if b["stale"] else "."))
    lines += ["", "### Working in a project",
              "- At the start of a conversation, use the latest progress (above) and the default skills to "
              "pick up where the work stopped: say what is next and do that one step (or the step the user "
              "names), save progress, then stop and propose the following step. Do not work through the whole "
              "Next list unasked, even when tools are auto-approved.",
              "- Save progress with `project_progress` when a piece of work is finished, before you stop, and "
              "whenever the user says they are done or asks you to save. One line `summary`, `done` items, "
              "concrete `next_steps` (the next session starts from them), `notes` for decisions and gotchas. "
              "Never invent results; point to run ids, files and commits instead of copying numbers.",
              "- Know-how worth reusing in this project goes into a skill with `project_skill_save`; add it to "
              "the defaults with `project_update(add_skills=[...])` if every session needs it.",
              "- Backtests and sweeps run now are tagged with this project automatically.",
              "- NotebookLM: when the user wants this research in NotebookLM, summarized or critiqued there, "
              "`project_bundle` compiles it (skills, progress, tagged runs) into bundle.md; add that as a source "
              "to a temporary notebook (nlm_create, nlm_use, nlm_add_source), then nlm_ask NotebookLM for a summary, report it "
              "back: NotebookLM is used once, nothing of it is saved (the notebook is left; the oldest go at the cap)."]
    return "\n".join(lines)


def make_tools(store: ProjectStore, slug: str, settings, cwd) -> list:
    def wiki_pages() -> list[dict]:
        from sophie_code.projects.research import pages_by_project, wikis

        return pages_by_project(wikis(settings, cwd), slug).get(slug, [])

    def has_wiki() -> bool:
        from sophie_code.projects.research import wikis

        return wikis(settings, cwd)[""] is not None

    @tool
    def project_progress(summary: str, done: list[str] | None = None, next_steps: list[str] | None = None,
                         notes: str = "", config: RunnableConfig = None,
                         state: Annotated[dict | None, InjectedState] = None) -> str:
        """Save the project's progress (appended to its PROGRESS.md, read at the start of every later
        session). summary: one line on where the work stands. done: what was finished. next_steps:
        concrete next actions, in order. notes: decisions, gotchas, pointers (run ids, files); what was assumed
        because the user did not answer a question is added to them."""
        tid = ((config or {}).get("configurable") or {}).get("thread_id", "")
        try:
            notes = with_assumptions(notes, (state or {}).get("messages", []))
            e = store.add_progress(slug, summary, done, next_steps, notes, thread_id=tid)
        except ProjectError as exc:
            return f"Error: {exc}"
        return f"Saved progress for project {slug} ({e.when}): {e.summary}"

    @tool
    def project_update(description: str = "", add_skills: list[str] | None = None,
                       remove_skills: list[str] | None = None, area: str = "", state: str = "", outcome: str = "",
                       monitors: list[str] | None = None, step: int = 0, study: int = 0, clear: list[str] | None = None) -> str:
        """Change this project's description, or its default skills (read at the start of every
        session). Skills are named as /skills lists them. For a research project also: area (options, factors,
        portfolio: which viewer tab shows its results), state (active, paper = rules frozen and followed forward,
        closed), outcome (one line: what came out of it so far) and monitors (the ids of its strategies on the
        viewer's Monitor tab; the whole list), step (1 to 10: where the research is; a step is refused until the
        ones before it have left their wiki pages, and 1 starts a new study, with a step-results page of its own; setting the area of a new project starts at 1),
        study (a project's studies run side by side: study=n brings study n into focus, so step= and the step gates act on it;
        the others wait where they are). An empty argument changes nothing; to empty a field, name it in
        clear (description, area, outcome, monitors)."""
        fields = {"description": "description", "area": "kind", "outcome": "outcome", "monitors": "monitors"}
        if wrong := [c for c in clear or [] if c not in fields]:
            return f"Error: clear takes {', '.join(fields)}, not {', '.join(wrong)}"
        p = store.get(slug)
        kind = area.strip().lower() or p.kind
        known_studies = {p.study, *map(int, p.other_studies or {})}
        if study and study not in known_studies:
            return (f"Error: there is no study {study}; its studies are {', '.join(map(str, sorted(known_studies)))}. "
                    "step=1 starts a new one. Nothing was changed.")
        if study and step == 1 and study != p.study:
            return "Error: give study= to work on an existing study, or step=1 alone to start a new one, not both. Nothing was changed."
        at = (p.step if not study or study == p.study else p.other_studies[str(study)].get("step", 0))  # where that study stands
        on = study or p.study
        if step:
            if not 1 <= step <= len(steps.STEPS):
                return f"Error: step is 1 to {len(steps.STEPS)}"
            if not kind:
                return "Error: only research has steps: set its area too, project_update(area=..., step=1)"
            if step > 1 and not has_wiki():
                return f"Error: {NO_WIKI}. Nothing was changed."
            if step > at and (gone := steps.unmet(wiki_pages(), step, on)):
                return (f"Error: not yet {steps.title(step)}. Earlier steps left undone: " + "; ".join(f"{a} → {b}" for a, b in gone)
                        + ". Nothing was changed.")
        if kind and not p.kind and not step and not p.step:
            step = 1  # an ordinary project becomes research: it is held to the steps from here on
        to, result = state.strip().lower(), " ".join(outcome.split()) or ("" if "outcome" in (clear or []) else p.outcome)
        if kind and to in ("paper", "closed") and to != p.state:
            if not result:
                return f"Error: say what came out of it (outcome=, one line) to set it to {to}. Nothing was changed."
            said = [x for x in wiki_pages() if x["role"] == "conclusions"] if to == "closed" and (step or p.step) and has_wiki() else []
            if said and all(x["missing"] for x in said):  # the user's call, 2026-12-30: a closed result says why it differs from the papers
                return (f"Error: before closing, add '## {PAPERS_SECTION}' to {said[0]['path']}: what the papers report, what we found, and why "
                        "they differ (stocks, years, costs, long-short or buy-only, data). Nothing was changed.")
            if to == "paper" and (step or p.step):  # rules frozen: everything up to the validation is there, and a card follows it
                gone = steps.unmet(wiki_pages(), 8, p.study) if has_wiki() else []
                if not (p.monitors if monitors is None else monitors):
                    gone.append(("no strategy on the Monitor tab", "monitors=[...]"))
                if gone:
                    return "Error: not ready to be followed forward: " + "; ".join(f"{a} → {b}" for a, b in gone) + ". Nothing was changed."
        new_area = bool(area.strip()) and area.strip().lower() != p.kind
        names = list(p.skills)
        known = _skills(settings, cwd)
        missing = [s for s in (add_skills or []) if s not in known]
        for s in add_skills or []:
            if s in known and s not in names:
                names.append(s)
        names = [s for s in names if s not in set(remove_skills or [])]
        emptied = {fields[c]: [] if c == "monitors" else "" for c in clear or []}
        try:
            p = store.update(slug, **{"description": description.strip() or None, "skills": names, "kind": area.strip().lower() or None,
                                      "state": state.strip().lower() or None, "outcome": " ".join(outcome.split()) or None,
                                      "monitors": monitors, "step": step or None,
                                      "study": study or (steps.next_study(p, wiki_pages()) if step == 1 and not study else None), **emptied})
        except ProjectError as exc:
            return f"Error: {exc}"
        out = f"Project {slug}: default skills {', '.join(p.skills) or 'none'}."
        if p.kind:
            out += f" Area {p.kind}, {p.state}. Result: {p.outcome or 'not written yet (outcome=)'}."
        if to == "closed":
            out += " Tick off or drop what is left on your to-do list."
        if step or study:
            out += " " + step_text(p, wiki_pages(), has_wiki()) + (steps.template(step, p.study) if step else "")
        elif new_area:
            out += " " + RESEARCH_START
        return out + (f" Not found (not added): {', '.join(missing)}." if missing else "")

    @tool
    def project_skill_save(name: str, description: str, body: str, default: bool = True) -> str:
        """Write a skill for this project (skills/<name>/SKILL.md in the project folder): reusable
        know-how such as how its data is laid out, the research rules, a workflow. name: lowercase
        with dashes. description: when to use it. body: the Markdown instructions. default=True also
        makes it a default skill, read at the start of every session."""
        name = name.strip().lower()
        if not SKILL_NAME.match(name):
            return "Error: name is lowercase letters, digits and dashes, e.g. spx-data-layout"
        folder = store.skills_dir(slug) / name
        existed = (folder / "SKILL.md").is_file()
        folder.mkdir(parents=True, exist_ok=True)
        desc = " ".join(description.split()).replace('"', "'")
        (folder / "SKILL.md").write_text(f'---\nname: {name}\ndescription: "{desc}"\n---\n\n{body.strip()}\n',
                                         encoding="utf-8")
        newly_default = False
        if default:
            p = store.get(slug)
            if name not in p.skills:
                store.update(slug, skills=[*p.skills, name])
                newly_default = True
        out = f"{'Updated' if existed else 'Created'} project skill {name}."
        if newly_default:
            out += " It is now a default skill: it is listed in the instructions from the next /project open or /reload."
        elif default:
            out += " (already a default skill)"
        return out

    @tool
    def project_bundle() -> str:
        """Compile this project into one bundle.md for Google NotebookLM: description, skills, the
        progress log and the tagged backtest runs (comparison, specs, red flags, sample trades). Use it
        when the user wants the research in NotebookLM or summarized there; the reply says the next steps
        (add it as a source, then ask NotebookLM for a summary)."""
        from sophie_code.projects.bundle import build_bundle

        try:
            path, stats = build_bundle(settings.home, slug)
        except (ProjectError, OSError, ImportError) as exc:
            return f"Error: {exc}"
        from sophie_code.projects.bundle import notebooklm_next

        return (f"Compiled {path} ({stats['runs']} runs, {stats['skills']} skills, {stats['progress_entries']} "
                f"progress entries, {stats['bytes']:,} bytes). {notebooklm_next(str(path))}")

    @tool
    def project_research_save(topic: str, title: str, summary: str, body: str, sources: list[str] | None = None,
                              related: list[str] | None = None, role: str = "") -> str:
        """Save a research summary of this project (a study's findings, NotebookLM's explanation of the
        bundle, what was learned) as a page in the user's wiki: `synthesis/<project>-<topic>`, marked as this
        project's. It is the only copy: don't also write it to a file in the project folder; the Projects tab
        and the Wiki tab both show this page. Saving the same topic again rewrites the page. topic: lowercase
        with dashes (plan, simple-test, methods, step-results (step-results-2 for a second study), conclusions, or a name such as rule-studies). summary: one sentence. body: the Markdown summary
        ($...$ math is fine). sources: where it came from (run ids, notebook, files). related: wiki paths. role: only when the topic does not end in what the page is: conclusions, methods, plan, test
        (e.g. topic simple-test-momentum, role test). Save a simple-test page with its rule before the test runs, and
        again with the result: the rule cannot change then."""
        from sophie_code.projects import research
        from sophie_code.projects.research import save_research

        wiki = user_wiki(settings, cwd)
        if wiki is None:
            return "Error: no wiki (set SOPHIE_WIKI_DIR): research summaries are saved as wiki pages."
        try:
            path, p, note = research.page_path(slug, topic.strip().lower()), store.get(slug), ""
            old_page = wiki.get_page(path)
            is_test = research.role(path, role or str(old_page.raw_frontmatter.get("role") or "" if old_page else "")) == "test"
            if p.step and is_test:  # the rule is fixed before the result is known
                gone, sha, old = research.missing_test(body), research.bar_sha(body), p.bars.get(path)
                if "Result and decision" not in gone:
                    if old and old["sha"] != sha:
                        return ("Error: the rule on this page is not the one saved before the test. Keep those lines as they were and add only "
                                f"the result, or test the new rule on a page of its own (topic {topic}-2). Nothing was changed.")
                    note = "" if old else " This rule was not saved before its result: say so in the conclusions."
            path = save_research(wiki, slug, topic, title, summary, body, sources, related, role)
            if p.step and is_test and gone == ["Result and decision"] and (not old or old["sha"] != sha):
                store.update(slug, bars={**p.bars, path: {"at": now(), "sha": sha}})
                note = " The rule is recorded: it cannot change once the result is in."
        except (ValueError, OSError) as exc:
            return f"Error: {exc}"
        return (f"Saved [[{path}|{title.strip()}]] in the wiki ({wiki.root}). It shows in the Projects tab under "
                "Research. Note it in project_progress (the page path, not a copy)." + note
                + (" " + step_text(p, wiki_pages()) if p.step and p.state == "active" else ""))

    return [project_progress, project_update, project_skill_save, project_bundle, project_research_save]


def load(ctx: PluginContext) -> Plugin | None:
    slug = getattr(ctx.settings, "project", None)
    if not slug:
        return None
    store = ProjectStore(ctx.settings.home)
    p = store.get(slug)
    if p is None:
        raise ProjectError(f"project {slug!r} does not exist (see /project list)")
    entries = store.progress(slug)
    return Plugin(
        name="project",
        tools=make_tools(store, slug, ctx.settings, ctx.cwd),
        ask_before=["project_skill_save"],
        prompt=build_prompt(store, slug, ctx.settings, ctx.cwd),
        status=lambda: f"project {p.name}",
        badge=p.name,
        banner=f"project {p.name}: {len(entries)} progress entr{'y' if len(entries) == 1 else 'ies'}, "
               f"{len(p.skills)} default skill{'s' if len(p.skills) != 1 else ''} (/project)",
    )
