"""The models SOPHIE can switch to right now, for `/model`'s numbered list.

Each source is asked only when it can work: the local llama.cpp server if it answers, DeepSeek when
its key is set, OpenCode Zen when a key is available (its catalog is public; only chat models with
tool calling are listed, since the agent needs tools). Free models come first. No UI imports.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from sophie_code.config import Settings
from sophie_code.models.registry import known_window, resolve

DEEPSEEK_MODELS = ("deepseek-chat", "deepseek-reasoner")   # when its model list cannot be read


@dataclass(frozen=True)
class Choice:
    provider: str
    model: str
    window: int | None = None
    price: str = ""          # "free", "local", "$0.15 / $0.60" (per 1M tokens in / out), "" unknown
    note: str = ""

    @property
    def free(self) -> bool:
        return self.price in ("free", "local")


def _local(settings: Settings) -> list[Choice]:
    from sophie_code.models.helper import local_model_id
    from sophie_code.models.providers import LLAMACPP_URL

    main_local = (p := resolve(settings.provider)) is not None and p.name == "llamacpp"
    url = (settings.base_url if main_local and settings.base_url else None) or settings.helper_url or LLAMACPP_URL
    model_id = local_model_id(url)
    if model_id is None:
        return []
    # the configured name is what SOPHIE already calls it (sampling presets match on it)
    name = settings.model if main_local else model_id
    return [Choice("llamacpp", name, settings.num_ctx, "local", url)]


def _deepseek(settings: Settings) -> list[Choice]:
    import httpx

    key = os.environ.get("DEEPSEEK_API_KEY") or (settings.api_key if settings.provider == "deepseek" else None)
    if not key:
        return []
    try:
        r = httpx.get("https://api.deepseek.com/models", headers={"Authorization": f"Bearer {key}"}, timeout=5)
        ids = [m["id"] for m in r.json().get("data") or []] if r.status_code == 200 else []
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        ids = []
    return [Choice("deepseek", m, known_window("deepseek", m), "paid") for m in (ids or DEEPSEEK_MODELS)]


def _price(m: dict) -> str:
    from sophie_code.models.providers import zen_free

    if zen_free(m):
        return "free"
    text = (m.get("cost") or {}).get("text") or {}
    cin, cout = (text.get("input") or {}).get("price"), (text.get("output") or {}).get("price")
    return f"${cin:g} / ${cout:g}" if isinstance(cin, (int, float)) and isinstance(cout, (int, float)) else ""


def _zen(settings: Settings, paid: bool) -> list[Choice]:
    from sophie_code.models.providers import opencode_key, zen_catalog, zen_window

    import dataclasses

    own = settings if resolve(settings.provider) is resolve("opencode") else dataclasses.replace(settings, api_key=None)
    if not opencode_key(own):
        return []
    out = []
    for mid, m in zen_catalog().items():
        tools = ((m.get("capabilities") or {}).get("tools") or {}).get("supported")
        if m.get("type") != "chat" or not tools:
            continue
        price = _price(m)
        if price == "free" or paid:
            out.append(Choice("opencode", mid, zen_window(m), price, m.get("name") or ""))
    return out


def available(settings: Settings, paid: bool = False) -> list[Choice]:
    """Local first, then free hosted models, then paid ones (by provider, then name). `paid` adds
    OpenCode's paid models (DeepSeek's are listed whenever its key is set)."""
    found = [*_local(settings), *_zen(settings, paid), *_deepseek(settings)]
    order = {"local": 0, "free": 1}
    found.sort(key=lambda c: (order.get(c.price, 2), c.provider, c.model))
    current = (resolve(settings.provider).name if resolve(settings.provider) else settings.provider, settings.model)
    if not any((c.provider, c.model) == current for c in found):  # the model in use is always listed
        found.insert(0, Choice(current[0], current[1], None, "", "in use"))
    return found
