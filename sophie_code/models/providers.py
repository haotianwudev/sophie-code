"""Chat-model providers, as a small registry.

A provider is a function `Settings -> BaseChatModel`. Three are built in because local models need
care that LangChain's generic factory does not give them:

- `llamacpp` (aliases: llama, llama.cpp, openai-compatible): any OpenAI-compatible server, by default
  llama.cpp's `llama-server` on http://127.0.0.1:8080/v1. Thinking is switched with the chat
  template's `enable_thinking` flag, which Qwen 3.x and Qwen 4 templates honour, and the server's
  `reasoning_content` is kept (stock ChatOpenAI drops it) so the UI can show the model thinking.
- `ollama`: a local Ollama server, with `num_ctx` set explicitly (Ollama's default is 4096).
- `deepseek`: DeepSeek's API through langchain-deepseek, which keeps the model's thinking.
- `gemini` (aliases: google, google_genai, aistudio): Google AI Studio's Gemini API through
  langchain-google-genai. The key comes from SOPHIE_API_KEY, GEMINI_API_KEY or GOOGLE_API_KEY; each
  model's window from Google's own model list. Thinking is shown when SOPHIE_THINK is on.
- `opencode` (aliases: zen, opencode-zen): OpenCode Zen's OpenAI-compatible API, including its free
  `*-free` models. The key comes from SOPHIE_API_KEY, OPENCODE_API_KEY, or the OpenCode CLI's own login;
  each model's context window comes from Zen's public catalog.
- `vercel` (the default, with DeepSeek V4.1 Flash; aliases: ai-gateway, token-pass): Vercel AI Gateway's OpenAI-compatible API. A Vercel Token Pass pays for its
  featured models (TOKEN_PASS_MODELS) first. The key comes from SOPHIE_API_KEY, VERCEL_AI_GATEWAY_API_KEY, AI_GATEWAY_API_KEY or VERCEL_OIDC_TOKEN.

Every other name is passed to LangChain's `init_chat_model` (anthropic, openai, deepseek, groq,
google_genai, ...), so any provider LangChain knows works once its package is installed.

Add a provider with `@register("name", local=True)`.
"""

from __future__ import annotations

from functools import cache

from langchain_core.language_models import BaseChatModel

from sophie_code.config import Settings
from sophie_code.models.registry import register, resolve

LLAMACPP_URL = "http://127.0.0.1:8080/v1"
ZEN_URL = "https://opencode.ai/zen/v1"
VERCEL_URL = "https://ai-gateway.vercel.sh/v1"


# Recommended sampling by model family (from the model cards), sent with each request so a bare
# llama-server works well without launch flags. Matched on the model name's prefix; add a family by
# adding a line. A family's "think"/"no_think" sets follow Settings.think.
SAMPLING: dict[str, dict[str, dict]] = {
    "qwen": {
        "think": {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0, "presence_penalty": 0.0},
        "no_think": {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0.0, "presence_penalty": 1.5},
    },
}
_OPENAI_SAMPLING = ("temperature", "top_p", "presence_penalty")  # the rest go in extra_body


def sampling_for(model: str, think: bool) -> dict:
    for prefix, sets in SAMPLING.items():
        if model.lower().startswith(prefix):
            return dict(sets["think" if think else "no_think"])
    return {}


# How hosted model families are told to think, on the providers that serve them (deepseek, opencode); goes in
# extra_body (vercel takes the same levels in its own shape: vercel_thinking). "efforts" are its levels, lowest first, "default" the one used unless Settings.effort picks another.
# DeepSeek thinks at "high" unless told otherwise, and also when thinking is off unless told to stop.
# https://api-docs.deepseek.com/guides/thinking_mode
THINKING: dict[str, dict] = {
    "deepseek": {
        "efforts": ("low", "high", "max"),
        "default": "high",
        "think": {"thinking": {"type": "enabled"}},
        "no_think": {"thinking": {"type": "disabled"}},
    },
}


THINKING_PROVIDERS = ("opencode", "deepseek", "vercel")


def _thinking_family(model: str) -> dict | None:
    return next((sets for prefix, sets in THINKING.items() if model.lower().startswith(prefix)), None)


def efforts_of(s: Settings) -> tuple[str, ...]:
    """The thinking levels SOPHIE can choose for this model, lowest first; () when there are none."""
    provider = resolve(s.provider)
    family = _thinking_family(s.model) if provider and provider.name in THINKING_PROVIDERS else None
    return family["efforts"] if family else ()


def effort_of(s: Settings) -> str:
    """The level in use: the one chosen (SOPHIE_THINK_EFFORT, /think <level>) when the model has it, else its default."""
    levels = efforts_of(s)
    return (s.effort if s.effort in levels else _thinking_family(s.model)["default"]) if levels else ""


def thinking_label(s: Settings) -> str:
    """For the banner, /think, /model and error reports: off, on, or on with the level."""
    if not s.think:
        return "off"
    effort = effort_of(s)
    return f"on, {effort} effort" if effort else "on"


def thinking_for(s: Settings) -> dict:
    """Constructor arguments for this model's thinking; {} for a family with no entry."""
    family = _thinking_family(s.model)
    if family is None:
        return {}
    if not s.think:
        return {"extra_body": dict(family["no_think"])}
    return {"extra_body": {**family["think"], "reasoning_effort": effort_of(s)}}


def _reasoning_of(obj) -> str | None:
    """reasoning_content (llama.cpp, vLLM, DeepSeek) or reasoning (OpenRouter) on a message/delta."""
    if obj is None:
        return None
    if not isinstance(obj, dict):
        obj = {**(getattr(obj, "model_extra", None) or {}), "reasoning_content": getattr(obj, "reasoning_content", None)}
    return obj.get("reasoning_content") or obj.get("reasoning")


@cache
def _chat_openai_compatible():
    """ChatOpenAI that keeps the server's thinking. Stock ChatOpenAI drops `reasoning_content`;
    this puts it in additional_kwargs["reasoning_content"], where langchain-deepseek puts it too."""
    from langchain_openai import ChatOpenAI

    class ChatOpenAICompatible(ChatOpenAI):
        def _create_chat_result(self, response, generation_info=None):
            result = super()._create_chat_result(response, generation_info)
            choices = response.get("choices") if isinstance(response, dict) else getattr(response, "choices", None)
            if choices:
                first = choices[0]
                msg = first.get("message") if isinstance(first, dict) else getattr(first, "message", None)
                if reasoning := _reasoning_of(msg):
                    result.generations[0].message.additional_kwargs["reasoning_content"] = reasoning
            return result

        def _convert_chunk_to_generation_chunk(self, chunk, default_chunk_class, base_generation_info):
            gen = super()._convert_chunk_to_generation_chunk(chunk, default_chunk_class, base_generation_info)
            choices = chunk.get("choices") or chunk.get("chunk", {}).get("choices") or []
            if gen is not None and choices and (reasoning := _reasoning_of(choices[0].get("delta"))):
                gen.message.additional_kwargs["reasoning_content"] = reasoning
            return gen

    return ChatOpenAICompatible


@register("llamacpp", "llama", "llama.cpp", "openai-compatible", "vllm", local=True)
def _llamacpp(s: Settings) -> BaseChatModel:
    sampling = sampling_for(s.model, s.think)
    direct = {k: sampling.pop(k) for k in _OPENAI_SAMPLING if k in sampling}
    return _chat_openai_compatible()(
        model=s.model,
        base_url=s.base_url or LLAMACPP_URL,
        api_key=s.api_key or "sk-no-key",
        extra_body={"chat_template_kwargs": {"enable_thinking": s.think}, **sampling},
        stream_usage=True,
        timeout=600,
        **direct,
    )


@register("ollama", local=True)
def _ollama(s: Settings) -> BaseChatModel:
    try:
        from langchain_ollama import ChatOllama
    except ImportError as exc:  # optional extra
        raise RuntimeError("Ollama support needs: pip install 'sophie-code[ollama]'") from exc

    kwargs = {"base_url": s.base_url} if s.base_url else {}
    return ChatOllama(model=s.model, num_ctx=s.num_ctx, reasoning=s.think, temperature=0, **kwargs)


@register("deepseek")
def _deepseek(s: Settings) -> BaseChatModel:
    """DeepSeek's API (deepseek-flash, deepseek-v4-pro). langchain-deepseek keeps the
    reasoning_content it streams, so its thinking shows like a local model's; effort: THINKING.
    The key comes from SOPHIE_API_KEY or DEEPSEEK_API_KEY."""
    try:
        from langchain_deepseek import ChatDeepSeek
    except ImportError as exc:  # optional extra
        raise RuntimeError("DeepSeek support needs: pip install 'sophie-code[deepseek]'") from exc

    import os

    key = s.api_key or os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("DeepSeek's own API needs a key: DEEPSEEK_API_KEY in ~/sophie-code-cache/.env. "
                           "For a local model instead: SOPHIE_PROVIDER=llamacpp and SOPHIE_MODEL=qwen4")
    kwargs = {"api_base": s.base_url} if s.base_url else {}
    return ChatDeepSeek(model=s.model, api_key=key, temperature=0, stream_usage=True,
                        **thinking_for(s), **kwargs)


# ---- OpenCode Zen -------------------------------------------------------------------------------

def opencode_key(s: Settings) -> str | None:
    """SOPHIE_API_KEY, then OPENCODE_API_KEY, then the OpenCode CLI's login (its auth.json)."""
    import json
    import os
    from pathlib import Path

    if s.api_key or os.environ.get("OPENCODE_API_KEY"):
        return s.api_key or os.environ["OPENCODE_API_KEY"]
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    try:
        entry = json.loads((base / "opencode" / "auth.json").read_text(encoding="utf-8")).get("opencode") or {}
        return entry.get("key") or None
    except (OSError, ValueError, AttributeError):
        return None


@cache
def zen_catalog(url: str = ZEN_URL) -> dict[str, dict]:
    """Zen's model list (public, no key), by id; {} when it cannot be read. Read once per process."""
    import httpx

    try:
        data = httpx.get(f"{url.rstrip('/')}/models", timeout=5).json().get("data") or []
        return {m["id"]: m for m in data if isinstance(m, dict) and m.get("id")}
    except (httpx.HTTPError, ValueError, AttributeError):
        return {}


def zen_window(model: dict) -> int | None:
    limit = model.get("limit") or {}
    value = limit.get("input") or limit.get("context")
    return value if isinstance(value, int) and value > 0 else None


def zen_free(model: dict) -> bool:
    """A text model whose listed input and output prices are both zero."""
    text = (model.get("cost") or {}).get("text") or {}
    prices = [(text.get(k) or {}).get("price") for k in ("input", "output")]
    return bool(text) and all(p == 0 for p in prices)


@register("opencode", "zen", "opencode-zen")
def _opencode(s: Settings) -> BaseChatModel:
    """OpenCode Zen (OpenAI-compatible). Free models end in -free; `/model` shows the window."""
    key = opencode_key(s)
    if not key:
        raise RuntimeError("OpenCode Zen needs a key: OPENCODE_API_KEY in ~/sophie-code-cache/.env, or log "
                           "in with the OpenCode CLI (`opencode auth login`). "
                           "For a local model instead: SOPHIE_PROVIDER=llamacpp and SOPHIE_MODEL=qwen4")
    url = s.base_url or ZEN_URL
    llm = _chat_openai_compatible()(model=s.model, base_url=url, api_key=key, stream_usage=True, timeout=600,
                                    temperature=0, **thinking_for(s))
    window = zen_window(zen_catalog(url).get(s.model, {})) if not s.context_window else None
    if window:
        llm.profile = {**(llm.profile or {}), "max_input_tokens": window}
    return llm


# ---- Vercel AI Gateway (Token Pass) --------------------------------------------------------------

# The models a Vercel Token Pass pays for, the default first; /model lists them. Vercel may change them at a billing
# period's start: https://vercel.com/docs/ai-gateway/token-pass (read 2027-01-01; its dated DeepSeek snapshots left out).
TOKEN_PASS_MODELS = ("deepseek/deepseek-v4.1-flash", "zai/glm-5.4", "zai/glm-5.3", "zai/glm-5.3-flash",
                     "moonshotai/kimi-k3.1-pro", "moonshotai/kimi-k3", "amazon/ergo-1.0")


def vercel_key(s: Settings) -> str | None:
    """SOPHIE_API_KEY, then VERCEL_AI_GATEWAY_API_KEY (SOPHIE's own name, so the key says whose it is), then
    AI_GATEWAY_API_KEY (the name Vercel's own tools use), then VERCEL_OIDC_TOKEN (`vercel env pull`; good for 12 hours)."""
    import os

    return (s.api_key or os.environ.get("VERCEL_AI_GATEWAY_API_KEY") or os.environ.get("AI_GATEWAY_API_KEY")
            or os.environ.get("VERCEL_OIDC_TOKEN") or None)


@cache
def vercel_catalog(url: str = VERCEL_URL) -> dict[str, dict]:
    """The gateway's model list (public, no key), by id; {} when it cannot be read. Read once per process."""
    import httpx

    try:
        data = httpx.get(f"{url.rstrip('/')}/models", timeout=5).json().get("data") or []
        return {m["id"]: m for m in data if isinstance(m, dict) and m.get("id")}
    except (httpx.HTTPError, ValueError, AttributeError):
        return {}


def vercel_credits(key: str, url: str = VERCEL_URL) -> str:
    """What is left on this key's team, in one line: the Token Pass, then the gateway credits; "" when unreadable."""
    import httpx

    try:
        r = httpx.get(f"{url.rstrip('/')}/credits", headers={"Authorization": f"Bearer {key}"}, timeout=5)
        data = r.json() if r.status_code == 200 else None
        if not isinstance(data, dict):
            return ""
        token_pass = data.get("token_pass")
        if not token_pass:
            parts = ["no active Token Pass"]
        else:
            left = token_pass.get("remaining")
            parts = [f"Token Pass {'unknown' if left is None else f'${float(left):.2f}'} left, "
                     f"resets {str(token_pass.get('resets_at') or '?')[:10]}"]
            if window := token_pass.get("window"):
                parts.append(f"5-hour window ${float(window['used']):.2f} of ${float(window['limit']):.2f} used"
                             + (f", resets {window['resets_at'][11:16]} UTC" if window.get("resets_at") else ""))
        if data.get("balance") is not None:
            parts.append(f"other gateway credits ${float(data['balance']):.2f}")
        return "Vercel: " + " · ".join(parts)
    except (httpx.HTTPError, ValueError, AttributeError, KeyError, TypeError):
        return ""


def vercel_thinking(s: Settings, model: dict) -> dict:
    """The gateway's `reasoning` object for this model (`model`: its catalog entry). A family in THINKING gets its level.
    Any other thinks as its maker set it, and is told to stop only when the catalog says that it can."""
    if efforts_of(s):
        return {"extra_body": {"reasoning": {"effort": effort_of(s)} if s.think else {"enabled": False}}}
    options = [o for o in model.get("reasoning_options") or [] if isinstance(o, dict)]
    can_stop = any(o.get("type") == "toggle" or "none" in (o.get("values") or []) for o in options)
    return {"extra_body": {"reasoning": {"enabled": False}}} if can_stop and not s.think else {}


@register("vercel", "ai-gateway", "vercel-ai-gateway", "token-pass")
def _vercel(s: Settings) -> BaseChatModel:
    """Vercel AI Gateway (OpenAI-compatible); model ids are `creator/model`. Vercel itself bills a Token Pass model to the
    pass first, so no routing is sent. No temperature either: some of its models refuse one."""
    key = vercel_key(s)
    if not key:
        raise RuntimeError("Vercel AI Gateway needs a key: VERCEL_AI_GATEWAY_API_KEY in ~/sophie-code-cache/.env (Vercel dashboard, "
                           "AI Gateway, API keys; \"Restrict to Token Pass only\" there means it can never spend more than the pass). "
                           "For a local model instead: SOPHIE_PROVIDER=llamacpp and SOPHIE_MODEL=qwen4")
    url = s.base_url or VERCEL_URL
    entry = vercel_catalog(url).get(s.model, {})
    llm = _chat_openai_compatible()(model=s.model, base_url=url, api_key=key, stream_usage=True, timeout=600,
                                    **vercel_thinking(s, entry))
    window = entry.get("context_window")
    if not s.context_window and isinstance(window, int) and window > 0:
        llm.profile = {**(llm.profile or {}), "max_input_tokens": window}
    return llm


# ---- Google AI Studio (Gemini) -------------------------------------------------------------------

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"


def gemini_key(s: Settings) -> str | None:
    import os

    return s.api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or None


@cache
def gemini_models(key: str) -> dict[str, dict]:
    """The key's Gemini models that can chat, by id (without "models/"); {} when unreadable."""
    import httpx

    try:
        r = httpx.get(f"{GEMINI_URL}/models", params={"key": key, "pageSize": 1000}, timeout=10)
        data = r.json().get("models") or [] if r.status_code == 200 else []
    except (httpx.HTTPError, ValueError, AttributeError):
        return {}
    out = {}
    for m in data:
        mid = str(m.get("name", "")).removeprefix("models/")
        if mid and "generateContent" in (m.get("supportedGenerationMethods") or []):
            out[mid] = m
    return out


@register("gemini", "google", "google_genai", "google-genai", "aistudio")
def _gemini(s: Settings) -> BaseChatModel:
    """Gemini through Google AI Studio. Thinking (include_thoughts) follows SOPHIE_THINK."""
    try:
        from langchain_google_genai import ChatGoogleGenerativeAI
    except ImportError as exc:  # optional extra
        raise RuntimeError("Gemini support needs: pip install 'sophie-code[google]'") from exc

    key = gemini_key(s)
    if not key:
        raise RuntimeError("Gemini needs a key: GEMINI_API_KEY in ~/sophie-code-cache/.env (from aistudio.google.com)")
    # no temperature: Gemini 4 models use fixed sampling and warn (over the TUI) when one is sent
    llm = ChatGoogleGenerativeAI(model=s.model, google_api_key=key, include_thoughts=s.think,
                                 max_retries=0, timeout=600)
    known = llm.profile.get("max_input_tokens") if isinstance(llm.profile, dict) else None
    if not s.context_window and not known:
        limit = (gemini_models(key).get(s.model) or {}).get("inputTokenLimit")
        if isinstance(limit, int) and limit > 0:
            llm.profile = {**(llm.profile or {}), "max_input_tokens": limit}
    return llm
