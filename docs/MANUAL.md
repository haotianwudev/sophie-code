# SOPHIE — user manual

## 1. Install

```bash
uv tool install -e "path/to/sophie-code[all]"   # from a clone; or "git+https://github.com/haotianwudev/sophie-code"
sophie --version
```

`[all]` adds the Ollama, Anthropic and DeepSeek providers. Without it you get llama.cpp and any
OpenAI-compatible server.

## 2. Start the model

SOPHIE defaults to **Qwen4-35B-A3B on llama.cpp** at `http://127.0.0.1:8080/v1`.

1. Get a recent llama.cpp build with Qwen4 support (any release from late 2026). On Windows with
   CUDA, use `llama-<build>-bin-win-cuda-12.4-x64.zip` plus the matching `cudart` zip.
2. Download a quant that fits your machine. Every quant is two files: the weights, and the
   11.5 GB n-gram ("engram") table that lives in RAM.

   ```bash
   hf download unsloth/Qwen4-35B-A3B-GGUF --include "UD-IQ3_S/*" --local-dir ~/models/qwen4
   ```

   For a 12 GB GPU with 32 GB of RAM, UD-IQ3_S or UD-IQ4_XS work.
3. Start the server. The scripts in `scripts/` do this. Set `SOPHIE_GGUF` to the first `.gguf` file,
   and `LLAMA_SERVER` if `llama-server` is not on PATH.

   ```bash
   scripts/llama-qwen4.sh              # Linux/macOS
   scripts\llama-qwen4.ps1             # Windows (PowerShell)
   ```

   Chat templates (`--jinja`) are on by default in current llama.cpp. They are needed for tool calls.
4. Check it: `sophie --check` must print `ok: tool call add(...)`.

**Let SOPHIE start it for you.** Set `SOPHIE_SERVER_CMD` to the command that starts your server.
When `sophie` finds no server, it runs that command in its own window and waits for the model to
load. Windows example (persisted for new terminals):

```powershell
setx SOPHIE_SERVER_CMD "powershell -NoProfile -ExecutionPolicy Bypass -File C:\models\qwen4\start-qwen4.ps1"
```

## 3. Run

```bash
cd your-project
sophie                                   # interactive
sophie -n "add a --verbose flag to cli.py and test it" --auto-approve   # one task, no UI
git diff | sophie -q -n "review this diff"                              # piped input
```

| Flag | Meaning |
|---|---|
| `-n TASK` | run one task without the UI; the answer goes to stdout, progress to stderr |
| `-q` | with `-n`: print only the answer |
| `--auto-approve` | approve edits and shell without asking (with `-n`, gated calls are rejected unless this is set) |
| `--model`, `--provider`, `--base-url` | choose the model (see §6) |
| `--think on/off` | the model's thinking (default on) |
| `--cwd DIR` | the workspace (default: current directory) |
| `--plugin MODULE:ATTR` | load a plugin (repeatable); `--no-plugins` skips installed ones |
| `--as-of YYYY-MM-DD` | point-in-time mode for data plugins; turns the shell off |
| `--check` | one tool-call round trip against the model, then exit |

## 4. The screen

```
 SOPHIE banner · cwd · model · plugins
 > your message
 ▶ ∴ Thought for 3s              ← the model's thinking, in lavender; Ctrl+R keeps these open
 ▶ ● grep(pattern='mean')  ⎿ /mathx.py     ← a tool call; Ctrl+O opens the last one
 ┌ Approve?  [y] yes  [n] no  [a] yes + auto-approve from now on ┐
 │ --- /mathx.py   - old line   + new line                       │
 └───────────────────────────────────────────────────── approved ┘
 answer, rendered as Markdown
 ✻ Doodling…  (12s · ↓ 340 tokens · esc to interrupt)
 ╭ Ask SOPHIE… ╮
 ask before edits/shell · qwen4 · sophie-20261223-1622-e68f · 28,336 tok
```

## 5. Keys and commands

| Key | Action |
|---|---|
| Enter | send |
| Esc | interrupt the current turn |
| Shift+Tab | approval mode: ask / auto |
| y / n / a | answer a pending approval (a = yes, and auto from now on) |
| Ctrl+O | open or close the last tool output |
| Ctrl+R | keep thinking blocks open or folded |
| Ctrl+T | show or hide subagent steps |
| Ctrl+D, Ctrl+C | quit |

| Command | Action |
|---|---|
| `/help` | commands and keys |
| `/clear` | new thread |
| `/threads`, `/threads <n or id>` | list recent threads, or resume one |
| `/model [name [provider]]` | show or switch the model mid-session |
| `/think [on/off]` | show or switch thinking |
| `/mode` | toggle approvals (same as Shift+Tab) |
| `/init` | have SOPHIE write an `AGENTS.md` for this project |
| `/remember [text]` | append to `~/.sophie/AGENTS.md`; with no text, the agent saves what it learned |
| `/agents` | list subagents |
| `/plugins` | loaded plugins and load errors |
| `/tokens` | token usage |
| `/quit`, `/exit` | quit |
| `!cmd` | run a shell command yourself (no model involved) |
| `@path` | attach a file's contents to your message |

## 6. Models

| Provider | Example | Notes |
|---|---|---|
| `llamacpp` (default) | `--model qwen4` | Any OpenAI-compatible server; `--base-url` for another port or host. Aliases: `llama`, `vllm`, `openai-compatible`. |
| `ollama` | `--provider ollama --model qwen3.5:latest` | Sets `num_ctx` from `SOPHIE_NUM_CTX` |
| `deepseek` | `--provider deepseek --model deepseek-reasoner` | Key from `DEEPSEEK_API_KEY`; deepseek-reasoner's thinking is shown |
| anything else | `--provider anthropic --model claude-sonnet-5-6` | Through LangChain's `init_chat_model`; install the provider's package |

For a local model, set `SOPHIE_NUM_CTX` to the context size the server was started with (default
32768). SOPHIE summarises older turns before that fills.

## 7. Web

- `web_search` uses DuckDuckGo with no key. Set `TAVILY_API_KEY` or `BRAVE_API_KEY` to use those
  instead. `SOPHIE_SEARCH=duckduckgo|tavily|brave` forces one.
- `web_fetch` reads a page as plain text.

## 8. Memory, skills, threads

- `~/.sophie/AGENTS.md` is long-term memory, loaded every turn. The project's own `AGENTS.md` and
  `CLAUDE.md` are loaded too.
- Skills come from `~/.sophie/skills/` and the project's `.agents/skills/` or `.claude/skills/`,
  each a folder with a `SKILL.md`. Only names and descriptions sit in the prompt; the body is read
  when needed.
- Threads are saved in `~/.sophie/threads.sqlite` and resumed with `/threads`.

## 9. Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `SOPHIE_MODEL` / `SOPHIE_PROVIDER` | `qwen4` / `llamacpp` | default model |
| `SOPHIE_BASE_URL` / `SOPHIE_API_KEY` | — | endpoint and key for OpenAI-compatible providers |
| `SOPHIE_NUM_CTX` | 32768 | a local model's context window |
| `SOPHIE_THINK` | 1 | 0 turns thinking off |
| `SOPHIE_EXECUTE_TIMEOUT` | 300 | seconds before a shell command is killed |
| `SOPHIE_HOME` | `~/.sophie` | memory, skills, threads |
| `SOPHIE_PLUGINS` | — | extra plugins, `module:attr,module:attr` |
| `SOPHIE_SERVER_CMD` | — | command that starts the local model server |
| `SOPHIE_SEARCH` | auto | force a web search backend |

## 10. Plugins

A plugin adds subagents, tools, prompt text and slash commands from another package:

```python
# my_pkg/sophie_plugin.py
from sophie_code import Plugin, PluginContext

def load(ctx: PluginContext) -> Plugin:
    return Plugin(
        name="mydata",
        subagents=[{"name": "analyst", "description": "Answers questions about our sales data.",
                    "system_prompt": "...", "tools": [...]}],
        prompt="## My data\nDelegate sales questions to `analyst`.",
        banner="mydata  analyst",
    )
```

Register it in the package's `pyproject.toml`:

```toml
[project.entry-points."sophie_code.plugins"]
mydata = "my_pkg.sophie_plugin:load"
```

Then run `sophie` in an environment where both packages are installed. Use `ctx.llm` to share the
session's model. A plugin that fails to load shows under `/plugins`; it never stops SOPHIE.

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `No model server at http://127.0.0.1:8080/v1` | Start llama-server, or set `SOPHIE_SERVER_CMD` |
| `--check` says no tool call | The server needs chat templates (`--jinja`; on by default in current llama.cpp) and a tool-capable model |
| "the model ended without an answer" | The answer stayed in the thinking. Ask again, or `/think off` |
| Replies get cut off or forget early turns | `SOPHIE_NUM_CTX` is larger than the server's `-c`; make them match |
| Slow first reply | The model is loading or the prompt cache is cold; later turns reuse the cache |
