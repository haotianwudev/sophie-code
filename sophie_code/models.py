"""Chat-model providers, as a small registry.

A provider is a function `Settings -> BaseChatModel`. Three are built in because local models need
care that LangChain's generic factory does not give them:

- `llamacpp` (aliases: llama, llama.cpp, openai-compatible): any OpenAI-compatible server, by default
  llama.cpp's `llama-server` on http://127.0.0.1:8080/v1. Thinking is switched with the chat
  template's `enable_thinking` flag, which Qwen 3.x and Qwen 4 templates honour, and the server's
  `reasoning_content` is kept (stock ChatOpenAI drops it) so the UI can show the model thinking.
- `ollama`: a local Ollama server, with `num_ctx` set explicitly (Ollama's default is 4096).
- `deepseek`: DeepSeek's API through langchain-deepseek, which keeps deepseek-reasoner's thinking.

Every other name is passed to LangChain's `init_chat_model` (anthropic, openai, deepseek, groq,
google_genai, ...), so any provider LangChain knows works once its package is installed.

Add a provider with `@register("name", local=True)`.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import Callable

from langchain_core.language_models import BaseChatModel

from .config import Settings

LLAMACPP_URL = "http://127.0.0.1:8080/v1"


@dataclass(frozen=True)
class Provider:
    name: str
    build: Callable[[Settings], BaseChatModel]
    # A local model's context window is whatever the server was started with; SOPHIE declares it
    # (Settings.num_ctx) so summarisation happens before the server truncates.
    local: bool = False


PROVIDERS: dict[str, Provider] = {}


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
    """DeepSeek's API (deepseek-chat, deepseek-reasoner). langchain-deepseek keeps the
    reasoning_content that deepseek-reasoner streams, so its thinking shows like a local model's.
    The key comes from SOPHIE_API_KEY or DEEPSEEK_API_KEY."""
    try:
        from langchain_deepseek import ChatDeepSeek
    except ImportError as exc:  # optional extra
        raise RuntimeError("DeepSeek support needs: pip install 'sophie-code[deepseek]'") from exc

    kwargs = {"api_key": s.api_key} if s.api_key else {}
    if s.base_url:
        kwargs["api_base"] = s.base_url
    return ChatDeepSeek(model=s.model, temperature=0, stream_usage=True, **kwargs)


def build_model(s: Settings) -> BaseChatModel:
    provider = resolve(s.provider)
    if provider is None:
        from langchain.chat_models import init_chat_model

        kwargs = {"base_url": s.base_url} if s.base_url else {}
        return init_chat_model(s.model, model_provider=s.provider.lower(), **kwargs)
    llm = provider.build(s)
    if provider.local:
        llm.profile = {**(llm.profile or {}), "max_input_tokens": s.num_ctx}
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


def ensure_server(s: Settings, wait: int = 300, say=print) -> bool:
    """For an OpenAI-compatible local server (llamacpp): True if it answers. If it does not and
    SOPHIE_SERVER_CMD is set, start that command in its own window and wait for the model to load."""
    import os
    import subprocess
    import time

    import httpx

    provider = resolve(s.provider)
    if provider is None or provider.name != "llamacpp":
        return True
    base = (s.base_url or LLAMACPP_URL).rstrip("/")

    def up() -> bool:
        try:
            return httpx.get(f"{base}/models", timeout=2).status_code == 200
        except httpx.HTTPError:
            return False

    if up():
        return True
    cmd = os.environ.get("SOPHIE_SERVER_CMD")
    if not cmd:
        say(f"No model server at {base}. Start llama-server first, or set SOPHIE_SERVER_CMD to the "
            "command that starts it (see docs/MANUAL.md).")
        return False
    say(f"Starting the model server: {cmd}")
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)  # its own window on Windows; logs stay out of the TUI
    subprocess.Popen(cmd, shell=True, creationflags=flags,
                     **({} if flags else {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "start_new_session": True}))
    deadline = time.time() + wait
    while time.time() < deadline:
        if up():
            say("Model server is up.")
            return True
        time.sleep(2)
    say(f"The model server did not come up within {wait}s.")
    return False
