# SOPHIE — progress log

Newest first. Each entry says what changed, how it was verified, and what is next. Keep it current:
every change that ships adds an entry here in the same commit (see AGENTS.md).

## 2026-12-23 — v0.1.0: standalone repo

**What changed**
- Split out of `sophie-pipeline/sophie_agent/deep/` into its own repo and package, `sophie-code`,
  with the `sophie` command. The Sophie data agents became a plugin that stays in sophie-pipeline
  (`sophie_agent/deep/plugin.py`, launched with `sophie-data`).
- Restructured into single-job modules with registries: providers, search backends, slash commands,
  plugins (entry point `sophie_code.plugins`).
- New: the model's thinking streams in its own colour and folds to "∴ Thought for Ns" (Ctrl+R).
- New: a Claude Code-style "✻ Doodling…" spinner with elapsed time and tokens.
- New: `web_search` (DuckDuckGo with no key; Tavily or Brave with a key) and `web_fetch`.
- New: `/init`, `/think`, `/plugins`; `--check`; server autostart (`SOPHIE_SERVER_CMD`).
- New providers: `llamacpp` (default, keeps `reasoning_content`, sends Qwen sampling presets) and
  `deepseek`.
- Docs: README, MANUAL, DESIGN, this log, AGENTS.md.

**Verified**
- `pytest`: 12 offline tests drive the real deepagents graph with a scripted model. They cover
  approval reject/approve, as_of and plugin shell-off, plugin loading, provider registry, reasoning
  extraction and help.
- Live, Qwen4-35B-A3B UD-IQ3_S on llama.cpp b13597 (RTX 4070 Ti 12 GB):
  - `--check` ok.
  - One-shot bug fix (edit, then run pytest, 1 passed) in 23 s.
  - Web question answered from search plus fetch.
  - Headless TUI run with thinking blocks, approvals and the spinner, checked in screenshots.
- Live, DeepSeek (`deepseek-chat`, `deepseek-reasoner`): `--check` ok; the one-shot bug fix passed.
- Live, `sophie-data` (pipeline plugin on Qwen4): a wiki question was delegated to `sophie-core`
  and answered from real pages.
- Server autostart: with the server stopped, `sophie --check` started it and passed in 17 s.

**Next**
- Multi-line prompt input (Shift+Enter) in place of the single-line Input.
- Pass thinking back to Qwen4 between turns (`preserve_thinking`). ChatOpenAI does not send
  `reasoning_content` back today.
- Context meter in the status bar (tokens used / `num_ctx`).
- A plan mode (read-only tools until the user approves a plan), as in Claude Code.
- MCP tools through `langchain-mcp-adapters`, as a built-in plugin.
- Tests for the TUI through Textual's pilot, and CI on GitHub Actions.
