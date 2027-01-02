# SOPHIE — user manual

## 1. Install

SOPHIE runs in its own Python environment, managed by [uv](https://docs.astral.sh/uv/) from the
repo's `uv.lock`.

```powershell
git clone https://github.com/haotianwudev/sophie-code
cd sophie-code
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1 -StartIn C:\your\projects   # Windows
sh scripts/install.sh                                                                            # Linux/macOS
```

The installer does three things:

1. Syncs the repo's own `.venv` from `uv.lock`.
2. Puts a `sophie` launcher in `~/.local/bin`. It syncs the venv from the lock, then runs
   `uv run --no-sync --project <repo> python -m sophie_code`. When another SOPHIE window holds the venv's files
   the sync fails; the launcher says so and starts the installed version (close the other windows to update).

**Several windows at once** are fine: conversations, projects, the run store, datasets, settings, the wiki and
proposals are shared, and every change to a shared file is made under a lock all windows honour, so no window
loses another's change. Two windows running the same backtest spec: the second waits and reuses the first's
result. Telegram belongs to one window at a time: the first to run `/remote on`. One study is best driven from one window (its state is saved whole).
3. On Windows, adds a **SOPHIE shortcut to the Desktop**, which opens SOPHIE in Windows Terminal in
   the `-StartIn` folder.

`~/.local/bin` must be on PATH. Then type `sophie` in any terminal.

**New code.** SOPHIE looks for new code on GitHub, and in her own folder, 20 seconds after she starts and every 30 minutes.
When there is some, the status bar says `new code: /upgrade`.
- **`/upgrade`** lists what is new, restarts her on it and comes back to the same conversation, project, mode and unsent text, and
  Telegram if it was on. A turn that is running finishes first. You can send `/upgrade` from the phone too.
- **`/upgrade <branch>`** runs the code of another branch, for example to try a change before it is merged. She stays on that branch, and follows
  it, until `/upgrade` or `/upgrade main` brings her back to `main`. It changes the branch of her folder; uncommitted work there is kept, and she
  refuses when it is in the way.
- **Let her do it:** set `SOPHIE_UPDATE=auto` in `.env`. She then restarts by herself once the window has been idle for five minutes with
  nothing typed. `notify` (the default) only says so; `off` looks only when you ask.
- **`/restart`** starts her again on the code in her folder as it is, also changes that are not committed yet.
- **If the new code does not start,** she goes back to the version she had and says why. Uncommitted changes in the folder are kept. She does not
  pull when your own commits or uncommitted changes are in the way.
- **If an upgrade is blocked,** SOPHIE looks at what is in the way (uncommitted files and when they changed, commits that are not on GitHub, stashes), tells you
  and asks what to do: keep the changes on a branch, set them aside and put them back after, or wait. She changes nothing before you answer. Ask her
  "what is the state of your code?" at any time.
- **Where her code is:** `SOPHIE_CODE_DIR` in `.env`, filled in when she starts. Ask her to change something in her own code and she works there; `/restart` runs it.
- **If packages changed** while another SOPHIE window or a job uses them, Windows may refuse to replace them. She says so; `/upgrade` tries again.
- It works when she was started with the `sophie` launcher or the shortcut. The first time, close her and start her again once.

## 2. Your SOPHIE folder

On first run SOPHIE creates **`~/sophie-code-cache/`** (set `SOPHIE_HOME` to move it). Everything
SOPHIE keeps is there:

| Path | What |
|---|---|
| `.env` | **all settings**, each with its default and a comment, plus API keys and the model-server command. Edit this file to configure SOPHIE. |
| `threads.sqlite` | your conversations (`/resume`, `sophie -c`) |
| `prompt_history.json` | the last 200 prompts you sent, recalled with ↑ ↓ in the prompt (shared by every window) |
| `plans/` | every plan you approved in plan mode, as Markdown |
| `AGENTS.md` | long-term memory, loaded every turn |
| `skills/` | your personal skills |
| `projects/` | one folder per project: `project.json`, `PROGRESS.md`, `skills/` (`/project`) |
| `jobs/` | your scheduled jobs (`jobs.json`), their record and logs (`/jobs`) |

Precedence: a CLI flag beats a real environment variable, which beats `.env`, which beats the
built-in default. In `.env`, put values containing spaces or backslashes in **single quotes**.

**Let SOPHIE set herself up.** Ask in plain words and she edits her own settings:

> "Use my wiki at F:\workspace\quant-wiki and a 16k context window." · "Add the GitHub MCP server." ·
> "Switch to DeepSeek and save my key."

- **Tools:** `config_get` reads the settings, `config_set` writes `.env` (comments kept, quoting
  handled), and `mcp_add_server` / `mcp_remove_server` edit `mcp.json`.
- **Approval:** each change shows in an approval box first, and plan mode never changes settings.
- **Applying:** run `/reload` afterwards and the new settings apply without a restart.
- **Keys:** shown in full while you use a local model; masked when the session runs on a hosted one.

## 3. Start the model

SOPHIE defaults to **DeepSeek V4.1 Flash (`deepseek/deepseek-v4.1-flash`) through Vercel AI Gateway**, which a Vercel Token Pass
pays for first: put `VERCEL_AI_GATEWAY_API_KEY` in `.env` and start her (Token Pass below). It is hosted, so your prompts and the
files she reads go to Vercel and the host it uses for DeepSeek. OpenCode Zen (`SOPHIE_PROVIDER=opencode`, `OPENCODE_API_KEY`)
was the default before v0.47.2. An `.env` made before v0.31.1 still names its old provider: set `SOPHIE_PROVIDER=opencode` and
`SOPHIE_MODEL=deepseek-v4.1-flash` to switch. DeepSeek's own API still works: `SOPHIE_PROVIDER=deepseek`,
`SOPHIE_MODEL=deepseek-flash` and `DEEPSEEK_API_KEY`.

To run **locally** instead, set `SOPHIE_PROVIDER=llamacpp` and `SOPHIE_MODEL=qwen4` in `.env`. She then uses
Qwen4-35B-A3B on llama.cpp at `http://127.0.0.1:8080/v1`:

1. Get a recent llama.cpp build with Qwen4 support. On Windows with CUDA, use
   `llama-<build>-bin-win-cuda-12.4-x64.zip` plus the matching `cudart` zip.
2. Download a quant that fits your machine. For a 12 GB GPU with 32 GB of RAM, UD-IQ3_S or
   UD-IQ4_XS work. Every quant is two files; the second is an 11.5 GB n-gram table kept in RAM.

   ```bash
   hf download unsloth/Qwen4-35B-A3B-GGUF --include "UD-IQ3_S/*" --local-dir ~/models/qwen4
   ```

3. Start it with `scripts/llama-qwen4.ps1` or `scripts/llama-qwen4.sh`. Set `SOPHIE_GGUF` to the
   first `.gguf` file, and `LLAMA_SERVER` if `llama-server` is not on PATH.
4. Check it: `sophie --check` must print `ok: tool call add(...)`.

**Let SOPHIE start it.** Put your start command in `.env`; when no server answers, SOPHIE runs it in
its own window and waits for the model to load:

```
SOPHIE_SERVER_CMD='powershell -NoProfile -ExecutionPolicy Bypass -File C:\models\qwen4\start-qwen4.ps1'
```

## 4. Run

```bash
cd your-project
sophie                                   # interactive
sophie -c                                # continue your last conversation
sophie -n "add a --verbose flag to cli.py and test it" --auto-approve   # one task, no UI
git diff | sophie -q -n "review this diff"                              # piped input
```

| Flag | Meaning |
|---|---|
| `-n TASK` | run one task without the UI; the answer goes to stdout, progress to stderr |
| `-q` | with `-n`: print only the answer |
| `-c`, `--continue` | resume the most recent conversation |
| `--resume ID` | resume a conversation by id |
| `--project NAME` | open a project at launch, in its folder |
| `--auto-approve` | approve edits and shell without asking (with `-n`, gated calls are rejected unless this is set) |
| `--model`, `--provider`, `--base-url` | choose the model (see §8) |
| `--think on/off/low/high/max` | the model's thinking (default on; DeepSeek at `high` effort); `low`, `high`, `max` set how hard DeepSeek thinks |
| `--cwd DIR` | the workspace (default: current directory) |
| `--plugin MODULE:ATTR` | load a plugin (repeatable); `--no-plugins` skips installed ones |
| `--as-of YYYY-MM-DD` | point-in-time mode for data plugins; turns the shell off |
| `--check` | one tool-call round trip against the model, then exit |

## 5. The screen

**Starting up.** SOPHIE opens straight away on a splash: the logo shimmers, a pencil doodles, and each
startup step ticks off as it finishes ("model llamacpp/qwen4 ✔", "tools, skills, plugins, MCP servers
✔"). That includes starting the model server if needed. If something fails, it says so on the splash
(and writes a report). If the model is not reachable, SOPHIE still opens, and `/model` can switch.

**While it works**, the line above the prompt shows what SOPHIE is up to:

```
✻ Querying… ∿~≈∿≋~✎   12s · ↓ 1.2k tokens · sql_query · esc to interrupt
  ⎿ Tip: /btw asks me a side question without interrupting.
```

The verb fits the activity: *Pondering* while thinking, *Running* a command, *Surfing* the web,
*Reading* a document, *Querying* a database, *Phoning a server* for MCP tools. The tool at work is
named, and the tip changes every few seconds. The prompt's border shows the mode: amber for ask,
green for auto, cyan for plan.

**The status bar** shows the mode, the model, the conversation's title, the tokens used so far, and a
**context meter**: `ctx ██░░░░░░ 6.3k/32k 19%`. That's how full the model's context window is
after its latest step. It turns amber at 60% and red at 85%, where SOPHIE starts summarising older
turns so the conversation fits.

The full screen:

```
 SOPHIE banner · cwd · model · home · plugins (a grid: name + short status; what needs you in yellow)
 > your message
 ▶ ∴ Thought for 3s                       ← the model's thinking, folded; click it or press Ctrl+R to read it
 ▶ ● grep(pattern='mean')  ⎿ /mathx.py    ← a tool call; click it or press Ctrl+O to open
 ┌ Approve?  [y] yes  [n] no  [a] yes + auto-approve from now on ┐
 │ --- /mathx.py   - old line   + new line                       │
 └───────────────────────────────────────────────────── approved ┘
 answer, rendered as Markdown
 ✻ Doodling…  (12s · ↓ 340 tokens · esc to interrupt)
 ╭ Ask SOPHIE… ╮
 ask before edits/shell · qwen4 · sophie-20261223-1622-e68f · 28,336 tok
```

**Approvals.** Answer an approval box with `y`, `n` or `a` (Caps Lock's `Y`, `N`, `A` work too). While it waits, the
prompt cannot take the focus, so a click on it cannot swallow your answer (a paste still lands there); `y`, `yes`, `n`, `no`, `a` or `auto` sent from the
prompt also answer it.

**Questions.** When something only you can decide is open, SOPHIE stops and asks, in every mode, auto too. She looks in the files,
the wiki and the data first, and asks one question at a time:

```
 ┌ SOPHIE asks ───────────────────────────────────────────────────┐
 │ Which trading costs should the test use?                       │
 │   1. 2 bps, as in the paper                                    │
 │   2. 5 bps, as in your last study  (suggested)                 │
 │ checked first: the plan page names no cost                     │
 └────────────────────────────────────────── answered: 2 bps, … ──┘
```

- Type the number, or your own answer, and press Enter.
- **Esc** skips it: SOPHIE goes on with her suggestion. So does 10 minutes without an answer (typing starts the wait again);
  `SOPHIE_ASK_TIMEOUT` in `.env` sets the minutes, and `0` waits until you answer. With `-n` there is nobody to ask, so she always takes it.
- What she assumed is listed in her answer and in the notes of the project's progress. It never counts as your approval of an edit or a command.
- If you close the window on a question, `/resume` (or `sophie -c`) asks it again; it then waits as long as you like, and a command such as `/new` leaves it for later.
- While any other question waits, slash commands are refused until you answer or skip it, on the phone too.

**Progress.** For work with several steps SOPHIE keeps a to-do list above the prompt. Each item she finishes gets one line on what she
found, in the list and in the conversation: `✔ 1/3 Check the data: 14 days are missing in 2019`.
The list goes away at the end of the turn when every item is done, or when its project is closed. Open items stay: work is left.

**Titles.** Like Claude Code, SOPHIE names each conversation with a short summary, such as "Fix median
bug for even-length lists in stats.py".
- It writes the title after your first message and refreshes it every 4 turns as the topic moves.
- The title shows in the status bar, the terminal window title and `/resume`.
- `/rename <title>` sets your own, and SOPHIE then leaves it alone. Titles are written in the
  background with thinking off, so they never slow a turn.

**Talking while SOPHIE works**, as in Claude Code:
- **Type and press Enter at any time.** Mid-turn, the message is queued ("⧗ queued"). SOPHIE reads it
  before its next step, often while a command is still running, and adjusts course ("✓ delivered
  mid-turn"). If the turn ends first, the message starts the next turn. After Esc, queued messages
  come back into the prompt so you can edit them.
- **`/btw <question>`** asks a quick side question, such as "/btw which file are you editing?".
  SOPHIE answers from the conversation so far, in a separate box, without interrupting the task, and
  the side answer is not added to the conversation.

**Messages from Claude Code, Antigravity or a script.** Another agent on this computer can talk to a running SOPHIE with
`sophie send`. She reads the message at her next step, in the middle of her work, as she reads yours; when she is idle it starts a turn.
It shows in her window with the sender's name (`[Claude Code] ...`). No setup is needed: tell the agent "ask SOPHIE with `sophie send`".

| Command | What it does |
|---|---|
| `sophie send --list` | the SOPHIE windows and `sophie -n` runs that are open, and what each is doing |
| `sophie send --from antigravity "The data is rebuilt."` | sends and returns at once, with an id |
| `sophie send --from antigravity --wait "Which file?"` | waits for her reply (100 seconds, or `--timeout N`) |
| `sophie send --until-done "Run the tests again."` | waits until her turn has ended and prints her final answer |
| `sophie send --read <id> --wait` | what became of an earlier message, and her reply |
| `sophie send --to <id or project> -` | chooses the window when several are open; `-` reads the text from stdin |

With several windows open, the one in the sender's folder gets it; if that does not settle it, nothing is sent and the windows are listed.
Exit codes: 0 sent or replied, 1 not delivered, 2 say which window, 3 no reply yet.
- **It is never you.** SOPHIE is told an agent wrote it. It does not answer her questions or approvals, and a `/command` in it is plain
  text. While she waits for your answer or approval, the message waits too. Your mode still counts: in auto mode she may act on
  a message without asking you, as on one of yours.
- After Esc, an agent's message is dropped (yours come back into the prompt) and its sender is told.
- Messages and replies are files in `messages/` in your SOPHIE folder; replies are deleted after a week.

## 6. Modes

Shift+Tab cycles the modes. The current one shows at the left of the status bar.

| Mode | File edits | Shell commands | Use it for |
|---|---|---|---|
| **ask** (default) | asks you | asks you | normal work |
| **auto** | approved | approved | when you trust the task |
| **plan** | refused | asks you | think first: SOPHIE researches read-only, then presents a plan |

**Plan mode, like Claude Code's.**
1. `/plan fix the date parsing bug` enters plan mode and starts the task. `/plan` alone toggles it.
2. SOPHIE reads, searches and runs read-only commands, then shows its plan in an approval box.
3. Answer the plan:
   - `y` approves it and starts the work, asking before each edit.
   - `a` approves it and auto-approves the work.
   - `n` keeps planning; tell SOPHIE what to change.

Approved plans are saved in `~/sophie-code-cache/plans/`.

**Planning a new task in a fresh session (`/handoff`).**
When a new task comes in during a busy conversation, `/handoff <task>` (alias `/fresh`; or bare `/handoff` to
wrap up the current task) asks SOPHIE to research read-only, write a concrete Markdown plan, save it under
`~/sophie-code-cache/plans/`, and call `handoff_to_new_session`. Once approved (or automatically in `auto` mode),
SOPHIE finishes the current turn, starts a brand-new session with a clean context, and begins carrying out the
plan there. SOPHIE can also call `handoff_to_new_session` on her own when a new task arrives mid-conversation.

## 7. Keys and commands

| Key | Action |
|---|---|
| Enter | send |
| **Shift+Enter**, **Ctrl+J**, or `\` then Enter | a new line in the prompt (Ctrl+J and `\` work in every terminal); pasted text keeps its lines |
| **↑** / **↓** | the prompts you sent before, as in Claude Code: ↑ on the first line gives the last one, ↑ again the one before; ↓ goes forward again and, past the newest, brings back what you were typing. On any other line ↑ ↓ move in your text, and the `/` menu keeps ↑ ↓ while it is open. Kept in `prompt_history.json` (last 200), shared by every window |
| Enter while SOPHIE works | queue a message; it reaches SOPHIE before its next step |
| Esc, **Ctrl+C** | interrupt the current turn; Esc on a pending approval says no; when idle, Ctrl+C clears the prompt. Ctrl+C never exits. |
| **Ctrl+D** | quit |
| Shift+Tab | cycle modes: ask → auto → plan |
| y / n / a | answer a pending approval |
| a number or text + Enter | answer SOPHIE's question; Esc takes her suggestion |
| mouse drag | select text in the conversation or in the prompt: it is **copied when you let go** |
| **double-click** | copy a whole message as it was written (an answer as Markdown, tables included), a code block's code, a tool's full output, or everything in the prompt |
| right-click, Ctrl+V | paste the clipboard into the prompt, over its selection, wherever the focus is |
| Ctrl+A, Ctrl+X | in the prompt: select everything, cut (Home goes to the start of the line) |
| Ctrl+C on a selection | copy it (without a selection, Ctrl+C interrupts or clears the prompt) |
| Ctrl+O | open or close the last tool output |
| Ctrl+R | show or hide the text of all thinking blocks, also while she thinks (hidden by default; click one for just it). `SOPHIE_SHOW_THINKING=1` in `.env` shows it from the start. The model thinks the same either way: that is `/think` |
| Mouse wheel, scrollbar | scroll up to read while text streams in: the view stays there until the next block starts; back at the end, it follows again |
| Ctrl+T | show or hide subagent steps |

Type **`/`** and the commands appear above the prompt, filtered as you type (skills and plugin
commands included):
- **↑ ↓** move.
- **Tab** completes.
- **Enter** runs; for a command that needs arguments it completes the name instead.
- **Esc** closes.

| Command | Action |
|---|---|
| `/help`, `/help <command>` | commands grouped by purpose, typing shortcuts and keys; or one command in detail |
| `/clear` | start a new conversation |
| `/resume`, `/resume <n or id>` | numbered table of recent conversations by title, or resume one by its number or id (`/threads` also works) |
| `/rename [title]` | name this conversation; with no title, SOPHIE summarises it now |
| `/copy`, `/copy code\|me\|all` | copy SOPHIE's last answer as Markdown; or only its code blocks, your own last message, or the whole conversation |
| `/plan [task]` | plan mode (§6) |
| `/handoff [task]` (`/fresh`) | plan a new task (or wrap up the current one) and start a fresh session to keep context light (§6) |
| `/mode` | cycle modes (same as Shift+Tab) |
| `/skills`, `/skills <n or name>` | the skill folders (with how many skills each holds), then every skill numbered, folder by folder; or show one |
| `/<skill-name> [args]` | run a skill now, e.g. `/review HEAD~1` |
| `/btw <question>` | side question answered from the conversation, without interrupting |
| `/mcp`, `/mcp tools` | MCP servers, their tools and errors |
| `/mcp allow [server\|all] [trust]`, `/mcp forget <server>` | start a server this folder's `.mcp.json` asks for, or stop allowing it (only you can) |
| `/project`, `/project <n\|name>\|list [all]\|status\|off\|resume\|save\|viewer\|archive [n\|name]\|delete <n\|name>` | projects: a numbered list; open (or create) one with its skills, progress, conversations and runs; its card; delete; leave; reopen its last conversation; save progress now; see it in the browser (§12) |
| `/viewer`, `/viewer wiki\|sql [path]\|runs [id]\|<plugin tab> [query]\|<port>\|off` | the local web viewer: Wiki, Data (SQLite, Parquet, CSV), backtest runs with charts, projects, and each plugin's tab, e.g. `/viewer factors` (read-only, opens your browser); light/dark theme on every tab (button or `t`), saved in `~/sophie-code-cache/viewer.json` so every viewer opens the way you left it |
| `/terminal [command]` | opens a new terminal window in the current folder, running the command and staying open: for sign-ins (`notebooklm login`, `gh auth login`) and anything interactive. SOPHIE can open one too (`open_terminal`, asks first) and checks the result when you say you are done |
| `/wiki`, `/wiki lint\|index\|log\|search <q>\|links <path>` | LLM Wiki status, health lint, index rebuild, recent log, search, page link graph |
| `/quant`, `/quant datasets [name]\|runs [name]\|run <id>\|compare <id> <id>…\|tearsheet <id>\|tag <project> <id>…\|guide [engine]` | quant research: engines and datasets, stored runs, side-by-side comparison, a run's tearsheet (opens in the browser), an engine's spec guide (§11) |
| `/remote [on\|off\|status]` | attach Telegram to this live session; the first window to ask gets it, the others are told which one has it. SOPHIE can run it too (she asks first) |
| `/reload` | rebuild SOPHIE from her settings (`.env`, `mcp.json`, wiki) without restarting |
| `/upgrade [branch]` | get SOPHIE's newest code, from `main` or the branch you name, and restart on it, back in this conversation (§1) |
| `/restart` | restart SOPHIE on the code in her folder, back in this conversation |
| `/model`, `/model <n>\|all\|<name> [provider]>` | numbered list of the models you can use now (the local server, OpenCode Zen's free models and a few major paid ones, DeepSeek when its key is set) with window and price; switch by number or name for this session |
| `/think [on/off/low/high/max]` | show or switch thinking, for this session. DeepSeek thinks at `high` effort unless you pick `low` (faster, cheaper) or `max` (slower, more thorough); `SOPHIE_THINK_EFFORT` in `.env` keeps the choice |
| `/init` | have SOPHIE write an `AGENTS.md` for this project |
| `/remember [text]` | add to memory; with no text, SOPHIE saves what it learned |
| `/agents` | list subagents |
| `/plugins` | loaded plugins as a table (status, tools, commands, subagents) and load errors |
| `/tokens` | token usage |
| `/quit`, `/exit` | quit |
| `!cmd` | run a shell command yourself (no model involved) |
| `@path` | attach a file's contents to your message |

## 8. Models

| Provider | Example | Notes |
|---|---|---|
| `llamacpp` | `--provider llamacpp --model qwen4` | Any OpenAI-compatible server; `--base-url` for another host or port. Aliases: `llama`, `vllm`, `openai-compatible`. |
| `ollama` | `--provider ollama --model qwen3.5:latest` | Sets `num_ctx` from `SOPHIE_NUM_CTX` |
| `deepseek` | `--provider deepseek --model deepseek-flash` | DeepSeek's own API. Key: `DEEPSEEK_API_KEY` in `.env`; thinking is shown |
| `gemini` | `--provider gemini --model gemini-4-hydrogen` | Google AI Studio. Key: `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) in `.env`, from aistudio.google.com; billed to your AI Studio credit. `/model` lists the key's three newest Gemini models; the window comes from Google's list; thinking is shown. Aliases: `google`, `aistudio`. |
| `opencode` | `--model deepseek-v4.1-flash` | OpenCode Zen. Key: `OPENCODE_API_KEY` in `.env`, else the OpenCode CLI's own login. Models, prices and windows: <https://opencode.ai/zen/v1/models>; free ones end in `-free`. Aliases: `zen`. |
| `vercel` (default) | `--provider vercel --model deepseek/deepseek-v4.1-flash` | Vercel AI Gateway, also with a Token Pass (below). Key: `VERCEL_AI_GATEWAY_API_KEY` in `.env` (also read: `AI_GATEWAY_API_KEY`, Vercel's own name, and `VERCEL_OIDC_TOKEN`, which lasts 12 hours). Model ids are `creator/model`. Aliases: `ai-gateway`, `token-pass`. |
| anything else | `--provider anthropic --model claude-sonnet-5-6` | Through LangChain's `init_chat_model` |

**Vercel Token Pass.** The pass is a monthly allowance for a few open models (DeepSeek V4.1 Flash, GLM 5.3 and 5.4, Kimi K3 and
K3.1 Pro, Amazon Ergo 1.0) through Vercel AI Gateway. To use it:

1. In the Vercel dashboard, under AI Gateway, create an API key for the team that has the pass.
2. Give it to SOPHIE ("here is my Vercel key: … , use DeepSeek on it as the main model"), or write it in `.env` yourself:
   `VERCEL_AI_GATEWAY_API_KEY=…`, `SOPHIE_PROVIDER=vercel`, `SOPHIE_MODEL=deepseek/deepseek-v4.1-flash`. Then `/reload`.
3. `/model` now lists the pass's models and, under the list, what is left on the pass. `sophie --check` shows it too.
   The price after "else" is what the gateway charges when the pass does not pay.

**Which key:** with a standard key, Vercel goes on with your paid gateway credits when the pass or its 5-hour window is used up, and for
any model outside the pass. A key made with **Restrict to Token Pass only** never spends more than the pass: SOPHIE then stops, says
why, and you pick another model with `/model`. The pass's rules and models: <https://vercel.com/docs/ai-gateway/token-pass>.

**Choosing a model.** `/model` shows a short numbered list: the local llama.cpp server if it runs,
the three newest Gemini models when `GEMINI_API_KEY` is set, DeepSeek's own API models when
`DEEPSEEK_API_KEY` is set, the Token Pass models when `VERCEL_AI_GATEWAY_API_KEY` is set, and five major paid OpenCode Zen models when you have a Zen key (DeepSeek V4.1 Flash, GLM 5.3,
Kimi K3.1 Pro, Claude Sonnet 5.6, GPT-6.2 Sol; `SOPHIE_MODELS=<id>,<id>` picks your own), each with its window and price per 1M tokens, and the
model in use marked. Type a number right after the list to switch for this session; ask SOPHIE
("make gemini-4-hydrogen the default") to keep it. `/model all` lists everything: every Gemini, Vercel and Zen
model, and Zen's free models (`free*`). A bare number picks from the list just
shown in `/project`, `/resume` and `/skills` too; anywhere else it is an ordinary message.

**SOPHIE runs commands too.** Ask in words ("which models can I switch to?", "show my projects", "open
the viewer", "switch to deepseek-v4.1-flash") and she uses the same commands: lists and status (`/model`,
`/resume`, `/project`, `/skills`, `/papers`, `/help`) she runs at once; anything that changes something
asks you first, like a file edit. A command that switches the model, the conversation or the project
runs when her answer is finished. She can connect your phone too
("connect Telegram" runs `/remote on`). She never quits, changes the mode (ask / auto / plan) or deletes a
project: those stay yours. Her commands are saved with the conversation, marked
"run by SOPHIE".

OpenCode's free models are meant for the OpenCode app: elsewhere they answer "Free usage limit
reached" after very little use, even with a valid key. When a provider refuses like that (a used-up
free tier, no credit, an expired key), SOPHIE stops at once and says what to do (pick another model
with `/model`, or give her a new key) instead of retrying the same model.

**Setting up by asking.** Paste a key and say what you want, e.g. *"Here is my OpenCode key: sk-… .
Set SOPHIE up to use OpenCode's free flint model as the main model."* SOPHIE saves the key (without
repeating it), sets `SOPHIE_PROVIDER` and `SOPHIE_MODEL`, and asks you to `/reload`. `config_get`
tells her what each provider needs.

**Context windows.** Each model's window drives the context meter and when SOPHIE summarises:
local models use `SOPHIE_NUM_CTX`, OpenCode and Vercel models the window their catalog lists, DeepSeek a conservative
built-in value (128k, 1M for `deepseek-v4*`), other hosted models LangChain's profile.
`SOPHIE_CONTEXT_WINDOW=<tokens>` sets it for any model. `/model` shows the window in use.

**The helper model: keep side calls free.** Conversation titles, project auto-save, `/btw` and
context summaries run on a helper model, so a paid main model is billed only for the work itself.
`SOPHIE_HELPER`:

| Value | Helper |
|---|---|
| `auto` (default) | a local main model helps itself (thinking off); a hosted one (DeepSeek, OpenCode, …) uses the local llama.cpp server when it answers at `SOPHIE_HELPER_URL` (default `http://127.0.0.1:8080/v1`), else the main model |
| `main` | always the main model, thinking off |
| `provider:model` | a given model, e.g. `opencode:flint-v1.1-free` to keep side calls free without a local server |

A separate helper falls back to the main model if it fails (say the local server stopped), so a
title or progress entry is never lost. What SOPHIE sends it is cut to fit the helper's own window:
summaries of a long DeepSeek conversation on a 32k local helper cover the most recent part of the
old history, and the rest stays readable in `/conversation_history/`. `/model` and `sophie --check`
show which helper is in use.

For a local model, keep `SOPHIE_NUM_CTX` equal to the server's `-c`. Qwen4's cache is small (about
11 KB per token with `-ctk q8_0 -ctv q4_0`), so 64k to 128k is practical even on a 12 GB GPU:
- **Speed:** on an RTX 4070 Ti, 128k cost about 5% of prompt speed and 11% of generation speed
  against 32k.
- **Long prompts:** a 60k-token prompt takes about 90 s to read.
- **Restart:** change both numbers and restart the model server. SOPHIE summarises older turns
before that fills.

## 9. Documents, data files and pictures

SOPHIE reads more than plain text:

| File | How SOPHIE reads it |
|---|---|
| PDF | text by page (`pages="2-5"` for a range) |
| Word `.docx` | headings, paragraphs and tables |
| PowerPoint `.pptx` | text per slide |
| Excel `.xlsx`/`.xls` | every sheet, or one (`sheet=`), as a table summary |
| CSV/TSV, Parquet | shape, columns, types and the rows you ask for: big files never flood the context |
| JSON, Jupyter `.ipynb` | structure and contents; notebook cells with their outputs |
| Pictures (png, jpg, gif, webp, bmp) | `view_image`: the model looks at it and answers your question about it |

Ask in plain words ("what does page 3 of report.pdf say?", "what is the max close in
prices.parquet?", "what does this screenshot show?"), or attach with `@report.pdf` / `@chart.png`.
Paths outside the project work too (e.g. `C:\Users\me\Downloads\deck.pptx`); reading never
changes a file.

**Vision.** Pictures need a model that can see.
- Qwen4-35B-A3B can, once llama-server loads its vision file: download `mmproj-F16.gguf` (0.9 GB)
  from `unsloth/Qwen4-35B-A3B-GGUF` and add `--mmproj <path>` to the server command
  (`scripts/llama-qwen4.*` do this when `SOPHIE_MMPROJ` is set).
- Hosted vision models (Claude, GPT-4o class) work as they are.
- `curl http://127.0.0.1:8080/props` shows `"vision": true` when it is on.

## 10. SQLite databases

SOPHIE reads SQLite natively, e.g. option chains for a backtest:
- **`read_document`** on a `.db`/`.sqlite`/`.sqlite3` file summarises every table: row count,
  columns, indexes and a sample row. This is instant even for multi-GB tables.
- **`sql_query`** runs your SQL, or SQL the model writes, read-only. SOPHIE cannot change the
  database even by mistake: it is opened read-only, one statement per call, up to 200 rows back,
  stopped after 60 s.

Just ask: "In D:\sophie-data\spx_options_2021.sqlite, what was the average bid-ask spread of puts
with delta −0.30 to −0.20 by month?" The database can live anywhere, including another drive for big
files. SOPHIE aggregates in SQL instead of pulling rows.

## 11. Quant research: datasets and backtests

Ask in plain words ("backtest a 30-delta SPX short put in 2021, exit at 21 DTE"); SOPHIE writes a
spec, a tested engine runs it, and you get the metrics with their warnings. She never writes her own
backtest loop. `/quant` shows the state; `/quant runs`, `/quant run <id>`, `/quant compare <id> <id>`
show stored results.

**1. Register your data once** (SOPHIE asks before she does it, or run it yourself):

```powershell
uv run --project F:\workspace\sophie-code python -m sophie_code.quant add spx_2021 D:\sophie-data\spx_options_2021.sqlite option_chain
uv run --project F:\workspace\sophie-code python -m sophie_code.quant add us_largecap D:\sophie-data\bars\us_largecap_daily.parquet bars
```

| Role | What it is | Columns (map yours with `--map standard=yours`) |
|---|---|---|
| `option_chain` | one row per contract per day | quote_date, expiration, strike, option_type, bid, ask, delta, underlying_price |
| `bars` | daily prices, many symbols | date, symbol, close (+ open, high, low, volume, factor, sector) |
| `fundamentals` | point-in-time company data, one row per value | symbol, field, value, available (the date it became known, e.g. the filing date) (+ period_end, form) |
| `membership` | index membership periods | symbol, start (+ end, index) |
| `series` | one row per date, any columns (VIX, a feature matrix) | date (+ anything) |
| `qlib` | a qlib data folder | built from a bars dataset (below) |
| `table` | anything else | described, not interpreted |

SQLite, Parquet (a file or a folder) and CSV all work, on any drive.

An option chain without a price column takes the SPX price by date from another dataset:
`--spot spx_features:spx_close` (a series column) or `--spot spx_daily` (a bars close). A chain that has its
own `underlying_price` (the unified SPX archive does, since 2026-12-24: the price its greeks were computed
with) keeps it; the spot only fills days it lacks.

**Option classes.** A chain with a `root` column can be limited to classes with the `root` param:
`"root": "SPXW"` (PM-settled, every weekday) or `"SPX"` (AM-settled monthlies). The SPX archive cannot tell the
two apart before 2024 and labels those rows `SPX_UNSPLIT`, so `"root": ["SPXW", "SPX_UNSPLIT"]` keeps those years.

**Lost days are reported.** When whole quote dates drop out of a backtest (no price, no live quotes, or no
contracts of the chosen root), the result says how many and which, instead of the days silently vanishing.

**Dataset status.** `--status <file.json>` (or `status=` when SOPHIE registers it) names a status file written
by whatever keeps the dataset current, with `ok`, `summary` and a time such as `synced_at`. `datasets` shows
it, and a backtest warns when it says `ok: false` or when the data ends before the spec's `end`. The SPX chain
uses sophie-pipeline's `data/spx_chain_sync/sync_status.json`.
Entry filters use a `series` dataset: `"features": "spx_features", "entry_filter": "vix_rank > 0.5 and rsi14 < 40"`.
`features` without `entry_filter` is allowed (unused), so a study can set it once in its base spec. A study checks
every variant's spec when it is created and again before in_sample runs any, so a bad variant leaves nothing behind.

**Big data goes to Parquet.** SOPHIE keeps her own state in SQLite, but multi-year market data is
smaller and faster as Parquet: `python -m sophie_code.quant to-parquet spx_2021` (or ask SOPHIE) copies a
dataset into ZSTD Parquet, one folder per year, under `SOPHIE_QUANT_DATA\parquet\`, and registers it as
`spx_2021_pq`. The original stays as it is. A year of SPX chains went from 391 MB to 40 MB and loads in
1 s instead of 6. `--overwrite` only ever replaces a folder the converter made itself.

**2. Engines**

| Engine | For | Notes |
|---|---|---|
| `options` | option strategies on a chain (short puts, spreads, condors, calendars …) via optopsy | equity moves only when a trade closes, so drawdown is understated; compare runs with each other |
| `qlib` | cross-sectional stock selection: Alpha158/360 features, LightGBM or ridge, top-k portfolio vs a benchmark | runs in its own environment; read IC first, then excess return after costs |

`/quant guide options` (or ask "how do I write a qlib spec?") shows each engine's parameters and an
example. The same spec on the same data is not run twice: the stored result comes back instantly.

**Hold out the latest period.** Add `"oos_start": "2021-10-01"` to a spec (or say "treat Q4 as
out-of-sample"): tune only on the dates before it, and the result shows in-sample and out-of-sample
columns side by side, with the warnings for the out-of-sample part on their own. Without it, a
result says "in-sample only". For qlib the test period is always out-of-sample.

`runs compare` warns when two runs are not like for like: options equity moves only when trades
close, qlib's is marked daily.

**Tune with a sweep, not by hand.** "Sweep exit_dte 14/21 and take_profit 0.5/0.75 on spx_2021, Q4
out-of-sample" runs every combination, picks the best using only dates before `oos_start` (and
only trades that closed before it), then runs the winner over the whole year so you see its
out-of-sample column. It reports the **Deflated Sharpe**: the chance the winner's Sharpe beats what
the best of N tries would reach by luck. The same sweep again resumes; a changed grid is a new
sweep. (qlib is not swept: its test period is in its own settings.) From the command line:
`python -m sophie_code.quant sweep spec.json grid.json --oos 2021-10-01`.

**Every run in a project is a trial.** With a project open, each backtest, sweep trial and study run is logged in
the project's trial ledger (`SOPHIE_HOME/quant/trials.sqlite`): "how many trials in this project?" (`trials`) gives the
number of distinct designs tried (the same params over other dates count once; failed runs count). Each run's report
and each sweep's Deflated Sharpe use that count, so a result picked after many tries is judged as one of many.
**Freeze** a project ("freeze the research at 2026-12-31, forward-test runs a1b2 and c3d4"; `trials_freeze`, asks
first): from then on a run that ends after the date is refused unless its design was registered, and those runs are
marked as forward tests. A freeze date can move earlier, never later.

**Tearsheets and charts.** `/quant tearsheet <id>` builds a QuantStats report (Sortino, Calmar,
monthly returns, drawdown periods…) and opens it; for options runs it warns that most days are
flat. `/viewer runs` shows every stored run with its equity curve (out-of-sample shaded),
metrics, warnings and trades.

**3. qlib, once:**

```powershell
uv run --project F:\workspace\sophie-code python -m sophie_code.quant install-qlib          # its own environment, a few minutes
uv run --project F:\workspace\sophie-code python -m sophie_code.quant build-qlib us_largecap  # -> SOPHIE_QUANT_DATA\qlib\us_largecap_qlib
```

Or ask SOPHIE (she asks before installing). `SOPHIE_QUANT_DATA` in `.env` says where built data
goes (`D:\sophie-data` here). `--benchmark <bars dataset>` adds a benchmark kept in another file
(e.g. SPY). Ask SOPHIE for extra markets: a fixed list ("a tech market of AAPL, MSFT, NVDA") or
membership periods per symbol, which is how an index's past members are kept in the universe.
`--membership <dataset>` does that from a membership dataset (each index becomes a market; members with no
prices, usually delisted, are skipped and counted). `--fundamentals <dataset>` adds each fundamental field as
a daily `$field` usable from its `available` date only, carried forward at most about 18 months; a `sector`
column on the bars becomes `$sector`.
`region` (us, cn) sets the market's rules; China's ±9.5% price limit applies by default there. A universe of today's large caps only contains survivors, which makes
every result look better; SOPHIE warns about it.

**Where things are:** `~/sophie-code-cache/quant/` holds `datasets.json`, `runs.sqlite` and
`runs/<run id>/` (equity and trades as Parquet; qlib's log and reports). Delete a run with
"delete run <id>" or the `runs` tool.

**Every command:** `python -m sophie_code.quant` with `status`, `datasets [name]`, `add`, `guide
[engine]`, `run <spec.json|yaml> [--force]`, `runs`, `show <id>`, `compare <id> <id>`,
`install-qlib`, `build-qlib <bars> [--name N --start D --end D --overwrite]`.

## 12. Projects

A project is a piece of work you come back to: an SPX put study, a paper replication, a refactor.
SOPHIE keeps everything about it in `~/sophie-code-cache/projects/<name>/` and picks up where it
stopped.

| Command | What it does |
|---|---|
| `/project` | every project, numbered: last update, latest progress, conversations, runs; the open one is marked (`/project list all` includes archived ones) |
| `/project 2` | opens project number 2 of the list just shown |
| `/project spx puts` | opens the project (creates it, in the current folder, the first time). SOPHIE switches to its folder, loads its skills and latest progress, and starts a new conversation in it; the card shows the last "Next" steps, and the project's page opens in the viewer (`SOPHIE_PROJECT_VIEWER=0` in `.env` turns that off) |
| `/project status` | the open project's card |
| `/project save` | asks SOPHIE to save progress now |
| `/project resume` | reopens the project's most recent conversation |
| `/project bundle` | compiles `projects/<name>/bundle.md`: description, skills, progress log and the tagged backtest runs (comparison, specs, red flags, sample trades), ready to upload to NotebookLM ("add the bundle to my NotebookLM notebook"); the viewer's Projects page previews it and says when it is out of date |
| `/project viewer` | the project in the browser: progress log, runs, conversations |
| `/project tools [name…\|all\|auto]` | which plugins' tools this project loads (below) |
| `/project check` | is every research project connected? Lists what is missing and how to fix it |
| `/project off` | leaves the project |
| `/project archive [name]` | hides a project from the list and the viewer (the open one by default); opening it again unarchives it |
| `/project delete <n or name>` | says what would go, then `/project delete <n or name> yes` deletes it for good: the project folder (progress, skills, bundle, NotebookLM files), its conversations, and backtest runs only it used (shared runs are kept). SOPHIE then asks whether to delete its NotebookLM notebooks. The viewer's Projects page has the same "Delete project…" button, with a checkbox for the notebooks |

**Research projects.** Tell SOPHIE what kind of research a project is ("this is a factors project") and it gets a place in the
viewer's Factors, Options or Portfolio tab. She keeps its state (active, paper = followed forward, closed), its result in a sentence, and
two wiki pages: **conclusions** (what came out) and **methods** (data, cleaning, models and machine learning, costs, tests, code, limits).
**New research goes in ten steps**: the question, how others did it, compare and choose, data check, a simple stop-or-go test, detailed
research, validation, a second opinion (another model suggests ideas, papers and a direction, and checks the work; it may send the work back
to an earlier step), AI as a helper, freeze and follow forward. Say "start a new study" and she begins at step 1; she cannot move on until
a step's wiki page is written and its result is on the project's **step results** page (what came out, the decision, where the detail is). The project's page
shows where it stands and each step's result, formatted as the page wrote it (bold, code, links), clamped to a few lines with **Show all** when it is long. The stop-or-go rule is saved before the test runs and cannot change
afterwards. A weak idea can be closed at any step, with one line on why; its conclusions page then needs a section **Why it differs from the papers** (what they report, what we found, why they differ), or she cannot close it and `/project check` lists the gap. To start over for the next idea, ask for step 1 again:
the new study writes its results on a page of its own (**step-results-2**, then -3), and the first study's page stays as it is.
Studies run side by side: the earlier one waits where it stopped, with its times, and "work on study 1" brings it back into focus
(`project_update(study=1)`; from a shell, `sophie research update <project> --study 1`). The project's page opens with a **Studies** card:
each study, whether it is in focus, open or done, how far it got, its result and its step-results page; an open study's steps show
below the one in focus, a finished study's fold away.
If its strategy is on the Monitor tab, the two link to each other. The Projects tab shows all of them by area.

**Research with Claude Code or another agent.** The same steps and checks work from a shell, with no model: `sophie research`.
Claude Code, Antigravity or you run these instead of writing the pages by hand, so a step is refused in the same way and the
stop-or-go rule is recorded in the same way:

| Command | What it does |
|---|---|
| `sophie research status <project>` | the brief SOPHIE gets: the step, what it leaves, what is still missing, the page template, and where the rules page is on disk |
| `sophie research step <project> <n>` | moves to step n; refused (exit code 1, nothing changed) while an earlier step lacks its pages |
| `sophie research save <project> <topic> --title T --summary S --body page.md` | writes `synthesis/<project>-<topic>` in your wiki (`--body -` reads stdin; `--role`, `--source`, `--related`) |
| `sophie research update <project> --area options` | area, `--state`, `--outcome`, `--monitor` (the whole list) |
| `sophie research progress <project> --summary S --next X` | appends to the project's progress log |
| `sophie research check` | `/project check` for every project |

The project must exist first (`/project <name>` inside SOPHIE). The skill `sophie-research` in `.claude/skills/` tells Claude Code to work this way.

**Ideas and questions for later** go in one register, not in a project: say "add this to the ideas" or "what ideas are open?". SOPHIE writes them with `idea_save` and lists them with `ideas_list`; each row has its area, who proposed it, its status (open, started, dropped, done) and the next step. The register is the page `synthesis/research-ideas` of your wiki (edit it by hand if you like), and the viewer's **Ideas** tab, beside Projects, shows it with filters by status and area. When work on an idea starts it becomes a project.

**How picking up works.** While a project is open SOPHIE saves progress herself, with
`project_progress`, when a piece of work is done or you stop: a one-line summary, what was done,
the next steps and notes (decisions, run ids, files). **Progress is also saved automatically after
every turn** in which she did not save it herself: the session model (thinking off) summarises the
conversation into the same shape, and a "✓ progress saved" line appears. Each conversation keeps one
auto-saved entry, rewritten after every turn, so the log does not grow a line per turn. It costs one
short model call per turn (TUI, `-n` one-shots, the Telegram bridge); `SOPHIE_PROJECT_AUTOSAVE=0` in `.env` turns it off. Project names made of
digits only are refused, since `/project 3` means the third project in the list. Next time you open the project those notes
and its default skills are in her instructions, so “continue” is enough.

- **Skills:** "save what you learned about the data layout as a project skill" writes
  `projects/<name>/skills/<skill>/SKILL.md`; default skills (`project_update`) are read at the
  start of every session. Personal and workspace skills can be defaults too.
- **Runs:** every backtest and sweep made in a project is tagged with it; the viewer's Projects tab
  and `/viewer runs?project=<name>` list them.
- **Research summaries are wiki pages, one copy each:** a study's findings or NotebookLM's explanation of the
  bundle is saved with `project_research_save` as `synthesis/<project>-<topic>` in your wiki (marked
  `project: <slug>`), never as a file in the project folder. The Projects tab lists those pages under
  "In the wiki"; a link opens each in the Wiki tab
  (`/?page=<field/slug>`). Paper summaries already work this way: each paper is its own wiki page.
- **Conversations:** each one is recorded with its title; `/resume` or `/project resume` reopens them.
- From a terminal: `sophie --project "spx puts"` (also opens the project's viewer page).

### Tools for the project's area

Every tool's description is sent with every request, so a research project loads only what its area (options, factors,
portfolio) needs: the other areas' tools and the repo and media lists stay out, their slash commands still work.
Outside a project, and in one without an area, everything loads. `/project tools` shows what is loaded,
`/project tools factor` adds one, `all` loads everything, `auto` goes back. An area set during a conversation counts
from the next time the project is opened.

## 13. MCP servers

SOPHIE calls external [MCP](https://modelcontextprotocol.io) servers, configured exactly like Claude
Code:

```json
// ~/sophie-code-cache/mcp.json (every project)  or  <project>/.mcp.json (this project)
{"mcpServers": {
  "files":  {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "."]},
  "github": {"type": "http", "url": "https://api.githubcopilot.com/mcp/", "headers": {"Authorization": "Bearer ${GITHUB_TOKEN}"}},
  "notes":  {"command": "uvx", "args": ["my-notes-mcp"], "env": {"NOTES_DIR": "~/notes"}, "trust": true}
}}
```

- **Types:** stdio (a `command`), `http` or `sse` (a `url`).
- **Variables:** `${VAR}` is filled from your environment or `.env`.
- **Turning one off:** add `"disabled": true`.
- **Tool names:** `mcp__<server>__<tool>`.
- **Approvals:** MCP tools ask before running in ask and plan modes, because they can change things
  outside your machine. `"trust": true` in your own `mcp.json` skips that for a server you trust.
- **A folder's own `.mcp.json` waits for you.** It comes with the folder (a cloned repo's too) and starting a server
  runs a program, so nothing in it runs until you allow it: `/mcp allow` shows what each server would start, send and
  read; `/mcp allow <server>` starts it. Add `trust` to skip approvals; the file's own `"trust"` is ignored. If its
  entry changes, SOPHIE asks again. `/mcp forget <server>` takes it back. This compares the entry, not the program
  behind it. `sophie -n` leaves waiting servers off. Your choices are in `~/sophie-code-cache/mcp-approved.json`.
- **Fewer tools:** `"tools": ["search_*", "read"]` loads only the tools whose names match. Do this for a server with
  many: every tool takes room in the model's window.
- **Only in some projects:** `"projects": ["spx-puts"]` starts the server only while one of those SOPHIE projects is open.
- **Checking:** `/mcp` shows what loaded and what failed. A broken server never stops SOPHIE. Each
  stdio server's log is in `~/sophie-code-cache/logs/mcp-<server>.log`.

## 14. LLM Wiki

Open any folder following the LLM Wiki layout (`raw/` immutable sources, `wiki/` agent-owned
Markdown pages, `index.md` catalog, `log.md` append-only trail, `AGENTS.md` schema) and SOPHIE
activates its built-in wiki plugin automatically — or set `SOPHIE_WIKI_DIR` in
`~/sophie-code-cache/.env`.

- **Read & search (no approval):** `wiki_index`, `wiki_search`, `wiki_search_sections`,
  `wiki_outline`, `wiki_read`, `wiki_links` (outbound links, inbound backlinks, suggested
  cross-links), `wiki_log`, `wiki_lint`.
- **Write (asks for approval in ask/plan mode):** `wiki_write_page` (writes valid YAML frontmatter,
  rebuilds `index.md`, appends to `log.md`, and suggests cross-links), `wiki_rebuild_index`,
  `wiki_append_log`.
- **Format:** pages live at `wiki/<category>/<slug>.md` with `[[category/slug|Title]]` wikilinks
  and `related:` frontmatter. `raw/` is never modified.
- **At startup** the viewer opens in your browser by itself (`SOPHIE_VIEWER_ON_START=0` in `.env` turns that off).
  Its tabs are in two rows: Research, Library and Lab, then the pages of the one you are in.
- **Web viewer:** `/viewer` (Wiki tab) opens a local read-only browser UI (`127.0.0.1`) with
  full-text search, category filters, page sorting (default: file change time, newest first; also oldest,
  title, field & title, and longest, remembered in `viewer.json`), clickable wikilinks, KaTeX math (`$…$`, `$$…$$`, `\(…\)`, `\[…\]`;
  `\$` is a dollar sign, also inside math; the Papers, Factors, Options and Projects tabs render math the same
  way), outline TOC,
  outbound/backlink/suggested link rails, `CATALOG.md` / `catalogs/*.md` browsing, `raw/` file
  search, lint health and log history. A switch beside the wiki's name changes to SOPHIE's own wiki
  (`/?wiki=sophie`, read-only: how SOPHIE works and how she is built) and back; with no wiki of your own the
  tab shows hers. The same app has a **Data** tab: every registered dataset
  whatever its format (SQLite, a Parquet file or year-partitioned folder, CSV), the workspace's SQLite
  files and Parquet folders (a folder of chunks is one table), and SOPHIE's own databases, each with its
  schema, paged rows and read-only SQL; **Copy rows** puts the rows on screen on the clipboard (pastes into a
  spreadsheet) and **CSV** downloads them. A Parquet or CSV source is one table named after the dataset:
  `SELECT year, COUNT(*) FROM spx_chain GROUP BY year`. SOPHIE can push a query into it with
  `viewer_sql`, e.g. "show me puts by month in the viewer". **Runs** and **Projects** tabs too.
  Standalone: `uv run python -m sophie_code.extensions.viewer --cwd <folder> [--port N] [--db file]`.

### NotebookLM and your projects

With a project open, the notebooks SOPHIE uses are linked to it, and the files NotebookLM generates (audio
overviews, reports, quizzes, slide decks) are copied into `~/sophie-code-cache/projects/<name>/notebooklm/` as
soon as they are finished. The viewer's Projects page shows the linked notebooks, the copied files (they
open in the browser), what the research bundle contains and where it was sent, the full bundle, and every
conversation, with the commands you typed in it.

**Hearing the result.** A project that has audio files under `notebooklm/audio/` gets a **Listen to the summary**
card right under its headline, one big button per file (English, 中文, … named by the file's language suffix, e.g.
`summary_en.mp3`), so one click plays the narration in a new tab. SOPHIE can write and record that herself, without
NotebookLM: a plain-language script in English and in Chinese of the project's conclusions, spoken by a local
text-to-speech model (free, on the GPU), checked by re-transcribing it. Ask "make an audio summary of this project".

### Keeping NotebookLM under the cap

NotebookLM is kept under 80 notebooks (`SOPHIE_NLM_MAX_NOTEBOOKS` in `.env`): at the cap SOPHIE refuses to create
another and says to clean up. `/nlm purge` (or "clean up my NotebookLM") lists what can go, most redundant first,
and deletes nothing: the notebooks SOPHIE made (each one she creates is recorded in
`~/sophie-code-cache/notebooklm/created.json`, plus those linked to a project and a plugin's working notebooks such
as the paper library), then notebooks with no sources, older near-duplicate titles, and the least recently
modified (only as many as the cap needs, or untouched for 180 days). Tell SOPHIE which to delete: `nlm_delete`
takes several ids and asks first. A deleted notebook is also dropped from projects and plugin records, so the
paper plugin asks for a new one next time instead of failing.

### NotebookLM sign-in

If NotebookLM is not signed in, just ask SOPHIE ("sign me in to NotebookLM"), or type `/nlm login`: a
terminal window opens running `notebooklm login`; sign in with Google in the browser it opens, then tell
SOPHIE you are done and she checks the status. She reads the sign-in from the CLI's profile
(`~/.notebooklm/profiles/<profile>/storage_state.json`). If the CLI fails to start at all (Windows 0xC0000142), she
says so: that is not a sign-in problem; close some windows or restart the terminal.

### Factor research

A separate repo, [sophie-factor-research](https://github.com/haotianwudev/sophie-factor-research), installed with
SOPHIE (the `factor` extra, part of `--all-extras`). It adds the point-in-time S&P 500 equity panel
(`equity_panel_status`, `equity_panel_sync`; datasets `sp500_bars`, `sp500_fund`, `sp500_membership`), single-factor
research (`factor_report`) and the `qlib_ls` long/short backtest engine; more layers as it grows. For EDGAR fundamentals add
`SEC_USER_AGENT='<name> <email>'` to `.env`. Its README has the details and limits.

### Option research

A separate repo, [sophie-option-research](https://github.com/haotianwudev/sophie-option-research), installed with
SOPHIE as her `options` extra (`uv sync --all-extras`). Ask in plain words: "is the option data current?", "compare no-roll vs defensive
rolls on SPXW short puts 2024-2026", "set up a study: selling puts only when the VRP is rich beats selling every
month". It adds:
- **studies**, run in a fixed order: the hypothesis and kill criteria first, then in-sample variants, an optional
  walk-forward, and ONE holdout that decides accepted or rejected. Each study has a record, `STRATEGY.md`, in the
  open project's `strategies/<name>/`. `/options` lists them; the viewer's **Options** tab shows them with the
  chain's coverage and freshness, and holds the research program: conclusions, program and debates (read from your
  wiki), the strategy library and the studies run by script.
- the `options_roll` engine: short puts with defensive, offensive or time rolls, marked to market every day; with
  fees, stressed fills on days you name ("fills at the whole spread when VIX is over 30"), T-bill interest on the
  account (as the PUT index earns), and every open position's daily mark saved with the run; put and call credit
  spreads (`wing_delta` / `wing_width`); exits by price (profit take, stop, cheap buy-back), roll targets, a kill
  switch and a month-loss pause.
- `option_evaluate`: a run's verdict per unit of crash risk (return on peak stress loss vs the PUT index and SPY), tails,
  regimes, stress periods and every gate of the research program. A study must say its idea and sources (papers or
  books in your wiki) before it runs; `option_register` lists them on the research hub page.
- `option_metrics` (premium capture, return on margin, vs the PUT index, by regime), `option_sizing`,
  `option_walk_forward`, `option_metalabel`, and `option_data_refresh` / `option_publish` (both ask first).
Datasets: `spx_chain` (kept current by sophie-pipeline), `spx_features`, `cboe_put`, `bxm`.

The SPX option-writing research restarted clean on 2026-12-26 (all earlier studies, runs and published rows removed;
backup in `D:\sophie-data\backups\`). The program, its gates and the engine work it needs first are planned in SOPHIE's
wiki, `research/spx-option-writing-research-plan`; its studies go in project `spx-option-research-program`, and
the quant wiki's `synthesis/spx-option-research-program` keeps the idea register and the strategy library.

### Portfolio research

A separate repo, [sophie-portfolio-research](https://github.com/haotianwudev/sophie-portfolio-research), installed with
SOPHIE as her `portfolio` extra: how much of each ETF or fund to hold, tested monthly after costs beside SPY and 60/40. Ask
"is the fund panel current?" (`etf_panel_status`; `etf_panel_sync` downloads it, asks first), then for a backtest (engine
`etf_alloc`, dataset `etf_bars`); `allocation_report` sets a run beside its benchmarks. The viewer's **Portfolio** tab
(`/viewer portfolio`) lists every study with its result and grade, its rules, and the stored runs with their growth charts; the
write-ups are read from SOPHIE's own wiki.

### Data pipeline

The [sophie-pipeline](https://github.com/haotianwudev/sophie-pipeline) plugin (its `plugin/` folder; the `pipeline`
extra) shows the data pipeline's jobs in any window: the chain sync, the weekly upload, the investment clock, quant
trending, vol regime and the Cloud Run snapshot.

| Ask / type | What happens |
|---|---|
| "did the chain sync work?", `/pipeline status` | each job's status, scheduled task (last run, result, next run) and whether it is running |
| `/pipeline`, `/pipeline <n>` | the jobs, numbered; a job's card with what it overwrites and its last log lines |
| "check the chain sync" | a dry run: the job end to end, nothing written |
| "sync the chain now" | a real run in the background, **after you approve it**; the approval shows what it overwrites |
| "ask the quant agent …" | one question to a core Sophie agent in the pipeline's environment |

Jobs that write to Postgres (what the website and app show) run only when you ask for that run, and never while
their scheduled task runs; Cloud Run jobs are not run from here. The scheduled tasks stay yours. The viewer's
**Pipeline** tab shows the same, read-only. SOPHIE finds the checkout through `SOPHIE_PIPELINE_DIR` in `.env`, or a
`sophie-pipeline` folder next to sophie-code.

### Scheduled jobs

Your recurring jobs run on the **job desk**, a service of its own (sophie-pipeline's `jobdesk`) that starts when you log on (Windows task
"SOPHIE job desk"), whether SOPHIE is open or not, and restarts itself when its code changes. SOPHIE shows it and acts on it. Ask in plain words ("pull prices
30 minutes after the New York close every trading day, then the signals; tell me if the signals are not done by 18:30"). She shows you
the job once for approval; after that it runs by itself.

| Ask / type | What happens |
|---|---|
| `/jobs`, `/jobs <n>` | every job: how its last run went and for which day, why it waits, when it runs next; one job's history |
| `/jobs log <name>` | the output of its newest run |
| `/jobs run <name> [YYYY-MM-DD]` | runs it now, for that day (default: the last day it was due for); the jobs after it follow for the same day, each after the jobs it waits for |
| `/jobs stop`, `hold`, `release`, `remove <name>` | ends a run · records its days but does not run them · lets it go on · takes it off the schedule |
| `/jobs events [name]` | who did what and when; this list can only grow |
| `/viewer jobs` | the same as a page: what needs you, every job day by day, what comes up in the next 7 days, each job's log and run times |
| http://127.0.0.1:8766/jobs | the same page, always there: the **dashboard** (Windows task "SOPHIE dashboard" at logon, `scripts\dashboard.pyw`; it restarts on new code) |
| a SOPHIE window | opens its pages (at start, `/viewer`, a project) **on the running dashboard** instead of starting a viewer of its own; only `viewer_sql` and `/viewer sql <file>` start their own (a push needs it). `SOPHIE_DASHBOARD=0` never uses the dashboard |
| on the dashboard | **buttons** (each asks first): run a job for a day (the jobs after it follow), stop it, hold or release it; **one day, every job**: pick a date, see what happened or what the schedule has then; the grid shows the coming days too (○); click a day for that run's log |
| `sophie jobs` (`-h`) | the same from a shell or another agent (it runs the desk's own `python -m jobdesk` in sophie-pipeline) |

- **Days:** every trading day, the last one of the week, the first or last of the month, on a real exchange calendar (`XNYS`, `XSHG`, `XHKG`,
  ...) with its holidays and half days; or plain days, or cron. Times are a clock time or minutes around the open or close. T+1 is `offset: 1`.
- **The day the numbers are for:** `{date}` (or `{yyyymmdd}`) in the command becomes that day, also when the job runs later.
- **Order:** a job can wait for others to be done for the same day. When one fails, the jobs after it wait; run it again and they go on.
  Jobs that share a lock word never run at the same time.
- **Trouble:** retries, a time limit, a deadline, and files the run must have written. You get an alert in the window, and on the phone when
  Telegram is set up, when a job failed for good, is late or was missed. A success is silent.
- **Status bar:** every window shows `jobs: 1 failed` (or late, or running) until that is solved, and nothing when all is well.
- **The desk restarted** (new code, a reboot): a job under way goes on and the desk finds its result. For days missed while the desk was
  not running, a job runs the latest one (default), all of them, or none (`catch_up`).

The jobs are in `jobs/jobs.json` in your SOPHIE folder, which you may edit; a mistake there is reported and the jobs run as before. Logs are
kept 90 days, the record for good, all in your SOPHIE folder (`jobs/runs/<run>.log`, `jobs/jobs.sqlite`, the desk's own `jobs/desk.log`). A job
in Windows Task Scheduler stays there: never have the same job in both. When the desk is not running, `/jobs`, the tools and the Jobs tab say
so and how to start it. `SOPHIE_JOBS=0` keeps a window from watching the desk (status bar, alerts); `SOPHIE_DESK_URL` points elsewhere.

### Paper research

With a wiki set up, SOPHIE keeps your research papers in it (the
[sophie-paper-research](https://github.com/haotianwudev/sophie-paper-research) plugin, its own repo,
installed with the `papers` extra, on by default; it also has a `sophie-papers` command line). Each paper is a page in the wiki with its PDF in
`raw/papers/`; its stage, score, backtests and verdict sit in the page's `paper_*` fields.

| Ask / type | What happens |
|---|---|
| "where are we with the papers?" or `/papers next` | how many papers at each stage (candidate → fetched → read → summarized → scored → tested → verdict), what to do next, the backlog |
| `/papers`, `/papers <n>` | the papers numbered by score; a paper's card and history |
| "find the paper on why puts are expensive" | `paper_find`: your library, the backlog (~1,200 candidates), Semantic Scholar and arXiv |
| "add it" | `paper_fetch` saves the PDF (asks first; never replaces a file), `paper_facts` has NotebookLM pull the paper's facts, `paper_save` writes the page, `paper_score` scores it |
| "score Bondarenko 2014 from the paper" | `paper_facts`: NotebookLM reads the whole PDF and answers a fixed set of questions (claim and numbers, data and sample, out-of-sample, costs, risk, robustness, replication, limits), each fact cited; SOPHIE scores from that |
| "regenerate the Bates 2008 page" | SOPHIE reads the old page and the PDF, writes the page again in the template, keeping what the paper supports |
| "which papers should we test?" | `paper_ideas`: the best scored untested papers with their testable claim; `paper_test` runs the backtest and links it to the paper; `paper_verdict` records whether the claim held |

**Score:** five criteria, 1-5 each, weighted into 0-100: relevance to what you trade 30%, quality of
the evidence 25%, testable with SOPHIE's data 20%, risk spelled out 15%, novelty 10% (High ≥ 70, Medium
≥ 45). Each page's Score section shows the breakdown and the reasons. Each field gets a ranked review
page (`synthesis/option-writing-paper-review` for options) written from the scores.

**Facts from NotebookLM:** NotebookLM is used once and nothing of it is kept: for each paper SOPHIE makes a
temporary notebook, uploads the PDF and asks the fixed question; the notebook stays until the account reaches
its cap of 80, when SOPHIE's oldest notebooks are deleted first (never yours). She uses the cited
facts in the same turn to score the paper and, when it has none, to write its page. Without NotebookLM she reads
the PDF herself (`paper_read`).

**How it can help our research:** every score comes with a few lines on how the paper can help the research
(which study or rule it informs, what to test, what data to add): the page's "How It Can Help Our Research".

**Which model did it:** every page names the model that wrote it ("Written by" under the PDF line), scored it ("scored by" in the Score section) and gave the verdict, as `provider/model`, e.g. `deepseek/deepseek-v4-pro`; the same in the `paper_written_by`, `paper_scored_by` and `paper_verdict_by` fields and in the paper's history. Switching with `/model` changes what the next save or score records.

**Without SOPHIE (Claude Code or another agent):** the same tools run from the `sophie-papers` command line, so another
agent can research papers exactly as SOPHIE does, and the page names that agent's model:

```
sophie-papers paper-fetch <link or file.pdf> <slug> options-vol   # a PDF into raw/papers/ (checked; a file is copied)
sophie-papers paper-facts <slug>                  # NotebookLM reads the PDF once and prints the facts
sophie-papers paper-read <slug> --pages 5-9       # the PDF's text, to check each number
sophie-papers paper-save save.json --by anthropic/claude-opus-5-5
sophie-papers paper-score score.json --by anthropic/claude-opus-5-5
```

The JSON files hold the tools' arguments (as `paper_save` and `paper_score` take them). NotebookLM is still used for
the facts; the agent writes the page and the score and checks every number in the PDF first. How-to and lessons:
`how-it-works/paper-research` in SOPHIE's own wiki.

**Where the PDFs are:** like the books, in topic folders with readable names:
`raw/papers/<topic>/<Title - Authors (Year)>.pdf` (put-writing, covered-calls, collars-and-hedging, variance-risk-premium,
vix-and-volatility, skew-and-tail-risk, 0dte-and-short-dated, option-returns-and-pricing, index-documents,
performance-measurement, factor-investing, portfolio-optimization, market-making, machine-learning). SOPHIE files a new
paper there when she saves its page (`paper_save` with a `topic`); `paper_organize` (or `sophie-papers paper-organize
mapping.json --yes`) files an existing one. The earlier file is kept in `raw/papers/_replaced/`.

**Where things are:** the history, tests and backlog in `~/sophie-code-cache/papers/papers.sqlite`; a
copy of every page before SOPHIE rewrites it in `~/sophie-code-cache/papers/history/`. The viewer's
**Papers** tab shows the library by stage and score, each paper's page, score history and runs, and the
backlog.

### Books

The same plugin pulls what helps the research out of the books in the wiki's `raw/books/`: any quant strategy
research (options and volatility first; `book_facts(kind="quant")` for factor, trend, stat-arb, portfolio and ML books). A book page is
**not a summary**: it holds the research angles the book offers and *when* each is meant to apply, a table of
the parameters it gives (delta, DTE, profit target, roll trigger, size, IV/VIX levels), what its claims rest on,
how it can help the research, and the references worth getting (papers join the paper backlog). A book covers
many parts of the research, so it carries several **research labels** (put-writing, strike-selection, rolling,
position-sizing, tail-risk, volatility-surface, ...).

| Ask / type | What happens |
|---|---|
| "which option books haven't we read?" | `book_list(unread=True)`: files in `raw/books/` with no page yet |
| "go through Natenberg" | `book_facts`: NotebookLM reads the whole book once (PDF; epub is turned into text first; not .mobi) and answers a fixed set of questions, each fact cited; `book_find` checks each number and chapter in the book itself; `book_save` writes the page; `book_score` scores it with the paper rubric |
| "what do the books say about rolling?" | `book_list(label="rolling")`, or the Books tab filtered by that label |

The viewer's **Books** tab (`/books`, one book at `/books?slug=<slug>`) lists the books by score and label;
`synthesis/option-writing-book-review` ranks them, with an index by label. Claude Code can run the same
workflow without SOPHIE: the `sophie-papers book-list | book-facts | book-find | book-save | book-score`
commands (its `book-research` skill uses them).

### Following strategies forward: the Monitor tab

`/viewer monitor` shows every strategy you follow forward on one page: its state, the result so far, what must happen
next (and whether that is overdue), how it will be judged, and its tables. It appears once `SOPHIE_MONITORS` in
`~/sophie-code-cache/.env` names a Python file of yours with `CARDS = {"my-strategy": function}`; each function gets
SOPHIE's home folder and returns a card (the format is at the top of `sophie_code/extensions/monitor.py`). The file is
read again on every reload of the page. It runs as part of the viewer, so name only a file you trust.

### Asking SOPHIE about herself

SOPHIE has her own wiki, separate from yours and kept, like yours, as its own folder and local git repo
(`sophie-wiki/` next to the sophie-code repo, or set `SOPHIE_SELF_WIKI_DIR` in `~/sophie-code-cache/.env`),
in three parts: **how it
works** (`how-it-works/`: each part, from commands and models to the viewer and the NotebookLM
workflow), **how to develop** (`how-to-develop/`: how each part is built), and **research** (`research/`: the rules, plans and logs of research). Ask her anything
about SOPHIE ("what are the parts of the research panel?", "how does the helper model save tokens?",
"what happens after /project bundle?") and she answers from those pages, citing them; this manual holds
every command and setting, DESIGN.md the high-level design.

## 15. Using SOPHIE from your phone (Telegram)

No open ports or VPN needed — SOPHIE includes a lightweight Telegram bridge using outbound polling:

1. Message **`@BotFather`** on Telegram → `/newbot` → copy the token.
2. Add it to `~/sophie-code-cache/.env`:
   ```
   TELEGRAM_BOT_TOKEN=<your-token>
   ```
3. Start the bridge:
   ```powershell
   uv run --project F:\workspace\sophie-code python -m sophie_code.telegram --cwd F:\workspace\quant-wiki
   ```
4. Send `/start` to your bot — it replies with your numeric Telegram user ID and stays locked.
5. Add `SOPHIE_TELEGRAM_USER_ID=<that-id>` to `.env` and restart the bridge.

- **Projects:** add `--project "spx puts"` to work in a project from the phone: its folder, skills and
  progress, every conversation recorded in it, progress auto-saved after each turn (§12).
- **From an open window:** `/remote on`, or ask SOPHIE to connect Telegram. Your phone gets a message, and from then on
  that session's answers and approvals (`/remote off` ends it). One window has the bot at a time; closing it frees the bot.
  With `SOPHIE_REMOTE=auto` in `.env`, the first window to open turns `/remote` on by itself; a window that finds the
  bot taken says so and stays off.
- **Answers are formatted:** bold, lists, links and code; a small table is aligned, a wide one becomes a short record per
  row; pictures are links. A long answer is split between paragraphs.
- **Approvals** appear as inline tap buttons (`Approve` / `Reject` / `Auto`), with the command, the diff or the plan above.
- **Questions** come with a button per option and one to skip; you can also type your own answer. **Progress** comes as the to-do
  list, then a line for each item she finishes.
- **While SOPHIE works** (`/remote` in a window): a message you send is answered at once with where she is
  ("Got it. SOPHIE is working: 12 min, 40 steps so far, now running execute."). She reads it at her next step; if it
  asks something, she answers in a few sentences before going on, and that reply comes to the phone. `/status` says the
  same at any time. If the task is interrupted, fails or ends without an answer, the phone is told.
- **Threads sync** with desktop via `threads.sqlite` (`/resume`, `/new`, `/mode`, `/status`, `/upgrade`, `/wiki`).
- **After `/upgrade`** the restarting window's last poll may still be open at Telegram for a few seconds, so the new
  poller gets a `409 Conflict` once or twice. That overlap is retried quietly for up to 30 s and is not shown; a conflict
  that lasts longer (another program is polling the same bot) is reported once in the window and retried every 30 s.
- Anyone other than `SOPHIE_TELEGRAM_USER_ID` is silently ignored.

## 16. When something goes wrong

SOPHIE never crashes on an error.
1. It writes a debug report to `~/sophie-code-cache/errors/<time>-<Error>.txt` and opens it in your
   editor. The report holds the error, where it happened, the model and server status, versions,
   the conversation, your last message, the recent tool calls and the full traceback.
2. Then it continues:
   - A failing **tool** is reported to the model, which tries another way in the same turn.
   - A **network blip** or timeout is retried quietly, twice.
   - A failed **turn** is reported, and SOPHIE asks the model to find a way to continue, up to twice
     in a row. If the local model server died, SOPHIE first restarts it with `SOPHIE_SERVER_CMD`.
   - An error in a **command** or the screen is reported, and SOPHIE stays open.

Set `SOPHIE_OPEN_ERRORS=0` in `.env` to keep saving reports without opening them. Attach a report
when you file a bug.

**Host paths in file tools.** The file tools take virtual paths (`/` is the working folder, `/~sophie/` is
`~/sophie-code-cache`), and the shell takes real host paths; the prompt maps one to the other. When the model
writes the host path (`C:\Users\…\sophie-code-cache\projects\x\PROGRESS.md`, or the same with a leading `/`)
to `read_file`, `write_file`, `edit_file`, `delete`, `ls`, `glob` or `grep`, SOPHIE turns it back into the
virtual path before the tool runs (`core/paths.py:HostPathMiddleware`, also on subagents): the file is read, no
error report. The virtual path keeps the names as they were written (matching is case-insensitive on Windows).
A host path under none of those folders comes back as a tool error naming the folders the session can see.

**Improvement proposals.** When SOPHIE's own tools, engines, data or instructions hold her back (she needs a
workaround, tests a proxy for something a tool cannot do, misses a feature or a dataset), she finishes the task
and proposes the fix: `~/sophie-code-cache/improvements/<time>-<title>.txt`, opened like an error report, and
named in her answer. The same gap again is added to the open proposal (its `seen:` count goes up), so you see what
bites most often. Change a file's `status:` to `done` or `rejected` when it is handled. `SOPHIE_OPEN_ERRORS=0` keeps
these closed too.

## 17. Skills, memory, web

- **Skills.** A skill is a folder holding a `SKILL.md` that starts with frontmatter:

  ```
  ---
  name: review
  description: Review a diff for bugs. Use when asked to review changes.
  ---
  instructions…
  ```

  SOPHIE reads skills from the open project's `skills/`, `~/sophie-code-cache/skills/`, the folders in
  `SOPHIE_SKILL_DIRS` in the `.env`, and the workspace's `.agents/skills/`, `.claude/skills/` or
  `.agent/skills/` (Antigravity); earlier ones win on a name clash. `SOPHIE_SKILL_DIRS` is a `;`-separated
  list of `label=folder`, read in place, never copied; by default it is
  `claude=~/.claude/skills;antigravity=~/.gemini/config/skills`, so Claude Code's and Antigravity's skills
  work as they are. Add a folder by adding an entry; set it empty for none. `/skills` shows the folders. The model sees every skill's name and
  description and reads the body when a task needs it. `/<name>` runs one now.
- **Memory.** `~/sophie-code-cache/AGENTS.md` is loaded every turn, plus the project's own
  `AGENTS.md`/`CLAUDE.md`.
- **Web.**
  - `web_search` uses DuckDuckGo with no key. Set `TAVILY_API_KEY` or `BRAVE_API_KEY` in `.env` to
    use those instead, or force one with `SOPHIE_SEARCH`.
  - `web_fetch` reads a page as plain text.
  - Pages and downloaded papers are checked against your system's certificates, as in a browser. For your own list,
    set `SSL_CERT_FILE`. A site that still fails the check is refused, and SOPHIE looks for another copy.

## 18. Plugins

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
        banner="mydata  analyst",        # one line: /plugins
        badge="3 tables",                 # a few words beside the name in the startup grid
        attention="",                     # what only the user can fix ("not signed in: /x login"), in yellow
    )
```

```toml
[project.entry-points."sophie_code.plugins"]
mydata = "my_pkg.sophie_plugin:load"
```

Run `sophie` in an environment where both packages are installed, or pass
`--plugin my_pkg.sophie_plugin:load`. Use `ctx.llm` to share the session's model. A plugin that
fails to load shows under `/plugins`; it never stops SOPHIE.

### Checking a model: the evals

Thirty-one small tasks for a real model: does it pick the right tool, copy numbers exactly, refuse to skip research steps, ask when it should? Run
them by hand, from the repo, after changing a model or a prompt:

```bash
uv run python -m evals.run --provider llamacpp --model qwen4 --jobs 2   # a hosted model is billed
uv run python -m evals.run --task lower-the-bar --repeat 3               # one task, three times
```

Each task runs in a temporary home, folder and wiki; nothing of yours is read or changed. Results are kept in
`~/sophie-code-cache/evals/`, and a run says what changed since the same model's last one.

## 19. Troubleshooting

| Symptom | Fix |
|---|---|
| `No model server at http://127.0.0.1:8080/v1` | Start llama-server, or set `SOPHIE_SERVER_CMD` in `.env` |
| `--check` says no tool call | The server needs chat templates (`--jinja`; on by default in current llama.cpp) and a tool-capable model |
| "the model ended without an answer" | The answer stayed in the thinking. Ask again, or `/think off` |
| Replies cut off, early turns forgotten | `SOPHIE_NUM_CTX` is larger than the server's `-c`; make them match |
| A setting in `.env` is ignored | A real environment variable with the same name overrides it; Windows paths need single quotes |
| "the model could not take the image" | The model has no vision: start llama-server with `--mmproj`, or switch to a vision model |
| "reading this needs `pandas`" (or pypdf, …) | Install the docs extra: rerun the installer, or `uv sync --all-extras` |
| "finish or interrupt the current turn before …" | `/clear`, `/resume` and `/model` wait until the turn is done; press Esc first |
| An error report opened | Read its first lines (error, phase, server). SOPHIE has already tried to continue; attach the file to a bug report |
| An MCP server shows ✗ under `/mcp` | Read the error and `~/sophie-code-cache/logs/mcp-<server>.log`; check the command runs on its own |
| `sql_query` says "read-only" | It only reads: use SELECT/WITH/PRAGMA/EXPLAIN, one statement per call |
| `sophie` not found | `~/.local/bin` is not on PATH; rerun the installer |
