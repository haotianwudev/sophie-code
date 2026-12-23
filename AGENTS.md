# Working in sophie-code

Before any change, read **`docs/DESIGN.md`**, the full developer guide (also available as the
`sophie-code-dev` skill in `.agents/skills/`). User-facing behaviour is in `docs/MANUAL.md`; where
work stopped is in `docs/PROGRESS.md`.

## Always, with every change

1. **`docs/PROGRESS.md`:** a dated entry (newest first) saying what changed, how it was verified,
   and what is next.
2. **`docs/DESIGN.md`** if the architecture, a module's job, an extension point, a workflow, or a
   lesson learned changed.
3. **`docs/MANUAL.md`** if a user would notice: a flag, command, key, setting, or behaviour.

All three go in the same commit as the code.

## Commands

```bash
uv sync --all-extras          # the repo's own .venv, from uv.lock
uv run pytest -q              # offline; no model needed
uv run sophie --check         # live: the model endpoint does tool calling
uv add <pkg>                  # dependencies only through uv; commit uv.lock
```
