"""Markdown → what Telegram can show, for the phone bridge and /remote (telegram.py).

Telegram's HTML mode has bold, italic, code, links and quotes, but no headings, lists or tables, and at most 4096
characters a message. `render(markdown)` gives the messages to send: headings are bold, lists get bullets, and a table
is aligned in a code block when it fits a phone, or one short record per row when it does not. Every tag opened in a
message is closed in it.

Telegram's newer rich messages (Bot API 10.1) have real tables, but some current clients show them as
"unsupported", so they are not used.
"""

from __future__ import annotations

import html
import re

from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode
from mdit_py_plugins.dollarmath import dollarmath_plugin
from rich.cells import cell_len

LIMIT = 3900        # visible characters in one message, under Telegram's 4096
TABLE_WIDTH = 38    # characters of a code block that fit across a phone
WRAP = {"strong": "b", "em": "i", "s": "s"}

_md = (MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
       .use(dollarmath_plugin, allow_space=False, allow_digits=False, double_inline=True))

esc = html.escape


def plain(text: str) -> str:
    """The text of one rendered message, without its tags."""
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _size(text: str) -> int:
    return len(plain(text).encode("utf-16-le")) // 2   # Telegram counts UTF-16 units


def _cut(text: str, limit: int) -> list[str]:
    """`text` in pieces of at most `limit` UTF-16 units, cut at line ends, then at spaces, where possible."""
    out = []
    while len(text.encode("utf-16-le")) // 2 > limit:
        head = text.encode("utf-16-le")[: limit * 2].decode("utf-16-le", "ignore")
        at = max(head.rfind("\n"), 0) or max(head.rfind(" "), 0)
        at = at if at > len(head) // 2 else len(head)
        out.append(text[:at].rstrip())
        text = text[at:].lstrip("\n") if text[at:at + 1] == "\n" else text[at:]
    return [*out, text] if text.strip() or not out else out


def _pre(code: str, lang: str = "") -> list[str]:
    lang = re.sub(r"[^\w+#-]", "", lang)
    start, end = (f'<pre><code class="language-{lang}">', "</code></pre>") if lang else ("<pre>", "</pre>")
    return [f"{start}{esc(piece, quote=False)}{end}" for piece in _cut(code.rstrip("\n"), LIMIT - 100)]


def _inline(node: SyntaxTreeNode) -> str:
    out = []
    for n in node.children:
        if n.type == "text":
            out.append(esc(n.content, quote=False))
        elif n.type in ("softbreak", "hardbreak"):
            out.append("\n")
        elif n.type in ("code_inline", "math_inline", "math_inline_double"):
            out.append(f"<code>{esc(n.content.strip(), quote=False)}</code>")
        elif n.type in WRAP:
            out.append(f"<{WRAP[n.type]}>{_inline(n)}</{WRAP[n.type]}>")
        elif n.type in ("link", "image"):   # an image is a link: a picture is never fetched by itself
            href = str(n.attrs.get("href") or n.attrs.get("src") or "")
            label = _inline(n) or esc(href, quote=False)
            web = re.match(r"(https?://|mailto:)", href, re.I)   # a wiki path or a file cannot open on a phone
            out.append(f'<a href="{esc(href)}">{label}</a>' if web else label)
        else:
            out.append(_inline(n) if n.children else esc(n.content, quote=False))
    return "".join(out)


def _table(node: SyntaxTreeNode) -> list[str]:
    rows = [[_inline(cell.children[0]) if cell.children else "" for cell in tr.children]
            for part in node.children for tr in part.children]
    aligns = ["right" in str(c.attrs.get("style", "")) for c in node.children[0].children[0].children]
    texts = [[plain(c) for c in r] for r in rows]
    widths = [max(cell_len(r[i]) for r in texts) for i in range(len(aligns))]
    if sum(widths) + 2 * (len(widths) - 1) <= TABLE_WIDTH:
        lines = ["  ".join(" " * (w - cell_len(c)) + c if right else c + " " * (w - cell_len(c))
                           for c, w, right in zip(r, widths, aligns)).rstrip() for r in texts]
        lines.insert(1, "  ".join("─" * w for w in widths))
        return _pre("\n".join(lines))
    head, *body = rows
    if not body:
        return [" · ".join(f"<b>{c}</b>" for c in head)]
    return ["\n".join([f"<b>{r[0]}</b>" if r[0] else "•"] + [f"{h}: {c}" if h else c for h, c in zip(head[1:], r[1:]) if c])
            for r in body]


def _list(node: SyntaxTreeNode) -> list[str]:
    items, first = [], int(node.attrs.get("start", 1))
    for i, item in enumerate(node.children):
        mark = f"{first + i}." if node.type == "ordered_list" else "•"
        text = ""
        for child in item.children:
            body = "\n".join(_block(child))
            if child.type in ("bullet_list", "ordered_list"):
                body = "\n".join("    " + line for line in body.split("\n"))
            text += ("\n" if text else "") + body
        for box, sign in (("[ ] ", "☐ "), ("[x] ", "☑ "), ("[X] ", "☑ ")):
            text = sign + text[len(box):] if text.startswith(box) else text
        items.append(f"{mark} {text}")
    return items


def _block(node: SyntaxTreeNode) -> list[str]:
    """One block as pieces that may go to different messages (list items, table rows, parts of long code)."""
    kind = node.type
    if kind == "heading":
        return [f"<b>{_inline(node.children[0])}</b>"]
    if kind == "paragraph":
        return [_inline(node.children[0])]
    if kind in ("fence", "code_block"):
        return _pre(node.content, node.info.split()[0] if node.info.strip() else "")
    if kind.startswith("math_block"):
        return _pre(node.content.strip("\n"))
    if kind == "table":
        return _table(node)
    if kind in ("bullet_list", "ordered_list"):
        return _list(node)
    if kind == "blockquote":   # Telegram has no quote inside a quote
        inner = "\n\n".join("\n".join(_block(c)) for c in node.children)
        return [f"<blockquote>{re.sub('</?blockquote>', '', inner)}</blockquote>"]
    if kind == "hr":
        return ["———"]
    return [esc(node.content, quote=False)] if not node.children else ["\n".join(_block(c)) for c in node.children]


def render(text: str) -> list[str]:
    """The messages (Telegram HTML) that show this Markdown, each within the size limit."""
    messages, current = [], ""
    for node in SyntaxTreeNode(_md.parse(text or "")).children:
        gap = "\n\n"
        for piece in _block(node):
            if _size(piece) > LIMIT:   # one very long paragraph: its text, without the formatting
                pieces = [esc(p, quote=False) for p in _cut(plain(piece), LIMIT)]
            else:
                pieces = [piece]
            for p in pieces:
                if current and _size(current) + _size(p) + 2 > LIMIT:
                    messages.append(current)
                    current = ""
                current = f"{current}{gap}{p}" if current else p
                gap = "\n" if node.type in ("bullet_list", "ordered_list") else "\n\n"
    if plain(current).strip():
        messages.append(current)
    return messages or ["(empty response)"]


def fenced(code: str, lang: str = "") -> str:
    """`code` as a Markdown code block, whatever backticks it holds."""
    ticks = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", code)), default=0))
    return f"{ticks}{lang}\n{code}\n{ticks}"
