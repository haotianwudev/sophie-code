"""Reading text and thinking out of LangChain messages, whatever the provider put them in."""

from __future__ import annotations

import re
import textwrap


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


ATTACHED = re.compile(r'\n\n<(?:file|image) path=".*', re.S)  # what an @file mention adds to a message
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n(.*?)^[ \t]*\1[ \t]*$", re.S | re.M)


def typed(msg) -> str:
    """What the user typed in this message: no reminders, no attached files."""
    return ATTACHED.sub("", REMINDER.sub("", text_of(msg))).strip()


def copy_of(messages: list, what: str = "") -> str:
    """The part of a conversation `/copy` puts on the clipboard, "" if there is none: the last answer as
    Markdown, its code blocks ("code"), the user's last message ("me") or everything said ("all")."""
    said = [(m.type, typed(m) if m.type == "human" else text_of(m).strip())
            for m in messages if m.type in ("human", "ai")]
    said = [(kind, text) for kind, text in said if text]
    if what == "all":
        return "\n\n".join(f"**{'You' if kind == 'human' else 'SOPHIE'}:**\n\n{text}" for kind, text in said)
    last = next((text for kind, text in reversed(said) if kind == ("human" if what == "me" else "ai")), "")
    if what == "code":
        return "\n\n".join(textwrap.dedent(m[2]).rstrip("\n") for m in FENCE.finditer(last))
    return last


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
