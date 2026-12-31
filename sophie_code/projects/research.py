"""A project's research summaries live in the user's wiki, one copy each: the project folder holds none.

A summary (a study's findings, NotebookLM's explanation of the research bundle, a write-up of what was learned)
is a `synthesis` page `synthesis/<project>-<topic>` with `project: <slug>` in its frontmatter. The project's
prompt lists those pages, the Projects tab shows them as the wiki has them (the Wiki tab opens the same file),
and the NotebookLM bundle reads them from there. Paper summaries already work this way: each paper is its own
wiki page (sophie-paper-research), which the Papers tab renders.

A page's name says its role: `...-conclusions` (what we know now), `...-methods` (the technical record: METHODS_SECTIONS),
`...-plan` (PLAN_SECTIONS), `...-simple-test` (the stop-or-go page: TEST_LINES), `...-step-results` (what each step found: RESULT_LINES; `...-step-results-2` for the second study), `...-program`, `...-debates`, trials. Pages in SOPHIE's own wiki can carry `project:` too (the long plans do).

    research_pages(store, slug)    the project's pages, newest first
    pages_by_project(wikis)        {project: its pages in every wiki, in reading order}, for the viewer and the check
    save_research(store, slug, …)  write one (the project_research_save tool)
    migrate_files(store, slug, …)  move summary files out of a project folder into pages (one-off)
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

FIELD = "synthesis"
LABEL = "Project Research"
TOPIC = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ROLES = ("conclusions", "results", "methods", "program", "debates", "plan", "test", "opinion", "trials")  # reading order; any other page follows
METHODS_SECTIONS = ("Data", "Cleaning", "Signals and models", "Backtest and costs", "Tests", "Code and rerun", "Known limits")
PLAN_SECTIONS = ("Question", "How others did it", "Comparison and choice")   # steps 1 to 3 (projects/steps.py)
PAPERS_SECTION = "Why it differs from the papers"  # a closed project's conclusions say why its result differs from (or agrees with) the papers it started from
TEST_BAR = ("Known result to reproduce", "Plainest version of our idea", "Data used, data reserved", "Costs", "Smallest edge this data can show",
            "Go on if", "Stop if", "Tries so far, this one included")        # written and saved before the test runs
TEST_LINES = (*TEST_BAR, "Result and decision")
RESULT_STEPS = tuple(f"Step {n}" for n in range(1, 10))   # each step but the last writes its result on the step-results page
RESULT_LINES = ("Result", "Decision", "Detail")


def page_path(slug: str, topic: str) -> str:
    return f"{FIELD}/{slug}-{topic}"


def research_pages(store, slug: str) -> list:
    """Wiki pages that belong to project `slug` (frontmatter `project:`), newest first."""
    if store is None:
        return []
    pages = [p for p in store.load_pages().values() if str(p.raw_frontmatter.get("project") or "") == slug]
    return sorted(pages, key=lambda p: (str(p.raw_frontmatter.get("date") or ""), p.path), reverse=True)


def role(path: str, said: str = "") -> str:
    """What a page is: what it says itself (frontmatter `role:`), else the last or the first word of its name, a version
    left out: spx-methods, trials-risk-models, spx-simple-test-v2."""
    if said in ROLES:
        return said
    words = re.sub(r"-v?\d+$", "", path.rsplit("/", 1)[-1]).split("-")
    return next((w for w in (words[-1], words[0]) if w in ROLES), "")


def label(page: dict, pages: list[dict]) -> str:
    """A page's short name in lists: its role, with the rest of its name when the project has several of that role."""
    if page["role"] and sum(x["role"] == page["role"] for x in pages) == 1:
        return page["role"]
    rest = " ".join(w for w in page["path"].rsplit("/", 1)[-1].split("-") if w != page["role"])
    return f"{page['role']}: {rest}" if page["role"] else rest


def missing_sections(body: str) -> list[str]:
    """The METHODS_SECTIONS a methods page does not have (a heading may say more: "## Data: what we used")."""
    return [s for s in METHODS_SECTIONS if not any(h.startswith(s.lower()) and _written(t) for h, t in _sections(body))]


def _sections(body: str) -> list[tuple[str, str]]:
    """[(heading in lowercase, its text with everything below it), ...]"""
    heads = list(re.finditer(r"^(##+) +(.+)$", body, re.M))
    out = []
    for i, h in enumerate(heads):
        end = next((n.start() for n in heads[i + 1:] if len(n[1]) <= len(h[1])), len(body))
        out.append((h[2].strip().lower(), body[h.end():end]))
    return out


def _hint(text: str) -> bool:
    """Nothing, or a template's hint: <...> or (filled in afterwards). "<0.3" is an answer."""
    return not text.strip() or bool(re.fullmatch(r"<[^<>]*>|\(filled in[^)]*\)", text.strip(), re.S))


def _written(text: str) -> bool:
    """Is there more here than the page template: a hint in <...>, a label with nothing after it, a table with no rows?"""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    rows = [x for x in lines if x.startswith("|")][2:]  # after the header and its rule
    return any(not _hint(c) for x in rows for c in x.strip("|").split("|")) or any(not x.startswith(("|", "<", "#")) and not re.fullmatch(r"[-*] \*\*[^*]+\*\*:?\s*(<.*>)?", x) for x in lines)


def missing_plan(body: str) -> list[str]:
    """The PLAN_SECTIONS a plan page does not have, or has only as an empty template."""
    return [s for s in PLAN_SECTIONS if not any(h.startswith(s.lower()) and _written(t) for h, t in _sections(body))]


def missing_test(body: str) -> list[str]:
    """The TEST_LINES of a stop-or-go page that are not filled in."""
    said = _labels(body)
    return [s for s in TEST_LINES if _hint(said.get(s.lower(), ""))]


def _labels(body: str) -> dict[str, str]:
    """{label in lowercase: its text} of a list of `- **Label:** text`; the text may go on over several lines. A note in
    brackets after the label is allowed and dropped from it, and the colon may close the bold or sit inside a longer bold
    part: `- **Go on if (all three):** ...`, `- **Result and decision (2026-12-29): FAILS.** ...`."""
    parts = re.split(r"^[-*] \*\*([^*:(]+?)(?:\s*\([^)]*\))?(?::\*\*:?|\*\*:?|:)|^#+ .*$", body, flags=re.M)
    return {k.strip().lower(): v.strip() for k, v in zip(parts[1::2], parts[2::2]) if k}


def bar_sha(body: str) -> str:
    """A mark of the stop-or-go rule on the page (TEST_BAR, not the result), to see whether it was changed later."""
    said = _labels(body)
    return hashlib.sha256("\n".join(" ".join(said.get(s.lower(), "").split()) for s in TEST_BAR).encode()).hexdigest()[:16]


def step_results(body: str) -> dict[str, str]:
    """{"Step 1": its result, ...}: the steps whose section has every one of RESULT_LINES filled in."""
    out = {}
    for h, text in _sections(body):
        if m := re.match(r"step (\d+)\b", h):
            said = _labels(text)
            if not any(_hint(said.get(s.lower(), "")) for s in RESULT_LINES):
                out[f"Step {m[1]}"] = " ".join(said["result"].split())
    return out


def study_of(path: str) -> int:
    """The study a step-results page belongs to, from its name: `idea-step-results` 1, `idea-step-results-2` 2."""
    m = re.search(r"-results-v?(\d{1,2})$", path)
    return int(m[1]) if m else 1


def missing_conclusions(body: str) -> list[str]:
    """[PAPERS_SECTION] when a conclusions page does not yet say why its result differs from the papers (checked once the project is closed)."""
    return [] if any(h.startswith(PAPERS_SECTION.lower()) and _written(x) for h, x in _sections(body)) else [PAPERS_SECTION]


def missing_results(body: str) -> list[str]:
    said = step_results(body)
    return [s for s in RESULT_STEPS if s not in said]


MISSING = {"methods": missing_sections, "plan": missing_plan, "test": missing_test, "results": missing_results, "conclusions": missing_conclusions}  # by page role: what the page still lacks


def wikis(settings, cwd) -> dict:
    """{"": the user's wiki, "sophie": SOPHIE's own}, None for one this machine does not have."""
    from sophie_code.extensions import selfwiki
    from sophie_code.extensions.wiki import WikiStore, resolve_wiki_root

    user, own = resolve_wiki_root(getattr(settings, "wiki_dir", None), cwd), selfwiki.find_root(getattr(settings, "self_wiki_dir", None))
    return {"": WikiStore(user) if user else None, "sophie": WikiStore(own) if own else None}


def pages_by_project(stores: dict, only: str = "") -> dict[str, list[dict]]:
    """Each project's pages in every wiki of `stores` ({key: store or None}), in reading order, without their text; `only`: just that project's."""
    out: dict[str, list[dict]] = {}
    for key, store in stores.items():
        for p in store.load_pages().values() if store is not None else ():
            slug = str(p.raw_frontmatter.get("project") or "")
            if slug and only in ("", slug):
                r = role(p.path, str(p.raw_frontmatter.get("role") or ""))
                out.setdefault(slug, []).append({"wiki": key, "path": p.path, "title": p.title, "summary": p.summary, "date": p.date, "role": r,
                                                 "missing": MISSING[r](p.body) if r in MISSING else [],
                                                 **({"results": step_results(p.body), "study": study_of(p.path)} if r == "results" else {})})
    for pages in out.values():
        pages.sort(key=lambda x: (ROLES.index(x["role"]) if x["role"] else len(ROLES), x["wiki"], x["path"]))
        for x in pages:
            x["label"] = label(x, pages)
    return out


def save_research(store, slug: str, topic: str, title: str, summary: str, body: str,
                  sources: list[str] | None = None, related: list[str] | None = None, role: str = "") -> str:
    """Write (or rewrite) the project's summary page for `topic`; returns its wiki path. `role`: one of ROLES, when the topic does not say it."""
    topic = topic.strip().lower()
    if not TOPIC.match(topic):
        raise ValueError("topic: lowercase letters, digits and dashes, e.g. rule-studies or notebooklm-explanation")
    if role and role not in ROLES:
        raise ValueError(f"role is one of {', '.join(ROLES)}")
    if len(body.strip()) < 40:
        raise ValueError("body: the summary itself (Markdown), not a pointer to a file")
    path = page_path(slug, topic)
    known = set(store.load_pages())
    store.write_page(path=path, title=title.strip(), body=body, page_type="synthesis", summary=summary.strip(),
                     labels=[LABEL], topics=[slug], related=[r for r in (related or []) if r in known],
                     sources=sources or None, extra={"project": slug, **({"role": role} if role else {})}, log_action="query",
                     log_note=f"research summary for project {slug}: {title.strip()}")
    return path


def migrate_files(store, slug: str, files: dict[str, tuple[str, str, Path]]) -> list[str]:
    """Move summary files into wiki pages: {topic: (title, summary, file)}. Each file is deleted once its page
    is written, so one copy is left. Returns the page paths."""
    done = []
    for topic, (title, summary, f) in files.items():
        body = Path(f).read_text(encoding="utf-8")
        body = re.sub(r"\A# [^\n]*\n+", "", body)  # the page title is the heading
        done.append(save_research(store, slug, topic, title, summary, body))
        Path(f).unlink()
    return done
