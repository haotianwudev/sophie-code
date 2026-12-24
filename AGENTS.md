# Working in sophie-code

Before any change, read **`docs/DESIGN.md`**, the full developer guide (also available as the
`sophie-code-dev` skill in `.agents/skills/`), and follow its **§0 Rules for changing SOPHIE** every
time. User-facing behaviour is in `docs/MANUAL.md`; where work stopped is in `docs/PROGRESS.md`;
SOPHIE's own wiki (what she answers about herself) is `docs/sophie-wiki/`.

## Always, with every change

1. **`docs/PROGRESS.md`:** a dated entry (newest first) saying what changed, how it was verified,
   and what is next.
2. **`docs/DESIGN.md`** if the architecture, a module's job, an extension point, a workflow, or a
   lesson learned changed.
3. **`docs/MANUAL.md`** if a user would notice: a flag, command, key, setting, or behaviour.
4. **`docs/sophie-wiki/`** if a page there became wrong, or a new part needs one.

All of them go in the same commit as the code, committed only when `uv run pytest -q` passes
(`&&`, never `;`), with your own files named rather than `git add -A`.

## Commands

```bash
uv sync --all-extras          # the repo's own .venv, from uv.lock
uv run pytest -q              # offline; no model needed
uv run sophie --check         # live: the model endpoint does tool calling
uv add <pkg>                  # dependencies only through uv; commit uv.lock
```
