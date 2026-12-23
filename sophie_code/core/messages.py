"""Reading text and thinking out of LangChain messages, whatever the provider put them in."""

from __future__ import annotations

import re


def text_of(msg) -> str:
    t = getattr(msg, "text", None)  # a str property in langchain-core 1.x
    if t is not None:
        return str(t)
    content = getattr(msg, "content", "")
    return content if isinstance(content, str) else ""


def reasoning_of(msg) -> str:
    """The model's thinking in this message or chunk.

    - OpenAI-compatible servers (llama.cpp, vLLM), DeepSeek, Ollama: additional_kwargs["reasoning_content"]
    - Anthropic: content blocks of type "thinking"
    - LangChain standard blocks: type "reasoning"
    """
    kw = getattr(msg, "additional_kwargs", None) or {}
    if kw.get("reasoning_content"):
        return str(kw["reasoning_content"])
    content = getattr(msg, "content", None)
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "thinking":
                    parts.append(block.get("thinking", ""))
                elif block.get("type") == "reasoning":
                    parts.append(block.get("reasoning", "") or "")
        return "".join(parts)
    return ""


REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)


def transcript(messages: list, max_chars: int = 6000) -> str:
    """User turns and the assistant's prose as plain text, newest kept when cut; tool traffic and
    system reminders left out. Used for titles and /btw."""
    lines = []
    for m in messages:
        text = text_of(m).strip()
        kind = getattr(m, "type", "")
        if kind == "human" and text:
            text = REMINDER.sub("", text).strip()  # what the user said, without SOPHIE's wrappers
            if text:
                lines.append(f"User: {text[:800]}")
        elif kind == "ai" and text:
            lines.append(f"Assistant: {text[:400]}")
    return "\n".join(lines)[-max_chars:]
