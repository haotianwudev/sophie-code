---
name: sophie-code-dev
description: "Develop SOPHIE, the terminal coding agent in this repo. Use before changing any code, test, script or doc here: how it is built, how to extend it, how to test it offline and live, the gotchas already hit, and the definition of done."
---

# Developing SOPHIE

Read `docs/DESIGN.md` from top to bottom first; it is the full developer guide. **§0 Rules for
changing SOPHIE** apply to every change (what SOPHIE must know about a feature, side calls on the
helper, short numbered lists, tests independent of the machine, committing only on a green suite).
- §0 rules for every change
- §2 environment and state
- §3 architecture
- §4 how a turn, the modes and models work, and quant research (datasets, engines, the run store)
- §5 recipes for each extension point
- §6 offline and live testing
- §7 lessons learned
- §9 decisions

Then:

1. Check `docs/PROGRESS.md` for where work stopped and what is next.
2. Make the change through the matching recipe (DESIGN §5). Keep one job per module, and add to a
   registry rather than branching existing code.
3. Run `uv run pytest -q`. If the change touches the model or UI, also run a live check
   (DESIGN §6: `uv run sophie --check`, a one-shot task, or `scripts/dev/pilot.py`).
4. In the same commit: a dated `docs/PROGRESS.md` entry (newest first); `docs/DESIGN.md` if the
   architecture, a workflow or a lesson changed; `docs/MANUAL.md` if users would notice; the page of
   `docs/sophie-wiki/` the change made wrong. Commit only when the suite passes, naming your files.
5. Dependencies only through uv (`uv add`, `uv lock`); commit `uv.lock`.
