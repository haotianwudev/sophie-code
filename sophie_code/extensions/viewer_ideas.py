"""The viewer's Ideas tab: the research ideas register (projects/ideas.py), filtered by status and area. Read-only: rows are
written by SOPHIE's idea_save tool or by hand in the wiki page, which the "page" link opens."""

BODY = r"""<div class="layout">
  <aside><div id="ideaFilters" class="muted">Loading…</div></aside>
  <main id="ideas"><div class="card muted">Loading…</div></main>
</div>
<script>
__COMMON_JS__
let DATA = {ideas: [], statuses: []}, PICK = {status: "open", area: ""};
const IDEA_COLUMNS = [
  {name: "No.", num: true, html: r => esc(r.no)},
  {name: "Idea or question", html: r => esc(r.idea)},
  {name: "Area", html: r => esc(r.area)},
  {name: "From", html: r => esc(r.source)},
  {name: "Added", html: r => esc(r.added)},
  {name: "Status", html: r => statusBadge(r.status)},
  {name: "Next, or why not", html: r => esc(r.next)},
];
function filters() {
  const count = f => DATA.ideas.filter(f).length;
  const btn = (key, value, label, n) => `<button class="item${PICK[key] === value ? " active" : ""}" data-key="${key}" data-value="${esc(value)}"><span class="t">${esc(label)}</span><span class="m">${n}</span></button>`;
  const areas = [...new Set(DATA.ideas.map(r => r.area).filter(Boolean))].sort();
  document.getElementById("ideaFilters").innerHTML = `<div class="label">Status</div>` + btn("status", "", "All", DATA.ideas.length) +
    DATA.statuses.map(s => btn("status", s, s[0].toUpperCase() + s.slice(1), count(r => r.status === s))).join("") +
    `<div class="label">Area</div>` + btn("area", "", "All areas", DATA.ideas.length) + areas.map(a => btn("area", a, a, count(r => r.area === a))).join("");
  document.querySelectorAll("#ideaFilters .item").forEach(b => b.onclick = () => { PICK[b.dataset.key] = b.dataset.value; draw(); });
}
function draw() {
  filters();
  const rows = DATA.ideas.filter(r => (!PICK.status || r.status === PICK.status) && (!PICK.area || r.area === PICK.area));
  const page = `<a class="link" href="/?page=${encodeURIComponent(DATA.page)}">the wiki page</a>`;
  document.getElementById("ideas").innerHTML = !DATA.has_wiki ? `<div class="card muted">No wiki: set SOPHIE_WIKI_DIR. The register is a page of the user's wiki.</div>` :
    `<div class="card"><div class="label">Ideas and questions (${rows.length} of ${DATA.ideas.length})</div>` +
    `<div class="muted" style="margin-bottom:8px">Written by SOPHIE's idea_save, or by hand in ${page}. An idea becomes a project when work starts.</div>` +
    (rows.length ? tableHtml(IDEA_COLUMNS, rows) : `<div class="muted">None here.</div>`) + `</div>`;
}
fetch("/api/ideas").then(r => r.json()).then(d => { DATA = d; draw(); })
  .catch(e => { document.getElementById("ideas").innerHTML = `<div class="card err">${esc(e.message)}</div>`; });
</script>"""
