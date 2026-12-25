# SOPHIE wiki: schema

SOPHIE's own wiki: what SOPHIE is, how each part works and how it is built. SOPHIE answers questions
about herself from it (`sophie_wiki_*` tools, `extensions/selfwiki.py`). It is separate from the
user's own wiki (SOPHIE_WIKI_DIR, e.g. quant-wiki).

## Layout

```
docs/sophie-wiki/
  SCHEMA.md     this file
  index.md      catalog of every page (rebuilt by WikiStore.write_page / rebuild_index)
  log.md        append-only trail: `## [YYYY-MM-DD] action | description`
  wiki/how-it-works/<slug>.md     part 1
  wiki/how-to-develop/<slug>.md   part 2
```

## The two parts (folders)

| Part | What belongs there | Read by |
|---|---|---|
| `how-it-works/` | what each part of SOPHIE does and how to use it: a turn, commands, settings, models, projects, the viewer, quant research, the wikis, NotebookLM, Telegram, each research plugin. Name the code only as a pointer. Starts at `how-it-works/overview` | users, and SOPHIE answering them |
| `how-to-develop/` | how each part is built and changed: architecture and modules, core / projects / quant internals, plugins and the research plugin repos, the pipeline's data plugin, recipes, testing, lessons learned, safety, the rules. Starts at `how-to-develop/architecture` | developers (people, Claude Code, agy, SOPHIE changing herself) |

A part that has both gets a page in each, linked both ways (e.g. `how-it-works/quant-research` and
`how-to-develop/quant-internals`). `docs/DESIGN.md` stays the entry point: rules, high-level design,
decisions; the detail lives here.

## Pages

Frontmatter as WikiStore writes it (`path`, `title`, `field`, `type`, `date`, `summary`, `labels`,
`topics`, `related`). `type`: `overview` (a whole area), `component` (one part: what it shows or
does, where its data comes from, the code), `workflow` (steps across parts), `reference` (lists).

Body: `## Overview`, then sections; name the code (`module.py:function`) so a reader can go further;
end with `## Related` using `[[part/slug|Title]]`.

## Keeping it current

A change that alters what a page says updates the page in the same commit (as DESIGN.md, MANUAL.md
and PROGRESS.md). Write through `WikiStore.write_page` so index.md and log.md stay in sync.
