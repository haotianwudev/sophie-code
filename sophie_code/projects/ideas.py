"""The research ideas register: every idea or question for later research, in one table on one page of the user's wiki.

An idea is not a project yet. It is written down the day it comes up (a second opinion's ideas, a paper, the user, SOPHIE
herself), with where it came from and what would come next, so it is not lost in a page or looked up again. When work
starts it becomes a project (`/project <name>`) and its row says which; a dropped idea keeps its row and the reason.
The user's call, 2026-12-30.

    PAGE                         synthesis/research-ideas: the one copy (projects/research.py rule: one copy, in the user's wiki)
    read(store)                  the rows, as dicts keyed by FIELDS
    save(store, ...)             add a row, or change one by its number (the idea_save tool)
    payload(stores)              what the viewer's Ideas tab draws
    load(ctx)                    the built-in plugin: idea_save and ideas_list, whenever the user has a wiki
"""

from __future__ import annotations

import re
from datetime import date

PAGE = "synthesis/research-ideas"
TITLE = "Research ideas and questions"
FIELDS = ("no", "idea", "area", "source", "added", "status", "next")
COLUMNS = ("No.", "Idea or question", "Area", "From", "Added", "Status", "Next, or why not")
STATUSES = ("open", "started", "dropped", "done")   # started: a project works on it (say which); done: answered
INTRO = ("Every idea or question for later research, in one table: what it is, its area, who or what proposed it, when, its "
         "status and what would come next. An idea becomes a project only when work starts; then its row names the project. A "
         "dropped idea keeps its row and the reason, so it is not proposed again. Written by SOPHIE's `idea_save` tool and shown "
         "in the viewer's Ideas tab; a row may also be edited here by hand. What was already tried: SOPHIE's wiki, `research/overview`.")


def _cells(line: str) -> list[str]:
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def parse(body: str) -> list[dict]:
    """The rows of the first table under the heading "Ideas"; a row with too few cells is padded."""
    m = re.search(r"^## Ideas\s*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    lines = [x for x in (m[1] if m else "").splitlines() if x.strip().startswith("|")][2:]
    rows = []
    for line in lines:
        cells = (_cells(line) + [""] * len(FIELDS))[:len(FIELDS)]
        row = dict(zip(FIELDS, cells))
        if row["idea"]:
            rows.append(row)
    return rows


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def render(rows: list[dict]) -> str:
    out = [INTRO, "", "## Ideas", "", "| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    out += ["| " + " | ".join(_cell(r.get(f, "")) for f in FIELDS) + " |" for r in rows]
    return "\n".join(out) + "\n"


def read(store) -> list[dict]:
    page = store.get_page(PAGE) if store is not None else None
    return parse(page.body) if page else []


def save(store, idea: str = "", area: str = "", source: str = "", status: str = "open", next_step: str = "", number: int = 0) -> tuple[dict, bool]:
    """Add an idea (number 0) or change row `number` (only the fields given). Returns (the row, whether it is new)."""
    from sophie_code.core.files import file_lock

    status = status.strip().lower()
    if status and status not in STATUSES:
        raise ValueError(f"status is one of {', '.join(STATUSES)}")
    with file_lock(store.root / "wiki" / "research-ideas.lock"):  # two SOPHIE windows may add ideas at once
        rows = read(store)
        if number:
            row = next((r for r in rows if r["no"] == str(number)), None)
            if row is None:
                raise ValueError(f"there is no idea {number}; ideas_list shows them")
            for k, v in (("idea", idea), ("area", area), ("source", source), ("status", status), ("next", next_step)):
                if v.strip():
                    row[k] = v.strip()
            new = False
        else:
            if len(idea.strip()) < 8:
                raise ValueError("idea: say what it is, in a sentence")
            if any(" ".join(r["idea"].lower().split()) == " ".join(idea.lower().split()) for r in rows):
                raise ValueError("this idea is already in the register; change its row with its number")
            last = max((int(r["no"]) for r in rows if r["no"].isdigit()), default=0)
            row = {"no": str(last + 1), "idea": idea.strip(), "area": area.strip(), "source": source.strip(),
                   "added": date.today().isoformat(), "status": status or "open", "next": next_step.strip()}
            rows.append(row)
            new = True
        store.write_page(path=PAGE, title=TITLE, body=render(rows), page_type="synthesis",
                         summary=f"{len(rows)} ideas and questions for later research, {sum(r['status'] == 'open' for r in rows)} open.",
                         labels=["Research ideas"], topics=["research ideas"], log_action="update",
                         log_note=f"idea {row['no']} {'added' if new else 'changed'}: {row['idea'][:80]}")
    return row, new


def payload(stores: dict) -> dict:
    store = (stores or {}).get("")
    return {"page": PAGE, "ideas": read(store), "statuses": list(STATUSES), "has_wiki": store is not None}


NEXT = ("To work on one: `/project <name>`, then idea_save(number=..., status='started', next_step='project <slug>'). "
        "Research follows SOPHIE's wiki `research/rules`.")


def make_tools(store) -> list:
    from langchain_core.tools import tool

    @tool
    def idea_save(idea: str = "", area: str = "", source: str = "", status: str = "", next_step: str = "", number: int = 0) -> str:
        """Write an idea or question for later research into the register (one table in the user's wiki, the viewer's Ideas
        tab), instead of leaving it in a project page or a reply. Use it when one comes up: a second opinion's ideas, an
        idea from a paper or the user, a question a project leaves open. idea: one sentence, what to find out. area: factors,
        options, portfolio, SOPHIE (her own tools) or a market. source: who or what proposed it, with a page or link, and
        whether its numbers were checked. next_step: the first test, or why it was dropped. status: open (default),
        started (a project works on it: name it in next_step), dropped (say why), done. To change a row, give its number
        (from ideas_list) and only what changes."""
        try:
            row, new = save(store, idea, area, source, status or ("" if number else "open"), next_step, number)
        except (ValueError, OSError) as exc:
            return f"Error: {exc}"
        return f"Idea {row['no']} {'added' if new else 'changed'} ({row['status']}) in [[{PAGE}|{TITLE}]]. {NEXT}"

    @tool
    def ideas_list(status: str = "open") -> str:
        """The ideas register: number, idea, area, source, status, next step. status: open (default), started, dropped,
        done, or all. Read it before proposing research, so an idea is not proposed twice."""
        rows = [r for r in read(store) if status in ("all", "") or r["status"] == status]
        if not rows:
            return f"No {status} ideas in {PAGE}." if status != "all" else f"The register {PAGE} is empty."
        return "\n".join(f"{r['no']}. [{r['status']}] {r['idea']} ({r['area'] or 'no area'}; from {r['source'] or '?'})"
                         + (f" Next: {r['next']}" if r["next"] else "") for r in rows)

    return [idea_save, ideas_list]


def load(ctx):
    """The built-in plugin (plugins.BUILTIN): the register's tools, whenever the user has a wiki."""
    from sophie_code.extensions.plugins import Plugin
    from sophie_code.extensions.wiki import WikiStore, resolve_wiki_root

    root = resolve_wiki_root(getattr(ctx.settings, "wiki_dir", None), ctx.cwd)
    if root is None:
        return None
    return Plugin(name="ideas", tools=make_tools(WikiStore(root)),
                  prompt="## Research ideas\nAn idea or question for later research goes in the register with `idea_save` "
                         "(the viewer's Ideas tab), not only in a reply or a project page; `ideas_list` before proposing research.")
