"""The viewer's Projects page: what goes under the shared header (extensions/viewer.py serves it). The project list is made
from COLUMNS and one project's page from PARTS: to add to either, add an entry. Data: projects/views.py."""

BODY = r"""<style>
  /* the project's audio (a research summary read aloud, one file per language): two big buttons, one click to play.
     #detail in every selector so the card's own link colour (`.card a:not(.btn)`) cannot repaint the label. */
  #detail .audio-row { display: flex; gap: 14px; flex-wrap: wrap; }
  #detail a.audio-btn, #detail a.audio-btn:visited { display: inline-flex; align-items: center; gap: 13px; padding: 12px 22px 12px 14px;
    min-width: 236px; border-radius: 13px; border: 1px solid transparent; text-decoration: none; color: #fff;
    background: linear-gradient(135deg, var(--accent), var(--violet));
    box-shadow: 0 2px 6px rgba(0,0,0,.18), 0 10px 24px rgba(110,168,254,.28);
    transition: transform 90ms, box-shadow 140ms; }
  #detail a.audio-btn:hover { transform: translateY(-1px); color: #fff; text-decoration: none;
    box-shadow: 0 4px 10px rgba(0,0,0,.2), 0 16px 34px rgba(110,168,254,.42); }
  #detail a.audio-btn:active { transform: translateY(0); }
  #detail a.audio-btn:focus-visible { outline: none; box-shadow: 0 0 0 3px var(--accent-soft), 0 10px 24px rgba(110,168,254,.28); }
  #detail .audio-btn .play { flex: none; width: 38px; height: 38px; border-radius: 50%; display: inline-flex; align-items: center;
    justify-content: center; background: rgba(255,255,255,.24); font-size: 14px; line-height: 1; padding-left: 2px; }
  #detail .audio-btn .t { display: flex; flex-direction: column; gap: 2px; text-align: left; }
  #detail .audio-btn .t strong { font-size: 15.5px; font-weight: 700; letter-spacing: .01em; }
  #detail .audio-btn .t span { font-size: 11.5px; opacity: .88; }
</style>
<div class="layout">
  <aside><div id="projList" class="muted">Loading…</div></aside>
  <main id="detail"><div class="card muted">Loading…</div></main>
</div>
<script>
__COMMON_JS__
const pct = v => v == null ? "-" : (v * 100).toFixed(1) + "%";
const num = v => v == null ? "-" : (Math.abs(v) >= 100 ? v.toLocaleString(undefined, {maximumFractionDigits: 2}) : v.toFixed(3));
const md = text => mdRender(text, {wikilink: (path, t) => `<a class="link" href="/?page=${encodeURIComponent(path)}">${t || path}</a>`});  // progress: [[links]] open the Wiki tab
const day = s => esc(String(s || "").slice(0, 16).replace("T", " "));
let LIST = [], PROBLEMS = [], CARDS = null;
const followed = () => CARDS ||= fetch("/api/monitor").then(r => r.ok ? r.json() : {cards: []}).then(r => Object.fromEntries((r.cards || []).map(c => [c.id, c]))).catch(() => ({}));
const card = (label, html, n) => `<div class="card"><div class="label">${label}${n == null ? "" : ` (${n})`}</div>${html}</div>`;
const fold = (label, html) => `<details class="card"><summary class="label" style="margin:0">${label}</summary><div style="margin-top:10px">${html}</div></details>`;
const areas = () => [...new Set(LIST.map(p => p.area))].map(a => [a, LIST.filter(p => p.area === a).sort((x, y) => (x.state === "closed") - (y.state === "closed"))]);  // closed ones last
function drawList(slug) {
  const el = document.getElementById("projList");
  el.innerHTML = `<button class="item${slug ? "" : " active"}" data-slug=""><span class="t">All projects</span><span class="m">${LIST.length} projects${PROBLEMS.length ? ` · ${PROBLEMS.length} to connect` : ""}</span></button>` +
    areas().map(([a, ps]) => `<div class="label">${esc(a)}</div>` + ps.map(p => `<button class="item${p.slug === slug ? " active" : ""}" data-slug="${esc(p.slug)}"><span class="t">${esc(p.name)}</span>` +
      `<span class="m">${p.kind ? statusBadge(p.state) + (p.step && p.state === "active" ? ` · step ${p.step}` : "") : "updated " + p.updated.slice(0, 10)}</span></button>`).join("")).join("");
  el.querySelectorAll(".item").forEach(b => b.onclick = () => go(b.dataset.slug));
}
function monitorCell(p, cards) {
  return p.monitors.map(m => cards[m] ? `<a class="link" href="/monitor?id=${encodeURIComponent(m)}">${statusBadge(cards[m].status)}</a>${cards[m].overdue ? ' <span class="late">overdue</span>' : ""}${cards[m].next ? `<div class="muted">next ${esc(cards[m].next[0])}</div>` : ""}` : esc(m)).join("<br>") || "–";
}
// The project list's columns; `when`: only for research areas (true) or only for the others (false).
const COLUMNS = [
  {name: "project", html: p => `<a href="/projects?slug=${esc(p.slug)}" class="link go" data-slug="${esc(p.slug)}"><strong>${esc(p.name)}</strong></a><div class="muted lines2">${p.kind ? esc(p.description) : ""}</div>`, w: "24%"},
  {name: "state", when: true, html: p => statusBadge(p.state) + (p.step && p.state === "active" ? `<div class="muted">step ${p.step} of ${p.steps}</div>` : ""), w: "14%"},
  {name: "result so far", when: true, html: p => `<div style="min-width:210px">${esc(p.outcome || "–")}</div>`},
  {name: "followed forward", when: true, html: (p, cards) => monitorCell(p, cards), w: "13%"},
  {name: "read", when: true, w: "11%", html: p => p.pages.filter(x => ["conclusions", "methods"].includes(x.role)).map(x => `<a class="link" href="${pageUrl(x)}" title="${esc(x.title)}">${esc(x.label)}</a>`).join("<br>") || "–"},
  {name: "latest", when: false, html: p => esc(p.latest || p.description)},
  {name: "runs", num: true, w: "7%", html: p => p.runs ? p.runs.toLocaleString("en-US") : "–"},
];
async function overview() {
  const el = document.getElementById("detail");
  if (!LIST.length) { el.innerHTML = `<div class="card muted">No projects yet. In SOPHIE: <code>/project &lt;name&gt;</code></div>`; return; }
  const draw = cards => areas().map(([a, ps]) => { const tab = ps[0].tab;
    return `<div class="card wraps"><div class="head"><strong style="font-size:15px">${esc(a)}</strong><span class="end">${tab ? `<a class="link" href="${tab.path}">Open the ${esc(tab.name)} tab</a>` : ""}</span></div>` +
      tableHtml(COLUMNS.filter(c => c.when == null || c.when === !!ps[0].kind).map(c => ({...c, html: p => c.html(p, cards)})), ps, "margin-top:10px") + `</div>`; }).join("") +
    (PROBLEMS.length ? card("To connect", `<div class="text">` + PROBLEMS.map(x => `<div>• ${x.project ? `<strong>${esc(x.project)}</strong>: ` : ""}${esc(x.problem)} <span class="muted">→ ${esc(x.fix)}</span></div>`).join("") + `</div>`, PROBLEMS.length)
      : `<div class="card muted">Every research project is connected to its result, its wiki pages, its followed strategies and its runs.</div>`);
  const put = html => { el.innerHTML = html; el.querySelectorAll("a.go").forEach(a => a.onclick = e => { e.preventDefault(); go(a.dataset.slug); }); };
  put(draw({}));
  const cards = await followed();
  if (!new URLSearchParams(location.search).get("slug")) put(draw(cards));
}
function go(slug) { history.pushState(null, "", "/projects" + (slug ? "?slug=" + encodeURIComponent(slug) : "")); route(); }
function route() {
  const want = new URLSearchParams(location.search).get("slug") || "", hit = LIST.find(p => p.slug === want);
  drawList(hit ? want : ""); document.getElementById("detail").scrollTop = 0;
  return hit ? show(want) : overview();
}
async function load(keepDetail) {
  const res = await fetch("/api/projects").then(r => r.json());
  LIST = res.projects || []; PROBLEMS = res.problems || [];
  if (keepDetail) drawList(""); else route();  // after a delete: the result stays on screen
}
addEventListener("popstate", route);
// ---- one project's page: its parts, top to bottom. A new part is one more entry; `{p, here}`: the project, and whether it is
// still the one on screen. A part from Python (the core's steps, a plugin's ViewerTab.sections) needs no entry: "sections" draws them.
// How much there is, each leading to its part below; what there is none of is left out: [label, count, part].
const HEAD_NUMBERS = p => [["studies", p.studies.length, "studies"], ["backtest runs", p.runs_total, "runs"], ["wiki pages", p.pages.length, p.pages.length === 1 && conclusions(p) ? "conclusions" : "wiki"], ["progress entries", p.progress.length, "progress"], ["conversations", p.threads.length, "conversations"]];
const RUN_COLUMNS = p => [
  {name: "run", html: r => `<a class="link" href="/runs?id=${esc(r.id)}&project=${esc(p.slug)}">${esc(r.name || r.id)}</a>`},
  {name: "engine · data", html: r => `${esc(r.engine)} · ${esc(r.data)}`},
  {name: "period", html: r => `${esc(r.start)}→${esc(r.end)}`},
  {name: "sharpe", html: r => num(r.sharpe)},
  {name: "return", html: r => pct(r.total_return)},
  {name: "trades", html: r => r.trades ?? "-"},
  {name: "flags", html: r => (r.oos ? "OOS " : "") + (r.has_tearsheet ? `<a href="/runs/tearsheet?id=${esc(r.id)}" target="_blank">tearsheet</a> ` : "") + (r.warnings ? "⚠" + r.warnings : "")},
];
const codes = (xs, none) => xs.length ? xs.map(s => `<code>${esc(s)}</code>`).join(" ") : `<span class="muted">${none}</span>`;
function headPart({p}) {
  const mine = PROBLEMS.filter(x => x.project === p.slug);
  return `<div class="card"><div class="head"><strong style="font-size:17px">${esc(p.name)}</strong>${p.kind ? `<span class="pill info">${esc(p.area)}</span> ${statusBadge(p.state)}` : ""}` +
    `<span class="end">${p.tab ? `<a class="btn primary sm" href="${p.tab.path}?project=${esc(p.slug)}">Open in the ${esc(p.tab.name)} tab</a>` : ""}</span></div>` +
    (p.outcome ? `<div class="result">${esc(p.outcome)}</div>` : "") +
    (p.description ? `<div class="text" style="margin-top:10px;color:var(--text-soft)">${esc(p.description)}</div>` : "") +
    (mine.length ? `<div style="margin-top:8px">${mine.map(x => `<div class="late" style="font-weight:600">To connect: ${esc(x.problem)}</div>`).join("")}</div>` : "") +
    `<div class="facts">${HEAD_NUMBERS(p).filter(x => x && x[1]).map(([label, n, part]) => `<button data-go="${part}"><b>${n.toLocaleString("en-US")}</b> ${esc(n === 1 ? label.replace(/ies$/, "y").replace(/s$/, "") : label)}</button>`).join("")}</div></div>`;
}
const goTo = (_, box) => box.querySelectorAll("[data-go]").forEach(b => b.onclick = () => { const to = document.querySelector(`[data-part="${b.dataset.go}"]`); if (to) { to.querySelectorAll(":scope > details").forEach(d => d.open = true); to.scrollIntoView({behavior: "smooth", block: "start"}); } });
// The conclusions page itself, from the wiki: what a finished project is for.
const conclusions = p => p.pages.find(x => x.role === "conclusions");
const conclusionsPart = ({p}) => { const x = conclusions(p); return x ? `<div class="card wraps"><div class="head"><span class="label" style="margin:0">Conclusions</span><span class="end"><a class="link" href="${pageUrl(x)}">Open in the wiki</a></span></div>` +
  `<div class="text clamp" id="concl"><div class="muted">Loading…</div></div><button class="btn sm" id="conclMore" style="margin-top:10px" hidden>Show all</button></div>` : ""; };
async function drawConclusions({p, here}, box) {
  const x = conclusions(p), r = await fetch(`/api/page?${x.wiki ? "wiki=" + x.wiki + "&" : ""}path=${encodeURIComponent(x.path)}`).then(a => a.json());
  if (!here()) return;
  const el = box.querySelector("#concl"), more = box.querySelector("#conclMore");
  el.innerHTML = r.error ? `<div class="err">${esc(r.error)}</div>` : mdRender(r.body, {wikilink: (path, t) => `<a class="link" href="${pageUrl({wiki: x.wiki, path: path.split("#")[0]})}">${t || path}</a>`});
  const long = el.scrollHeight > el.clientHeight + 40;
  el.classList.toggle("clamp", long); more.hidden = !long;
  more.onclick = () => { more.textContent = el.classList.toggle("clamp") ? "Show all" : "Show less"; };
}
async function drawForward({p, here}) {
  const cards = await followed(), box = document.getElementById("forward");
  if (box && here()) { box.className = ""; box.innerHTML = p.monitors.map(m => { const c = cards[m]; return !c ? `<div class="err">${esc(m)}: not on the Monitor tab</div>` :
      `<div style="font-size:13.5px"><a class="link" href="/monitor?id=${encodeURIComponent(m)}"><strong>${esc(c.name)}</strong></a> &nbsp;${statusBadge(c.status)}${c.overdue ? ' <span class="late">overdue</span>' : ""}<div class="muted">${c.kpis.length ? `${esc(c.kpis[0][0])} ${esc(c.kpis[0][1])} · ` : ""}${c.next ? `next ${esc(c.next[0])}: ${esc(c.next[1])}` : ""}</div></div>`; }).join(""); }
}
const wikiPart = ({p}) => { const x = conclusions(p), rest = p.pages.filter(y => y !== x);
  if (x && !rest.length) return "";
  return card(x ? "More in the wiki" : "In the wiki", rest.length ? `<div class="pagelist">` + rest.map(y => `<span class="pill info">${esc(y.role || "page")}</span><div style="min-width:0"><a class="link" href="${pageUrl(y)}"><strong>${esc(y.title)}</strong></a>` +
      `<div class="muted lines2" title="${esc(y.summary)}">${esc(y.summary)}</div></div>`).join("") + `</div>` : `<div class="muted">${p.has_wiki ? "None yet: SOPHIE saves findings as wiki pages (<code>project_research_save</code>) and they show here."
        : "No wiki is configured (SOPHIE_WIKI_DIR): research summaries are wiki pages."}</div>`, rest.length); };
const studiesPart = ({p}) => p.studies_error ? `<div class="card err">${esc(p.studies_error)}</div>` : p.studies.length ? `<div class="card wraps"><div class="label">Studies (${p.studies.length})</div>` + tableHtml([
  {name: "study", id: true, html: s => `<a class="link" href="${esc(s.href)}">${esc(s.name)}</a>`},
  {name: "state", html: s => { const t = String(s.status || "").replace(/\*+/g, "").replace(/_/g, " ").trim(); return stateLook(t) == null ? esc(t) : statusBadge(t); }},
  {name: "what", style: "max-width:none", html: s => `<div class="lines2" title="${esc(s.note)}">${md(s.note)}</div>`}], p.studies) + `</div>` : "";
const runsPart = ({p}) => p.runs_total ? `<div class="card"><div class="label">Newest runs</div>` +
  tableHtml(RUN_COLUMNS(p), p.runs.filter(r => !/#\d+$/.test(r.name || "")), "max-height:340px") +  // sweep trials (<study>#<n>) are in the Runs tab
  `<div style="margin-top:8px;font-size:12.5px"><a class="link" href="/runs?project=${encodeURIComponent(p.slug)}">All ${p.runs_total.toLocaleString("en-US")} in the Runs tab</a></div></div>` : "";
const progressPart = ({p}) => !p.progress.length && p.kind ? "" : card("Progress, newest first", p.progress.map((e, i) => `<details ${i === 0 ? "open" : ""} style="margin-bottom:10px"><summary><strong>${esc(e.summary)}</strong> <span class="muted">${esc(e.when)}</span></summary>` +
      `<div style="margin-top:6px;font-size:13px;line-height:1.55">${md(e.body)}</div></details>`).join("") || `<div class="muted">No progress saved yet.</div>`);
function threadsPart({p}) {
  if (!p.threads.length) return "";
  const threads = p.threads.length ? `<div class="table-wrap"><table><thead><tr><th>conversation</th><th>id</th><th>started</th><th>last</th></tr></thead><tbody>` +
      p.threads.map(t => `<tr><td><a href="#" class="conv link" data-id="${esc(t.id)}">${esc(t.title || "untitled")}</a></td><td>${esc(t.id)}</td><td>${day(t.started)}</td><td>${day(t.last)}</td></tr>`).join("") + `</tbody></table></div>` +
      `<div class="muted" style="margin-top:6px">Click one to read it here; reopen it in SOPHIE with <code>/resume</code> or <code>/project resume</code>.</div>` : `<div class="muted">No conversations yet.</div>`;
  return fold(`Conversations (${p.threads.length})`, threads + `<div id="convView"></div>`);
}
function notebooklmPart({p}) {
  const b = p.bundle, fileUrl = f => `/projects/file?slug=${encodeURIComponent(p.slug)}&path=${encodeURIComponent(f.path)}`, files = p.notebooklm_files || [], nbs = p.notebooks || [];
  if (!b && !files.length && !nbs.length) return "";
  const bundle = b ? `<div class="muted" style="margin-bottom:8px"><code>${esc(b.path)}</code> · compiled ${day(b.compiled)}${b.stale ? " · <strong>out of date</strong>: the project changed since" : ""} · refresh with <code>/project bundle</code></div>` +
      `<div style="font-size:13px;margin-bottom:6px">Sent to NotebookLM: ${b.sent && b.sent.length ? b.sent.map(x => `<strong>${esc(x.notebook)}</strong> <span class="muted">${day(x.added)}</span>`).join(", ") : `<span class="muted">not yet</span>`}` +
      ` · <a class="btn sm" href="/projects/bundle?slug=${encodeURIComponent(p.slug)}" target="_blank">Open full bundle.md ↗</a></div><details><summary style="font-size:13px">Preview</summary><pre class="box">${esc(b.preview)}</pre></details>`
    : `<div class="muted">No <code>bundle.md</code> yet. <code>/project bundle</code> in SOPHIE compiles skills, progress and results for NotebookLM.</div>`;
  const nlm = nbs.map(n => `<div style="margin-top:8px"><strong>${esc(n.title || "(untitled)")}</strong> <span class="muted"><code>${esc(n.id)}</code> · linked ${day(n.linked)}</span></div>`).join("") +
    (files.length ? `<div class="table-wrap" style="margin-top:10px"><table><thead><tr><th>file</th><th>kind</th><th>size</th></tr></thead><tbody>` + files.map(f =>
      `<tr><td><a class="link" href="${fileUrl(f)}" target="_blank">${esc(f.path.split("/").pop())}</a></td><td>${esc(f.kind)}</td><td>${(f.bytes / 1024).toFixed(1)} KB</td></tr>`).join("") + `</tbody></table></div>` : "");
  return fold(`NotebookLM: research bundle, ${nbs.length} notebook(s), ${files.length} file(s)`, bundle + nlm);
}
// The project's audio, if it has any (a research result read aloud: `projects/<slug>/notebooklm/audio/*.mp3`): one big
// button per file, named by the language suffix of its file name, so a click plays it. Nothing for a project without audio.
const AUDIO_LANG = {en: "English", zh: "中文", cn: "中文", ja: "日本語", ko: "한국어", yue: "粵語", es: "Español", fr: "Français", de: "Deutsch"};
function audioName(f) {
  const base = f.path.split("/").pop().replace(/\.[a-z0-9]+$/i, ""), m = base.match(/[_-]([a-z]{2,3})$/i), code = m ? m[1].toLowerCase() : "";
  return {lang: AUDIO_LANG[code] || code.toUpperCase() || "Audio", name: f.path.split("/").pop()};
}
function audioPart({p}) {
  const files = (p.notebooklm_files || []).filter(f => f.kind === "audio");
  if (!files.length) return "";
  const url = f => `/projects/file?slug=${encodeURIComponent(p.slug)}&path=${encodeURIComponent(f.path)}`;
  return `<div class="card"><div class="label">Listen to the summary</div><div class="audio-row">` + files.map(f => { const a = audioName(f);
    return `<a class="audio-btn" href="${url(f)}" target="_blank" rel="noopener" title="Play ${esc(a.name)} in a new tab">` +
      `<span class="play">▶</span><span class="t"><strong>${esc(a.lang)}</strong><span>${esc(a.name)} · ${(f.bytes / 1048576).toFixed(1)} MB</span></span></a>`; }).join("") +
    `</div></div>`;
}
const PARTS = [
  {id: "head", html: headPart, after: goTo},
  {id: "audio", html: audioPart},  // right under the headline: a click to hear the result, before the long sections
  {id: "sections", html: ({p}) => p.sections.map(s => `<div data-section="${esc(s.id)}">${sectionHtml(s)}</div>`).join("")},
  {id: "forward", html: ({p}) => p.monitors.length ? `<div class="card"><div class="label">Followed forward</div><div id="forward" class="muted">Loading…</div></div>` : "", after: drawForward},
  {id: "conclusions", html: conclusionsPart, after: drawConclusions},
  {id: "wiki", html: wikiPart},
  {id: "studies", html: studiesPart},
  {id: "runs", html: runsPart},
  {id: "progress", html: progressPart},
  {id: "conversations", html: threadsPart, after: ({p}, box) => box.querySelectorAll("a.conv").forEach(a => a.onclick = e => { e.preventDefault(); showConversation(p.slug, a.dataset.id); })},
  {id: "notebooklm", html: notebooklmPart},
  {id: "details", after: ({p}) => { document.getElementById("delBtn").onclick = () => confirmDelete(p.slug); }, html: ({p}) => fold("Project details", `<div class="muted" style="margin-bottom:4px">Name <code>${esc(p.slug)}</code> · folder <code>${esc(p.folder || "?")}</code> · created ${esc(p.created.slice(0, 10))}</div>` + `<div class="muted">Read at the start of every session: ${codes(p.skills, "none yet")}</div><div class="muted" style="margin-top:4px">This project's own: ${codes(p.project_skills, "none")}</div><button class="btn danger sm" id="delBtn" style="margin-top:12px" title="See what would be deleted, then confirm">Delete project…</button>`)},
];
async function show(slug) {
  const here = () => new URLSearchParams(location.search).get("slug") === slug;  // still this project once an answer arrives?
  const p = await fetch(`/api/project?slug=${encodeURIComponent(slug)}`).then(r => r.json());
  if (!here()) return;
  const el = document.getElementById("detail");
  if (p.error) { el.innerHTML = `<div class="card err">${esc(p.error)}</div>`; return; }
  drawParts(el, PARTS, {p, here});
}
async function showConversation(slug, id) {  // a read-only transcript (core/transcript.py)
  const box = document.getElementById("convView");
  box.innerHTML = `<div class="muted" style="margin-top:10px">Loading…</div>`;
  const c = await fetch(`/api/thread?slug=${encodeURIComponent(slug)}&id=${encodeURIComponent(id)}`).then(r => r.json());
  if (c.error) { box.innerHTML = `<div class="err">${esc(c.error)}</div>`; return; }
  const bubble = (who, color, body) => `<div class="bubble" style="border-left-color:${color}"><div class="who">${who}</div>${body}</div>`;
  const rows = (c.events || []).map(e => {
    if (e.kind === "user") return bubble("you", "var(--accent)", `<div style="font-size:13px;line-height:1.55">${md(e.text)}</div>`);
    if (e.kind === "command") return bubble("you ran a command", "#a78bfa", `<code>${esc(e.text)}</code>` +
      (e.output ? `<details><summary class="muted" style="cursor:pointer;font-size:12px">output</summary><pre style="white-space:pre-wrap;font-size:12px;margin:6px 0 0">${esc(e.output)}</pre></details>` : ""));
    if (e.kind === "tool") return `<details style="margin:2px 0 2px 18px"><summary class="muted" style="cursor:pointer;font-size:12px">↳ ${esc(e.name)} result</summary><pre style="white-space:pre-wrap;font-size:12px">${esc(e.text)}</pre></details>`;
    return bubble("SOPHIE", "var(--green)",
      (e.thinking ? `<details><summary class="muted" style="cursor:pointer;font-size:12px">thinking</summary><div class="muted" style="font-size:12px;white-space:pre-wrap">${esc(e.thinking)}</div></details>` : "") +
      (e.text ? `<div style="font-size:13px;line-height:1.55">${md(e.text)}</div>` : "") +
      (e.tools || []).map(t => `<div class="muted" style="font-size:12px;font-family:ui-monospace,monospace">● ${esc(t.name)}(${esc(t.args)})</div>`).join(""));
  }).join("");
  box.innerHTML = `<div style="margin-top:12px"><div class="head"><strong>${esc(c.title || c.id)}</strong>` +
    `<span class="muted">${esc(c.id)} · ${(c.events || []).length} entries</span><span class="end"><button class="btn ghost sm" id="convClose" title="Close this conversation">✕ Close</button></span></div>` +
    (rows || `<div class="muted">Nothing recorded in this conversation.</div>`) + `</div>`;
  document.getElementById("convClose").onclick = () => { box.innerHTML = ""; };
  box.scrollIntoView({behavior: "smooth", block: "start"});
}
async function confirmDelete(slug) {  // what goes, typed confirmation, then the server deletes (projects/purge.py)
  const pl = await fetch(`/api/project/delete-plan?slug=${encodeURIComponent(slug)}`).then(r => r.json());
  const el = document.getElementById("detail");
  el.scrollTop = 0;  // the button is at the bottom of the page, the question at its top
  if (pl.error) { el.insertAdjacentHTML("afterbegin", `<div class="card err">${esc(pl.error)}</div>`); return; }
  const li = (n, what) => n ? `<li>${what}</li>` : "";
  const nbs = pl.notebooks || [];
  el.insertAdjacentHTML("afterbegin", `<div class="card danger" id="delCard">` +
    `<div class="label" style="color:var(--red)">Delete ${esc(pl.name)} for good</div><ul style="font-size:13px;line-height:1.6;margin:6px 0">` +
    li(1, `the project folder: ${pl.files} files, ${(pl.bytes / 1024).toFixed(1)} KB (progress, skills, bundle, NotebookLM files) <code>${esc(pl.folder)}</code>`) +
    li(pl.runs_deleted.length, `${pl.runs_deleted.length} backtest run(s) only this project uses, with their equity, trades and tearsheets`) +
    li(pl.runs_untagged.length, `${pl.runs_untagged.length} run(s) other projects also use are <strong>kept</strong>, only untagged`) +
    li(pl.threads.length, `${pl.threads.length} conversation(s) with their titles`) +
    li(pl.trash_copies.length, `${pl.trash_copies.length} earlier copy/copies in projects/.trash`) + `</ul>` +
    (nbs.length ? `<label style="display:block;font-size:13px;margin:8px 0;cursor:pointer"><input type="checkbox" id="delNlm" checked> also delete the linked NotebookLM notebook(s) in your Google account, with their sources and generated content: ` +
      nbs.map(n => `<strong>${esc(n.title || n.id)}</strong>`).join(", ") + ` <span class="muted">(cannot be undone)</span></label>` : "") +
    `<div class="row"><input id="delConfirm" class="input" placeholder="type ${esc(slug)} to confirm" style="min-width:260px">` +
    `<button class="btn danger solid" id="delGo" disabled>Delete for good</button><button class="btn ghost" id="delCancel">Cancel</button>` +
    `<span id="delStatus" class="muted"></span></div></div>`);
  const input = document.getElementById("delConfirm"), go = document.getElementById("delGo");
  input.focus();
  input.oninput = () => { go.disabled = input.value.trim() !== slug; };
  document.getElementById("delCancel").onclick = () => document.getElementById("delCard").remove();
  go.onclick = async () => {
    go.disabled = true; go.classList.add("busy"); document.getElementById("delStatus").textContent = "deleting…";
    const nlm = document.getElementById("delNlm");
    const res = await fetch("/api/project/delete", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({slug, confirm: input.value.trim(), notebooklm: !!(nlm && nlm.checked)})}).then(r => r.json());
    if (res.error) { document.getElementById("delStatus").textContent = res.error; go.disabled = false; go.classList.remove("busy"); return; }
    history.replaceState(null, "", "/projects");
    el.innerHTML = `<div class="card">${esc(res.summary)}.` + ((res.errors || []).length ? `<div class="err" style="margin-top:6px">${res.errors.map(esc).join("<br>")}</div>` : "") + `</div>`;
    await load(true);
  };
}
load();
</script>
</body>
</html>
"""
