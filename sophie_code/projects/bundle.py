"""Export a SOPHIE project into a single clean Markdown `bundle.md` for NotebookLM.

Compiles:
- project metadata & description
- project skill instructions (`skills/*/SKILL.md`)
- full `PROGRESS.md` log
- study records (`strategies/*/STRATEGY.md`, written by the research plugins on quant/study.py)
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

MAX_DETAILED = 12   # runs written out in full (spec, metrics, sample trades); the rest are counted
MAX_COMPARED = 8    # runs in the side-by-side table
BUNDLE = "bundle.md"


def notebooklm_next(path: str, nlm_loaded: bool = True) -> str:
    """What to do with a fresh bundle: it exists for NotebookLM, and the point is NotebookLM's summary.
    Shared by /project bundle's note to the model, the project_bundle tool and the project prompt."""
    if not nlm_loaded:
        return ("This bundle is made for Google NotebookLM, but the NotebookLM tools are not loaded (the "
                "`notebooklm` CLI is missing): suggest the user uploads it at notebooklm.google.com and asks there "
                "for a summary of the findings, the risks (overfitting, few trades) and open questions.")
    return ("This bundle is made for Google NotebookLM, used once (nothing of NotebookLM is kept). Next: ask the user "
            "whether to have NotebookLM explain it. If yes: nlm_create a temporary notebook (named after the project, "
            f"'(temp)'), nlm_use it with its full id, nlm_add_source `{path}`, then nlm_ask for a summary: the main "
            "findings, what the backtests do and do not support, risks (overfitting, few trades, closed-trade equity) "
            "and open questions. Use the answer in this turn: report it to the user and fold what holds into the "
            "project's own findings (project_research_save, in your words, with the run ids), never saved as "
            "NotebookLM's own page or file. Leave the notebook: the oldest are cleared at the account's cap.")


def bundle_status(home: Path, slug: str) -> dict | None:
    """The bundle's file, size, when it was compiled, and whether the project changed since (a newer
    progress entry, project update or tagged run): what the viewer shows. None when there is none."""
    store = ProjectStore(home)
    f = store.dir(slug) / BUNDLE
    if not f.is_file():
        return None
    compiled = datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds")
    # what the bundle is made of; not project.updated, which every conversation turn restamps
    entries = store.progress(slug)
    newest = [entries[-1].when] if entries else []
    newest += [r.get("created", "") for r in project_runs(home, slug, limit=1)]
    newest += [datetime.fromtimestamp(r.stat().st_mtime).isoformat(timespec="seconds") for r in study_records(store, slug)]
    when = compiled.replace("T", " ")
    stale = any(s and s.replace("T", " ")[:len(s)] > when[:len(s)] for s in newest)
    contents = {}
    side = f.with_suffix(".json")
    if side.is_file():
        try:
            contents = json.loads(side.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            contents = {}
    p = store.get(slug)
    sent = [{"notebook": n.get("title") or n.get("id"), "id": n.get("id"), "added": s.get("added", "")}
            for n in (p.notebooks if p else []) for s in n.get("sources", []) if s.get("title") == BUNDLE]
    return {"path": str(f), "bytes": f.stat().st_size, "compiled": compiled, "stale": stale,
            "sections": contents.get("sections", []), "stats": contents.get("stats", {}), "sent": sent}


def study_records(store: ProjectStore, slug: str) -> list[Path]:
    """The project's study records (STRATEGY.md of each strategies/<name>/), by name."""
    base = store.dir(slug) / "strategies"
    return sorted(base.glob("*/STRATEGY.md")) if base.is_dir() else []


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

    # Study records: each research question's hypothesis, kill criteria, stages and verdict, as the plugin wrote it
    records = study_records(store, slug)
    if records:
        lines += ["", "---", "", f"## Study Records ({len(records)})",
                  "", "Each study wrote its hypothesis and kill criteria before any run; its holdout runs once."]
        for rec in records:
            text = rec.read_text(encoding="utf-8", errors="replace").strip()
            # the record's own headings sit one level below its title in the bundle
            text = "\n".join(("##" + ln if ln.startswith("#") else ln) for ln in text.splitlines())
            lines += ["", f"### Study: {rec.parent.name}", "", text]

    # Tagged quant backtest runs (sweep trials, "<study>#<n>", are left out: the winner run stands for them)
    runs = [r for r in project_runs(home, slug, limit=500) if "#" not in (r["spec"].get("name") or "")]
    if runs:
        from sophie_code.quant import runner
        from sophie_code.quant.home import QuantHome
        from sophie_code.quant.store import RunStore

        qh = QuantHome(root=home / "quant", data_dir=home, qlib_python=home)
        rs = RunStore(qh)

        lines += ["", "---", "", f"## Backtest Results ({len(runs)} runs)",
                  "", "Every number below was computed by SOPHIE's tested engines from the spec shown; the "
                      "red flags travel with each run. Equity marked closed-trade is not marked to market daily."]
        if len(runs) > MAX_DETAILED:
            lines += ["", f"_Newest {MAX_DETAILED} of {len(runs)} runs in detail; the rest are listed by id at the end._"]
        if len(runs) >= 2:
            lines += ["", "### Side-by-Side Comparison", "", runner.format_compare(runs[:MAX_COMPARED])]
        for r in runs[:MAX_DETAILED]:
            lines += ["", f"### Run `{r['run_id']}` — {r['spec'].get('name') or ''}", "", runner.format_run(r, qh)]
            lines += ["", "**Spec:**", "```json", json.dumps(r["spec"], indent=2), "```"]
            trades = rs.trades(r["run_id"])
            if trades is not None and len(trades):
                cols = [c for c in ("entry_date", "exit_date", "description", "exit_type", "pnl") if c in trades.columns]
                lines += ["", f"**Sample trades (first 10 of {len(trades)}):**", "```",
                          trades[cols].head(10).to_string(index=False), "```"]
        if len(runs) > MAX_DETAILED:
            lines += ["", "### Earlier runs", ""] + [
                f"- `{r['run_id']}` {r['spec'].get('name') or ''} ({r['engine']} on `{r['data']}`)"
                for r in runs[MAX_DETAILED:]]

    from sophie_code.tools.config import _atomic_write

    dest = Path(out) if out else (store.dir(slug) / BUNDLE)
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines).rstrip() + "\n"
    _atomic_write(dest, text)  # a viewer reading the bundle never sees half a file
    sections = [{"heading": ln.lstrip("# ").strip(), "level": len(ln) - len(ln.lstrip("#"))}
                for ln in text.splitlines() if ln.startswith("## ") or ln.startswith("### ")]
    stats = {
        "slug": slug,
        "path": str(dest),
        "bytes": len(text.encode("utf-8")),
        "skills": len(skill_files),
        "progress_entries": len(entries),
        "study_records": len(records),
        "runs": len(runs),
    }
    if out is None:  # what is inside, for the viewer (transparency: what NotebookLM gets)
        _atomic_write(dest.with_suffix(".json"), json.dumps({"compiled": datetime.now().isoformat(timespec="seconds"),
                                                             "stats": stats, "sections": sections}, indent=2))
    return dest, stats
