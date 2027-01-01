# SOPHIE — a light terminal coding agent

[![CI](https://github.com/haotianwudev/sophie-code/actions/workflows/ci.yml/badge.svg)](https://github.com/haotianwudev/sophie-code/actions/workflows/ci.yml)

SOPHIE is a small, local-first coding agent for the terminal, built on LangChain
[deepagents](https://github.com/langchain-ai/deepagents). It follows the look and loop of Deep Agents
Code (`dcode`) and Claude Code, but it is small enough to read in one sitting (about 1,600 lines).
It runs on DeepSeek (through Vercel AI Gateway, with a Token Pass) by default, or fully locally on Qwen4 served by llama.cpp.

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
- **Asks when it is unsure:** one question at a time, with a suggested answer it falls back on (and says so) if you are away.
- **Shows its work:** the model's thinking is one folded line (Ctrl+R shows it, streaming in its own colour). A "✻ Doodling…" line shows
  elapsed time and tokens. Tool calls fold open and closed.
- **Plans first when asked:** `/plan` researches read-only and asks you to approve a plan, as in Claude Code.
- **Reads documents and sees pictures:** PDF, Word, Excel, PowerPoint, CSV, Parquet, notebooks; screenshots and charts through the model's vision.
- **Talk to it while it works:** messages typed mid-turn reach it before its next step; `/btw` asks a side question.
- **MCP and SQLite:** external MCP servers (Claude Code's `.mcp.json` format) and read-only SQL on SQLite files, e.g. option data for backtests.
- **Projects:** `/project <name>` keeps a piece of work's skills, progress log, conversations and backtest runs together; next time SOPHIE picks up from the last "Next" steps.
- **Quant research:** name a dataset once (SQLite, Parquet, CSV), then ask for backtests: option strategies through optopsy, stock-selection models through Microsoft qlib (in its own environment). Every result is stored, comparable and comes with its red flags.
- **Remembers:** conversations can be resumed (`/resume`, `sophie -c`). Long-term memory lives in `~/sophie-code-cache/AGENTS.md`.
  It reads the project's `AGENTS.md`/`CLAUDE.md` and skills from `.agents/skills` or `.claude/skills`.
- **Extensible:** model providers, tools, slash commands and plugins are each a registry or an
  entry point. A plugin can add data subagents without SOPHIE knowing about them.

## Install

Needs [uv](https://docs.astral.sh/uv/). SOPHIE runs in its own venv, synced from `uv.lock`.

```bash
git clone https://github.com/haotianwudev/sophie-code && cd sophie-code
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1   # Windows: `sophie` + Desktop shortcut
sh scripts/install.sh                                                 # Linux/macOS: `sophie`
```

## Run

```bash
sophie --check                   # the model answers with a tool call
cd your-project && sophie        # go; `sophie -c` continues the last conversation
```

- **Model.** By default SOPHIE talks to `deepseek/deepseek-v4.1-flash` on Vercel AI Gateway (`VERCEL_AI_GATEWAY_API_KEY` in `.env`); OpenCode Zen still works (`--provider opencode`).
  Local: `--provider llamacpp --model qwen4`; see the manual for setup. Others: `--provider ollama --model qwen3.5:latest`, or
  anything LangChain's `init_chat_model` knows. A Vercel Token Pass works too: `--provider vercel` (`VERCEL_AI_GATEWAY_API_KEY`).
- **Settings, conversations, plans and memory** live in `~/sophie-code-cache/`; edit its `.env`.
- **Inside:** `/plan`, `/skills`, `/resume`, `/help`. Ctrl+C interrupts and Ctrl+D quits.

## Docs

- [docs/MANUAL.md](docs/MANUAL.md): the user manual (commands, keys, configuration, models, plugins)
- [docs/DESIGN.md](docs/DESIGN.md): the entry point for developers: rules, high-level design, decisions
- SOPHIE's own wiki (how each part works, and how to develop it) is a separate local wiki and repo, like the
  user's wiki: `sophie-wiki/` next to this repo, or set `SOPHIE_SELF_WIKI_DIR`. Without it SOPHIE runs, but
  can't answer questions about herself from it
- [docs/PROGRESS.md](docs/PROGRESS.md): progress log: what is done, what is next

## License

MIT
