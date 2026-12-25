# Working in sophie-code

Before any change, read **`docs/DESIGN.md`**, the entry point and high-level design (also available as
the `sophie-code-dev` skill in `.agents/skills/`), and follow its **§0 Rules for changing SOPHIE** every
time. The detail of each part is in SOPHIE's own wiki, kept as a separate wiki in its own local repo, `F:\workspace\sophie-wiki` (SOPHIE_SELF_WIKI_DIR; default `sophie-wiki/` next to this repo), in two parts:
`how-it-works/` (what each part does; SOPHIE answers users from it) and `how-to-develop/` (how it is
built: modules, recipes, testing, lessons learned). User-facing behaviour is in `docs/MANUAL.md`; where
work stopped is in `docs/PROGRESS.md`.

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

## Commands

```bash
uv sync --all-extras          # the repo's own .venv, from uv.lock
uv run pytest -q              # offline; no model needed
uv run sophie --check         # live: the model endpoint does tool calling
uv add <pkg>                  # dependencies only through uv; commit uv.lock
```
