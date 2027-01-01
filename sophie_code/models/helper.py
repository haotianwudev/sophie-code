"""The helper model: SOPHIE's repeated side calls (conversation titles, project auto-save, /btw,
context summaries) run on it, so a paid main model is billed only for the agent's own work.

SOPHIE_HELPER picks it:

    auto (default)   the main model with thinking off when the main model is local (it is free); when
                     it is hosted (deepseek, anthropic, ...) the local llama.cpp server if one answers
                     at SOPHIE_HELPER_URL (default http://127.0.0.1:8080/v1), else the main model
    main             always the main model, thinking off
    provider:model   a given model, e.g. llamacpp:qwen4, ollama:qwen3:8b, deepseek:deepseek-chat

A separate helper falls back to the main model (thinking off) when a call fails, so a local server
that went away costs tokens, never a missing title or progress entry. Each helper reports its own
input window (`Helper.window`): callers size what they send to it (`char_budget`), because a free
local helper usually has a much smaller window than a hosted main model.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Any

from sophie_code.config import Settings
from sophie_code.models.providers import LLAMACPP_URL
from sophie_code.models.registry import build_model, resolve

CHARS_PER_TOKEN = 3       # conservative: English prose is ~4, code and CJK fewer
PROBE_TIMEOUT = 0.7       # seconds: the local server is on this machine


@dataclass
class Helper:
    llm: Any                 # what to invoke (a separate helper carries a fallback to the main model)
    window: int | None       # the helper's input window in tokens, None when unknown
    label: str               # for /model and --check
    separate: bool           # not the main model
    chat_model: Any = None   # the helper itself, without the fallback wrapper


def window_of(llm) -> int | None:
    profile = getattr(llm, "profile", None) or {}
    value = profile.get("max_input_tokens") if isinstance(profile, dict) else None
    return value if isinstance(value, int) else None


def char_budget(window: int | None, cap: int, share: float = 0.5) -> int:
    """Characters of text to send a model with this window: `share` of it, at most `cap`."""
    if not window:
        return cap
    return max(2000, min(cap, int(window * share * CHARS_PER_TOKEN)))


def local_model_id(url: str) -> str | None:
    """The model a local OpenAI-compatible server serves, or None when nothing answers."""
    import httpx

    try:
        r = httpx.get(f"{url.rstrip('/')}/models", timeout=PROBE_TIMEOUT)
        if r.status_code != 200:
            return None
        data = r.json().get("data") or []
        return short_model_name(str(data[0].get("id") or "local")) if data else "local"
    except (httpx.HTTPError, ValueError, AttributeError, IndexError):
        return None


def short_model_name(model_id: str) -> str:
    """llama-server names its model by the GGUF path; keep the file name, lower case and without the
    shard suffix, so the sampling presets (matched on the name, e.g. "qwen") apply."""
    import re
    from pathlib import PureWindowsPath

    name = PureWindowsPath(model_id).name
    if name.lower().endswith(".gguf"):
        name = re.sub(r"-\d{5}-of-\d{5}$", "", name[:-5])
    return name.lower() or "local"


def _is_local(s: Settings) -> bool:
    provider = resolve(s.provider)
    return bool(provider and provider.local)


def _main_quiet(settings: Settings, main_llm, injected: bool):
    """The main model with thinking off (the model itself when it was injected, e.g. in tests)."""
    if injected:
        return main_llm
    return build_model(settings.with_(think=False))


def resolve_helper(settings: Settings, main_llm, injected: bool = False) -> Helper:
    choice = (settings.helper or "auto").strip()
    main_label = f"{settings.provider}/{settings.model}"
    if injected or choice.lower() == "main" or (choice.lower() == "auto" and _is_local(settings)):
        llm = _main_quiet(settings, main_llm, injected)
        return Helper(llm, window_of(llm) or window_of(main_llm), f"{main_label} (the main model, thinking off)",
                      False, llm)
    url = settings.helper_url or LLAMACPP_URL
    if choice.lower() == "auto":
        model_id = local_model_id(url)
        if model_id is None:
            llm = _main_quiet(settings, main_llm, injected)
            return Helper(llm, window_of(llm) or window_of(main_llm),
                          f"{main_label} (thinking off; no local server at {url})", False, llm)
        hs = dataclasses.replace(settings, provider="llamacpp", model=model_id, base_url=url, api_key=None,
                                 think=False)
    else:
        sep = min((c for c in ":/" if c in choice), key=choice.index, default=":")   # vercel:zai/glm-5.3, ollama/qwen3:8b
        provider, _, model = choice.partition(sep)
        if not provider or not model:
            raise ValueError(f"SOPHIE_HELPER={choice!r}: use auto, main or provider:model")
        hs = dataclasses.replace(settings, provider=provider, model=model, base_url=settings.helper_url or None,
                                 api_key=None, think=False)
    helper = build_model(hs)
    fallback = _main_quiet(settings, main_llm, injected)
    return Helper(helper.with_fallbacks([fallback]), window_of(helper), f"{hs.provider}/{hs.model}"
                  + (" (local)" if _is_local(hs) else ""), True, helper)


def make_summarizer(helper: Helper, prompt: str):
    """deepagents' context summary written by the helper (with its fallback), as a `summarizer`
    function: the main model still decides when to summarise and what to keep."""
    from langchain_core.messages import get_buffer_string

    from sophie_code.core.messages import text_of

    def summarize(messages: list) -> str:
        body = get_buffer_string(messages, format="xml")
        return text_of(helper.llm.invoke(prompt.format(messages=body).rstrip())).strip() or "(no summary)"

    return summarize
