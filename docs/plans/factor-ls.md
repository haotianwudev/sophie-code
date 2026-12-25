# Plan: factor long/short strategies in qlib (moved)

The plan now lives with the code it describes, in the standalone plugin repo **sophie-factor-research**
(github.com/haotianwudev/sophie-factor-research, `docs/PLAN.md`; progress in `docs/PROGRESS.md`).

What stays in sophie-code is generic: step 1 (v0.25.0), the `fundamentals` and `membership` dataset roles,
bars' `sector`, and point-in-time fields / lenient markets in `build_qlib_data`. Anything else the plugin needs
from the core is added here as an extension point, never as a factor-specific branch. SOPHIE's own wiki page
about it: `how-it-works/factor-research` in SOPHIE's own wiki (`F:\workspace\sophie-wiki`).
