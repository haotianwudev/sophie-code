"""The paper research tools. The model reads, judges and writes the prose; these do the bookkeeping:
the page template, the paper_* fields, the index and its history, the review table, the backlog."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.tools import tool

from sophie_paper_research import pages as tpl
from sophie_paper_research import score as scoring
from sophie_paper_research import search
from sophie_paper_research.library import STAGES, Library, Paper, later, slugify, stage_index
from sophie_paper_research.migrate import migrate, write_review

# The tools that write to the user's wiki or raw/ (ask/plan modes confirm them).
ASK_BEFORE = ["paper_fetch", "paper_save", "papers_import"]


def candidates_dir(home: Path) -> Path:
    return Path(home) / "projects" / "paper-library" / "candidates"


def fields(p: Paper) -> dict:
    """The paper_* frontmatter of a paper (None removes an empty key)."""
    f = {"paper_status": p.status, "paper_authors": p.authors, "paper_year": p.year, "paper_venue": p.venue,
         "paper_link": p.link, "paper_doi": p.doi, "paper_pdf": p.pdf, "paper_claim": p.claim,
         "paper_relevance": p.relevance, "paper_note": p.note, "paper_verdict": p.verdict, "paper_holds": p.holds,
         "paper_score": p.score, "paper_scores": scoring.as_list(p.scores) if p.scores else None,
         "paper_runs": p.runs or None}
    return {k: (v if v not in ("", [], None) else None) for k, v in f.items()}


def card(p: Paper, events: list[dict] | None = None) -> str:
    lines = [f"**{p.title}** — {p.authors or '?'} ({p.year or '?'})",
             f"stage {p.status} · score {p.score if p.score is not None else '—'} · relevance {p.relevance or '—'} · "
             f"page {p.path or 'none yet'} · PDF {p.pdf or 'none'}"]
    if p.claim:
        lines.append(f"claim: {p.claim}")
    if p.runs:
        lines.append(f"runs: {', '.join(p.runs)}")
    if p.verdict:
        lines.append(f"verdict ({p.holds or 'open'}): {p.verdict}")
    for e in events or []:
        lines.append(f"  {e['ts'][:16].replace('T', ' ')} {e['kind']} {e['detail']}")
    return "\n".join(lines)


def board(lib: Library, area: str = "") -> str:
    papers = [p for p in lib.sync() if not area or p.area == area]
    by = {s: [p for p in papers if p.status == s] for s in STAGES}
    lines = [f"**Papers{' in ' + area if area else ''}: {len(papers)}** · "
             + " · ".join(f"{s} {len(by[s])}" for s in STAGES if by[s])]
    areas = {}
    for p in papers:
        areas[p.area] = areas.get(p.area, 0) + 1
    if not area and len(areas) > 1:
        lines.append("by area: " + ", ".join(f"{a} {n}" for a, n in sorted(areas.items(), key=lambda x: -x[1])))
    todo = []
    no_page = [p for p in papers if not p.path]
    unscored = [p for p in papers if p.path and p.score is None]
    untested = sorted([p for p in papers if p.status == "scored"], key=lambda p: -(p.score or 0))
    no_pdf = [p for p in papers if p.path and not p.pdf]
    if unscored:
        todo.append(f"score {len(unscored)} summarized papers (paper_score), e.g. {unscored[0].slug}")
    if untested:
        todo.append(f"test the best scored ideas (paper_ideas): {', '.join(p.slug for p in untested[:3])}")
    if no_page:
        todo.append(f"summarize {len(no_page)} PDFs that have no page yet (paper_read, then paper_save), "
                    f"e.g. {no_page[0].pdf}")
    if no_pdf:
        todo.append(f"find PDFs for {len(no_pdf)} pages (paper_find, paper_fetch), e.g. {no_pdf[0].slug}")
    topics = lib.index.candidate_topics()
    if topics:
        todo.append(f"backlog: {sum(topics.values())} open candidates ("
                    + ", ".join(f"{t} {n}" for t, n in list(topics.items())[:4]) + ")")
    lines += ["next:"] + [f"- {t}" for t in todo] if todo else []
    ev = lib.index.events(limit=6)
    if ev:
        lines.append("recent: " + "; ".join(f"{e['ts'][5:16].replace('T', ' ')} {e['slug']} {e['kind']}" for e in ev))
    return "\n".join(lines)


def make_tools(lib: Library, settings) -> list:
    store = lib.store

    def get(slug: str) -> Paper | None:
        return lib.get(slug)

    def rewrite(p: Paper, body: str | None = None, note: str = "") -> None:
        """Write a paper's page with its current fields (labels keep one `Relevance:` label)."""
        page = store.get_page(p.path)
        labels = [x for x in page.labels if not x.lower().startswith("relevance:")]
        labels = (labels or ["Research Paper"]) + ([f"Relevance: {p.relevance}"] if p.relevance else [])
        store.write_page(path=p.path, title=page.title, body=page.body if body is None else body,
                         page_type=page.page_type or "source", summary=str(page.raw_frontmatter.get("summary") or ""),
                         labels=labels, topics=page.topics or None, related=page.related or None,
                         sources=page.sources or ([p.pdf] if p.pdf else None), extra=fields(p),
                         log_note=note or f"Updated paper {p.path}")

    def runs_of(p: Paper) -> tuple[list[dict], dict]:
        tests = lib.index.tests(p.slug)
        runs = {}
        try:
            from sophie_code.quant.home import QuantHome
            from sophie_code.quant.store import RunStore

            rs = RunStore(QuantHome.from_settings(settings))
            runs = {t["run_id"]: rs.get(t["run_id"]) for t in tests}
        except Exception:  # noqa: BLE001 - no quant extra: list the run ids without metrics
            pass
        return tests, runs

    @tool
    def papers_status(area: str = "") -> str:
        """The paper library at a glance: how many papers at each stage (candidate, fetched, read, summarized,
        scored, tested, verdict), by area, what to do next, the backlog and recent activity. Start here."""
        return board(lib, area.strip())

    @tool
    def paper_list(stage: str = "", area: str = "", min_score: int = 0, query: str = "", limit: int = 30) -> str:
        """Papers in the library, best score first: slug, year, stage, score, title. Filter by stage, area
        (wiki field, e.g. options-vol), min_score, or words in the title/authors."""
        ps = [p for p in lib.sync() if (not stage or p.status == stage) and (not area or p.area == area)
              and (p.score or 0) >= min_score
              and all(w in f"{p.title} {p.authors} {p.slug}".lower() for w in query.lower().split())]
        ps.sort(key=lambda p: (p.score is None, -(p.score or 0), p.title))
        rows = [f"- {p.slug} · {p.year or '?'} · {p.status} · {p.score if p.score is not None else '—'} · {p.title}"
                for p in ps[:limit]]
        return "\n".join(rows + ([f"({len(ps) - limit} more)"] if len(ps) > limit else [])) or "no papers match"

    @tool
    def paper_find(query: str, online: bool = True, limit: int = 5) -> str:
        """Look for a paper everywhere before adding it: the library (is there a page already?), the
        candidates backlog (is it queued?), and online (Semantic Scholar + arXiv: authors, year, DOI, an open
        PDF link). For SSRN or journal papers not found online, use web_search."""
        words = [w for w in query.lower().split() if len(w) > 2]
        mine = [p for p in lib.papers() if words and sum(w in f"{p.title} {p.authors}".lower() for w in words) >= max(1, len(words) // 2)]
        out = ["**In the library:**"] + ([f"- {p.slug} ({p.status}, page {p.path or 'none'})" for p in mine[:8]] or ["- none"])
        cands = lib.index.candidates(query=" ".join(words[:4]), status="", limit=8)
        out += ["**In the backlog:**"] + ([f"- #{c['id']} [{c['status']}] {c['title']} — {c['authors']} {c['year']} ({c['topic']})"
                                         for c in cands] or ["- none"])
        if online:
            found, problems = search.online(query, limit)
            out += ["**Online:**"] + ([search.fmt(r) for r in found] or ["- nothing found"])
            out += [f"(unavailable: {x})" for x in problems]
        return "\n".join(out)

    @tool
    def paper_fetch(url: str, slug: str, area: str) -> str:
        """Download a paper's PDF into the wiki's raw/papers/<folder>/<slug>.pdf (raw/ is append-only: an
        existing file is never replaced). slug = <first-author>[-<co-author>]-<year>-<short-title>, lowercase
        kebab-case; area = the wiki field the paper belongs to (options-vol, factor-investing, ...). The link
        must be the PDF itself, not a landing page."""
        from sophie_code.tools.web import DownloadError, download

        slug = slugify(slug)
        dest = lib.pdf_target(area.strip(), slug)
        try:
            got = download(url, dest)
        except DownloadError as exc:
            return f"Error: {exc}"
        rel = Path(got["path"]).relative_to(lib.root).as_posix()
        lib.index.event(slug, "fetched", rel)
        p = get(slug)
        if p and p.path:
            p.pdf, p.status = rel, later(p.status, "fetched")
            rewrite(p, note=f"PDF for {p.path} fetched")
        lib.sync()
        return f"saved {rel} ({got['bytes']:,} bytes). Next: paper_read('{slug}') and then paper_save."

    @tool
    def paper_read(slug: str, pages: str = "", max_chars: int = 30000) -> str:
        """Read a paper's PDF (from raw/) in page ranges, e.g. pages="1-6", then "7-14". With no pages it
        reads from the start up to max_chars and says how many pages there are. Read the paper before
        writing or regenerating its page."""
        from sophie_code.tools.documents import read

        p = get(slug)
        if p is None or not p.pdf:
            return f"no PDF for {slug} in raw/ (paper_find to look for one)"
        text = read(lib.root / p.pdf, pages=pages or None, max_chars=max_chars)
        if stage_index(p.status) < stage_index("read"):
            lib.index.event(p.slug, "read", pages or "start")
            if p.path:
                p.status = "read"
                rewrite(p, note=f"Read {p.path}")
        return text

    @tool
    def paper_save(slug: str, area: str, title: str, summary: str, overview: str, claim: str, method: str,
                   results: str, trading: str, authors: str = "", year: str = "", venue: str = "", link: str = "",
                   doi: str = "", citations: list[dict] | None = None, related: list[str] | None = None,
                   topics: list[str] | None = None) -> str:
        """Write (or regenerate) a paper's page in the house template, after reading the paper.
        summary: one sentence. overview: 2-5 plain lines. claim: the testable claim, one paragraph a backtest
        could check. method: data, sample period, method. results: the key numbers, exactly as the paper
        gives them. trading: how it bears on what the user trades, and with which SOPHIE dataset it could be
        tested. citations: [{"title", "authors", "year", "why"}] worth following up (they join the backlog).
        related: wiki paths to link (concept pages, e.g. options-vol/variance-risk-premium). The score, tests
        and review table are kept and written by code. Regenerating an old page: read it first
        (wiki_read) and keep every fact and number it has that the paper supports."""
        slug = slugify(slug)
        old = get(slug)
        path = old.path if old and old.path else f"{area.strip()}/{slug}"
        if old and old.path:
            lib.backup(old.path)
        p = old or Paper(slug=slug, path=path, title=title, area=area.strip())
        if not (old and old.path):
            p.area = area.strip()   # a PDF with no page yet takes the field it is saved under
        pdf = p.pdf or (lib.pdf_target(p.area, slug).relative_to(lib.root).as_posix()
                        if lib.pdf_target(p.area, slug).is_file() else "")
        p.path, p.title, p.pdf, p.claim = path, title, pdf, claim.strip()
        p.authors, p.year = authors or p.authors, str(year or p.year)
        p.venue, p.link, p.doi = venue or p.venue, link or p.link, doi or p.doi
        p.status = later(p.status if old else "fetched", "summarized")
        pages_now = store.load_pages()
        keep = [r.strip().removesuffix(".md") for r in (related or []) if r.strip().removesuffix(".md") in pages_now]
        dropped = [r for r in (related or []) if r.strip().removesuffix(".md") not in pages_now]
        from sophie_paper_research.library import review_page

        rel = list(dict.fromkeys(keep + ([review_page(p.area)] if review_page(p.area) in pages_now else [])))
        hist = lib.index.score_history(slug)
        tests, runs = runs_of(p)
        parts = {"Overview": overview, "Testable Claim": claim, "Method and Data": method, "Key Results": results,
                 "For Our Trading": trading}
        body = tpl.body(p, parts, citations or [], rel, why=hist[-1]["why"] if hist else None, tests=tests, runs=runs,
                        titles={r: pages_now[r].title for r in rel if r in pages_now})
        labels = ["Research Paper"] + ([f"Relevance: {p.relevance}"] if p.relevance else [])
        store.write_page(path=path, title=title, body=body, page_type="source", summary=summary, labels=labels,
                         topics=topics or [x for x in (p.area, p.year) if x], related=rel,
                         sources=[pdf] if pdf else None, extra=fields(p), log_action="ingest" if not old or not old.path else "update")
        added = sum(lib.index.add_candidate(title=c.get("title", ""), authors=c.get("authors", ""),
                                            year=str(c.get("year", "")), why=c.get("why", ""), topic=p.area,
                                            surfaced_by=slug) for c in citations or [])
        lib.index.close_candidate_by_title(title, slug)
        lib.index.event(slug, "summarized", "regenerated" if old and old.path else "new page")
        write_review(lib, p.area, lib.sync())
        lint = store.lint()
        broken = [b for b in lint["broken_links"] if b.startswith(path)]
        return (f"saved {path} (stage {p.status}); {added} citations added to the backlog; review page updated."
                + (f" Not linked (no such page): {', '.join(dropped)}." if dropped else "")
                + (f" Broken links: {broken}" if broken else "")
                + (" Next: paper_score." if p.score is None else ""))

    @tool
    def paper_score(slug: str, relevance: int, evidence: int, replicable: int, risk: int, novelty: int,
                    why: dict) -> str:
        """Score a paper you have read, each criterion a whole number 1-5, with a short reason per criterion
        in `why` ({"relevance": "...", ...}). The 0-100 total is computed from the rubric in your
        instructions; it is stored on the page (Score section, paper_score) and in the score history, and the
        review table is re-ranked. Score again whenever you learn more (e.g. after a backtest)."""
        p = get(slug)
        if p is None or not p.path:
            return f"no page for {slug}: paper_save it first"
        s = {"relevance": relevance, "evidence": evidence, "replicable": replicable, "risk": risk, "novelty": novelty}
        err = scoring.check(s)
        if err:
            return f"Error: {err}"
        p.scores, p.score = s, scoring.total(s)
        p.relevance = scoring.relevance_grade(p.score)
        p.status = later(p.status, "scored")
        page = store.get_page(p.path)
        rewrite(p, tpl.replace_section(page.body, "Score", tpl.score_section(p, why)), note=f"Scored {p.path}: {p.score}")
        lib.index.add_score(p.slug, p.score, s, why or {})
        lib.index.event(p.slug, "scored", str(p.score))
        write_review(lib, p.area, lib.sync())
        return f"{p.slug}: {p.score}/100 ({p.relevance}); review re-ranked."

    @tool
    def paper_ideas(limit: int = 5, area: str = "") -> str:
        """Strategy ideas from the library: the best scored papers not yet tested, with their testable claim
        and how they bear on our trading, plus the datasets SOPHIE has. Pick one, draft a spec with
        backtest_guide, and run it with paper_test so the result is linked to the paper."""
        ps = [p for p in lib.sync() if p.score is not None and stage_index(p.status) < stage_index("tested")
              and (not area or p.area == area)]
        ps.sort(key=lambda p: -(p.score + 5 * p.scores.get("replicable", 0)))
        if not ps:
            return "no scored, untested papers yet (paper_score some first)"
        try:
            from sophie_code.quant import datasets
            from sophie_code.quant.home import QuantHome

            have = ", ".join(d.name for d in datasets.list_datasets(QuantHome.from_settings(settings))) or "none registered"
        except Exception:  # noqa: BLE001
            have = "unknown (quant extra not installed)"
        out = [f"datasets: {have}"]
        for p in ps[:limit]:
            page = store.get_page(p.path)
            trading = tpl.section(page.body, "For Our Trading") or tpl.section(page.body, "Relevance to Personal Trading")
            claim = p.claim or tpl.section(page.body, "Testable Claim") or tpl.section(page.body, "Testable Hypothesis")
            out.append(f"\n**{p.slug}** ({p.score}/100, replicable {p.scores.get('replicable', '?')}/5)\n"
                       f"claim: {claim[:500]}\nfor us: {trading[:400]}")
        return "\n".join(out)

    @tool
    def paper_test(slug: str, spec: dict | str, claim: str = "") -> str:
        """Run a backtest that tests a paper's claim (same spec as `backtest`), and link the run to the paper:
        its page's Tests section, paper_runs, stage `tested`. claim = which claim of the paper this run
        checks. Then compare with the paper's own numbers and record paper_verdict."""
        p = get(slug)
        if p is None or not p.path:
            return f"no page for {slug}"
        try:
            from sophie_code.quant import runner
            from sophie_code.quant.home import QuantHome
            from sophie_code.quant.tools import EXPECTED
        except ImportError:
            return "backtests need the quant extra"
        home = QuantHome.from_settings(settings)
        try:
            run = runner.run_spec(home, spec, project=getattr(settings, "project", None))
        except EXPECTED as exc:
            return f"Error: {exc}"
        except RuntimeError as exc:
            return f"The engine failed: {exc}"
        spec_d = spec if isinstance(spec, dict) else json.loads(spec) if str(spec).strip().startswith("{") else {}
        lib.index.add_test(p.slug, run["run_id"], spec_d.get("name", "") or run.get("spec", {}).get("name", ""), claim)
        p.runs = list(dict.fromkeys(p.runs + [run["run_id"]]))
        p.status = later(p.status, "tested")
        tests, runs = runs_of(p)
        page = store.get_page(p.path)
        rewrite(p, tpl.replace_section(page.body, "Tests and Verdict", tpl.tests_section(p, tests, runs)),
                note=f"Tested {p.path}: run {run['run_id']}")
        lib.index.event(p.slug, "tested", run["run_id"])
        lib.sync()
        return runner.format_run(run, home) + f"\n\nlinked to {p.path}. Next: paper_verdict."

    @tool
    def paper_verdict(slug: str, verdict: str, holds: str) -> str:
        """After testing: does the paper's claim hold in SOPHIE's backtests? holds = yes | partly | no;
        verdict = one or two sentences comparing the paper's numbers with the run's (name the run ids)."""
        holds = holds.strip().lower()
        if holds not in ("yes", "partly", "no"):
            return "Error: holds is yes, partly or no"
        p = get(slug)
        if p is None or not p.path:
            return f"no page for {slug}"
        p.verdict, p.holds, p.status = verdict.strip(), holds, later(p.status, "verdict")
        tests, runs = runs_of(p)
        page = store.get_page(p.path)
        rewrite(p, tpl.replace_section(page.body, "Tests and Verdict", tpl.tests_section(p, tests, runs)),
                note=f"Verdict on {p.path}: {holds}")
        lib.index.event(p.slug, "verdict", holds)
        write_review(lib, p.area, lib.sync())
        return f"{p.slug}: verdict recorded ({holds})."

    @tool
    def paper_candidates(query: str = "", topic: str = "", status: str = "open", limit: int = 20) -> str:
        """The backlog of papers worth getting (~1,200 from citations and the user's research docs): filter
        by words, topic (the backlog's topic names, listed when nothing matches) and status (open, got,
        skipped; "" for all). Check here before searching online."""
        rows = lib.index.candidates(query=query, topic=topic, status=status, limit=limit)
        if not rows:
            return "no candidates match; topics: " + ", ".join(f"{t} ({n})" for t, n in lib.index.candidate_topics().items())
        return "\n".join(f"- #{c['id']} [{c['status']}] {c['title']} — {c['authors']} {c['year']} ({c['topic']}): "
                         f"{c['why'][:160]}" for c in rows)

    @tool
    def paper_candidate(action: str, cid: int = 0, status: str = "", title: str = "", authors: str = "",
                        year: str = "", why: str = "", topic: str = "") -> str:
        """Change the backlog. action="add" with title (+authors, year, why, topic); action="set" with cid and
        status: got (when its page exists), skipped (not worth it, say why in your reply), or open."""
        if action == "add":
            ok = lib.index.add_candidate(title=title, authors=authors, year=year, why=why, topic=topic)
            return "added" if ok else "already in the backlog"
        if action == "set" and cid and status in ("got", "skipped", "open"):
            return "updated" if lib.index.set_candidate(cid, status) else f"no candidate #{cid}"
        return "Error: action is add (with title) or set (with cid and status got|skipped|open)"

    @tool
    def papers_import(dry_run: bool = True) -> str:
        """Bring the hand-made library under the plugin, once: each paper page gets its paper_* fields from
        what it already says (the body is not changed), the old Markdown backlog goes into the candidates
        table, and each field's review page is rewritten from the index. dry_run=True only counts; the real
        run backs the wiki up first."""
        rep = migrate(lib, candidates_dir(settings.home), dry_run=dry_run)
        return json.dumps(rep, indent=1)

    return [papers_status, paper_list, paper_find, paper_fetch, paper_read, paper_save, paper_score, paper_ideas,
            paper_test, paper_verdict, paper_candidates, paper_candidate, papers_import]
