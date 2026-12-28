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
    return (200, cards(home)) if route == "/api/monitor" else (404, {"error": "unknown monitor route"})


BODY = r"""<style>
  :root { --s1: #338ced; --s2: #e76624; --s3: #00a888; }
  :root[data-theme="light"] { --s1: #257de0; --s2: #f47230; --s3: #00b894; }
  .st { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; white-space: nowrap; }
  .st i { width: 9px; height: 9px; border-radius: 50%; flex: none; }
  .st.ok i { background: var(--green); } .st.watch i { background: var(--amber); } .st.breach i { background: var(--red); }
  .st.waiting i { box-shadow: inset 0 0 0 2px var(--muted); }
  .late { color: var(--red); font-weight: 700; }
  .card + .card { margin-top: 12px; }
  .scroll { max-height: 420px; overflow: auto; }
  #detail td { white-space: normal; max-width: none; overflow-wrap: anywhere; } #detail th.num { text-align: right; }
  #tip { position: fixed; display: none; pointer-events: none; z-index: 9; background: var(--panel-3); border: 1px solid var(--border-strong); border-radius: 8px; padding: 7px 10px; font-size: 12px; }
  .key { display: inline-block; width: 14px; height: 0; border-top: 2px solid; margin-right: 6px; vertical-align: middle; }
</style>
<div class="layout">
  <aside><div class="label">Strategies</div><div id="list" class="muted">Loading…</div></aside>
  <main id="detail"><div class="card muted">Loading the strategies…</div></main>
</div>
<div id="tip"></div>
<script>
__COMMON_JS__
let CARDS = [];
const WORDS = {ok: "on track", watch: "watch", breach: "limit broken", waiting: "not started"};
const st = c => `<span class="st ${c.status}"><i></i>${WORDS[c.status]}</span>`;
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
    `<div class="card"><div class="table-wrap"><table><thead><tr><th>strategy</th><th>state</th><th>result so far</th><th>numbers from</th><th>next step</th></tr></thead><tbody>` +
    CARDS.map(c => `<tr><td><a href="#" class="link pick" data-id="${esc(c.id)}">${esc(c.name)}</a><div class="muted">${esc(c.kind)}</div></td><td>${st(c)}</td>` +
      `<td>${c.kpis.length ? `${esc(c.kpis[0][1])} <span class="muted">${esc(c.kpis[0][0])}</span>` : "—"}</td><td>${esc(c.asof || "—")}</td><td style="white-space:normal">${due(c)}</td></tr>`).join("") + `</tbody></table></div></div>`;
}
function detail(c) {
  return `<div class="card"><div class="head"><strong style="font-size:17px">${esc(c.name)}</strong><span class="end">${st(c)}</span></div><div class="muted">${esc(c.kind)}</div>` +
    (c.note ? `<div style="margin-top:8px">${esc(c.note)}</div>` : "") +
    (c.kpis.length ? `<div class="kpis">${c.kpis.map(([l, v]) => `<div class="kpi"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("")}</div>` : "") +
    `<div style="margin-top:12px;line-height:1.8"><div><span class="muted">Next:</span> ${due(c)}</div>` +
    (c.started ? `<div><span class="muted">Followed since:</span> ${esc(c.started)}</div>` : "") + (c.asof ? `<div><span class="muted">Numbers from:</span> ${esc(c.asof)}</div>` : "") +
    (c.judge ? `<div><span class="muted">Judged:</span> ${esc(c.judge)}</div>` : "") +
    (c.links.length ? `<div>${c.links.map(([t, p]) => `<a class="link" href="${esc(p)}">${esc(t)}</a>`).join(" · ")}</div>` : "") + `</div></div>` +
    (c.chart ? `<div class="card"><div class="label">${esc(c.chart.title)}</div><div id="chart"></div></div>` : "") +
    c.tables.map(t => `<div class="card"><div class="label">${esc(t.title)}</div>${t.note ? `<div class="muted" style="margin-bottom:8px">${esc(t.note)}</div>` : ""}${table(t)}</div>`).join("");
}
function drawChart(ch) {
  const box = document.getElementById("chart"), W = Math.max(320, box.clientWidth), H = 260, L = 52, R = 12, T = 10, B = 24, u = ch.unit || "";
  const all = ch.series.flatMap(s => s.values).filter(v => v != null), lo0 = Math.min(0, ...all), hi0 = Math.max(0, ...all), pad = (hi0 - lo0 || 1) * .06, lo = lo0 - pad, hi = hi0 + pad;
  const n = ch.dates.length, x = i => L + i * (W - L - R) / (n - 1), y = v => T + (hi - v) * (H - T - B) / (hi - lo), f = v => (Math.abs(v) < 10 ? v.toFixed(2) : v.toFixed(0)) + u;
  const raw = (hi - lo) / 4, p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map(k => k * p).find(k => k >= raw), ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) ticks.push(Math.abs(v) < step / 1e6 ? 0 : v);
  const path = s => { let d = "", up = true; s.values.forEach((v, i) => { if (v == null) { up = true; return; } d += `${up ? "M" : "L"}${x(i).toFixed(1)},${y(v).toFixed(1)}`; up = false; }); return d; };
  const marks = [...new Set([0, Math.floor((n - 1) / 2), n - 1])];
  box.innerHTML = `<svg width="${W}" height="${H}" role="img" aria-label="${esc(ch.title)}" style="display:block">` +
    ticks.map(v => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--border${v ? "" : "-strong"})"/><text x="${L - 7}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="var(--muted)">${f(v)}</text>`).join("") +
    marks.map(i => `<text x="${x(i)}" y="${H - 6}" font-size="11" fill="var(--muted)" text-anchor="${i === 0 ? "start" : i === n - 1 ? "end" : "middle"}">${esc(ch.dates[i])}</text>`).join("") +
    ch.series.map((s, k) => `<path d="${path(s)}" fill="none" stroke="var(--s${k + 1})" stroke-width="2" stroke-linejoin="round"/>`).join("") +
    `<line id="hair" y1="${T}" y2="${H - B}" stroke="var(--muted)" visibility="hidden"/></svg>` +
    `<div style="display:flex;gap:18px;flex-wrap:wrap;margin:6px 0 8px">${ch.series.map((s, k) => `<span><span class="key" style="border-color:var(--s${k + 1})"></span>${esc(s.name)}</span>`).join("")}</div>` +
    `<details><summary class="muted">Show the numbers</summary>${table({columns: ["date", ...ch.series.map(s => s.name)], rows: ch.dates.map((d, i) => [d, ...ch.series.map(s => s.values[i] == null ? null : f(s.values[i]))]).reverse()})}</details>`;
  const svg = box.querySelector("svg"), hair = box.querySelector("#hair"), tip = document.getElementById("tip");
  svg.onpointermove = e => {
    const i = Math.max(0, Math.min(n - 1, Math.round((e.clientX - svg.getBoundingClientRect().left - L) / (W - L - R) * (n - 1))));
    hair.setAttribute("x1", x(i)); hair.setAttribute("x2", x(i)); hair.setAttribute("visibility", "visible");
    tip.innerHTML = `<div class="muted">${esc(ch.dates[i])}</div>` + ch.series.map((s, k) => `<div><span class="key" style="border-color:var(--s${k + 1})"></span><b>${s.values[i] == null ? "–" : f(s.values[i])}</b> ${esc(s.name)}</div>`).join("");
    tip.style.display = "block"; tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = e.clientY + 14 + "px";
  };
  svg.onpointerleave = () => { hair.setAttribute("visibility", "hidden"); tip.style.display = "none"; };
}
function show(id) {
  const c = CARDS.find(x => x.id === id), el = document.getElementById("detail");
  history.replaceState(null, "", "/monitor" + (c ? "?id=" + encodeURIComponent(id) : ""));
  drawList(c ? id : "");
  el.innerHTML = c ? detail(c) : overview();
  el.querySelectorAll(".pick").forEach(a => a.onclick = e => { e.preventDefault(); show(a.dataset.id); });
  if (c && c.chart) drawChart(c.chart);
}
(async () => {
  const r = await fetch("/api/monitor").then(x => x.json());
  if (r.error) { document.getElementById("list").textContent = ""; document.getElementById("detail").innerHTML = `<div class="card err">${esc(r.error)}</div>`; return; }
  CARDS = r.cards;
  show(new URLSearchParams(location.search).get("id") || "");
  addEventListener("resize", () => { const c = CARDS.find(x => x.id === new URLSearchParams(location.search).get("id")); if (c && c.chart) drawChart(c.chart); });
})();
</script>
"""


def tab():
    from sophie_code.extensions.viewer import ViewerTab

    return ViewerTab(name="Monitor", path="/monitor", body=lambda: BODY, api_prefix="/api/monitor", api=api, shared_header=True)
