# Working in sophie-code

Read `docs/DESIGN.md` first; it is the map. User-facing behaviour is in `docs/MANUAL.md`.

## Always, with every change

1. **Update `docs/PROGRESS.md`:** a dated entry (newest first) saying what changed, how it was
   verified, and what is next.
2. **Update `docs/DESIGN.md`** if the change touches the architecture, a module's job, an extension
   point, or a design decision.
3. **Update `docs/MANUAL.md`** if a user would notice the change: a flag, command, key, env var, or
   behaviour.

All three go in the same commit as the code.

## Conventions

- One job per module. A new provider, search backend, slash command or tool is one decorated
  function in its registry, not a branch in existing code.
- Nothing below `tui.py`/`cli.py` imports Textual.
- Domain knowledge (data sources, company tools) belongs in plugins, not in the core.

## Commands

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv -e ".[dev,all]"
.venv/Scripts/python -m pytest -q        # offline; no model needed
sophie --check                           # live: the model endpoint does tool calling
```
