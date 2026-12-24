"""Skills on disk: folders holding a SKILL.md whose frontmatter has `name` and `description`.

deepagents' skills middleware already puts each skill's name and description in the prompt and lets
the model read the body when it needs it. This module is the same discovery for the user's side:
`/skills` lists them, and `/<skill-name> [args]` asks the agent to follow one now.

Sources, in priority order (a name found earlier wins):
    ~/sophie-code-cache/skills/  personal, in every project    (virtual path /~sophie/skills/)
    <project>/.agents/skills/                                (virtual path /.agents/skills/)
    <project>/.claude/skills/                                (virtual path /.claude/skills/)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    source: str        # "personal" or the project folder it came from
    path: Path         # the SKILL.md on disk
    virtual_path: str  # the same file as the agent's file tools see it


def _frontmatter(text: str) -> dict[str, str]:
    """`key: value` lines between the leading `---` fences; values may be quoted. Enough for the
    two fields used here without pulling in a YAML parser."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep and not line.startswith((" ", "\t")):
            out[key.strip()] = value.strip().strip("\"'")
    return out


def discover(sources: list[tuple[str, Path, str]]) -> list[Skill]:
    """sources: (label, folder on disk, virtual folder) in priority order."""
    found: dict[str, Skill] = {}
    for label, folder, virtual in sources:
        if not folder.is_dir():
            continue
        files = {p.parent: p for p in folder.glob("*/skill.md")}  # lowercase too (Claude Code allows it)
        files.update({p.parent: p for p in folder.glob("*/SKILL.md")})
        for skill_md in sorted(files.values()):
            meta = _frontmatter(skill_md.read_text(encoding="utf-8", errors="replace"))
            name = meta.get("name") or skill_md.parent.name
            if name in found:
                continue
            found[name] = Skill(
                name=name,
                description=meta.get("description", ""),
                source=label,
                path=skill_md,
                virtual_path=f"{virtual}{skill_md.parent.name}/{skill_md.name}",
            )
    return sorted(found.values(), key=lambda s: s.name)


def body(skill: Skill) -> str:
    """SKILL.md without its frontmatter."""
    text = skill.path.read_text(encoding="utf-8", errors="replace")
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4:].lstrip("\n")
    return text


def run_prompt(skill: Skill, args: str) -> str:
    return (
        f"Use the `{skill.name}` skill now. Read `{skill.virtual_path}` and follow it."
        + (f"\n\nArguments: {args}" if args else "")
    )
