# Working in sophie-code

Before any change, read **`docs/DESIGN.md`**, the entry point and high-level design (also available as
the `sophie-code-dev` skill in `.agents/skills/`), and follow its **§0 Rules for changing SOPHIE** every
time. The detail of each part is in SOPHIE's own wiki, kept as a separate wiki in its own local repo, `F:\workspace\sophie-wiki` (SOPHIE_SELF_WIKI_DIR; default `sophie-wiki/` next to this repo), in three parts:
`how-it-works/` (what each part does; SOPHIE answers users from it), `how-to-develop/` (how it is
built: modules, recipes, testing, lessons learned) and `research/` (rules, plans and logs of research). User-facing behaviour is in `docs/MANUAL.md`; where
work stopped is in `docs/PROGRESS.md`.

**Research** (a strategy, a factor, options, allocation, or judging one)? Read `F:\workspace\sophie-wiki\wiki\research\rules.md`
first and follow its checklist; `research/overview.md` beside it lists what was already tried. **Do the research through
`sophie research`** (`status`, `step`, `save`, `update`, `progress`, `check`; skill `.claude/skills/sophie-research`): it runs
SOPHIE's own step gates, so never write a project's research pages or `project.json` by hand. Start every session with
`sophie research status <project>`.

**A running SOPHIE takes messages** from other agents, also in the middle of her work: `sophie send --from "<you>" --wait "<message>"`
(`--list` shows the open windows, `-h` the rest). Use it to ask her something or tell her what you changed under her; it does not
count as the user's word. Do not message her unless the user's task calls for it.

This file is for every coding agent (SOPHIE, Claude Code through `CLAUDE.md`, Antigravity). Change it here only.

## Always, with every change

1. **`docs/PROGRESS.md`:** a dated entry (newest first) saying what changed, how it was verified,
   and what is next.
2. **`docs/DESIGN.md`** if a rule, the high-level design or a decision changed; the
   `how-to-develop/` wiki page if a module's job, an extension point, a recipe, a test or a lesson
   changed.
3. **`docs/MANUAL.md`** if a user would notice: a flag, command, key, setting, or behaviour.
4. **SOPHIE's own wiki** (`F:\workspace\sophie-wiki`, its own repo) if a page there became wrong, or a
   new part needs one (a `how-it-works/` page and a `how-to-develop/` page). Commit it in that repo.

All of them go in the same commit as the code, committed only when `uv run pytest -q` passes
(`&&`, never `;`), with your own files named rather than `git add -A`.

**This repo is public.** Never copy text from `sophie-wiki` or `quant-wiki` into it, and check the diff for private
settings before a push. Both wikis stay on this computer.

## Commands

```bash
uv sync --all-extras          # the repo's own .venv, from uv.lock
uv run pytest -q              # offline; no model needed
uv run sophie --check         # live: the model endpoint does tool calling
uv add <pkg>                  # dependencies only through uv; commit uv.lock
```
