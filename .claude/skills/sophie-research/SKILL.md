---
name: sophie-research
description: "Do SOPHIE research (a strategy, a factor, options, allocation, or judging one) as Claude Code or another agent: follow the ten research steps through `sophie research`, which runs SOPHIE's own step gates. Use before any research step, any write to a research project's wiki pages, or when asked to continue a research project."
---

# Research through SOPHIE's steps, from outside SOPHIE

SOPHIE holds every research project to ten steps (question, how others did it, compare and choose, data check, simple
stop-or-go test, detailed research, validation, second opinion, AI as a helper, freeze and follow forward). Her own tools
refuse a step until the earlier ones have left their wiki pages, and record the stop-or-go rule before its result. You
reach the same tools with `sophie research`; it needs no model. (Inside SOPHIE herself, use her project tools instead.)

1. **Start of every session:** `sophie research status <project>`. It prints the brief SOPHIE gets: the step, what it
   does, what it leaves, what is still missing, the page template, and where the rules page (`research/rules`) is on
   disk. Read that rules page before working on a step. `sophie research check` lists every project's gaps.
2. **Work on one step only**, then stop and propose the next one. The model never computes results: specs go to
   SOPHIE's engines (`sophie -n "<task>" --project <project>` or the plugin's tools), and every number keeps its caveats.
3. **Write a page** with the template from `status`, to a file, then
   `sophie research save <project> <topic> --title "..." --summary "One sentence." --body page.md`. Topics: `plan`,
   `simple-test`, `methods`, `step-results`, `conclusions`, `second-opinion`. Save the simple-test page with its rule
   **before** the test runs; afterwards add only the result (a changed rule is refused). `step-results` is one page for
   all steps: keep the earlier sections when you save it again. A new study (`step <project> 1` again) has its own page,
   `step-results-2`; the replies name it. Never rewrite an earlier study's page for it.
4. **Move on** with `sophie research step <project> <n>`. Exit code 1 means it was refused: do what the reply names,
   never work around it. Close a weak idea with
   `sophie research update <project> --state closed --outcome "One line on why."`.
5. **Before you stop:** `sophie research progress <project> --summary "..." --done "..." --next "..."`.

Never write `synthesis/<project>-*` pages, `project.json` or `PROGRESS.md` by hand, and never edit a saved rule: the
gates hold only through these commands. A new project is made inside SOPHIE (`/project <name>`), then
`sophie research update <name> --area options|factors|portfolio` starts it at step 1.
