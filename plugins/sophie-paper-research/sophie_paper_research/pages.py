"""The paper page template and the parts of pages written by code (score, tests, the review table).

A paper page, top to bottom:
    bullet header (authors, year and venue, link, PDF)
    ## Overview            plain language, 2-5 lines           (the model)
    ## Testable Claim      one paragraph a backtest could check (the model)
    ## Method and Data     sample, period, method               (the model)
    ## Key Results         the numbers                          (the model)
    ## For Our Trading     how it bears on what the user trades (the model)
    ## Score               the rubric table                     (code, from paper_scores)
    ## Tests and Verdict   linked backtest runs and the verdict (code, from the index)
    ## Citations to Follow Up                                   (the model; also added to the backlog)
    ## Related Reading     links                                (the model + code)
"""

from __future__ import annotations

import re

from sophie_paper_research import score as scoring

MODEL_SECTIONS = ("Overview", "Testable Claim", "Method and Data", "Key Results", "For Our Trading")
CODE_SECTIONS = ("Score", "Tests and Verdict")


def header(p) -> str:
    year = p.year + (f" ({p.venue})" if p.venue else "")
    link = f"[{p.link}]({p.link})" if p.link.startswith("http") else (p.link or "not known")
    pdf = f"`{p.pdf}`" if p.pdf else "not in raw/ yet"
    return "\n".join([f"- **Authors:** {p.authors or 'not known'}", f"- **Year:** {year or 'not known'}",
                      f"- **Link:** {link}", f"- **PDF:** {pdf}"])


def score_section(p, why: dict | None = None) -> str:
    if not p.scores:
        return "Not scored yet."
    rows = ["| Criterion | Weight | Score | Why |", "|---|---:|---:|---|"]
    for k, w, *_ in scoring.RUBRIC:
        if k in p.scores:
            rows.append(f"| {k} | {w}% | {p.scores[k]}/5 | {(why or {}).get(k, '').replace('|', '/')} |")
    return f"**{p.score}/100** ({p.relevance or scoring.relevance_grade(p.score or 0)} relevance)\n\n" + "\n".join(rows)


def tests_section(p, tests: list[dict], runs: dict) -> str:
    if not tests and not p.verdict:
        return "No backtest yet."
    lines = []
    for t in tests:
        r = runs.get(t["run_id"]) or {}
        m = r.get("metrics") or {}
        bits = [f"{k} {m[k]:.2f}" if isinstance(m.get(k), (int, float)) else "" for k in ("sharpe", "cagr", "max_drawdown")]
        lines.append(f"- run `{t['run_id']}` {t['name']}: " + (", ".join(b for b in bits if b) or "see the Runs tab")
                     + (f" — tests: {t['claim']}" if t.get("claim") else ""))
    if p.verdict:
        lines.append(f"\n**Verdict** ({p.holds or 'open'}): {p.verdict}")
    return "\n".join(lines)


def body(p, parts: dict, citations: list[dict], related: list[str], why: dict | None = None,
         tests: list[dict] | None = None, runs: dict | None = None, titles: dict | None = None) -> str:
    out = [header(p), ""]
    for name in MODEL_SECTIONS:
        out += [f"## {name}", (parts.get(name) or "").strip() or "_to do_", ""]
    out += ["## Score", score_section(p, why), "", "## Tests and Verdict", tests_section(p, tests or [], runs or {}), ""]
    out.append("## Citations to Follow Up")
    if citations:
        for c in citations:
            who = ", ".join(x for x in (c.get("authors", ""), str(c.get("year", ""))) if x)
            out.append(f"- **{c.get('title', '').strip()}**" + (f" ({who})" if who else "")
                       + (f" — {c['why'].strip()}" if c.get("why") else ""))
    else:
        out.append("None noted.")
    titles = titles or {}
    out += ["", "## Related Reading"] + [f"- [[{r}|{titles[r]}]]" if titles.get(r) else f"- [[{r}]]" for r in related] + [""]
    return "\n".join(out)


def replace_section(text: str, name: str, content: str) -> str:
    """`## name` up to the next `## ` heading replaced by `content`; added before Citations if missing."""
    pat = re.compile(rf"^## {re.escape(name)}\s*$.*?(?=^## |\Z)", re.M | re.S)
    block = f"## {name}\n{content.strip()}\n\n"
    if pat.search(text):
        return pat.sub(lambda _: block, text, count=1)
    anchor = re.search(r"^## (Citations to Follow Up|Notable Citations to Follow Up|Related Reading)\s*$", text, re.M)
    return text[:anchor.start()] + block + text[anchor.start():] if anchor else text.rstrip() + "\n\n" + block


def section(text: str, name: str) -> str:
    m = re.search(rf"^## {re.escape(name)}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def review_body(area: str, papers: list) -> str:
    """The ranking page of a field: scored papers by score, then the rest by their old grade."""
    order = {"High": 0, "Medium": 1, "Low": 2}
    ranked = sorted(papers, key=lambda p: (p.score is None, -(p.score or 0), order.get(p.relevance, 3), p.title))
    rows = ["| Paper | Year | Score | Relevance | Stage | Why |", "|---|---|---:|---|---|---|"]
    for p in ranked:
        title = p.title.replace("|", "/")
        link = f"[[{p.path}|{title}]]" if p.path else title
        why = (p.claim or p.note or p.summary).replace("|", "/").replace("\n", " ")
        rows.append(f"| {link} | {p.year} | {p.score if p.score is not None else '—'} | {p.relevance or '—'} | "
                    f"{p.status} | {why[:180]} |")
    scored = sum(p.score is not None for p in papers)
    return (f"## Overview\n\nEvery paper in `{area}`, ranked by its score (0-100, the rubric on each page's Score "
            f"section); {scored} of {len(papers)} scored so far. Written by the paper research plugin from the "
            "papers' own pages: change a paper's page (or score), not this table.\n\n" + "\n".join(rows) + "\n")
