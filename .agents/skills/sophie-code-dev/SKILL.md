---
name: sophie-code-dev
description: "Develop SOPHIE, the terminal coding agent in this repo, or one of her plugins. Use before changing any code, test, script or doc here: the rules, the high-level design, where each part's detail lives, how to test offline and live, the gotchas already hit, and the definition of done."
---

# Developing SOPHIE

Read `docs/DESIGN.md` first: the entry point and high-level design. **§0 Rules for changing SOPHIE**
apply to every change (what SOPHIE must know about a feature, side calls on the helper, short numbered
lists, tests independent of the machine, committing only on a green suite).
- §0 rules for every change
- §2 environment and state
- §3 high-level design: packages, a turn, registries and plugins, the main designs, dependency rules
- §4 where the detail lives
- §5 decisions

The detail is in SOPHIE's own wiki (its own repo, `F:\workspace\sophie-wiki`), part 2, `wiki/how-to-develop/`:
- `architecture` (every module's job and extension point)
- `core-internals`, `projects-internals`, `quant-internals`
- `plugins`, `research-plugins` (the plugin repos and the kit), `sophie-data-plugin`
- `recipes`, `testing`, `lessons-learned`, `safety`

Part 1, `how-it-works/`, says what each part does for users. Part 3, `research/`, holds the rules, plans and logs of
research: read `research/rules` before any research.

Then:

1. Check `docs/PROGRESS.md` for where work stopped and what is next (`docs/plans/` for plans).
2. Make the change through the matching recipe (`how-to-develop/recipes`). Keep one job per module, and add to
   a registry rather than branching existing code. A piece two plugins need goes in the core.
3. Run `uv run pytest -q`. If the change touches the model or UI, also run a live check
   (`how-to-develop/testing`: `uv run sophie --check`, a one-shot task, or `scripts/dev/pilot.py`).
4. In the same commit:
   - a dated `docs/PROGRESS.md` entry (newest first);
   - `docs/DESIGN.md` if a rule, the high-level design or a decision changed;
   - the `how-to-develop/` page if a module, recipe, test or lesson changed;
   - `docs/MANUAL.md` and the `how-it-works/` page if users would notice.

   Commit only when the suite passes, naming your files.
5. Dependencies only through uv (`uv add`, `uv lock`); commit `uv.lock`.
