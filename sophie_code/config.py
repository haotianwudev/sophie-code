"""Settings: one place for every knob. Defaults come from the environment, the CLI overrides them.

Environment variables (all optional):
    SOPHIE_MODEL / SOPHIE_PROVIDER   model name and provider (default: qwen4 on llamacpp)
    SOPHIE_BASE_URL / SOPHIE_API_KEY endpoint for OpenAI-compatible providers (llamacpp, vllm, ...)
    SOPHIE_NUM_CTX                   context window of a local model (default 32768)
    SOPHIE_THINK=0                   turn the model's thinking off (on by default; shown in the UI)
    SOPHIE_EXECUTE_TIMEOUT           seconds before a shell command is killed (default 300)
    SOPHIE_HOME                      memory, skills and threads (default ~/.sophie)
    SOPHIE_PLUGINS                   extra plugins, comma separated "module:attr"
    SOPHIE_SERVER_CMD                command that starts the local model server; run when it is down
    SOPHIE_SEARCH                    force a web_search backend (tavily, brave, duckduckgo)
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    model: str = field(default_factory=lambda: _env("SOPHIE_MODEL", "qwen4"))
    provider: str = field(default_factory=lambda: _env("SOPHIE_PROVIDER", "llamacpp"))
    base_url: str | None = field(default_factory=lambda: _env("SOPHIE_BASE_URL"))
    api_key: str | None = field(default_factory=lambda: _env("SOPHIE_API_KEY"))
    # A local model's real context window. It is also declared as the model's max_input_tokens, so
    # deepagents summarises before the window fills instead of the server silently truncating.
    num_ctx: int = field(default_factory=lambda: int(_env("SOPHIE_NUM_CTX", "32768")))
    # Thinking is on and streamed to the UI. Some models (qwen3.5 was one) then end a turn with the
    # answer inside the reasoning and an empty message; the UI flags that, and SOPHIE_THINK=0 or
    # /think turns it off.
    think: bool = field(default_factory=lambda: _env("SOPHIE_THINK", "1") == "1")
    execute_timeout: int = field(default_factory=lambda: int(_env("SOPHIE_EXECUTE_TIMEOUT", "300")))
    home: Path = field(default_factory=lambda: Path(_env("SOPHIE_HOME", str(Path.home() / ".sophie"))))
    plugins: tuple[str, ...] = field(
        default_factory=lambda: tuple(p.strip() for p in (_env("SOPHIE_PLUGINS", "") or "").split(",") if p.strip())
    )
    # Load plugins advertised through the `sophie_code.plugins` entry point group.
    entry_point_plugins: bool = True

    def with_(self, **changes) -> "Settings":
        """A copy with the given fields changed; None values are ignored (unset CLI flags)."""
        return replace(self, **{k: v for k, v in changes.items() if v is not None})

    @property
    def threads_db(self) -> Path:
        return self.home / "threads.sqlite"

    @property
    def memory_file(self) -> Path:
        return self.home / "AGENTS.md"
