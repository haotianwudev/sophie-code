"""The viewer's Monitor tab: every strategy that is set and followed forward, on one page. This part is general and
knows no strategy. Which strategies there are and how their records are read is private code of the user's, in the
Python file that SOPHIE_MONITORS names (read again on every request, so it is never stale):

    CARDS = {"my-strategy": function}      # function(home) -> card

A card is a dict; only `name` is needed:
    name, kind      "Cheap stocks", "A shares, paper"
    status          waiting (not started) | ok | watch | breach, and `note`: one sentence on why or what it does
    started, asof   the first day followed; the day the numbers are from (YYYY-MM-DD)
    next            [YYYY-MM-DD, "what must happen"]: a date in the past shows as OVERDUE
    judge           how and when it will be judged
    kpis            [[label, text], ...]
    chart           {"title", "unit": "%", "dates": [...], "series": [{"name", "values"}, ...]}: at most three lines
    tables          [{"title", "columns", "rows", "note"}, ...]
    links           [[text, viewer path], ...], e.g. ["the plan", "/?page=..."]
A function that fails shows its error on its own card; the others still show. Read-only."""

from __future__ import annotations

import datetime as dt
import math
import os
from pathlib import Path
from typing import Any

STATUSES = ("breach", "watch", "ok", "waiting")  # worst first
MAX_LINES = 3
SETTING = "SOPHIE_MONITORS"


def source() -> Path | None:
    raw = os.environ.get(SETTING, "").strip()
    return Path(raw).expanduser() if raw else None


def _load(path: Path) -> dict:
    scope: dict[str, Any] = {"__name__": "sophie_monitors", "__file__": str(path)}
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), scope)  # noqa: S102 - the user's own file, named in their settings
    cards = scope.get("CARDS")
    if not isinstance(cards, dict):
        raise ValueError("it needs CARDS = {\"id\": function}")
    return cards


def card_ids() -> list[str] | None:
    """The strategies the file names, without making their cards; None when there is no file or it cannot be read."""
    try:
        return [str(k) for k in _load(source())] if source() else None
    except Exception:  # noqa: BLE001 - the tab itself says what is wrong with the file
        return None


def _clean(v: Any) -> Any:
    """JSON the browser accepts: no NaN, dates as text, numpy numbers as numbers."""
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):
        v = v.item()
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    return v if v is None or isinstance(v, (str, int, bool)) else str(v)


def _card(cid: str, raw: dict, today: dt.date) -> dict:
    card = {"name": cid, "kind": "", "status": "ok", "note": "", "started": "", "asof": "", "next": None, "judge": "", "kpis": [],
            "chart": None, "tables": [], "links": [], **_clean(raw), "id": cid}
    if card["status"] not in STATUSES:
        raise ValueError(f"status {card['status']!r} is not one of {', '.join(STATUSES)}")
    if card["chart"]:
        n = len(card["chart"]["dates"])
        if len(card["chart"]["series"]) > MAX_LINES or any(len(s["values"]) != n for s in card["chart"]["series"]):
            raise ValueError(f"a chart takes at most {MAX_LINES} lines, each as long as its dates ({n})")
        if n < 2:
            card["chart"] = None
    card["overdue"] = bool(card["next"]) and dt.date.fromisoformat(card["next"][0][:10]) < today
    return card


def cards(home: Path | None, today: dt.date | None = None) -> dict:
    """{"cards": [...], "error": why the file could not be read, or ""}"""
    path, today = source(), today or dt.date.today()
    if path is None:
        return {"cards": [], "error": f"{SETTING} is not set"}
    try:
        makers = _load(path)
    except Exception as exc:  # noqa: BLE001 - a broken file is a message, not a dead viewer
        return {"cards": [], "error": f"{path}: {type(exc).__name__}: {exc}"}
    out = []
    for cid, make in makers.items():
        try:
            out.append(_card(str(cid), make(home), today))
        except Exception as exc:  # noqa: BLE001 - one broken strategy must not hide the others
            out.append({**_card(str(cid), {}, today), "status": "watch", "note": f"This card could not be made: {type(exc).__name__}: {exc}"})
    return {"cards": out, "error": ""}


def api(route: str, qs: dict, home, store) -> tuple[int, object]:
    if route != "/api/monitor":
        return 404, {"error": "unknown monitor route"}
    data, owner = cards(home), {}
    if home is not None:
        from sophie_code.projects.store import ProjectStore

        owner = {m: {"slug": p.slug, "name": p.name} for p in ProjectStore(home).list() if not p.archived for m in p.monitors}
    for c in data["cards"]:
        c["project"] = owner.get(c["id"])
    return 200, data


BODY = r"""<style>
  .scroll { max-height: 420px; overflow: auto; }
</style>
<div class="layout">
  <aside><div class="label">Strategies</div><div id="list" class="muted">Loading…</div></aside>
  <main id="detail" class="wraps"><div class="card muted">Loading the strategies…</div></main>
</div>
<script>
__COMMON_JS__
let CARDS = [];
const st = c => statusBadge(c.status);
const proj = c => c.project ? `<a class="link" href="/projects?slug=${esc(c.project.slug)}">${esc(c.project.name)}</a>` : "";
const due = c => c.next ? `${c.overdue ? '<span class="late">OVERDUE</span> ' : ""}${esc(c.next[0])}: ${esc(c.next[1])}` : "—";
const table = t => `<div class="table-wrap scroll"><table><thead><tr>${t.columns.map((x, i) => `<th${t.rows.some(r => typeof r[i] === "number") ? ' class="num"' : ""}>${esc(x)}</th>`).join("")}</tr></thead><tbody>` +
  t.rows.map(r => `<tr>${r.map(v => `<td${typeof v === "number" ? ' class="num"' : ""}>${esc(typeof v === "number" ? v.toLocaleString("en-US") : v ?? "–")}</td>`).join("")}</tr>`).join("") + `</tbody></table></div>`;
function drawList(id) {
  const el = document.getElementById("list");
  el.innerHTML = `<button class="item${id ? "" : " active"}" data-id=""><span class="t">All strategies</span><span class="m">${CARDS.length} followed</span></button>` +
    CARDS.map(c => `<button class="item${c.id === id ? " active" : ""}" data-id="${esc(c.id)}"><span class="t">${esc(c.name)}</span><span class="m">${st(c)}${c.overdue ? ' · <span class="late">overdue</span>' : ""}</span></button>`).join("");
  el.querySelectorAll(".item").forEach(b => b.onclick = () => show(b.dataset.id));
}
function overview() {
  const n = s => CARDS.filter(c => c.status === s).length, late = CARDS.filter(c => c.overdue).length;
  const kpi = (l, v) => `<div class="kpi"><b>${v}</b><span>${l}</span></div>`;
  return `<div class="card"><strong style="font-size:17px">Strategies followed forward</strong><div class="kpis">${kpi("on track", n("ok"))}${kpi("watch", n("watch"))}${kpi("limit broken", n("breach"))}${kpi("not started", n("waiting"))}${kpi("overdue", late)}</div></div>` +
    `<div class="card"><div class="table-wrap"><table><thead><tr><th>strategy</th><th>state</th><th>result so far</th><th>numbers from</th><th>next step</th><th>project</th></tr></thead><tbody>` +
    CARDS.map(c => `<tr><td><a href="#" class="link pick" data-id="${esc(c.id)}">${esc(c.name)}</a><div class="muted">${esc(c.kind)}</div></td><td>${st(c)}</td>` +
      `<td>${c.kpis.length ? `${esc(c.kpis[0][1])} <span class="muted">${esc(c.kpis[0][0])}</span>` : "—"}</td><td>${esc(c.asof || "—")}</td><td>${due(c)}</td><td>${proj(c) || "–"}</td></tr>`).join("") + `</tbody></table></div></div>`;
}
function detail(c) {
  return `<div class="card"><div class="head"><strong style="font-size:17px">${esc(c.name)}</strong><span class="end">${st(c)}</span></div><div class="muted">${esc(c.kind)}</div>` +
    (c.note ? `<div style="margin-top:8px">${esc(c.note)}</div>` : "") +
    (c.kpis.length ? `<div class="kpis">${c.kpis.map(([l, v]) => `<div class="kpi"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("")}</div>` : "") +
    `<div style="margin-top:12px;line-height:1.8">${c.project ? `<div><span class="muted">Research project:</span> ${proj(c)}</div>` : ""}<div><span class="muted">Next:</span> ${due(c)}</div>` +
    (c.started ? `<div><span class="muted">Followed since:</span> ${esc(c.started)}</div>` : "") + (c.asof ? `<div><span class="muted">Numbers from:</span> ${esc(c.asof)}</div>` : "") +
    (c.judge ? `<div><span class="muted">Judged:</span> ${esc(c.judge)}</div>` : "") +
    (c.links.length ? `<div>${c.links.map(([t, p]) => `<a class="link" href="${esc(p)}">${esc(t)}</a>`).join(" · ")}</div>` : "") + `</div></div>` +
    (c.chart ? `<div class="card"><div class="label">${esc(c.chart.title)}</div>${chartHtml(c.chart)}</div>` : "") +
    c.tables.map(t => `<div class="card"><div class="label">${esc(t.title)}</div>${t.note ? `<div class="muted" style="margin-bottom:8px">${esc(t.note)}</div>` : ""}${table(t)}</div>`).join("");
}
function show(id) {
  const c = CARDS.find(x => x.id === id), el = document.getElementById("detail");
  history.replaceState(null, "", "/monitor" + (c ? "?id=" + encodeURIComponent(id) : ""));
  drawList(c ? id : "");
  el.innerHTML = c ? detail(c) : overview();
  el.querySelectorAll(".pick").forEach(a => a.onclick = e => { e.preventDefault(); show(a.dataset.id); });
}
(async () => {
  const r = await fetch("/api/monitor").then(x => x.json());
  if (r.error) { document.getElementById("list").textContent = ""; document.getElementById("detail").innerHTML = `<div class="card err">${esc(r.error)}</div>`; return; }
  CARDS = r.cards;
  show(new URLSearchParams(location.search).get("id") || "");
})();
</script>
"""


def tab():
    from sophie_code.extensions.viewer import ViewerTab

    return ViewerTab(name="Monitor", path="/monitor", body=lambda: BODY, api_prefix="/api/monitor", api=api, shared_header=True)
