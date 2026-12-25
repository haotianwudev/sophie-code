# Plan: paper research in SOPHIE (proposal, not started)

Written 2026-12-24. Status: **built** (v0.27.0), now its own repo github.com/haotianwudev/sophie-paper-research (v0.27.2). Decisions taken: a separate
package; every area, options first; state in the page frontmatter **and** a SQLite history/backlog; Semantic
Scholar + arXiv **and** web_search; the rubric below; the old library imported, pages regenerated with the
old pages as reference. Not done yet from §3: `pdf_info`, the bundle/NotebookLM lines, helper-model notes
for long papers (§2 `paper_read`). The text below is the proposal as written.

## 1. What exists today

| Piece | Where | State |
|---|---|---|
| The library | quant-wiki: one `type: source` page per paper (55 source pages; 33 cite `raw/papers/`), PDFs in `raw/papers/` (64 files: 24 general, 32 option-writing, 8 portfolio-optimization) | good content, all hand-made by the model |
| The ranking | `synthesis/option-writing-paper-review`: one Markdown table row per paper (relevance High/Medium/Low, rationale, citations surfaced) | option writing only; one coarse grade; edited by hand |
| The recipe | `paper-library` project skill `paper-summary` (6 manual steps: search, get PDF, read, write page, add review row, add citations to backlog, lint) | every step is the model following prose; easy to skip one |
| The backlog | `projects/paper-library/candidates/*.md` (~1,200 rows, 10 topics) + `FOLLOWUP-CANDIDATES.md` | Markdown tables, titles contain `|`, no status per row |
| Progress | `projects/paper-library/PROGRESS.md` (project progress + autosave) | free text; nothing counts papers by stage |
| Reading | `read_document` (PDF pages in ranges) | fine; long papers fill the main model's context |
| Fetching | `web_fetch` refuses non-text content | **cannot download a PDF**; 8 pages say "PDF: not in raw/ yet" |
| Writing | `wiki_write_page` (asks first) | **rewrites the whole frontmatter**: any field it doesn't know (score, status, runs) is dropped on the next update |
| Strategy testing | `backtest`/`sweep`, runs tagged with the open project (`store.tag`) | no link from a run to the paper it tests, nor back |
| Viewer | Wiki tab shows pages; Projects tab shows the project | no view of papers by stage or score, nor of paper → strategy → run |

## 2. Proposal: a `papers` plugin

A built-in plugin (`extensions/papers.py`), on when a wiki is configured. **The wiki stays the library**:
each paper is still its `source` page, and the paper's state lives in that page's frontmatter (one source
of truth, visible in the Wiki tab, kept if SOPHIE is replaced). The plugin turns the manual recipe into
tools that do the bookkeeping in code; the model does the reading, judging and writing.

### Lifecycle (a `status` per paper)
`candidate → fetched → read → summarized → scored → strategy → tested → verdict`

### Frontmatter added to a source page
```yaml
paper:
  status: tested
  authors: "Bates"
  year: 2008
  doi: "10.1016/j.jedc.2007.09.010"
  pdf: raw/papers/option-writing/bates-2008-market-for-crash-risk.pdf
  score: {total: 78, relevance: 5, evidence: 4, replicable: 4, novelty: 3, risk_clarity: 4}
  strategies: [projects/spx-short-put-45dte/strategies/crash-insurance-put]
  runs: [a1b2c3d4]
  verdict: "claim holds in-sample (Sharpe 0.9 vs paper's 1.1); weaker after 2018"
```

### Tools (* = asks first)
| Tool | What it does in code |
|---|---|
| `paper_find(query)` | one answer from the wiki (existing page?), the candidates backlog (already queued?) and an academic search (arXiv + Semantic Scholar APIs, free, no key; `web_search` as fallback): title, authors, year, DOI, open PDF link |
| `paper_fetch(url_or_doi, slug, area)`* | downloads the PDF into `raw/papers/<area>/<slug>.pdf`: checks `%PDF`, a size cap, never overwrites (raw/ stays append-only); sets `status: fetched` |
| `paper_read(slug, pages)` | the PDF in page ranges; for long papers the **helper model** (DESIGN rule 8) makes per-section notes cached in `SOPHIE_HOME/papers/<slug>/notes.md`, so the main model reads notes, not 60 pages |
| `paper_save(slug, …)`* | writes the source page from structured fields (hypothesis, overview, detailed summary, relevance, citations, related) in the fixed template; adds or updates the review row; appends each citation to the matching candidates page (row-safe); runs lint. Replaces skill steps 4-6 |
| `paper_score(slug, relevance, evidence, replicable, novelty, risk_clarity, why)` | the model gives 1-5 per criterion with reasons; code computes the weighted total (0-100), stores it, and redraws the review table sorted by score |
| `paper_strategy(slug)` | from the page's testable hypothesis + `datasets` + `backtest_guide`: a draft spec and a `STRATEGY.md` (same place as the factor-ls plan, `projects/<slug>/strategies/<name>/`); links both ways |
| `backtest` / `sweep` (changed) | accept `paper=<slug>`: the run is tagged with the paper (like a project) and the page's `runs:` updated |
| `paper_verdict(slug, text)` | paper's claim vs SOPHIE's result, from the linked runs' metrics; sets `status: verdict` |
| `papers_status()` | the pipeline board: counts by stage, the top unread candidates, scored-but-untested papers, stale ones |

**Score rubric** (weights in one place, `RUBRIC` in `papers.py`; proposal): relevance to the user's trading 30%,
evidence quality (sample length, out-of-sample, costs) 25%, replicable with data we have 20%, novelty 10%,
risk clearly described 15%.

### Command
`/papers` — numbered (`core/text.py numbered`): title · year · status · score; `/papers <n>` opens the page,
`/papers next` = what to do next (from `papers_status`), `/papers <status>` filters.

### Progress
Each tool that changes a paper's status also leaves a command-style note (`tell`) and, in the open project,
a progress line through the existing autosave path, so "where are we" is answered by `papers_status`
(counts) plus `PROGRESS.md` (decisions). No second progress store.

## 3. Code to change in existing modules

| File | Change | Why |
|---|---|---|
| `extensions/wiki.py` `WikiStore.write_page` | keep frontmatter fields it doesn't manage (merge, not replace); `extra` fields parameter; `pages` payload returns `paper` | otherwise every page update silently drops the score/status |
| `extensions/wiki.py` (store) | `frontmatter(path)` / `set_fields(path, **fields)` for small updates without rewriting the body | status/score changes shouldn't go through a full page write |
| `tools/web.py` | `download(url, dest, kinds, max_bytes)` beside `web_fetch` (same User-Agent, transient-error rules, streaming cap) | `paper_fetch` reuses it; no second HTTP client |
| `tools/documents.py` | `pdf_info(path)`: pages, title, DOI from the first page | `paper_find`/`paper_fetch` fill metadata |
| `quant/runner.py`, `quant/store` | a generic `tags` (project and paper) instead of the project-only `tag` | run ↔ paper links |
| `projects/bundle.py` | for a project with papers: each paper's score, verdict and linked runs | NotebookLM gets the research trail |
| `extensions/notebooklm.py` | `nlm_add` of a paper PDF to the project's notebook (already possible; add a recipe line) | "ask NotebookLM about this paper" |
| `extensions/viewer.py` | **Papers tab**: table (title, year, area, status, score, PDF ✓, runs), filters by status/area/score; detail = the wiki page + score breakdown + linked strategies/runs (links to the Runs tab) + citations; pipeline counts on top | see the whole library and where each paper is |
| `ui/commands.py` | `/papers` | |
| `extensions/plugins.py` | `papers` in `BUILTIN` after `wiki` | |
| `paper-library/skills/paper-summary` | shrinks to "use the paper_* tools", keeps the house style notes | the tools enforce the steps |
| quant-wiki `SCHEMA.md` | document the `paper:` frontmatter block | the wiki's own rules (user's repo: change only with a yes) |
| docs | DESIGN module rows + §0 rule ("a paper's state is its page's frontmatter"), MANUAL section, self-wiki page `extensions/papers`, PROGRESS | rule 17 |
| tests | `test_papers.py` (fetch refuses non-PDF and overwrite, score total, review table rewrite keeps rows with `|`, frontmatter merge keeps unknown fields, run tagged with paper), viewer route test | |

**Migration** (one-off script, read-then-write, backup first like the last migration): read the 40 option-writing
source pages (8 still without a PDF) + review table → fill `paper:` (status `summarized`, relevance → a provisional score,
PDF present or not) so the board starts full, not empty.

## 4. Order of work
1. Frontmatter merge in `WikiStore` + tests (safe on its own, fixes a latent loss).
2. `papers.py`: `paper_find`, `paper_fetch`, `paper_save`, `paper_score`, `papers_status`; `/papers`; migration.
3. `paper_read` with helper-model notes.
4. Run ↔ paper tags; `paper_strategy`, `paper_verdict`.
5. Viewer Papers tab.
6. Bundle / NotebookLM lines; docs and self-wiki throughout.

## 5. Questions for the user
1. Scope: option-writing papers first, or every area of `raw/papers/` from the start?
2. Scores in the page frontmatter (recommended) or a separate database?
3. Academic search: add arXiv + Semantic Scholar (free, no key), or `web_search` only?
4. The rubric and its weights above: keep, or change?
5. The migration writes `paper:` into the 40 existing paper pages in quant-wiki (and SCHEMA.md). OK to do it?
