# SOPHIE — design

SOPHIE is a light terminal coding agent. It copies the loop and look of Deep Agents Code (`dcode`)
and Claude Code at a much smaller size: about 1,000 lines of Python on top of LangChain
`deepagents`, which provides the agent loop, file tools, shell, todos, subagents, summarisation,
memory and skills. SOPHIE adds a terminal UI, model providers tuned for local models, web tools,
approvals, threads, and a plugin seam.

> Keep this document current. Any change to the architecture, a module's job, or an extension
> point updates this file in the same commit (see AGENTS.md).

## Goals and non-goals

| Goals | Non-goals |
|---|---|
| Code in any local repo: read, edit, run tests, iterate, search the web | Feature parity with `dcode` or Claude Code |
| Run fully local (llama.cpp, Ollama); work with hosted models too | A web UI |
| Approvals before anything changes the machine | Sandboxed execution (the shell runs on the host, behind approvals) |
| Show the model's work: thinking, tool calls, subagent steps | Multi-user or server deployment |
| Extensible without editing core files: providers, tools, commands, plugins | Domain knowledge in the core (it belongs in plugins) |

## Architecture

```
┌─ TERMINAL ────────────────────────────────────────────────────────────────────┐
│  cli.py      argparse · one-shot (-n, piped stdin) · --check · server autostart│
│  tui.py      SophieApp (Textual): banner · transcript · thinking · tool rows · │
│              approvals · todos · "✻ Doodling…" spinner · status bar           │
│  commands.py slash-command registry  (/help /model /think /threads /init ...) │
└───────────────┬───────────────────────────────────────────────────────────────┘
                │ graph.stream(updates | messages | custom, subgraphs=True)
                │ Command(resume=decisions) after an approval
┌─ AGENT ───────┴─ agent.py · build_agent(settings, cwd, as_of, checkpointer) ──┐
│  model ....... models.build_model(settings): provider registry               │
│  tools ....... deepagents built-ins + tools.DEFAULT_TOOLS + plugin tools     │
│  prompt ...... prompts.build_prompt: sections + plugin sections              │
│  backend ..... CompositeBackend                                              │
│                  /          LocalShellBackend(cwd)  or FilesystemBackend     │
│                  /~sophie/  FilesystemBackend(SOPHIE_HOME): memory, skills   │
│  subagents ... general-purpose (deepagents) + plugin subagents               │
│  approvals ... interrupt_on: write_file, edit_file, execute                  │
└───────────────┬───────────────────────────────────────────────────────────────┘
                │ plugins.load_plugins(PluginContext(settings, llm, cwd, as_of))
┌─ PLUGINS ─────┴─ entry point group "sophie_code.plugins", --plugin, SOPHIE_PLUGINS
│  Plugin(subagents, tools, prompt, commands, disable_shell, usage, banner)    │
│  e.g. sophie-pipeline's sophie_agent/deep/plugin.py: the Sophie data agents  │
└───────────────────────────────────────────────────────────────────────────────┘
```

## Modules

| Module | Job | Extension point |
|---|---|---|
| `config.py` | `Settings`: every knob, env defaults, CLI overrides (`with_`) | add a field |
| `models.py` | provider registry: `llamacpp`, `ollama`, `deepseek`, else `init_chat_model`; sampling presets; `check_model`; `ensure_server` | `@register("name", local=True)`, `SAMPLING["family"]` |
| `tools.py` | `web_search` (backend registry), `web_fetch` | append to `DEFAULT_TOOLS`; `@search_backend` |
| `prompts.py` | system prompt from sections | add a section |
| `plugins.py` | `Plugin`, `PluginContext`, discovery and loading | entry point `sophie_code.plugins` |
| `agent.py` | assembles the deep agent; `approve`/`reject` resume helpers | `APPROVAL_TOOLS`, `MEMORY_FILES`, `SKILL_DIRS` |
| `messages.py` | text and thinking out of any provider's messages | new provider formats |
| `threads.py` | sqlite checkpointer, thread ids, recent threads | |
| `commands.py` | slash commands as a registry | `@command("/name", ...)`, `Plugin.commands` |
| `tui.py` | the Textual app | public methods used by commands |
| `cli.py` | `sophie` entry point | flags |

Dependencies point one way: `cli`/`tui` → `commands` → `agent` → `models`/`tools`/`plugins`/`prompts`
→ `config`. Nothing below the UI imports Textual. The one-shot runner and the TUI share `agent.py`.

## A turn, end to end

1. **Input.** `/commands` go to the registry, `!cmd` runs a shell command directly, and `@path`
   attaches a file. Anything else becomes a HumanMessage.
2. **Run.** A worker thread streams the graph (`SqliteSaver` is sync-only, so the UI loop must not
   block). Every UI change returns through `call_from_thread`.
3. **Stream.**
   - `messages` from the top-level `model` node: thinking goes to a lavender `Thinking` block, answer
     text to a Markdown widget.
   - `updates`: tool-call rows and their results, and the todo panel.
   - `custom`: subagent progress events from plugins (`⎿ quant · sql_query`).
4. **Approval.** HITL middleware interrupts on `write_file`/`edit_file`/`execute`. The UI shows a
   diff, a file preview or the command. `y`/`n`/`a` resume with decisions. In auto mode the UI
   approves without asking.
5. **Finish.** If the model ends with no text and no tool call (a thinking model that put its
   answer in its reasoning), the UI says so instead of failing silently.

## Models

- **Default: Qwen4 on llama.cpp** (`llamacpp` provider, `http://127.0.0.1:8080/v1`). This is
  `ChatOpenAI` subclassed to keep `reasoning_content`, which stock ChatOpenAI drops.
  - Thinking is switched per request with `chat_template_kwargs.enable_thinking`.
  - The model card's sampling for Qwen (`SAMPLING["qwen"]`) is sent with each request, so a bare
    `llama-server` works without sampling flags.
- **Context.** For local providers, `Settings.num_ctx` is declared as the model's
  `max_input_tokens`, so deepagents summarises at 85% of the real window. Without it, deepagents
  assumes 170k tokens and the server truncates.
- **Server autostart.** `ensure_server` checks `/v1/models`. If nothing answers and
  `SOPHIE_SERVER_CMD` is set, it starts that command in its own console and waits.
- **Other providers.** `deepseek` uses langchain-deepseek, which keeps deepseek-reasoner's
  thinking. `ollama` sets `num_ctx`. Any other name goes to `init_chat_model`.
- **Plugins share the session model** through `PluginContext.llm`, so a local server never loads
  a second model.

## Safety

| Risk | Control |
|---|---|
| Agent edits files | `write_file`/`edit_file` need approval in ask mode. File tools are virtual-rooted at the workspace (`..`, `~` and absolute paths are blocked). |
| Agent runs a harmful command | `execute` needs approval in ask mode. It is **not sandboxed**. Auto mode is an explicit choice. |
| Non-interactive runs | `-n` rejects every gated call unless `--auto-approve` is passed |
| Point-in-time research | `--as-of`, or a plugin's `disable_shell`, swaps the shell backend for a plain filesystem one |
| Web content as instructions | Fetched pages and search results come back as tool output (data), never as system prompt |

## Decisions

- **deepagents over a hand-rolled loop.** Its middleware already does the hard parts: summarisation,
  tool-call patching after an interrupt, HITL, skills and memory. SOPHIE stays a thin shell.
- **Plugins reach domain agents through `task`.** About 35 data tools would crowd a 32k local
  context. Behind `task` they cost one line per subagent, and the domain agent keeps its own
  guarantees.
- **Registries, not if/else chains**, for providers, search backends and commands, so a new one is
  one decorated function.
- **Sampling in the client, per model family.** Users' existing server scripts work unchanged.
