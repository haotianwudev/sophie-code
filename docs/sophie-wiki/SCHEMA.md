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
  wiki/<field>/<slug>.md
```

## Fields (folders)

| Field | What belongs there |
|---|---|
| `architecture` | the whole: packages, a turn, errors, settings and home folder |
| `interface` | the terminal UI: commands, keys, modes, numbered picks, notes to the model |
| `models` | providers, context windows, the helper model, choosing a model |
| `projects` | projects, progress and auto-save, the NotebookLM research bundle |
| `viewer` | the local web viewer: tabs, each panel, settings, safety |
| `quant` | datasets, engines, runs, sweeps |
| `extensions` | plugins, MCP, the wikis, NotebookLM, Telegram |

## Pages

Frontmatter as WikiStore writes it (`path`, `title`, `field`, `type`, `date`, `summary`, `labels`,
`topics`, `related`). `type`: `overview` (a whole area), `component` (one part: what it shows or
does, where its data comes from, the code), `workflow` (steps across parts), `reference` (lists).

Body: `## Overview`, then sections; name the code (`module.py:function`) so a reader can go further;
end with `## Related` using `[[field/slug|Title]]`.

## Keeping it current

A change that alters what a page says updates the page in the same commit (as DESIGN.md, MANUAL.md
and PROGRESS.md). Write through `WikiStore.write_page` so index.md and log.md stay in sync.
