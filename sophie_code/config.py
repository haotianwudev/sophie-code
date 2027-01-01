"""Settings: one place for every knob.

Everything SOPHIE keeps lives in one folder, SOPHIE_HOME (default ~/sophie-code-cache):

    .env            every setting with its default, plus API keys; created on first run
    threads.sqlite  conversations (/resume, sophie -c)
    plans/          each approved plan, as Markdown
    AGENTS.md       long-term memory
    skills/         personal skills
    projects/       one folder per project: project.json, PROGRESS.md, skills/ (/project)
    jobs/           jobs.json (the scheduled jobs), jobs.sqlite (their record), runs/ (logs) (/jobs)
    quant/          datasets.json, runs.sqlite + runs/, envs/qlib (see sophie_code/quant)

Precedence: CLI flag > process environment > SOPHIE_HOME/.env > built-in default.

Environment variables (all optional):
    SOPHIE_MODEL / SOPHIE_PROVIDER   model name and provider (default: deepseek/deepseek-v4.1-flash on vercel, the Token Pass)
    SOPHIE_BASE_URL / SOPHIE_API_KEY endpoint for OpenAI-compatible providers (llamacpp, vllm, ...)
    SOPHIE_NUM_CTX                   context window of a local model (default 32768)
    SOPHIE_THINK=0                   turn the model's thinking off (on by default; shown in the UI)
    SOPHIE_THINK_EFFORT=max          how hard DeepSeek thinks: low, high, max (default: high)
    SOPHIE_EXECUTE_TIMEOUT           seconds before a shell command is killed (default 300)
    SOPHIE_HOME                      the folder above (only settable in the real environment)
    SOPHIE_PLUGINS                   extra plugins, comma separated "module:attr"
    SOPHIE_SERVER_CMD                command that starts the local model server; run when it is down
    SOPHIE_SEARCH                    force a web_search backend (tavily, brave, duckduckgo)
    SOPHIE_QUANT_DATA                where built quant data (qlib bins) goes; big, so D: is fine
    SOPHIE_QLIB_PYTHON               python of the separate qlib environment (see sophie_code/quant)
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _minutes(raw: str) -> float:
    try:
        return max(0.0, float(raw))
    except ValueError:   # a typo in the .env must not stop SOPHIE from starting
        return 10.0


def _update_policy() -> str:
    value = (_env("SOPHIE_UPDATE", "notify") or "").strip().lower()
    return value if value in ("auto", "off") else "notify"


DEFAULT_HOME = Path.home() / "sophie-code-cache"
LEGACY_HOME = Path.home() / ".sophie"

# Skill folders of other agents SOPHIE reads in place (SOPHIE_SKILL_DIRS; core/agent.py skill_sources).
DEFAULT_SKILL_DIRS = "claude=~/.claude/skills;antigravity=~/.gemini/config/skills"


def _skill_dirs() -> tuple[str, ...]:
    """SOPHIE_SKILL_DIRS entries (`label=folder` or a bare folder); unset = DEFAULT_SKILL_DIRS, empty = none."""
    raw = os.environ.get("SOPHIE_SKILL_DIRS")
    return tuple(d.strip() for d in (DEFAULT_SKILL_DIRS if raw is None else raw).split(";") if d.strip())


# Written to SOPHIE_HOME/.env on first run. Values already in the process environment are filled in.
ENV_TEMPLATE = [
    ("Model", [
        ("SOPHIE_MODEL", "deepseek/deepseek-v4.1-flash", "model name"),
        ("SOPHIE_PROVIDER", "vercel", "vercel, opencode, llamacpp, ollama, deepseek, gemini, anthropic, openai, ..."),
        ("SOPHIE_BASE_URL", "", "OpenAI-compatible endpoint; empty = http://127.0.0.1:8080/v1 for llamacpp"),
        ("SOPHIE_API_KEY", "", "key for SOPHIE_BASE_URL, if it needs one"),
        ("SOPHIE_NUM_CTX", "32768", "the local model's context window; match the server's -c"),
        ("SOPHIE_THINK", "1", "1 = model thinking on (shown in the UI), 0 = off"),
        ("SOPHIE_THINK_EFFORT", "", "how hard DeepSeek thinks: low, high or max; empty = high"),
        ("SOPHIE_CONTEXT_WINDOW", "", "the main model's input window in tokens; empty = known value (num_ctx for local models)"),
        ("SOPHIE_HELPER", "auto", "model for titles, auto-save, /btw, summaries: auto (free local server when the main model is hosted), main, or provider:model"),
        ("SOPHIE_HELPER_URL", "", "the helper's server; empty = http://127.0.0.1:8080/v1"),
        ("SOPHIE_MODELS", "", "paid OpenCode Zen or Vercel models /model lists, comma separated ids; empty = a built-in pick (GLM, DeepSeek, Kimi, Claude, GPT, Gemini)"),
        ("SOPHIE_SERVER_CMD", "", "command that starts the local model server when it is down"),
    ]),
    ("Agent", [
        ("SOPHIE_EXECUTE_TIMEOUT", "300", "seconds before a shell command is killed"),
        ("SOPHIE_PLUGINS", "", "extra plugins, comma separated module:attr"),
        ("SOPHIE_SEARCH", "", "force a web_search backend: duckduckgo, tavily, brave; empty = auto"),
        ("SOPHIE_OPEN_ERRORS", "1", "1 = open each error report (errors/ folder) in your editor, 0 = only save it"),
        ("SOPHIE_WIKI_DIR", "", "LLM Wiki root (containing wiki/, index.md, raw/, log.md); empty = auto-detect in cwd"),
        ("SOPHIE_SELF_WIKI_DIR", "", "SOPHIE's own wiki (about herself), its own folder and repo; empty = sophie-wiki next to the sophie-code repo"),
        ("SOPHIE_MONITORS", "", "Python file with the strategies the viewer's Monitor tab follows (CARDS = {id: function}); empty = no tab"),
        ("SOPHIE_SKILL_DIRS", DEFAULT_SKILL_DIRS, "other agents' skill folders, read in place: label=folder, separated by ; (empty = none)"),
        ("SOPHIE_VIEWER_ON_START", "1", "1 = launch the local viewer in the browser when SOPHIE starts, 0 = don't"),
        ("SOPHIE_PROJECT_VIEWER", "1", "1 = opening a project also opens its page in the local viewer, 0 = don't"),
        ("SOPHIE_PROJECT_AUTOSAVE", "1", "1 = save a project's progress after every turn (one model call), 0 = only when SOPHIE or you ask"),
        ("SOPHIE_SHOW_THINKING", "0", "1 = show the model's thinking text as it streams, 0 = one folded line (click it, or Ctrl+R for all, to read it)"),
        ("SOPHIE_ASK_TIMEOUT", "10", "minutes SOPHIE waits for an answer to her question before she takes the option she suggested; 0 = wait until you answer"),
        ("SOPHIE_JOBS", "1", "1 = an open SOPHIE window runs the scheduled jobs (/jobs), 0 = this one never does"),
        ("SOPHIE_CODE_DIR", "", "the folder of SOPHIE's own code (the sophie-code git repository); filled in at the first start"),
        ("SOPHIE_UPDATE", "notify", "new SOPHIE code: notify = say so in the status bar (/upgrade restarts on it), auto = also restart on it by herself when idle, off = only look on /upgrade"),
        ("SOPHIE_NLM_MAX_NOTEBOOKS", "80", "cap on NotebookLM notebooks; nlm_create refuses at it, nlm_purge lists what can go"),
    ]),
    ("Quant research", [
        ("SOPHIE_QUANT_DATA", "", "where big built data (qlib bins) go, e.g. D:\\sophie-data; empty = SOPHIE_HOME/quant/data"),
        ("SOPHIE_QLIB_PYTHON", "", "python of the separate qlib environment; empty = SOPHIE_HOME/quant/envs/qlib"),
    ]),
    ("API keys (only the providers you use)", [
        ("DEEPSEEK_API_KEY", "", ""),
        ("OPENCODE_API_KEY", "", "OpenCode Zen (provider opencode); empty = the OpenCode CLI's own login"),
        ("VERCEL_AI_GATEWAY_API_KEY", "", "Vercel AI Gateway (provider vercel); a Vercel Token Pass pays for its models first. AI_GATEWAY_API_KEY works too"),
        ("GEMINI_API_KEY", "", "Google AI Studio (provider gemini), from aistudio.google.com"),
        ("ANTHROPIC_API_KEY", "", ""),
        ("OPENAI_API_KEY", "", ""),
        ("TAVILY_API_KEY", "", "web_search via Tavily"),
        ("BRAVE_API_KEY", "", "web_search via Brave"),
        ("TELEGRAM_BOT_TOKEN", "", "optional phone bridge via python -m sophie_code.telegram"),
        ("SOPHIE_TELEGRAM_USER_ID", "", "your numeric Telegram user ID (lock the bot to you)"),
    ]),
]


def resolve_home() -> Path:
    return Path(os.environ.get("SOPHIE_HOME") or DEFAULT_HOME)


def _quote(value: str) -> str:
    # Single quotes: python-dotenv reads them literally, so Windows backslashes survive.
    return f"'{value}'" if any(c in value for c in ' #"\\') else value


def _move_legacy(home: Path) -> None:
    """Move a pre-0.1 ~/.sophie (memory, skills, threads) into the new home, item by item, so a home
    that already holds something (an icon, a .env) still receives them."""
    import shutil

    home.mkdir(parents=True, exist_ok=True)
    for item in LEGACY_HOME.iterdir():
        target = home / item.name
        if not target.exists():
            shutil.move(str(item), str(target))
    if not any(LEGACY_HOME.iterdir()):
        LEGACY_HOME.rmdir()


def ensure_home_dirs(home: Path) -> None:
    """The folders and memory file every session needs; safe to call repeatedly."""
    for sub in ("", "skills", "plans", "errors"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    memory = home / "AGENTS.md"
    if not memory.exists():
        memory.write_text("# SOPHIE memory\n\n", encoding="utf-8")


def _record_code_dir(env_file: Path) -> None:
    """Write where SOPHIE's code is into the .env when it does not say so yet (she runs from that checkout)."""
    from dotenv import dotenv_values

    from sophie_code.core.update import REPO

    if os.environ.get("SOPHIE_CODE_DIR") or dotenv_values(env_file).get("SOPHIE_CODE_DIR") or not (REPO / ".git").exists():
        return
    from sophie_code.tools.config import set_value

    try:
        set_value(env_file, "SOPHIE_CODE_DIR", str(REPO))
    except OSError:  # a read-only .env: she still finds the checkout she runs from
        pass


def init_home(home: Path) -> Path:
    """Create SOPHIE_HOME and its .env on first run (moving a legacy ~/.sophie in), then load the
    .env into the process environment without overriding what is already set. Returns the .env path."""
    if home == DEFAULT_HOME and LEGACY_HOME.is_dir() and not (home / "threads.sqlite").exists():
        _move_legacy(home)
    ensure_home_dirs(home)
    env_file = home / ".env"
    if not env_file.exists():
        lines = ["# SOPHIE settings. Real environment variables and CLI flags override these.", ""]
        for section, entries in ENV_TEMPLATE:
            lines.append(f"# --- {section}")
            for key, default, note in entries:
                if note:
                    lines.append(f"# {note}")
                lines.append(f"{key}={_quote(os.environ.get(key, default))}")
            lines.append("")
        env_file.write_text("\n".join(lines), encoding="utf-8")
    _record_code_dir(env_file)
    from dotenv import load_dotenv

    load_dotenv(env_file, override=False)
    return env_file


@dataclass(frozen=True)
class Settings:
    model: str = field(default_factory=lambda: _env("SOPHIE_MODEL", "deepseek/deepseek-v4.1-flash"))
    provider: str = field(default_factory=lambda: _env("SOPHIE_PROVIDER", "vercel"))
    base_url: str | None = field(default_factory=lambda: _env("SOPHIE_BASE_URL"))
    api_key: str | None = field(default_factory=lambda: _env("SOPHIE_API_KEY"))
    # A local model's real context window. It is also declared as the model's max_input_tokens, so
    # deepagents summarises before the window fills instead of the server silently truncating.
    num_ctx: int = field(default_factory=lambda: int(_env("SOPHIE_NUM_CTX", "32768")))
    # Thinking is on and streamed to the UI. Some models (qwen3.5 was one) then end a turn with the
    # answer inside the reasoning and an empty message; the UI flags that, and SOPHIE_THINK=0 or
    # /think turns it off.
    think: bool = field(default_factory=lambda: _env("SOPHIE_THINK", "1") == "1")
    # How hard it thinks, for models with levels (models/providers.py THINKING); "" = the model's default there.
    effort: str = field(default_factory=lambda: (_env("SOPHIE_THINK_EFFORT", "") or "").strip().lower())
    # The main model's input window when its profile does not say (models/registry.py).
    context_window: int | None = field(default_factory=lambda: int(v) if (v := _env("SOPHIE_CONTEXT_WINDOW", "")) and v.isdigit() else None)
    # The model for side calls: titles, project auto-save, /btw, context summaries (models/helper.py).
    helper: str = field(default_factory=lambda: _env("SOPHIE_HELPER", "auto") or "auto")
    helper_url: str | None = field(default_factory=lambda: _env("SOPHIE_HELPER_URL"))
    # Paid OpenCode Zen models /model lists besides the free ones (models/catalog.py FEATURED).
    featured_models: str | None = field(default_factory=lambda: _env("SOPHIE_MODELS"))
    execute_timeout: int = field(default_factory=lambda: int(_env("SOPHIE_EXECUTE_TIMEOUT", "300")))
    home: Path = field(default_factory=resolve_home)
    plugins: tuple[str, ...] = field(
        default_factory=lambda: tuple(p.strip() for p in (_env("SOPHIE_PLUGINS", "") or "").split(",") if p.strip())
    )
    # Load plugins advertised through the `sophie_code.plugins` entry point group.
    entry_point_plugins: bool = True
    # Optional LLM Wiki root; when unset, auto-detected if cwd has wiki/ plus index.md, raw/, or log.md.
    wiki_dir: str | None = field(default_factory=lambda: _env("SOPHIE_WIKI_DIR"))
    # SOPHIE's own wiki (extensions/selfwiki.py); unset = sophie-wiki/ next to the repo.
    self_wiki_dir: str | None = field(default_factory=lambda: _env("SOPHIE_SELF_WIKI_DIR"))
    # Quant research (sophie_code/quant): where built data goes, and the separate qlib environment.
    quant_data_dir: str | None = field(default_factory=lambda: _env("SOPHIE_QUANT_DATA"))
    qlib_python: str | None = field(default_factory=lambda: _env("SOPHIE_QLIB_PYTHON"))
    # The open project (sophie_code/projects), set by /project or --project; never from the .env,
    # so a new window starts outside any project.
    project: str | None = None
    # Other skill folders (SOPHIE_SKILL_DIRS): Claude Code's and Antigravity's unless the .env says otherwise.
    skill_dirs: tuple[str, ...] = field(default_factory=_skill_dirs)
    # Launch the local viewer in the browser when SOPHIE starts (SOPHIE_VIEWER_ON_START=0 turns it off).
    viewer_on_start: bool = field(default_factory=lambda: _env("SOPHIE_VIEWER_ON_START", "1") != "0")
    # Opening a project also opens its page in the viewer (extensions/viewer.py).
    project_viewer: bool = field(default_factory=lambda: _env("SOPHIE_PROJECT_VIEWER", "1") != "0")
    # After every turn in a project, save its progress unless the model did (projects/autosave.py).
    project_autosave: bool = field(default_factory=lambda: _env("SOPHIE_PROJECT_AUTOSAVE", "1") != "0")

    # Minutes a question of SOPHIE's waits before its suggested option is taken (core/ask.py); 0 = no limit.
    show_thinking: bool = field(default_factory=lambda: _env("SOPHIE_SHOW_THINKING", "0") == "1")  # the text in the window
    ask_timeout: float = field(default_factory=lambda: _minutes(_env("SOPHIE_ASK_TIMEOUT", "10")))

    # What to do about new SOPHIE code (ui/update.py): notify, auto or off.
    update: str = field(default_factory=_update_policy)

    def with_(self, **changes) -> "Settings":
        """A copy with the given fields changed; None values are ignored (unset CLI flags)."""
        return replace(self, **{k: v for k, v in changes.items() if v is not None})

    @property
    def threads_db(self) -> Path:
        return self.home / "threads.sqlite"

    @property
    def plans_dir(self) -> Path:
        return self.home / "plans"

    @property
    def env_file(self) -> Path:
        return self.home / ".env"

    @property
    def memory_file(self) -> Path:
        return self.home / "AGENTS.md"
