"""The viewer's Jobs tab: the board of the scheduled jobs, each job's history and log, and the event log (sophie_code/jobs).
Read-only: jobs are changed through SOPHIE, `/jobs` or `sophie jobs`. Shown once there is a jobs.json."""

from __future__ import annotations

from pathlib import Path


def wanted(home: Path | None) -> bool:
    from sophie_code.jobs import spec

    return home is not None and spec.path_of(home).is_file()


def api(route: str, qs: dict, home, store) -> tuple[int, object]:
    from sophie_code.jobs import report

    name = qs.get("name", [""])[0]
    if route == "/api/jobs":
        return 200, {**report.board(home), "events": report.events(home, limit=100)}
    if route == "/api/jobs/one" and name:
        return 200, {"history": report.history(home, name, 60), "events": report.events(home, name), "log": report.log(home, name, 200)}
    return 404, {"error": "unknown jobs route"}


BODY = r"""<div class="layout">
  <aside><div class="label">Jobs</div><div id="list" class="muted">Loading…</div></aside>
  <main id="detail" class="wraps"><div class="card muted">Loading the jobs…</div></main>
</div>
<script>
__COMMON_JS__
let DATA = {jobs: [], events: []};
const LOOK = {ok: "ok", failed: "breach", missed: "breach", running: "watch", waiting: "watch", stopped: "off", skipped: "off", held: "off"};
const state = r => `<span class="st ${r.late && r.status !== "ok" ? "breach" : LOOK[r.status] || "waiting"}"><i></i>${esc(r.status || "not run yet")}${r.late ? (r.status === "ok" ? ", was late" : ", late") : ""}</span>`;
const EVENTS = [{name: "When", html: e => esc(e.at)}, {name: "Job", html: e => esc(e.job)}, {name: "What", html: e => esc(e.kind)}, {name: "Detail", html: e => esc(e.text)}, {name: "Who", html: e => esc(e.who)}];
const BOARD = [
  {name: "Job", html: r => `<a href="#" class="link pick" data-name="${esc(r.name)}">${esc(r.name)}</a><div class="muted">${esc(r.about)}</div>`},
  {name: "State", html: r => state(r) + (r.hold ? ' <span class="muted">on hold</span>' : "") + (r.reason ? `<div class="muted">${esc(r.reason)}</div>` : "")},
  {name: "For", html: r => esc(r.asof || "–")},
  {name: "Ended", html: r => esc(r.ended || "–")},
  {name: "Took", html: r => esc(r.took || "–")},
  {name: "Next run", html: r => esc(r.next || "–")},
  {name: "Schedule", html: r => esc(r.when) + (r.due_by ? `<div class="muted">deadline ${esc(r.due_by)}</div>` : "")},
];
const HISTORY = [
  {name: "For", html: h => esc(h.asof)}, {name: "Due", html: h => esc(h.due)}, {name: "How", html: h => esc(h.how)}, {name: "Result", html: state},
  {name: "Tries", num: true, html: h => esc(h.tries)}, {name: "Ended", html: h => esc(h.ended)}, {name: "Took", html: h => esc(h.took)}, {name: "Note", html: h => esc(h.reason)},
];
const warning = () => DATA.error ? `<div class="card err">jobs.json cannot be used: ${esc(DATA.error)}</div>` : DATA.desk ? "" : `<div class="card err">Nothing starts now: no SOPHIE runs the desk.</div>`;
function drawList(name) {
  const el = document.getElementById("list");
  el.innerHTML = `<button class="item${name ? "" : " active"}" data-name=""><span class="t">All jobs</span><span class="m">${DATA.jobs.length}</span></button>` +
    DATA.jobs.map(r => `<button class="item${r.name === name ? " active" : ""}" data-name="${esc(r.name)}"><span class="t">${esc(r.name)}</span><span class="m">${state(r)}</span></button>`).join("");
  el.querySelectorAll(".item").forEach(b => b.onclick = () => show(b.dataset.name));
}
function board() {
  const n = (...s) => DATA.jobs.filter(r => s.includes(r.status)).length, late = DATA.jobs.filter(r => r.late && r.status !== "ok").length;
  return warning() + `<div class="card"><strong style="font-size:17px">Scheduled jobs</strong>` +
    kpis([["done", n("ok")], ["running", n("running")], ["waiting", n("waiting")], ["failed or missed", n("failed", "missed")], ["late", late]]) + `</div>` +
    `<div class="card">` + (DATA.jobs.length ? tableHtml(BOARD, DATA.jobs) : `<div class="muted">No jobs yet. Ask SOPHIE to schedule one.</div>`) + `</div>` +
    `<div class="card"><div class="label">What happened, newest first</div>${tableHtml(EVENTS, DATA.events)}</div>`;
}
async function show(name) {
  const r = DATA.jobs.find(x => x.name === name), el = document.getElementById("detail");
  history.replaceState(null, "", "/jobs" + (r ? "?name=" + encodeURIComponent(name) : ""));
  drawList(r ? name : "");
  if (!r) { el.innerHTML = board(); el.querySelectorAll(".pick").forEach(a => a.onclick = e => { e.preventDefault(); show(a.dataset.name); }); return; }
  const d = await fetch("/api/jobs/one?name=" + encodeURIComponent(name)).then(x => x.json());
  el.innerHTML = warning() + `<div class="card"><div class="head"><strong style="font-size:17px">${esc(r.name)}</strong><span class="end">${state(r)}</span></div><div class="muted">${esc(r.about)}</div>` +
    `<div style="margin-top:12px;line-height:1.8"><div><span class="muted">Schedule:</span> ${esc(r.when)}</div>` + (r.next ? `<div><span class="muted">Next run:</span> ${esc(r.next)}, for ${esc(r.next_day)}</div>` : "") +
    (r.due_by ? `<div><span class="muted">Deadline:</span> ${esc(r.due_by)}</div>` : "") + `<div><span class="muted">Runs:</span> <code>${esc(r.command)}</code> in <code>${esc(r.cwd)}</code></div></div></div>` +
    `<div class="card"><div class="label">Runs</div>${tableHtml(HISTORY, d.history)}</div>` +
    `<div class="card"><div class="label">Newest log</div><pre style="white-space:pre-wrap;max-height:420px;overflow:auto">${esc(d.log)}</pre></div>` +
    `<div class="card"><div class="label">What happened, newest first</div>${tableHtml(EVENTS, d.events)}</div>`;
}
const load = () => fetch("/api/jobs").then(x => x.json()).then(d => { DATA = d; return show(new URLSearchParams(location.search).get("name") || ""); })
  .catch(e => { document.getElementById("detail").innerHTML = `<div class="card err">${esc(e.message)}</div>`; });
load();
setInterval(load, 30000);
</script>
"""


def tab():
    from sophie_code.extensions.viewer import ViewerTab

    return ViewerTab(name="Jobs", path="/jobs", body=lambda: BODY, api_prefix="/api/jobs", api=api, shared_header=True)
