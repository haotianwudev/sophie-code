# sophie-paper-research

SOPHIE's paper research plugin: find, fetch, read, summarize, score and backtest research papers, with
the library kept in an LLM Wiki (quant-wiki). A separate package in its own folder, found by SOPHIE through
entry points (`sophie_code.plugins` for the tools and `/papers`, `sophie_code.viewer_tabs` for the
viewer's Papers tab). Installed as sophie-code's `papers` extra (in `all`).

## The model

| What | Where | Written by |
|---|---|---|
| a paper | a `source` page `wiki/<field>/<slug>.md` in the house template | `paper_save` (the model writes the prose) |
| its state | flat `paper_*` frontmatter on that page (`paper_status`, `paper_score`, `paper_scores`, `paper_runs`, `paper_verdict`, …) | the tools only |
| its PDF | `raw/papers/<folder>/<slug>.pdf` (append-only) | `paper_fetch` |
| index, history, backlog | `SOPHIE_HOME/papers/papers.sqlite`: `papers` (rebuilt from the pages), `events`, `scores`, `tests`, `candidates` | the tools |
| a field's ranking | `synthesis/<field>-paper-review` (options-vol: `synthesis/option-writing-paper-review`) | code, from the index |
| page backups | `SOPHIE_HOME/papers/history/` (before every rewrite; a tarball before the import) | the tools |

The page is the truth for a paper's current state; the database keeps what pages cannot: history,
tests and the ~1,200-row backlog. `sync()` rebuilds the index from the pages at any time.

Stages: candidate → fetched → read → summarized → scored → tested → verdict (never moves back).

## Tools (* asks first)

`papers_status`, `paper_list`, `paper_find` (library + backlog + Semantic Scholar + arXiv), `paper_fetch`*,
`paper_read`, `paper_save`*, `paper_score`, `paper_ideas`, `paper_test`, `paper_verdict`,
`paper_candidates`, `paper_candidate`, `papers_import`*.

## Score

Five criteria, 1-5 each, weighted into 0-100 (`score.py` `RUBRIC`): relevance 30%, evidence 25%,
replicable 20%, risk 15%, novelty 10%. High ≥ 70, Medium ≥ 45, else Low.

## Develop

Tests run with SOPHIE's: `uv run pytest` in the sophie-code repo (testpaths include
`plugins/sophie-paper-research/tests`).
