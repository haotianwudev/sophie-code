"""The model-provider registry.

A provider is a function `Settings -> BaseChatModel`, registered by name with `@register("name",
local=True)`. Built-in providers live in providers.py; any other name goes to LangChain's
`init_chat_model` (anthropic, openai, groq, google_genai, ...).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from langchain_core.language_models import BaseChatModel

from sophie_code.config import Settings


@dataclass(frozen=True)
class Provider:
    name: str
    build: Callable[[Settings], BaseChatModel]
    # A local model's context window is whatever the server was started with; SOPHIE declares it
    # (Settings.num_ctx) so summarisation happens before the server truncates.
    local: bool = False


PROVIDERS: dict[str, Provider] = {}

# Input windows (tokens) for hosted models whose LangChain profile has none, matched on the model
# name's prefix, longest first. Conservative on purpose: too small only summarises early, too big
# lets the provider reject or cut the conversation. SOPHIE_CONTEXT_WINDOW overrides any model.
KNOWN_WINDOWS: dict[str, dict[str, int]] = {
    "deepseek": {"deepseek-v4": 1_000_000, "deepseek-chat": 128_000, "deepseek-reasoner": 128_000,
                 "deepseek": 128_000},
    "opencode": {"": 128_000},   # when Zen's catalog cannot be read
    "vercel": {"deepseek/deepseek-v4": 1_000_000, "": 128_000},   # when the gateway's catalog cannot be read
    "gemini": {"": 1_000_000},   # when neither LangChain nor Google's model list says
}


def known_window(provider: str, model: str) -> int | None:
    registered = PROVIDERS.get(_key(provider))
    table = KNOWN_WINDOWS.get(_key(registered.name if registered else provider), {})
    name = model.lower()
    hit = next((p for p in sorted(table, key=len, reverse=True) if name.startswith(p)), None)
    return table[hit] if hit is not None else None


def _key(name: str) -> str:
    return name.lower().replace("-", "").replace("_", "").replace(".", "").replace(" ", "")


def register(*names: str, local: bool = False):
    def deco(fn: Callable[[Settings], BaseChatModel]):
        for n in names:
            PROVIDERS[_key(n)] = Provider(names[0], fn, local)
        return fn

    return deco


def resolve(name: str) -> Provider | None:
    return PROVIDERS.get(_key(name))


def build_model(s: Settings) -> BaseChatModel:
    provider = resolve(s.provider)
    if provider is None:
        from langchain.chat_models import init_chat_model

        kwargs = {"base_url": s.base_url} if s.base_url else {}
        llm = init_chat_model(s.model, model_provider=s.provider.lower(), **kwargs)
    else:
        llm = provider.build(s)
    window = s.context_window or (s.num_ctx if provider and provider.local else None)
    if window is None and not (isinstance(llm.profile, dict) and llm.profile.get("max_input_tokens")):
        window = known_window(s.provider, s.model)
    if window:
        llm.profile = {**(llm.profile or {}), "max_input_tokens": window}
    return llm


def check_model(llm: BaseChatModel) -> tuple[bool, str]:
    """One real round trip that must come back as a tool call: proves the endpoint is up, the model
    is loaded and its chat template does tool calling (llama-server needs --jinja for that)."""
    from langchain_core.tools import tool

    @tool
    def add(a: int, b: int) -> int:
        """Add two integers."""
        return a + b

    try:
        reply = llm.bind_tools([add]).invoke("Use the add tool to add 2 and 3.")
    except Exception as exc:  # noqa: BLE001 - report whatever the endpoint said
        return False, f"request failed: {exc}"
    calls = getattr(reply, "tool_calls", None) or []
    if calls and calls[0]["name"] == "add":
        return True, f"ok: tool call add({calls[0]['args']})"
    return False, f"no tool call in reply (is llama-server running with --jinja?): {str(reply.content)[:200]!r}"
