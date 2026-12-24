"""Export a SOPHIE project into a single clean Markdown `bundle.md` for NotebookLM.

Compiles:
- project metadata & description
- project skill instructions (`skills/*/SKILL.md`)
- full `PROGRESS.md` log
- tagged quant backtest runs (comparison table, specs, warnings/red flags, sample trades)

Then upload `bundle.md` to NotebookLM via `nlm_add_source` (or `/nlm`) and ask it to summarize,
critique overfitting risks, or generate a Briefing Doc / Audio Overview.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from sophie_code.projects.store import ProjectError, ProjectStore
from sophie_code.projects.views import project_runs


def build_bundle(home: Path, slug: str, out: Path | None = None) -> tuple[Path, dict]:
    """Write `<project_dir>/bundle.md` (or `out`) and return `(path, stats)`."""
    home = Path(home)
    store = ProjectStore(home)
    p = store.get(slug)
    if p is None:
        raise ProjectError(f"no project {slug!r}")

    lines: list[str] = [
        f"# Research Bundle: {p.name}",
        "",
        f"- **Project slug:** `{p.slug}`",
        f"- **Workspace:** `{p.folder}`",
        f"- **Compiled:** {datetime.now().isoformat(timespec='seconds')}",
    ]
    if p.description:
        lines += ["", p.description]

    # Project skills / research protocol
    skills_dir = store.skills_dir(slug)
    skill_files = sorted(skills_dir.glob("*/SKILL.md")) if skills_dir.is_dir() else []
    if skill_files:
        lines += ["", "---", "", "## Research Protocol & Skills"]
        for sf in skill_files:
            lines += ["", f"### Skill: {sf.parent.name}", "", sf.read_text(encoding="utf-8", errors="replace").strip()]

    # Progress log
    entries = store.progress(slug)
    if entries:
        lines += ["", "---", "", "## Progress Log"]
        for e in entries:
            lines += ["", f"### {e.when} — {e.summary}", "", e.body]

    # Tagged quant backtest runs
    runs = project_runs(home, slug, limit=50)
    if runs:
        from sophie_code.quant import runner
        from sophie_code.quant.home import QuantHome
        from sophie_code.quant.store import RunStore

        qh = QuantHome(root=home / "quant", data_dir=home, qlib_python=home)
        rs = RunStore(qh)

        lines += ["", "---", "", f"## Backtest Results ({len(runs)} runs)"]
        if len(runs) >= 2:
            lines += ["", "### Side-by-Side Comparison", "", runner.format_compare(runs[:8])]
        for r in runs[:12]:
            lines += ["", f"### Run `{r['run_id']}` — {r['spec'].get('name') or ''}", "", runner.format_run(r, qh)]
            lines += ["", "**Spec:**", "```json", json.dumps(r["spec"], indent=2), "```"]
            trades = rs.trades(r["run_id"])
            if trades is not None and len(trades):
                cols = [c for c in ("entry_date", "exit_date", "description", "exit_type", "pnl") if c in trades.columns]
                lines += ["", "**Sample trades (first 10):**", "```", trades[cols].head(10).to_string(index=False), "```"]

    dest = Path(out) if out else (store.dir(slug) / "bundle.md")
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines).rstrip() + "\n"
    dest.write_text(text, encoding="utf-8")
    stats = {
        "slug": slug,
        "path": str(dest),
        "bytes": len(text.encode("utf-8")),
        "skills": len(skill_files),
        "progress_entries": len(entries),
        "runs": len(runs),
    }
    return dest, stats
