---
path: how-it-works/paper-research
title: "Paper research (sophie-paper-research)"
field: how-it-works
type: component
date: 2026-12-24
summary: "The paper research plugin: papers as wiki pages with paper_* state, a SQLite history and backlog, 13 paper tools, scoring, strategy tests, /papers and the viewer's Papers tab."
labels: ["SOPHIE"]
topics: ["papers", "paper research", "paper_find", "paper_save", "paper_score", "paper_ideas", "paper_test", "/papers", "Papers tab", "score rubric", "backlog"]
related: [how-it-works/quant-research, how-it-works/viewer-overview, how-it-works/wikis, how-to-develop/plugins, how-to-develop/research-plugins]
---

## Overview
The paper library: research papers as pages of the user's wiki, each moving through stages (candidate → fetched → read → summarized → scored → tested → verdict), scored on a fixed rubric, and tested with SOPHIE's own backtests. It comes from the sophie-paper-research plugin and is on whenever a wiki is configured. It has 13 `paper_*` tools, `/papers`, the viewer's Papers tab and a command line, `sophie-papers`. How it is installed and built: [[how-to-develop/research-plugins|Research plugins (for developers)]].

## Where a paper lives
- **The page** `wiki/<field>/<slug>.md` (`type: source`) is the truth: its prose, and its state in flat
  `paper_*` frontmatter keys (`paper_status`, `paper_score`, `paper_scores`, `paper_runs`, `paper_verdict`,
  `paper_holds`, `paper_authors`, `paper_year`, `paper_pdf`, `paper_note`...). `WikiStore.write_page`
  keeps keys it does not manage, so a normal page edit never drops them. The plugin claims the `paper_` prefix in
  `wiki.OWNED_PAGES`, so `wiki_write_page` refuses a paper page and names `paper_save`.
- **The PDF** in `raw/papers/<folder>/<slug>.pdf` (options-vol uses `option-writing/`); raw stays append-only.
- **The database** `SOPHIE_HOME/papers/papers.sqlite`: `papers` (an index rebuilt from the pages by
  `Library.sync`, plus PDFs that have no page yet), `events` (the progress trail), `scores` (history),
  `tests` (runs that test a paper), `candidates` (the backlog, imported from the paper-library project).
- **Backups** of every page before a rewrite in `SOPHIE_HOME/papers/history/`.

## Stages
candidate → fetched → read → summarized → scored → tested → verdict. A stage never moves back
(`library.later`): saving a tested paper's summary again keeps it tested.

## The page template
Header bullets (authors, year and venue, link, PDF), then Overview, Testable Claim, Method and Data, Key
Results, For Our Trading (written by the model), Score and Tests and Verdict (written by code), Citations
to Follow Up (also added to the backlog) and Related Reading. Each field has a review page ranked by
score, written by code (`synthesis/<field>-paper-review`; options: `synthesis/option-writing-paper-review`).

## Tools
`papers_status`, `paper_list`, `paper_find` (library, backlog, Semantic Scholar, arXiv), `paper_fetch`
(asks first), `paper_read`, `paper_save` (asks first), `paper_score`, `paper_ideas`, `paper_test`,
`paper_verdict`, `paper_candidates`, `paper_candidate`, `papers_import` (asks first). `paper_save(pdf=...)` attaches a PDF already in
`raw/` under another name (raw files are never renamed); rewriting an old page adds the code-written
Tests and Verdict section when it is missing.

## Score
Five criteria scored 1-5 by the model with a reason each; code computes 0-100 (`score.RUBRIC`): relevance
30%, evidence 25%, replicable 20%, risk 15%, novelty 10%. High from 70, Medium from 45.

## Strategy ideas and tests
`paper_ideas` ranks scored, untested papers (score plus how replicable they are) and lists SOPHIE's
datasets; the model drafts a spec with `backtest_guide`, `paper_test` runs it like `backtest` and links
the run to the paper; `paper_verdict` records yes / partly / no.

## Viewer: the Papers tab
Library overview (counts by stage, best scored, the rubric, the backlog by topic, recent activity); a
list filtered by area, stage and words; a paper's stages, score and its history, runs (links to the Runs
tab), verdict, page and history; the backlog by topic. Routes `/papers`, `/api/papers`,
`/api/papers/one`, `/api/papers/candidates`.

## Related Reading
- [[how-it-works/wikis|The two wikis]]
- [[how-to-develop/plugins|Plugins and extension points]]
- [[how-it-works/viewer-overview|The viewer]]
- [[how-it-works/quant-research|Quant research]]
