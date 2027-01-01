"""The viewer's Jobs tab: the board of the scheduled jobs, each job's history and log, and the event log. The desk is its own
service (sophie-pipeline's jobdesk); this tab shows what its API says (sophie_code/jobs/client.py) and passes on the actions of
its buttons (`action`, a POST the viewer checks first: JSON, same origin). Shown once there is a jobs.json."""

from __future__ import annotations

from pathlib import Path

ROUTES = ("/api/jobs", "/api/jobs/one", "/api/jobs/run", "/api/jobs/day")


def wanted(home: Path | None) -> bool:
    return home is not None and (Path(home) / "jobs" / "jobs.json").is_file()


def api(route: str, qs: dict, home, store) -> tuple[int, object]:
    from sophie_code.jobs import client

    if route not in ROUTES:
        return 404, {"error": "unknown jobs route"}
    try:
        return 200, client.get(route, **{k: v[0] for k, v in qs.items() if v})
    except client.DeskRefused as exc:
        return 400, {"error": str(exc)}
    except client.DeskDown as exc:
        return 503, {"error": str(exc), "down": True}


def action(body: dict) -> tuple[int, object]:
    """A button of the tab: run (with the chain after it), stop, hold or release one job, said to be the user's."""
    from sophie_code.jobs import client

    if body.get("action") not in ("run", "stop", "hold", "release"):
        return 400, {"error": "the buttons run, stop, hold or release a job"}
    try:
        return 200, client.post("/api/jobs/action", {**{k: str(body.get(k) or "") for k in ("name", "action", "day")}, "who": "user (dashboard)"})
    except client.DeskRefused as exc:
        return 400, {"error": str(exc)}
    except client.DeskDown as exc:
        return 503, {"error": str(exc)}


BODY = r"""<style>
  .grid th.day, .grid td.day { text-align: center; padding-left: 3px; padding-right: 3px; }
  .grid th.day small { display: block; font-weight: 500; opacity: .7; }
  .cell { display: inline-flex; width: 22px; height: 22px; border-radius: 6px; align-items: center; justify-content: center; font-size: 12px; font-weight: 700; cursor: pointer;
    color: var(--muted); border: 1px solid var(--border-strong); background: none; padding: 0; }
  .cell.ok { color: var(--green); border-color: var(--green); } .cell.watch { color: var(--amber); border-color: var(--amber); }
  .cell.breach { color: #fff; background: var(--red); border-color: var(--red); }
  .cell.was { border-style: dashed; } .none { color: var(--muted); opacity: .5; }
  .legend { display: flex; gap: 16px; flex-wrap: wrap; margin-top: 12px; font-size: 12px; color: var(--muted); align-items: center; }
  .legend .cell { cursor: default; margin-right: 6px; }
  .needs { border-left: 3px solid var(--red); font-size: 13px; }
  .needs div + div { margin-top: 8px; }
  .log { white-space: pre-wrap; max-height: 420px; overflow: auto; }
  .cell.planned { border-style: dotted; color: var(--muted); font-weight: 500; }
  .grid th.day.future { font-style: italic; opacity: .75; }
  .bar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-top: 12px; }
  .bar .input { height: 32px; width: 150px; }
  .said { border-left: 3px solid var(--accent); font-size: 13px; }
  .said.err { border-left-color: var(--red); }
  .runhead { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
</style>
<div class="layout">
  <aside><div class="label">Jobs</div><div id="list" class="muted">Loading…</div></aside>
  <main class="wraps"><div id="said"></div><div id="runpanel"></div><div id="detail"><div class="card muted">Loading the jobs…</div></div></main>
</div>
<script>
__COMMON_JS__
let DATA = {jobs: [], events: [], days: [], planned: [], cells: {}, upcoming: []}, LAST = "", DAY = "";
const LOOK = {ok: "ok", failed: "breach", missed: "breach", running: "watch", waiting: "watch", stopped: "off", skipped: "off", held: "off", planned: "planned"};
const SIGN = {ok: "✓", failed: "✗", missed: "✗", running: "▶", waiting: "…", stopped: "■", skipped: "–", held: "‖", planned: "○"};
const today = () => new Date().toLocaleDateString("en-CA");   // YYYY-MM-DD, this computer's day
// The buttons: each asks first, then goes to the desk (POST /api/jobs/action; the viewer checks it is JSON from this page).
async function act(name, action, day) {
  const what = {run: `Run ${name}${day ? " for " + day : ""}, and the jobs after it?`, stop: `Stop the run of ${name}?`,
                hold: `Hold ${name}? Its days are recorded but not run, and the jobs after it wait.`, release: `Release ${name}? It runs on its schedule again.`}[action];
  if (!confirm(what)) return;
  const res = await fetch("/api/jobs/action", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({name, action, day: day || ""})})
    .then(x => x.json()).catch(e => ({error: e.message}));
  document.getElementById("said").innerHTML = `<div class="card said${res.error ? " err" : ""}">${esc(res.error || res.said)}</div>`;
  setTimeout(() => load(true), 800);
}
async function showRun(id) {
  const el = document.getElementById("runpanel");
  const r = await fetch("/api/jobs/run?id=" + encodeURIComponent(id)).then(x => x.json());
  if (r.error) { el.innerHTML = `<div class="card err">${esc(r.error)}</div>`; return; }
  el.innerHTML = `<div class="card"><div class="runhead"><strong style="font-size:15px">${esc(r.job)} · run ${esc(r.id)}</strong>${state({status: r.result || "running"})}` +
    `<span class="muted">for ${esc(r.asof)} · try ${esc(r.attempt)} · started ${esc(r.started)}${r.ended ? " · ended " + esc(r.ended) : ""}</span>` +
    `<span class="end"></span><button class="btn sm" data-act="run" data-name="${esc(r.job)}" data-day="${esc(r.asof)}">Run again for ${esc(r.asof)}</button>` +
    (r.result ? "" : `<button class="btn sm danger" data-act="stop" data-name="${esc(r.job)}">Stop</button>`) +
    `<button class="btn sm ghost" data-close="1">Close</button></div>` +
    (r.detail ? `<div style="margin-top:6px">${esc(r.detail)}</div>` : "") +
    `<div class="muted" style="margin-top:6px;font-size:12px"><code>${esc(r.command)}</code> · log: <code>${esc(r.log_file)}</code></div>` +
    `<pre class="log" style="margin-top:8px">${esc(r.log)}</pre></div>`;
  const p = el.querySelector(".log"); p.scrollTop = p.scrollHeight;
  el.scrollIntoView({behavior: "smooth", block: "start"});
}
function clicks(e) {
  const b = e.target.closest("[data-act],[data-run],[data-close],[data-cell]");
  if (!b) return;
  e.preventDefault();
  if (b.dataset.close) { document.getElementById("runpanel").innerHTML = ""; return; }
  if (b.dataset.run) return showRun(b.dataset.run);
  if (b.dataset.cell) { const c = (DATA.cells[b.dataset.name] || {})[b.dataset.cell] || {};
    return c.run ? showRun(c.run) : showDay(b.dataset.cell); }
  const day = b.dataset.day || (b.dataset.pick && document.getElementById(b.dataset.pick).value) || "";
  act(b.dataset.name, b.dataset.act, day);
}
function showDay(d) { DAY = d; const i = document.getElementById("dayPick"); if (i) { i.value = d; drawDay(); i.scrollIntoView({behavior: "smooth", block: "center"}); } else show("", false); }
const late = r => r.late && (r.status === "running" || r.status === "waiting");
const trouble = r => r.status === "failed" || r.status === "missed" || late(r);
const look = r => late(r) ? "breach" : LOOK[r.status] || "waiting";
const word = r => (r.status || "not run yet") + (r.for ? ` ${r.for}` : "") + (late(r) ? ", late" : r.late ? ", was late" : "");
const state = r => `<span class="st ${look(r)}"><i></i>${esc(word(r))}</span>`;
const pick = (name, text) => `<a href="/jobs?name=${encodeURIComponent(name)}" class="link pick" data-name="${esc(name)}">${esc(text || name)}</a>`;
const box = (r, title, name, day) => `<button class="cell ${look(r)}${r.late && !late(r) ? " was" : ""}" title="${esc(title)}" aria-label="${esc(title)}"` +
  (name ? ` data-name="${esc(name)}" data-cell="${esc(day)}"` : "") + `>${SIGN[r.status] || "·"}</button>`;
const indent = r => r.depth ? `<span class="muted" style="padding-left:${(r.depth - 1) * 16}px">└ </span>` : "";
const record = r => r.of ? `${r.done} of ${r.of}` : "–";
const EVENTS = [{name: "When", html: e => esc(e.at)}, {name: "Job", html: e => esc(e.job)}, {name: "What", html: e => esc(e.kind)}, {name: "Detail", html: e => esc(e.text)}, {name: "Who", html: e => esc(e.who)}];
const HISTORY = [
  {name: "For", html: h => esc(h.asof)}, {name: "Due", html: h => esc(h.due)}, {name: "How", html: h => esc(h.how)}, {name: "Result", html: state},
  {name: "Tries", num: true, html: h => esc(h.tries)}, {name: "Ended", html: h => esc(h.ended)}, {name: "Took", html: h => esc(h.took)}, {name: "Note", html: h => esc(h.reason)},
  {name: "Log", html: h => h.run ? `<a href="#" class="link" data-run="${esc(h.run)}">run ${esc(h.run)}</a>` : '<span class="none">–</span>'},
];
const COMING = [
  {name: "When", html: u => esc(u.at)}, {name: "Job", html: u => pick(u.name)}, {name: "For", html: u => esc(u.day)},
  {name: "Then", html: u => u.then.length ? u.then.map(n => pick(n)).join(", ") : '<span class="none">–</span>'},
];
const dayHead = d => { const t = new Date(d + "T12:00"), fut = DATA.planned.includes(d);
  return `<th class="day${fut ? " future" : ""}" title="${esc(d)}${fut ? " (coming, from the schedule)" : ""}"><small>${t.toLocaleDateString("en-GB", {month: "short"})}</small>${t.getDate()}</th>`; };
const wide = () => { const narrow = window.innerWidth < 1100, past = DATA.days.filter(d => !DATA.planned.includes(d));
  return [...past.slice(narrow ? -5 : -10), ...DATA.planned.slice(0, narrow ? 3 : 7)]; };
function gridHtml() {
  const days = wide();
  return `<div class="table-wrap"><table class="grid"><thead><tr><th>Job</th>${days.map(dayHead).join("")}<th>Now</th><th>Next run</th><th>Done</th><th>Usually</th></tr></thead><tbody>` +
    DATA.jobs.map(r => `<tr><td>${indent(r)}${pick(r.name)}<div class="muted" style="padding-left:${r.depth * 16}px">${esc(r.about)}</div></td>` +
      days.map(d => { const c = (DATA.cells[r.name] || {})[d];
        const tip = c && (c.status === "planned" ? `${r.name}, ${d}: ${c.after ? "after the job before it" : "due " + c.at}` : `${r.name}, ${d}: ${word(c)}${c.tries > 1 ? `, ${c.tries} tries` : ""}${c.run ? " · click for its log" : ""}`);
        return `<td class="day">${c ? box(c, tip, r.name, d) : '<span class="none">·</span>'}</td>`; }).join("") +
      `<td>${state(r)}${r.hold ? ' <span class="muted">on hold</span>' : ""}</td><td>${r.next ? esc(r.next_near) : `<span class="muted">${esc(r.hold ? "on hold" : r.when)}</span>`}</td><td>${record(r)}</td><td>${esc(r.usual || "–")}</td></tr>`).join("") + `</tbody></table></div>`;
}
const legend = () => `<div class="legend">` + [["ok", "done"], ["failed", "failed or missed"], ["running", "running"], ["waiting", "waiting"], ["planned", "coming (schedule)"], ["held", "on hold"], ["skipped", "skipped"]]
  .map(([s, t]) => `<span>${box({status: s}, t)}${t}</span>`).join("") + `<span>${box({status: "ok", late: true}, "done late")}done late</span></div>`;
const PARTS = [
  {id: "warning", html: () => DATA.error ? `<div class="card err">jobs.json cannot be used: ${esc(DATA.error)}</div>` : DATA.desk ? "" : `<div class="card err">Nothing starts now: no SOPHIE runs the jobs. Open a SOPHIE window.</div>`},
  {id: "summary", html: () => { const n = s => DATA.jobs.filter(r => r.status === s).length;
    return `<div class="card"><strong style="font-size:17px">Scheduled jobs</strong>` + kpis([["need you", DATA.jobs.filter(trouble).length], ["running", n("running")], ["waiting", n("waiting")], ["done", n("ok")], ["next run", (DATA.upcoming[0] || {}).at]]) + `</div>`; }},
  {id: "needs you", html: () => { const bad = DATA.jobs.filter(trouble);
    return bad.length && `<div class="card needs"><div class="label">Needs you</div>` + bad.map(r => `<div>${state(r)} ${pick(r.name)} for ${esc(r.asof)}${r.reason ? `: ${esc(r.reason)}` : ""} ` +
      `<button class="btn sm" data-act="run" data-name="${esc(r.name)}" data-day="${esc(r.asof)}">Run again</button></div>`).join("") + `</div>`; }},
  {id: "day", html: () => `<div class="card"><div class="label">One day, every job</div><div class="bar">` +
      `<input type="date" id="dayPick" class="input" value="${esc(DAY || today())}"><button class="btn sm" id="dayGo">Show</button>` +
      `<span class="muted" style="font-size:12px">what happened that day, or what the schedule has then</span></div><div id="dayRows" style="margin-top:10px"></div></div>`,
    after: () => { document.getElementById("dayGo").onclick = () => { DAY = document.getElementById("dayPick").value; drawDay(); };
      document.getElementById("dayPick").onchange = () => { DAY = document.getElementById("dayPick").value; drawDay(); }; return drawDay(); }},
  {id: "days", html: () => `<div class="card"><div class="label">Every job, day by day</div>` + (DATA.jobs.length ? gridHtml() + legend() : `<div class="muted">No jobs yet. Ask SOPHIE to schedule one.</div>`) + `</div>`},
  {id: "coming up", html: () => DATA.upcoming.length && `<div class="card"><div class="label">Coming up in the next 7 days</div>${tableHtml(COMING, DATA.upcoming)}</div>`},
  {id: "events", html: () => `<div class="card"><div class="label">What happened, newest first</div>${tableHtml(EVENTS, DATA.events)}</div>`},
];
const DAYROWS = [
  {name: "Job", html: r => `${indent(r)}${pick(r.name)}`}, {name: "That day", html: r => r.status === "none" ? `<span class="muted">${esc(r.reason)}</span>` : state(r)},
  {name: "Tries", num: true, html: r => r.tries ? esc(r.tries) : ""}, {name: "Note", html: r => r.status === "none" ? "" : esc(r.reason)},
  {name: "Log", html: r => r.run ? `<a href="#" class="link" data-run="${esc(r.run)}">run ${esc(r.run)}</a>` : ""},
  {name: "", html: r => r.status === "none" ? "" : `<button class="btn sm" data-act="run" data-name="${esc(r.name)}" data-day="${esc(DAY || today())}">Run for this day</button>`},
];
async function drawDay() {
  const el = document.getElementById("dayRows"), d = DAY || document.getElementById("dayPick").value || today();
  if (!el) return;
  const got = await fetch("/api/jobs/day?day=" + encodeURIComponent(d)).then(x => x.json()).catch(e => ({error: e.message}));
  el.innerHTML = got.error ? `<div class="err">${esc(got.error)}</div>` : tableHtml(DAYROWS, got.jobs);
}
const timed = d => d.history.filter(h => h.status === "ok" && h.seconds != null).reverse();
const ONE = [
  PARTS[0],
  {id: "job", html: ({r}) => `<div class="card"><div class="head"><strong style="font-size:17px">${esc(r.name)}</strong><span class="end">${state(r)}</span></div><div class="muted">${esc(r.about)}</div>` +
    (r.reason ? `<div style="margin-top:8px">${esc(r.reason)}</div>` : "") + kpis([["next run", r.hold ? "on hold" : r.next_near || r.when], ["days done", record(r)], ["usually takes", r.usual || "–"], r.due_by && ["deadline", r.due_by]]) +
    `<div style="margin-top:12px;line-height:1.8;font-size:13px"><div><span class="muted">Schedule:</span> ${esc(r.when)}</div>` + (r.after.length ? `<div><span class="muted">Waits for:</span> ${r.after.map(n => pick(n)).join(", ")}</div>` : "") +
    (DATA.jobs.some(j => j.after.includes(r.name)) ? `<div><span class="muted">Waiting for it:</span> ${DATA.jobs.filter(j => j.after.includes(r.name)).map(j => pick(j.name)).join(", ")}</div>` : "") +
    `<div><span class="muted">Runs:</span> <code>${esc(r.command)}</code> in <code>${esc(r.cwd)}</code></div></div>` +
    `<div class="bar"><input type="date" id="runDay" class="input" value="${esc(r.asof || today())}">` +
    `<button class="btn sm primary" data-act="run" data-name="${esc(r.name)}" data-pick="runDay">Run for this day</button>` +
    (r.status === "running" ? `<button class="btn sm danger" data-act="stop" data-name="${esc(r.name)}">Stop</button>` : "") +
    (r.hold ? `<button class="btn sm" data-act="release" data-name="${esc(r.name)}">Release</button>` : `<button class="btn sm ghost" data-act="hold" data-name="${esc(r.name)}">Hold</button>`) +
    `</div></div>`},
  {id: "log", html: ({d}) => `<div class="card"><div class="label">Newest log</div><pre class="log">${esc(d.log)}</pre></div>`, after: (_, el) => { const p = el.querySelector(".log"); p.scrollTop = p.scrollHeight; }},
  {id: "run time", html: ({d}) => { const t = timed(d); return t.length > 2 && `<div class="card"><div class="label">Run time in minutes</div>${chartHtml({title: "Run time", unit: " min", dates: t.map(h => h.asof), series: [{name: "in the newest good run", values: t.map(h => +(h.seconds / 60).toFixed(2))}]})}</div>`; }},
  {id: "runs", html: ({d}) => `<div class="card"><div class="label">Runs</div>${tableHtml(HISTORY, d.history)}</div>`},
  {id: "events", html: ({d}) => `<div class="card"><div class="label">What happened, newest first</div>${tableHtml(EVENTS, d.events)}</div>`},
];
function drawList(name) {
  const el = document.getElementById("list");
  el.innerHTML = `<button class="item${name ? "" : " active"}" data-name=""><span class="t">All jobs</span><span class="m">${DATA.jobs.length}</span></button>` +
    DATA.jobs.map(r => `<button class="item${r.name === name ? " active" : ""}" data-name="${esc(r.name)}"><span class="t">${indent(r)}${esc(r.name)}</span><span class="m">${state(r)}</span></button>`).join("");
  el.querySelectorAll(".item").forEach(b => b.onclick = () => show(b.dataset.name));
}
async function show(name, keep) {   // keep: the same page with newer data, so it stays where it was scrolled
  const r = DATA.jobs.find(x => x.name === name), el = document.getElementById("detail");
  let d = r && await fetch("/api/jobs/one?name=" + encodeURIComponent(name)).then(x => x.json());
  if (d && !d.history) d = {history: [], events: [], log: d.error || ""};
  const text = JSON.stringify([name, DATA, d]), top = [el.scrollTop, window.scrollY];
  if (keep && text === LAST) return;
  LAST = text;
  history.replaceState(null, "", "/jobs" + (r ? "?name=" + encodeURIComponent(name) : ""));
  drawList(r ? name : "");
  drawParts(el, r ? ONE : PARTS, {r, d});
  el.querySelectorAll(".pick").forEach(a => a.onclick = e => { e.preventDefault(); show(a.dataset.name); });
  if (keep) { el.scrollTop = top[0]; window.scrollTo(0, top[1]); } else { el.scrollTop = 0; window.scrollTo(0, 0); }
}
const load = keep => fetch("/api/jobs").then(x => x.json()).then(d => { DATA = d.jobs ? d : {jobs: [], events: [], days: [], cells: {}, upcoming: [], desk: false, error: d.error, down: d.down}; return show(new URLSearchParams(location.search).get("name") || "", keep); })
  .catch(e => { if (!keep) document.getElementById("detail").innerHTML = `<div class="card err">${esc(e.message)}</div>`; });
document.querySelector("main").addEventListener("click", clicks);
load();
setInterval(() => load(true), 10000);
</script>
"""


def tab():
    from sophie_code.extensions.viewer import ViewerTab

    return ViewerTab(name="Jobs", path="/jobs", body=lambda: BODY, api_prefix="/api/jobs", api=api, shared_header=True)
