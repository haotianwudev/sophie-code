"""The viewer's Papers tab (`sophie_code.viewer_tabs` entry point): the library by stage and score, a paper's
page, score breakdown and history, linked runs, and the backlog. Read-only."""

from __future__ import annotations

from sophie_paper_research import score as scoring
from sophie_paper_research.library import STAGES, Library


def _lib(home, store) -> Library | None:
    return Library(store, home) if store is not None and home is not None else None


def api(route: str, qs: dict, home, store) -> tuple[int, object]:
    lib = _lib(home, store)
    if lib is None:
        return 404, {"error": "the Papers tab needs a wiki (SOPHIE_WIKI_DIR)"}
    one = lambda k: (qs.get(k) or [""])[0]  # noqa: E731
    if route == "/api/papers":
        papers = [p.row() for p in lib.sync()]
        return 200, {"papers": papers, "stages": list(STAGES),
                     "areas": sorted({p["area"] for p in papers}),
                     "rubric": [{"key": k, "weight": w, "high": hi, "low": lo} for k, w, hi, lo in scoring.RUBRIC],
                     "candidates": lib.index.candidate_topics(), "events": lib.index.events(limit=12)}
    if route == "/api/papers/one":
        p = lib.get(one("slug"))
        if p is None:
            return 404, {"error": "no such paper"}
        page = store.get_page(p.path) if p.path else None
        return 200, {"paper": p.row(), "body": page.body if page else "", "events": lib.index.events(p.slug, 40),
                     "scores": lib.index.score_history(p.slug), "tests": lib.index.tests(p.slug)}
    if route == "/api/papers/candidates":
        return 200, {"candidates": lib.index.candidates(query=one("q"), topic=one("topic"),
                                                        status=one("status") or "open", limit=200),
                     "topics": lib.index.candidate_topics()}
    return 404, {"error": "unknown papers route"}


BODY = r"""<body>
<header>
  <div class="brand"><span class="mark">S</span> SOPHIE Viewer</div>
  <nav class="tabs">
    <a id="wikiTab" href="/">Wiki</a>
    <a href="/sqlite">Data</a>
    <a id="runsTab" href="/runs">Runs</a>
    <a href="/projects">Projects</a>
    <a class="active" href="/papers">Papers</a>
  </nav>
  <span class="pill">read-only</span>
  <button class="btn sm theme-btn" id="themeBtn" title="Toggle light/dark theme (t)"><span class="ico">◐</span> <span id="themeLabel">Light</span></button>
</header>
<div class="layout">
  <aside>
    <div class="label">Papers</div>
    <input id="q" class="input" placeholder="search title, author…" style="width:100%;margin-bottom:8px">
    <div class="row" style="gap:6px;margin-bottom:8px">
      <select id="area" class="input" style="flex:1"><option value="">all areas</option></select>
      <select id="stage" class="input" style="flex:1"><option value="">all stages</option></select>
    </div>
    <button class="btn ghost sm" id="backlogBtn" style="width:100%;margin-bottom:10px">Backlog of candidates</button>
    <div id="list" class="muted">Loading…</div>
  </aside>
  <main id="detail"><div class="card muted">Loading the library…</div></main>
</div>
<script>
if (!__HAS_WIKI__) document.getElementById("wikiTab").style.display = "none";
if (!__HAS_RUNS__) document.getElementById("runsTab").style.display = "none";
__COMMON_JS__
let DATA = null;
const scoreOf = p => p.score == null ? "—" : p.score;
function md(text) {  // a page's Markdown: headings, bullets, tables, bold, code, links; escaped first
  const inline = s => esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\[\[([^|\]]+)\|([^\]]+)\]\]/g, (m, path, t) => `<a class="link" href="/papers?slug=${encodeURIComponent(path.split("/").pop())}">${t}</a>`)
    .replace(/\[\[([^\]]+)\]\]/g, (m, path) => `<span class="link">${path}</span>`)
    .replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, `<a class="link" href="$2" target="_blank">$1</a>`);
  const out = []; let table = null;
  for (const line of text.split("\n")) {
    if (/^\|/.test(line)) {
      if (/^\|[\s:|-]+\|$/.test(line)) continue;
      const cells = line.trim().replace(/^\||\|$/g, "").split("|");
      if (!table) { table = `<div class="table-wrap"><table><thead><tr>${cells.map(c => `<th>${inline(c.trim())}</th>`).join("")}</tr></thead><tbody>`; continue; }
      table += `<tr>${cells.map(c => `<td>${inline(c.trim())}</td>`).join("")}</tr>`; continue;
    }
    if (table) { out.push(table + "</tbody></table></div>"); table = null; }
    if (/^### /.test(line)) out.push(`<h4 style="margin:12px 0 4px">${inline(line.slice(4))}</h4>`);
    else if (/^## /.test(line)) out.push(`<h3 style="margin:16px 0 6px">${inline(line.slice(3))}</h3>`);
    else if (/^\s*[-*] /.test(line)) out.push(`<div style="padding-left:14px">• ${inline(line.replace(/^\s*[-*] /, ""))}</div>`);
    else out.push(line.trim() ? `<div>${inline(line)}</div>` : `<div style="height:6px"></div>`);
  }
  if (table) out.push(table + "</tbody></table></div>");
  return out.join("");
}
function filtered() {
  const q = document.getElementById("q").value.toLowerCase().split(/\s+/).filter(Boolean);
  const a = document.getElementById("area").value, s = document.getElementById("stage").value;
  return DATA.papers.filter(p => (!a || p.area === a) && (!s || p.status === s) &&
    q.every(w => `${p.title} ${p.authors} ${p.slug}`.toLowerCase().includes(w)))
    .sort((x, y) => (x.score == null) - (y.score == null) || (y.score || 0) - (x.score || 0) || (!x.path) - (!y.path) || x.title.localeCompare(y.title));
}
function drawList() {
  const ps = filtered(), el = document.getElementById("list");
  el.innerHTML = ps.length ? ps.map(p => `<button class="item" data-slug="${esc(p.slug)}"><span class="t">${esc(p.title)}</span>` +
    `<span class="m">${esc(p.year || "?")} · ${esc(p.status)} · score ${scoreOf(p)}${p.pdf ? "" : " · no PDF"}${p.runs.length ? " · " + p.runs.length + " runs" : ""}</span></button>`).join("")
    : `<div class="muted">No papers match.</div>`;
  el.querySelectorAll(".item").forEach(b => b.onclick = () => show(b.dataset.slug));
}
function overview() {
  const ps = DATA.papers, count = s => ps.filter(p => p.status === s).length;
  const kpi = (label, val) => `<div class="kpi"><b>${val}</b><span>${label}</span></div>`;
  const best = ps.filter(p => p.score != null).sort((a, b) => b.score - a.score).slice(0, 8);
  const cands = Object.entries(DATA.candidates);
  document.getElementById("detail").innerHTML =
    `<div class="card"><div class="head"><strong style="font-size:17px">Paper library</strong><span class="muted">${ps.length} papers · ${DATA.areas.length} areas</span></div>` +
    `<div class="kpis">${DATA.stages.map(s => kpi(s, count(s))).join("")}</div></div>` +
    `<div class="card" style="margin-top:12px"><div class="label">Best scored</div>` +
    (best.length ? `<table><thead><tr><th>paper</th><th>year</th><th>score</th><th>stage</th></tr></thead><tbody>` +
      best.map(p => `<tr><td><a href="#" class="link pick" data-slug="${esc(p.slug)}">${esc(p.title)}</a></td><td>${esc(p.year)}</td><td class="num">${p.score}</td><td>${esc(p.status)}</td></tr>`).join("") + `</tbody></table>`
      : `<div class="muted">Nothing scored yet: ask SOPHIE to score the summarized papers (paper_score).</div>`) + `</div>` +
    `<div class="card" style="margin-top:12px"><div class="label">How a paper is scored</div>` +
      DATA.rubric.map(r => `<div style="margin:3px 0"><strong>${esc(r.key)}</strong> <span class="muted">${r.weight}%</span> — 5: ${esc(r.high)}; 1: ${esc(r.low)}</div>`).join("") + `</div>` +
    `<div class="card" style="margin-top:12px"><div class="label">Backlog (open candidates)</div>${cands.map(([t, n]) => `<code>${esc(t)}</code> ${n}`).join(" · ") || '<span class="muted">empty</span>'}</div>` +
    `<div class="card" style="margin-top:12px"><div class="label">Recent activity</div>${DATA.events.map(e => `<div>${esc(e.ts.slice(0, 16).replace("T", " "))} <code>${esc(e.slug)}</code> ${esc(e.kind)} <span class="muted">${esc(e.detail)}</span></div>`).join("") || '<span class="muted">none yet</span>'}</div>`;
  document.querySelectorAll("#detail .pick").forEach(a => a.onclick = (e) => { e.preventDefault(); show(a.dataset.slug); });
}
async function show(slug) {
  document.querySelectorAll("#list .item").forEach(b => b.classList.toggle("active", b.dataset.slug === slug));
  history.replaceState(null, "", "/papers?slug=" + encodeURIComponent(slug));
  const r = await fetch(`/api/papers/one?slug=${encodeURIComponent(slug)}`).then(x => x.json());
  const el = document.getElementById("detail");
  if (r.error) { el.innerHTML = `<div class="card err">${esc(r.error)}</div>`; return; }
  const p = r.paper;
  const stages = DATA.stages.map(s => `<span style="padding:2px 7px;border-radius:6px;font-size:11px;${s === p.status ? "background:var(--accent-soft);color:var(--accent);font-weight:700" : "color:var(--muted)"}">${esc(s)}</span>`).join("›");
  const runs = r.tests.length ? r.tests.map(t => `<div><a class="link" href="/runs?id=${esc(t.run_id)}">${esc(t.run_id)}</a> ${esc(t.name)} <span class="muted">${esc(t.claim)}</span></div>`).join("") : `<span class="muted">no runs yet</span>`;
  const hist = r.scores.length > 1 ? `<div class="muted" style="margin-top:6px">score history: ${r.scores.map(s => `${s.total} (${esc(s.ts.slice(0, 10))})`).join(" → ")}</div>` : "";
  el.innerHTML = `<div class="card"><div class="head"><strong style="font-size:16px">${esc(p.title)}</strong>` +
    `<span class="end"><span class="kpi" style="min-width:auto;padding:6px 12px"><b>${scoreOf(p)}</b><span>score</span></span></span></div>` +
    `<div class="muted" style="margin-top:4px">${esc(p.authors || "?")} · ${esc(p.year || "?")} · ${esc(p.area)} · ${p.pdf ? `<code>${esc(p.pdf)}</code>` : "no PDF yet"}</div>` +
    `<div style="margin-top:10px">${stages}</div>${hist}` +
    (p.verdict ? `<div style="margin-top:10px"><strong>Verdict (${esc(p.holds)}):</strong> ${esc(p.verdict)}</div>` : "") +
    `<div style="margin-top:10px"><div class="label">Backtests</div>${runs}</div></div>` +
    `<div class="card" style="margin-top:12px;font-size:13.5px;line-height:1.6">${r.body ? md(r.body) : '<span class="muted">No page yet: ask SOPHIE to read and summarize it (paper_read, paper_save).</span>'}</div>` +
    `<div class="card" style="margin-top:12px"><div class="label">History</div>${r.events.map(e => `<div>${esc(e.ts.slice(0, 16).replace("T", " "))} ${esc(e.kind)} <span class="muted">${esc(e.detail)}</span></div>`).join("") || '<span class="muted">nothing recorded yet</span>'}</div>`;
}
async function backlog(topic) {
  document.querySelectorAll("#list .item").forEach(b => b.classList.remove("active"));
  const r = await fetch(`/api/papers/candidates?topic=${encodeURIComponent(topic || "")}`).then(x => x.json());
  const topics = Object.entries(r.topics).map(([t, n]) => `<a href="#" class="link topic" data-t="${esc(t)}">${esc(t)}</a> ${n}`).join(" · ");
  document.getElementById("detail").innerHTML = `<div class="card"><div class="head"><strong>Backlog${topic ? ": " + esc(topic) : ""}</strong><span class="muted">${r.candidates.length} shown</span></div>` +
    `<div style="margin:8px 0">${topics}</div><div class="table-wrap"><table><thead><tr><th>#</th><th>title</th><th>authors / year</th><th>why</th></tr></thead><tbody>` +
    r.candidates.map(c => `<tr><td>${c.id}</td><td>${esc(c.title)}</td><td>${esc(c.authors)} ${esc(c.year)}</td><td>${esc(c.why)}</td></tr>`).join("") + `</tbody></table></div></div>`;
  document.querySelectorAll("#detail .topic").forEach(a => a.onclick = (e) => { e.preventDefault(); backlog(a.dataset.t); });
}
async function init() {
  DATA = await fetch("/api/papers").then(r => r.json());
  if (DATA.error) { document.getElementById("detail").innerHTML = `<div class="card err">${esc(DATA.error)}</div>`; document.getElementById("list").textContent = ""; return; }
  document.getElementById("area").innerHTML += DATA.areas.map(a => `<option>${esc(a)}</option>`).join("");
  document.getElementById("stage").innerHTML += DATA.stages.map(s => `<option>${esc(s)}</option>`).join("");
  ["q", "area", "stage"].forEach(id => document.getElementById(id).oninput = drawList);
  document.getElementById("backlogBtn").onclick = () => backlog("");
  drawList();
  const want = new URLSearchParams(location.search).get("slug");
  if (want) show(want); else overview();
}
init();
</script>
</body>
</html>
"""


def tab():
    from sophie_code.extensions.viewer import ViewerTab

    return ViewerTab(name="Papers", path="/papers", body=lambda: BODY, api_prefix="/api/papers", api=api)
