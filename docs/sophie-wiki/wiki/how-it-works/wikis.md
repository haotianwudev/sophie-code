---
path: how-it-works/wikis
title: "The two wikis: the user's and SOPHIE's own"
field: how-it-works
type: component
date: 2026-12-25
summary: "SOPHIE reads two LLM Wikis: the user's (wiki_* tools, SOPHIE_WIKI_DIR) for their subject, and her own (sophie_wiki_*) for questions about herself."
labels: ["SOPHIE"]
topics: ["LLM Wiki", "wiki_search", "sophie_wiki", "selfwiki", "quant-wiki"]
related: [how-to-develop/plugins, how-it-works/viewer-overview]
---

## Overview
Both follow the LLM Wiki layout: `wiki/<field>/<slug>.md` pages, `index.md`, `log.md`, a schema.

## The user's wiki
`SOPHIE_WIKI_DIR` (e.g. quant-wiki) or a wiki in the working folder (`extensions/wiki.py`). Tools `wiki_*`:
index, search, section search, outline, read, links, log, lint, and write tools that ask first. Its prompt says
to search the wiki before the web. Browsed in the viewer's Wiki tab.

Research papers in it are run by the [[how-it-works/paper-research|paper research plugin]].

## SOPHIE's own wiki
`docs/sophie-wiki/` in the repo (`extensions/selfwiki.py`): pages like this one, about SOPHIE herself. Read-only
tools `sophie_wiki_*` (made by `make_wiki_tools(prefix=..., read_only=True)`), and a prompt section that sends
questions about SOPHIE there. Developers keep the pages current with the code (see its SCHEMA.md). The viewer's
Wiki tab shows it too: the switch beside the wiki's name, or `/?wiki=sophie` (`UnifiedViewerServer.wiki`).

## Related
- [[how-to-develop/plugins|Plugins]]
