# SOPHIE — a light terminal coding agent

SOPHIE is a small, local-first coding agent for the terminal, built on LangChain
[deepagents](https://github.com/langchain-ai/deepagents). It follows the look and loop of Deep Agents
Code (`dcode`) and Claude Code, but it is small enough to read in one sitting (about 1,600 lines).
It runs on a local model by default: Qwen4 served by llama.cpp.

```
 ███████  ██████  ██████  ██   ██ ██ ███████
 ██      ██    ██ ██   ██ ██   ██ ██ ██
 ███████ ██    ██ ██████  ███████ ██ █████
      ██ ██    ██ ██      ██   ██ ██ ██
 ███████  ██████  ██      ██   ██ ██ ███████
```

- **Codes in any repo:** it reads, greps, edits with diffs, runs tests and iterates, and keeps a todo list.
- **Asks before it acts:** every file write, edit and shell command needs your approval
  (`Shift+Tab` switches to auto).
- **Shows its work:** the model's thinking streams in its own colour. A "✻ Doodling…" line shows
  elapsed time and tokens. Tool calls fold open and closed.
- **Remembers:** threads can be resumed (`/threads`). Long-term memory lives in `~/.sophie/AGENTS.md`.
  It reads the project's `AGENTS.md`/`CLAUDE.md` and skills from `.agents/skills` or `.claude/skills`.
- **Extensible:** model providers, tools, slash commands and plugins are each a registry or an
  entry point. A plugin can add data subagents without SOPHIE knowing about them.

## Install

```bash
uv tool install "git+https://github.com/haotianwudev/sophie-code"     # puts `sophie` on PATH
# or, from a clone:
uv tool install -e .
```

## Run

```bash
# 1. serve a model (Qwen4-35B-A3B on llama.cpp; see docs/MANUAL.md for the download)
scripts/llama-qwen4.sh            # or scripts\llama-qwen4.ps1 on Windows
# 2. check it does tool calling
sophie --check
# 3. go
cd your-project && sophie
```

Other models: `sophie --provider ollama --model qwen3.5:latest`,
`sophie --provider anthropic --model claude-sonnet-5-6`, or any provider LangChain's `init_chat_model`
knows, once its package is installed.

## Docs

- [docs/MANUAL.md](docs/MANUAL.md): the user manual (commands, keys, configuration, models, plugins)
- [docs/DESIGN.md](docs/DESIGN.md): the high-level design and its extension points
- [docs/PROGRESS.md](docs/PROGRESS.md): progress log: what is done, what is next

## License

MIT
