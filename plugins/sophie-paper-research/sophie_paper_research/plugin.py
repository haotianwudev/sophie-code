"""SOPHIE plugin entry point (`sophie_code.plugins` group): on whenever a wiki is configured."""

from __future__ import annotations

from sophie_paper_research import score as scoring
from sophie_paper_research.library import STAGES, Library
from sophie_paper_research.tools import ASK_BEFORE, board, card, make_tools

PROMPT = """## Paper research (the paper_* tools)
The wiki is the paper library: each paper is a `source` page (`wiki/<field>/<slug>.md`, slug
`<first-author>[-<co-author>]-<year>-<short-title>`) with its PDF in `raw/papers/`. Its stage, score, runs
and verdict live in the page's `paper_*` fields, written only by these tools; never edit those fields, the
Score or Tests sections, or a `*-paper-review` page by hand.

Stages: {stages}.

**Where are we / what next:** `papers_status` (counts, next steps, backlog, recent activity); `paper_list`.
**Add a paper:** `paper_find` (library, backlog, Semantic Scholar + arXiv) → `paper_fetch` the PDF →
`paper_read` it in page ranges, all of it that matters → `paper_save` → `paper_score`.
**Regenerate an old page:** `wiki_read` the old page, `paper_read` the PDF, then `paper_save` in the template;
keep every fact and number of the old page that the paper supports, drop padding and repetition.
**Score** each criterion 1-5 with a reason ({rubric_weights}); be strict, most papers are not a 5:
{rubric}
**Strategy ideas:** `paper_ideas` → draft a spec with `backtest_guide` → `paper_test` (the run is linked to
the paper) → compare with the paper's own numbers → `paper_verdict` (yes / partly / no).
**Backlog:** `paper_candidates` before searching online; `paper_candidate` to add or close one.
Report numbers from the paper or a run exactly; never invent a result, a page or a citation.
"""


def prompt() -> str:
    weights = ", ".join(f"{k} {w}%" for k, w, *_ in scoring.RUBRIC)
    return PROMPT.format(stages=" → ".join(STAGES), rubric=scoring.rubric_text(), rubric_weights=weights)


def _command(lib: Library):
    from sophie_code.extensions.plugins import SlashCommand

    def run(app, arg: str):
        from sophie_code.core.text import numbered
        from sophie_code.ui.commands import listed_item, show_list

        arg = arg.strip()
        if arg in ("next", "status"):
            app.markdown(board(lib))
            return
        if arg == "import":
            app.submit("Import the paper library: run papers_import with dry_run=True, show me the counts, "
                       "and run it for real if I agree.", shown="/papers import")
            return
        slug = listed_item(app, "papers_listing", arg)
        if slug:
            p = lib.get(slug)
            app.markdown(card(p, lib.index.events(p.slug, 8)) if p else f"no paper {slug}")
            return
        papers = lib.sync()
        if arg in STAGES:
            papers = [p for p in papers if p.status == arg]
        elif arg and arg != "all":
            papers = [p for p in papers if arg.lower() in f"{p.title} {p.slug} {p.area}".lower()]
        papers.sort(key=lambda p: (p.score is None, -(p.score or 0), p.path is None, p.title))
        shown = papers if arg else papers[:15]
        app.papers_listing = [p.slug for p in shown]
        app.pick_command = "/papers" if shown else None
        if not shown:
            app.info("no papers match")
            return
        rows = [f"{p.title[:70]} · {p.year or '?'} · {p.status} · {p.score if p.score is not None else '—'}" for p in shown]
        more = f" · {len(papers) - len(shown)} more: /papers all" if len(papers) > len(shown) else ""
        show_list(app, numbered(rows, "type a number for a paper's card · /papers next · /papers <stage>" + more))

    return SlashCommand("/papers", "[n | next | all | <stage> | <words> | import]",
                        "the paper library: numbered by score; a paper's card; what to do next",
                        run, group="Project & knowledge")


def load(ctx):
    from sophie_code.extensions.wiki import WikiStore, resolve_wiki_root

    root = resolve_wiki_root(getattr(ctx.settings, "wiki_dir", None), ctx.cwd)
    if root is None:
        return None
    from sophie_code.extensions.plugins import Plugin

    lib = Library(WikiStore(root), ctx.settings.home)
    return Plugin(name="papers", tools=make_tools(lib, ctx.settings), ask_before=list(ASK_BEFORE),
                  prompt=prompt(), commands=[_command(lib)])
