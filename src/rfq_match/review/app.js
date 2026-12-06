// rfq-match review screen. No build step: plain modules, one state object, render on change.
// Static build (GitHub Pages): decisions live in this browser. `rfq-match serve`: decisions go to SQLite.

const FIELDS = [
  ["description", "Description", "--f-desc"],
  ["part_number", "Part number", "--f-pn"],
  ["qty", "Quantity", "--f-qty"],
  ["uom", "Unit", "--f-uom"],
  ["need_date", "Need by", "--f-date"],
];
const COLOR = Object.fromEntries(FIELDS.map(([k, , c]) => [k, `var(${c})`]));
const RUN_LABEL = { claude: "Claude, recorded", rules: "Rules, no model" };
const MODEL_LABEL = { "claude-haiku-5-5": "Claude Haiku 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5", rules: "rules" };
const TYPE_LABEL = { pdf: "PDF form", scan: "Scanned PDF", sheet: "Spreadsheet", email: "Email" };

const S = {
  mode: "static", runNames: [], run: null, bundles: {}, docs: [], docById: {}, fixed: [],
  reviews: {}, reviewer: "", view: "review", docId: null, n: null, filter: "todo", editing: false, adding: false,
  split: null, caseCritical: false, help: false, scrollTo: false,
};
const SPLIT_LABEL = { fresh: "Fresh batch", test: "Test split", tune: "Tune split", all: "All" };

const $app = document.getElementById("app");
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const pct = (v, d = 1) => (v == null ? "n/a" : `${(v * 100).toFixed(d)}%`);
const store = {
  get(k, f) { try { const v = localStorage.getItem(k); return v == null ? f : JSON.parse(v); } catch { return f; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode: keep in memory */ } },
};

async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

async function boot() {
  let cfg;
  try { cfg = await getJSON("api/config"); } catch { cfg = await getJSON("data/config.json"); }
  S.mode = cfg.mode;
  S.runNames = cfg.runs;
  S.fixed = cfg.fixed || [];
  S.docs = await getJSON("data/docs.json");
  S.docById = Object.fromEntries(S.docs.map((d) => [d.id, d]));
  await Promise.all(S.runNames.map(async (n) => { S.bundles[n] = await getJSON(`data/run-${n}.json`); }));
  for (const b of Object.values(S.bundles)) b.byDoc = Object.fromEntries(b.docs.map((d) => [d.id, d]));
  S.reviewer = store.get("rfq-match:reviewer", S.mode === "static" ? "you" : "");
  await selectRun(store.get("rfq-match:run", S.runNames[0]));
  window.addEventListener("hashchange", route);
  document.addEventListener("keydown", onKey);
  $app.addEventListener("click", onClick);
  $app.addEventListener("change", onChange);
  route();
}

async function selectRun(name) {
  S.run = S.runNames.includes(name) ? name : S.runNames[0];
  store.set("rfq-match:run", S.run);
  if (S.mode === "server") {
    const rows = await getJSON("api/reviews");
    S.reviews = Object.fromEntries(rows.map((r) => [`${r.doc_id}#${r.line}`, r]));
  } else {
    S.reviews = store.get(`rfq-match:reviews:${S.run}`, {});
  }
}

function route() {
  const [view, docId, n] = location.hash.replace(/^#\/?/, "").split("/");
  S.view = ["accuracy", "bad-reads"].includes(view) ? view : "review";
  if (S.view === "review") {
    S.docId = S.docById[docId] ? docId : S.docId || firstDoc();
    const items = itemsOf(S.docId);
    S.n = items.some((it) => String(it.n) === n) ? Number(n) : (S.n && items.some((it) => it.n === S.n) ? S.n : firstOpen(S.docId));
  }
  S.editing = false;
  S.adding = false;
  render();
}

const B = () => S.bundles[S.run];
const bundleDoc = (id) => B().byDoc[id];
const keyOf = (docId, n) => `${docId}#${n}`;

// Lines a reviewer added (rows the run never extracted) are kept with the decisions, as action "add".
function addedItems(docId) {
  return Object.values(S.reviews).filter((r) => r.doc_id === docId && r.action === "add").sort((a, b) => a.line - b.line)
    .map((r) => ({
      n: r.line, added: true, src: [], cands: [], conf: null, decision: "review", flags: [], order: null, gold: null,
      f: Object.fromEntries(FIELDS.map(([k]) => [k, { v: null, r: [], ok: true }])),
      pick: { sku: null, why: `Added by ${r.reviewer}: the run did not extract this line.`, by: "review" },
    }));
}
const itemsOf = (docId) => [...bundleDoc(docId).items, ...addedItems(docId)];
const item = (docId, n) => itemsOf(docId).find((it) => it.n === n);

function stateOf(docId, it) {
  const r = S.reviews[keyOf(docId, it.n)];
  const st = { accept: "accepted", change: "changed", add: "added", no_match: "nomatch" };
  if (r) return { st: st[r.action] || "nomatch", sku: r.sku ?? null, r };
  return { st: it.decision === "auto" ? "auto" : "review", sku: it.pick.sku, r: null };
}

function fieldValues(docId, it) {
  const r = S.reviews[keyOf(docId, it.n)];
  const out = Object.fromEntries(FIELDS.map(([k]) => [k, it.f[k].v]));
  return r ? { ...out, ...r.edits } : out;
}

// What differs from the label, by the rule the accuracy report uses for an auto-accepted line: the item,
// the quantity and the unit are what reach the quote. null when the line has no label.
function labelDiff(it, sku, v) {
  if (!it.gold) return null;
  const g = it.gold;
  const out = [];
  if (!(g.expected.length ? g.expected.includes(sku) : sku == null)) out.push("item");
  if (v.qty !== g.qty) out.push("quantity");
  if (v.uom !== g.uom) out.push("unit");
  return out;
}

const todo = (docId) => itemsOf(docId).filter((it) => stateOf(docId, it).st === "review").length;
const firstDoc = () => (S.docs.find((d) => todo(d.id) > 0) || S.docs[0]).id;
function firstOpen(docId) {
  const items = itemsOf(docId);
  return (items.find((it) => stateOf(docId, it).st === "review") || items[0] || {}).n ?? null;
}

// ---------------------------------------------------------------------------------------------- render

function render() {
  const nav = [["review", "Review"], ["accuracy", "Accuracy"], ["bad-reads", "Bad reads"]]
    .map(([v, l]) => `<a href="#/${v}" ${S.view === v ? 'aria-current="page"' : ""}>${l}</a>`).join("");
  const seg = S.runNames.map((n) => `<button data-run="${esc(n)}" aria-pressed="${n === S.run}">${esc(RUN_LABEL[n] || n)}</button>`).join("");
  const top = `<header class="top">
    <a class="brand" href="#/review"><i><b></b><b></b><b></b></i>rfq-match</a>
    <nav class="tabs">${nav}</nav>
    <div class="seg" role="group" aria-label="Run">${seg}</div>
    <span class="spacer"></span>
    <span class="note">Sample data · Harbor Line Supply</span>
    <a class="gh" href="https://github.com/isaiahbjork/rfq-match">GitHub</a>
  </header>`;
  const body = S.view === "accuracy" ? renderAccuracy() : S.view === "bad-reads" ? renderBadReads() : renderReview();
  $app.innerHTML = top + body + (S.help ? renderHelp() : "");
  if (S.view === "review" && S.scrollTo) {
    S.scrollTo = false;
    document.querySelector(".docpane .sel")?.scrollIntoView({ block: "center", behavior: "smooth" });
    document.querySelector("tr.it.sel")?.scrollIntoView({ block: "nearest" });
  }
}

function renderReview() {
  const docs = S.filter === "todo" ? S.docs.filter((d) => todo(d.id) > 0 || d.id === S.docId) : S.docs;
  const open = S.docs.reduce((a, d) => a + todo(d.id), 0);
  const queue = docs.map((d) => {
    const t = todo(d.id);
    const w = bundleDoc(d.id).warnings?.length;
    return `<a class="q" href="#/review/${esc(d.id)}" ${d.id === S.docId ? 'aria-current="true"' : ""}>
      <div class="r1"><span class="id">${esc(d.id)}</span>${t ? `<span class="count todo">${t} to review</span>` : '<span class="count done">done</span>'}</div>
      <div class="cust">${esc(d.customer || d.file)}</div>
      <div class="meta"><span>${esc(d.form.replace("scan ", "scan, "))}</span><span>${itemsOf(d.id).length} lines${w ? ` · ${w} unread row${w > 1 ? "s" : ""}` : ""}</span></div></a>`;
  }).join("");
  return `<main class="review">
    <aside class="queue">
      <div class="filters">
        <button class="chipbtn" data-filter="todo" aria-pressed="${S.filter === "todo"}">To review · ${open}</button>
        <button class="chipbtn" data-filter="all" aria-pressed="${S.filter === "all"}">All ${S.docs.length}</button>
      </div>${queue}</aside>
    <section class="docpane">${renderDoc()}</section>
    <section class="lines">${renderLines()}</section>
  </main>`;
}

function renderDoc() {
  const d = S.docById[S.docId];
  const bd = bundleDoc(d.id);
  const legend = FIELDS.map(([, l, c]) => `<span style="--c:var(${c})">${l}</span>`).join("");
  const head = `<div class="dochead"><h2>${esc(d.customer || d.file)}</h2>
    <span class="kv">${esc(d.file)} · <b>${esc(d.form)}</b>${bd.rfq_no ? ` · RFQ <b>${esc(bd.rfq_no)}</b>` : ""}${d.split ? ` · ${esc(SPLIT_LABEL[d.split] || d.split).toLowerCase()}` : ""}</span>
    <span class="legend">${legend}</span></div>`;
  const refs = refMap(d.id);
  let body;
  if (d.kind === "pdf" || d.kind === "scan") body = d.pages.map((p) => renderPage(d, p, refs)).join("");
  else if (d.kind === "email") body = `<div class="paper">${renderMail(d, refs)}</div>`;
  else body = `<div class="paper">${renderGrid(d, refs)}</div>`;
  return head + `<div class="pages">${body}</div>`;
}

// word "line:index" -> {field, n}
function refMap(docId) {
  const m = new Map();
  for (const it of bundleDoc(docId).items) {
    for (const [k] of FIELDS) for (const [l, w] of it.f[k].r) if (!m.has(`${l}:${w}`)) m.set(`${l}:${w}`, { k, n: it.n });
  }
  return m;
}

function wordClass(hit) {
  if (!hit) return "";
  return hit.n === S.n ? "sel" : S.n != null ? "dimmed" : "";
}

function renderPage(d, p, refs) {
  const lines = d.lines.filter((l) => l.p === p.n);
  let rects = "";
  const it = S.n != null ? item(d.id, S.n) : null;
  if (it && it.src.length) {
    const src = lines.filter((l) => it.src.includes(l.id));
    if (src.length) {
      const y0 = Math.min(...src.flatMap((l) => l.w.map((w) => w[2]))) - 3;
      const y1 = Math.max(...src.flatMap((l) => l.w.map((w) => w[4]))) + 3;
      rects += `<rect class="row-band" x="0" y="${y0}" width="${p.w}" height="${y1 - y0}"/>`;
    }
  }
  for (const l of lines) {
    // one rectangle per field per line: the union of that field's words on the line
    const groups = new Map();
    l.w.forEach((w, i) => {
      const hit = refs.get(`${l.id}:${i}`);
      if (!hit) return;
      const g = groups.get(`${hit.n}:${hit.k}`) || { hit, x0: 1e9, y0: 1e9, x1: -1, y1: -1 };
      g.x0 = Math.min(g.x0, w[1]); g.y0 = Math.min(g.y0, w[2]); g.x1 = Math.max(g.x1, w[3]); g.y1 = Math.max(g.y1, w[4]);
      groups.set(`${hit.n}:${hit.k}`, g);
    });
    for (const g of groups.values()) {
      rects += `<rect class="box ${wordClass(g.hit)}" data-n="${g.hit.n}" style="--c:${COLOR[g.hit.k]}" x="${g.x0 - 1.5}" y="${g.y0 - 1.5}" width="${g.x1 - g.x0 + 3}" height="${g.y1 - g.y0 + 3}" rx="1.5"/>`;
    }
  }
  return `<div class="page" style="aspect-ratio:${p.w}/${p.h}"><img src="${p.img}" alt="Page ${p.n} of ${esc(d.file)}" loading="lazy">
    <svg viewBox="0 0 ${p.w} ${p.h}" preserveAspectRatio="none" aria-hidden="true">${rects}</svg></div>`;
}

function renderMail(d, refs) {
  const rows = [];
  let y = 0;
  for (const l of d.lines) {
    const ly = l.w[0][2];
    while (y < ly) { rows.push('<span class="ln"></span>'); y++; }
    let s = "";
    let x = 0;
    l.w.forEach((w, i) => {
      s += " ".repeat(Math.max(0, w[1] - x));
      const hit = refs.get(`${l.id}:${i}`);
      s += hit ? `<span class="w hit ${wordClass(hit)}" data-n="${hit.n}" style="--c:${COLOR[hit.k]}">${esc(w[0])}</span>` : esc(w[0]);
      x = w[3];
    });
    rows.push(`<span class="ln${l.q ? " quoted" : ""}">${s}</span>`);
    y = ly + 1;
  }
  return `<div class="mail">${rows.join("")}</div>`;
}

function renderGrid(d, refs) {
  const p = d.pages[0];
  const cells = new Map();
  for (const l of d.lines) l.w.forEach((w, i) => cells.set(`${w[2]}:${w[1]}`, { text: w[0], hit: refs.get(`${l.id}:${i}`) }));
  const cols = Array.from({ length: p.w }, (_, c) => `<th>${String.fromCharCode(65 + c)}</th>`).join("");
  let rows = "";
  for (let r = 0; r < p.h; r++) {
    let tds = `<td class="rn">${r + 1}</td>`;
    for (let c = 0; c < p.w; c++) {
      const cell = cells.get(`${r}:${c}`);
      if (cell && cell.hit) tds += `<td><span class="w hit ${wordClass(cell.hit)}" data-n="${cell.hit.n}" style="--c:${COLOR[cell.hit.k]}">${esc(cell.text)}</span></td>`;
      else tds += `<td>${esc(cell?.text ?? "")}</td>`;
    }
    rows += `<tr>${tds}</tr>`;
  }
  return `<table class="grid"><thead><tr><th></th>${cols}</tr></thead><tbody>${rows}</tbody></table>`;
}

function renderLines() {
  const d = S.docById[S.docId];
  const bd = bundleDoc(d.id);
  const items = itemsOf(d.id);
  const counts = { auto: 0, review: 0, done: 0 };
  for (const it of items) {
    const st = stateOf(d.id, it).st;
    counts[st === "auto" ? "auto" : st === "review" ? "review" : "done"]++;
  }
  const exp = S.mode === "server"
    ? `<a class="btn" href="api/export.csv">CSV</a><a class="btn" href="api/export.json">ERP JSON</a>`
    : `<button class="btn" data-export="csv">CSV</button><button class="btn" data-export="erp">ERP JSON</button>`;
  const who = `<label class="who">Reviewer <input data-reviewer value="${esc(S.reviewer)}" placeholder="your name"></label>`;
  let rows = "";
  for (const it of items) {
    const { st, sku } = stateOf(d.id, it);
    const v = fieldValues(d.id, it);
    const diff = labelDiff(it, sku, v);
    const chip = { auto: "auto", review: "review", accepted: "accepted", changed: "changed", added: "added", nomatch: "no match" }[st];
    const mark = diff == null ? "" : `<span class="lab ${diff.length ? "no" : "ok"}" title="${diff.length ? `differs from the label: ${diff.join(", ")}` : "matches the label: item, quantity and unit"}">${diff.length ? "✗" : "✓"}</span>`;
    rows += `<tr class="it ${it.n === S.n ? "sel" : ""}" data-n="${it.n}">
      <td class="n">${it.n}</td><td class="qt">${esc(v.qty)} ${esc(v.uom || "")}</td>
      <td class="d">${v.part_number ? `<span class="pn">${esc(v.part_number)}</span>` : ""}${esc(v.description)}</td>
      <td class="s"><span class="st st-${st}">${chip}</span>${mark}</td></tr>`;
    if (it.n === S.n) rows += `<tr class="detail"><td colspan="4">${renderCard(d.id, it)}</td></tr>`;
  }
  if (S.adding) rows += `<tr class="detail"><td colspan="4">${renderAdd()}</td></tr>`;
  const missed = bd.missed?.length
    ? `<div class="missed">The label has ${bd.missed.length} line${bd.missed.length > 1 ? "s" : ""} this run did not extract: ${bd.missed.map((g) => esc(g.part_number || g.description)).join("; ")}</div>` : "";
  const warn = bd.warnings?.length
    ? `<div class="missed unread"><b>Rows that look like items, but no line was read from them</b>${bd.warnings.map((w) => `<div>${esc(w)}</div>`).join("")}</div>` : "";
  const add = S.adding ? "" : `<button class="btn" data-act="add">Add a missed line <kbd>+</kbd></button>`;
  return `<div class="bar"><span class="sum">${items.length} lines · ${counts.auto} auto-accepted · ${counts.review} to review${counts.done ? ` · ${counts.done} decided` : ""}</span>${who}${exp}</div>
    ${warn}${missed}<table class="items"><tbody>${rows}</tbody></table><div class="addbar">${add}</div>`;
}

function renderAdd() {
  const f = (k, l, c, ph) => `<dt style="--c:var(${c})">${l}</dt><dd><input data-add="${k}" placeholder="${ph}"></dd>`;
  const units = ["EA", "BX", "PK", "FT", "RL", "PR"].map((u) => `<option>${u}</option>`).join("");
  return `<div class="card addform"><h4>A line the run did not extract</h4><dl class="fields">
    ${f("description", "Description", "--f-desc", "as the customer wrote it")}${f("part_number", "Part number", "--f-pn", "optional")}
    ${f("qty", "Quantity", "--f-qty", "whole number")}<dt style="--c:var(--f-uom)">Unit</dt><dd><select data-add="uom">${units}</select></dd>
    ${f("need_date", "Need by", "--f-date", "YYYY-MM-DD, optional")}${f("sku", "SKU", "--f-pn", "optional; leave empty to source it")}</dl>
    <div class="actions"><button class="btn primary" data-act="add-save">Add line <kbd>↵</kbd></button><button class="btn" data-act="add-cancel">Cancel <kbd>esc</kbd></button></div></div>`;
}

function catTitle(sku) {
  const c = B().catalog[sku];
  return c ? { mfr: c[0], pn: c[1], desc: c[2], uom: c[3], pack: c[4] } : null;
}

function renderCard(docId, it) {
  const { st, sku, r } = stateOf(docId, it);
  const v = fieldValues(docId, it);
  const fields = FIELDS.map(([k, l, c]) => {
    const f = it.f[k];
    const val = v[k] ?? "";
    const input = k === "uom"
      ? `<select data-edit="${k}">${["EA", "BX", "PK", "FT", "RL", "PR"].map((u) => `<option ${u === val ? "selected" : ""}>${u}</option>`).join("")}</select>`
      : `<input data-edit="${k}" value="${esc(val)}">`;
    const warn = f.ok ? "" : '<span class="warn">not in the source text</span>';
    return `<dt style="--c:var(${c})">${l}</dt><dd>${S.editing ? input : `${esc(val) || '<span class="dim">none</span>'}${warn}`}</dd>`;
  }).join("");
  const by = MODEL_LABEL[it.pick.by] || it.pick.by;
  const cur = sku ? catTitle(sku) : null;
  const head = cur ? `<div class="sku">${esc(sku)} · ${esc(cur.mfr)} ${esc(cur.pn)}</div><div class="title">${esc(cur.desc)}</div>`
    : sku ? `<div class="sku">${esc(sku)}</div><div class="title">SKU entered by the reviewer</div>` : '<div class="title">No match</div>';
  const pick = `<div class="pick">
    ${head}
    <div class="why"><small>${esc(by)}</small>${esc(it.pick.why)}</div>
    ${r ? `<div class="why"><small>review</small>${({ accept: "accepted", change: "changed", no_match: "no match", add: "added" })[r.action] || esc(r.action)} by ${esc(r.reviewer)}</div>` : ""}
    ${it.order && sku === it.pick.sku && it.order.note ? `<div class="why"><small>order</small>${esc(it.order.note)}</div>` : ""}
  </div>`;
  const cal = B().run.calibration;
  const meter = it.conf != null && cal ? `<div class="meter">Confidence ${it.conf.toFixed(2)}
    <span class="track"><span class="fill ${it.conf < cal.threshold ? "low" : ""}" style="width:${it.conf * 100}%"></span><span class="tick" style="left:${cal.threshold * 100}%" title="auto-accept line ${cal.threshold}"></span></span>auto at ${cal.threshold.toFixed(2)}</div>` : "";
  const shown = it.flags.filter((f) => !f.startsWith("no match"));  // the pick block already says why
  const flags = st === "review" && shown.length ? `<ul class="flags">${shown.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : "";
  const cands = it.cands.map((c, i) => {
    const t = catTitle(c.sku);
    const sig = [c.pn ? '<span class="tag g">part no.</span>' : "", `<span class="tag">covers ${Math.round(c.cov * 100)}%</span>`,
      ...c.miss.map((m) => `<span class="tag b">lacks ${esc(m)}</span>`)].join("");
    return `<button class="cand ${c.sku === sku ? "chosen" : ""}" data-choose="${esc(c.sku)}"><span class="k">${i + 1}</span>
      <span class="t"><span class="mono">${esc(t.pn)}</span>${esc(t.desc)}</span><span class="sig">${sig}</span></button>`;
  }).join("");
  let label = "";
  if (it.gold) {
    const diff = labelDiff(it, sku, v);
    const g = it.gold;
    const exp = g.expected.length ? g.expected.map((s) => `${esc(s)} (${esc(catTitle(s)?.pn ?? "")})`).join(" or ") : "no match: not stocked";
    label = `<div class="label-row">Labeled answer: <b>${exp}</b>, ${esc(g.qty)} ${esc(g.uom)} · <span class="${diff.length ? "no" : "ok"}">${diff.length ? `this differs: ${diff.join(", ")}` : "item, quantity and unit are right"}</span></div>`;
  }
  const actions = S.editing
    ? `<button class="btn primary" data-act="save">Save fields <kbd>↵</kbd></button><button class="btn" data-act="cancel">Cancel <kbd>esc</kbd></button>`
    : `<button class="btn primary" data-act="accept" ${sku ? "" : "disabled"}>Accept <kbd>A</kbd></button>
       <button class="btn" data-act="nomatch">No match <kbd>N</kbd></button>
       <button class="btn" data-act="edit">Edit fields <kbd>E</kbd></button>
       ${r ? '<button class="btn" data-act="reset">Undo <kbd>U</kbd></button>' : ""}
       <button class="btn" data-act="help"><kbd>?</kbd></button>`;
  return `<div class="card"><dl class="fields">${fields}</dl>${pick}${meter}${flags}
    <div class="cands"><h4>Candidates · press 1–${it.cands.length} to choose</h4>${cands || '<span class="dim">none</span>'}</div>
    <div class="actions">${actions}</div>${label}</div>`;
}

function renderHelp() {
  const keys = [["J / K or ↓ / ↑", "next / previous line"], ["A", "accept the pick"], ["1–5", "choose a candidate"], ["N", "no match"],
    ["E", "edit fields (Enter saves)"], ["U", "undo the decision"], ["+", "add a line the run missed"], ["] / [", "next / previous RFQ"], ["?", "this help"]];
  return `<div class="overlay" data-act="help"><div class="sheet"><b>Keyboard</b><dl>${keys.map(([k, v]) => `<dt><kbd>${k}</kbd></dt><dd>${v}</dd>`).join("")}</dl></div></div>`;
}

// ---------------------------------------------------------------------------------------------- reports

const splits = () => ["fresh", "test"].filter((k) => B().report[k]);
const curSplit = () => (splits().includes(S.split) ? S.split : splits()[0]);
const ci = (r) => (r.auto_ci ? ` (95% interval ${pct(r.auto_ci[0])}–${pct(r.auto_ci[1])})` : "");
const LEDE = {
  fresh: "Forty RFQs generated from a new seed after the code, the prompts and the calibration were frozen, then run once. Nothing that reads, matches or decides was changed after seeing them. They come from the same generator as the first 80, so they test this code on unseen documents, not on new customers' wording.",
  test: "The first batch's test split. The confidence model never saw it, but some checks and two prompt rules were written while reading misses on all 80 documents, test split included, so these numbers lean optimistic. The fresh batch is the honest test.",
};

function renderAccuracy() {
  const runs = S.runNames.map((n) => ({ n, b: S.bundles[n] }));
  const cur = B();
  const split = curSplit();
  const rep = cur.report[split];
  const total = rep.rows.at(-1);
  const tiles = [
    [pct(total.top1), "Top-1 match", `right SKU, or "no match" when not stocked; ${total.lines} lines`],
    [pct(total.auto_share), "Auto-accepted", "went straight through, no person"],
    [`${total.auto_correct}/${total.auto}`, "Correct when auto-accepted", `item, quantity and unit${ci(total)}`],
    [pct(total.field_accuracy), "Field accuracy", "part no., description, qty, unit, date; scored strictly"],
  ].map(([v, l, s]) => `<div class="tile"><div class="v">${v}</div><div class="l">${l}</div><div class="s">${esc(s)}</div></div>`).join("");
  const chips = splits().map((k) => `<button class="chipbtn" data-split="${k}" aria-pressed="${k === split}">${SPLIT_LABEL[k]} · ${cur.report[k].rows.at(-1).documents} RFQs</button>`).join("");
  const other = runs.find((r) => r.n !== S.run);
  const hdr = `<tr><th>Documents</th><th>RFQs</th><th>Lines</th><th>Field accuracy</th><th>Top-1 match</th><th>Auto-accepted</th><th>Correct when auto</th></tr>`;
  const vs = (a, b, k) => (b ? `<span class="vs">${pct(b[k])}</span>` : "");
  const rows = rep.rows.map((r, i) => {
    const o = other?.b.report[split]?.rows[i];
    return `<tr class="${r.type === "all" ? "total" : ""}"><td>${esc(r.name)}</td><td>${r.documents}</td><td>${r.lines}</td>
      <td>${pct(r.field_accuracy)}${vs(r, o, "field_accuracy")}</td><td>${pct(r.top1)}${vs(r, o, "top1")}</td>
      <td>${pct(r.auto_share)}${vs(r, o, "auto_share")}</td><td>${pct(r.auto_precision)} <span class="vs">${r.auto_correct}/${r.auto}</span></td></tr>`;
  }).join("");
  const fh = `<tr><th>Documents</th><th>Part number</th><th>Description</th><th>Quantity</th><th>Unit</th><th>Need-by date</th><th>Lines found</th></tr>`;
  const frows = rep.rows.map((r) => `<tr class="${r.type === "all" ? "total" : ""}"><td>${esc(r.name)}</td>${["part_number", "description", "qty", "uom", "need_date"].map((f) => `<td>${pct(r.fields[f])}</td>`).join("")}<td>${r.lines_found}/${r.lines}${r.extra_lines ? ` +${r.extra_lines}` : ""}</td></tr>`).join("");
  const u = cur.run.usage || {};
  const usage = Object.entries(u).map(([m, x]) => `${MODEL_LABEL[m] || m}: ${x.calls} calls, ${Math.round(x.input_tokens).toLocaleString()} in / ${Math.round(x.output_tokens).toLocaleString()} out tokens, $${x.cost_usd.toFixed(2)}`).join("<br>");
  const cal = cur.run.calibration;
  const who = cur.run.extractor === "rules" ? "the rules extractor and the rules picker (no model)" : `${MODEL_LABEL[cur.run.extractor]} reading, ${MODEL_LABEL[cur.run.picker]} picking`;
  return `<main class="report">
    <h1>Accuracy: ${esc(SPLIT_LABEL[split].toLowerCase())}, ${total.documents} RFQs</h1>
    <div class="filters" style="display:flex;gap:6px;margin-bottom:12px">${chips}</div>
    <p class="lede">${LEDE[split]} Labels are the generator's ground truth for each line. This run: ${esc(who)}.${other ? ` Grey figures are the ${esc(RUN_LABEL[other.n] || other.n)} run on the same documents.` : ""}</p>
    <div class="tiles">${tiles}</div>
    <h2>By document type</h2><div class="tscroll"><table class="t"><thead>${hdr}</thead><tbody>${rows}</tbody></table></div>
    <h2>Fields</h2><div class="tscroll"><table class="t"><thead>${fh}</thead><tbody>${frows}</tbody></table></div>
    <h2>How these are counted</h2>
    <div class="facts">
      <div class="fact"><b>Top-1 match</b>The run's SKU is one the label accepts (any maker's version when the customer named none), or the run said "no match" for a line Harbor Line doesn't stock. A line the run never extracted counts as wrong.</div>
      <div class="fact"><b>Field accuracy</b>A description needs the same words in any order and exactly the same numbers; a part number must match letter for letter, ignoring separators. A missed line counts as five wrong fields.</div>
      <div class="fact"><b>Auto-accept</b>${cal ? `No check fired (value not on the page, OCR unsure or contradicted by a second read, part number corrected, item lacks a size or spec, pack mismatch...) and confidence at least ${cal.threshold.toFixed(2)}, the lowest score at which ${pct(cal.tune_precision)} of tune-split lines were right.` : "Needs a calibration: run rfq-match tune."} Everything else waits for a person.</div>
      <div class="fact"><b>Run cost</b>${usage || "No model calls: rules only, $0."}</div>
    </div>
    <p>The sample documents, their wording and the synonym tables were written by the same person, so a perfect read of this sample says the tables cover this sample's wording, not every customer's. The bad-reads page lists every line this run got wrong.</p>
  </main><footer class="foot">Sample data: Harbor Line Supply and its customers are invented. Built by Isaiah Bjorklund.</footer>`;
}

function cropOf(d, lineIds) {
  const lines = d.lines.filter((l) => lineIds.includes(l.id));
  if (!lines.length) return "";
  if (d.kind === "pdf" || d.kind === "scan") {
    const p = d.pages[lines[0].p - 1];
    const ws = lines.filter((l) => l.p === p.n).flatMap((l) => l.w);
    const y0 = Math.max(0, Math.min(...ws.map((w) => w[2])) - 16);
    const y1 = Math.min(p.h, Math.max(...ws.map((w) => w[4])) + 16);
    const x0 = Math.max(0, Math.min(...ws.map((w) => w[1])) - 14);
    const bw = Math.min(p.w, Math.max(...ws.map((w) => w[3])) + 14) - x0;
    const bh = y1 - y0;
    return `<div class="crop" style="aspect-ratio:${bw}/${bh}"><img src="${p.img}" alt="" loading="lazy" style="width:${(p.w / bw) * 100}%;left:${(-x0 / bw) * 100}%;top:${(-y0 / bh) * 100}%"></div>`;
  }
  return "";
}

function ocrText(d, lineIds) {
  return d.lines.filter((l) => lineIds.includes(l.id)).map((l) => l.w.map((w) => (w[5] != null && w[5] < 60 ? `<span class="lc" title="OCR confidence ${w[5]}">${esc(w[0])}</span>` : esc(w[0]))).join(" ")).join("\n");
}

function findGoldLines(d, g) {
  const needle = (g.part_number || g.description || "").toLowerCase().slice(0, 14);
  const hit = d.lines.find((l) => l.w.map((w) => w[0]).join(" ").toLowerCase().includes(needle));
  return hit ? [hit.id] : [];
}

function renderBadReads() {
  const rep = B().report.all;
  const split = S.split === "all" ? "all" : curSplit();
  const inSplit = (c) => split === "all" || S.docById[c.doc_id]?.split === split;
  let cases = rep.cases.filter(inSplit);
  if (S.caseCritical) cases = cases.filter((c) => c.critical);
  const crit = rep.cases.filter((c) => c.critical && inSplit(c)).length;
  const cards = cases.map((c) => {
    const d = S.docById[c.doc_id];
    const src = c.source_lines.length ? c.source_lines : c.gold ? findGoldLines(d, c.gold) : [];
    const chips = c.problems.map((p) => `<span class="tag ${/match|stock/.test(p) ? "b" : ""}">${esc(p)}</span>`).join("");
    const rowsF = FIELDS.map(([k, l]) => {
      const pv = c.pred ? c.pred[k] : null;
      const gv = c.gold ? c.gold[k] : null;
      const bad = c.problems.some((p) => p === `wrong ${l.toLowerCase().replace("need by", "need date")}` || p === `wrong ${k.replace("_", " ")}`);
      return `<tr><td>${l}</td><td class="${bad ? "x" : ""}">${esc(pv ?? "")}</td><td>${esc(gv ?? "")}</td></tr>`;
    }).join("");
    const pickT = c.pred?.sku ? `${esc(c.pred.sku)} (${esc(catTitle(c.pred.sku)?.pn ?? "")})` : "no match";
    const expT = c.gold ? (c.gold.expected.length ? c.gold.expected.map((s) => `${esc(s)} (${esc(catTitle(s)?.pn ?? "")})`).join(" or ") : "no match") : "";
    const link = c.pred ? `#/review/${esc(c.doc_id)}/${c.pred.n}` : `#/review/${esc(c.doc_id)}`;
    return `<article class="case ${c.critical ? "critical" : ""}"><header><span class="id">${esc(c.doc_id)}</span><span class="form">${esc(c.form)}</span>${c.critical ? '<span class="tag b">auto-accepted and wrong</span>' : ""}${chips}<a href="${link}">Open in review</a></header>
      <div class="body"><div class="src">${cropOf(d, src)}<div class="ocr">${ocrText(d, src) || '<span class="dim">no source line found</span>'}</div></div>
      <div class="cmp"><table><thead><tr><th></th><th>Read as</th><th>Labeled</th></tr></thead><tbody>${rowsF}
        <tr><td>Match</td><td class="${c.problems.some((p) => /match|stock/.test(p)) ? "x" : ""}">${pickT}</td><td>${expT}</td></tr></tbody></table>
        ${c.pred ? `<div class="why">${esc(MODEL_LABEL[B().run.picker] || B().run.picker)}: ${esc(c.pred.reason)}${c.pred.decision === "review" ? " · sent to review" : ""}</div>` : '<div class="why">Not extracted, so it never reached matching.</div>'}
      </div></div></article>`;
  }).join("");
  const fixed = S.fixed.map((f) => `<div class="fx"><b>${esc(f.title)}</b><span>${esc(f.what)} ${esc(f.fix)}</span><code>${esc(f.test)}</code></div>`).join("");
  return `<main class="report">
    <h1>Bad reads</h1>
    <p class="lede">Every labeled line this run got wrong anywhere: a field, the match, or the line itself. Each shows the page region, the text as OCR read it (wavy underline: OCR confidence under 60), what the run produced and what the label says. "Auto-accepted and wrong" is the failure that costs money; everything else was in front of a person.</p>
    <div class="filters" style="display:flex;gap:6px;margin-bottom:16px">
      ${splits().map((k) => `<button class="chipbtn" data-split="${k}" aria-pressed="${k === split}">${SPLIT_LABEL[k]}</button>`).join("")}
      <button class="chipbtn" data-split="all" aria-pressed="${split === "all"}">All ${S.docs.length}</button>
      <button class="chipbtn" data-critical aria-pressed="${S.caseCritical}">Auto-accepted and wrong · ${crit}</button>
    </div>
    <div class="cases">${cards || '<p class="dim">Nothing here.</p>'}</div>
    ${fixed ? `<h2>Fixed, each with a regression test</h2><p>Misses found while building this, on the first 80 documents, the fix, and the test that keeps each one fixed. The fresh batch came after all of them.</p><div class="fixed">${fixed}</div>` : ""}
  </main><footer class="foot">Sample data: Harbor Line Supply and its customers are invented. Built by Isaiah Bjorklund.</footer>`;
}

// ---------------------------------------------------------------------------------------------- actions

async function decide(action, sku, edits = {}) {
  if (S.n == null) return;
  const it = item(S.docId, S.n);
  if (!S.reviewer.trim()) { toast("Type your name in Reviewer first"); document.querySelector("[data-reviewer]")?.focus(); return; }
  const k = keyOf(S.docId, S.n);
  const prevEdits = S.reviews[k]?.edits || {};
  const row = { doc_id: S.docId, line: S.n, action, sku: action === "no_match" ? null : sku, edits: { ...prevEdits, ...edits }, reviewer: S.reviewer.trim() };
  if (S.mode === "server") {
    const r = await fetch("api/reviews", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(row) });
    if (!r.ok) { toast((await r.json()).detail || "Could not save"); return; }
  }
  if (action === "reset") delete S.reviews[k];
  else S.reviews[k] = { ...row, action: it.added ? "add" : action, at: new Date().toISOString() };  // an added line stays added
  if (S.mode === "static") store.set(`rfq-match:reviews:${S.run}`, S.reviews);
  S.editing = false;
  if (action === "reset" && it.added) { S.n = firstOpen(S.docId); render(); }
  else if (action !== "reset") nextLine(true, it.n);
  else render();
}

async function saveAdd() {
  const v = Object.fromEntries([...document.querySelectorAll("[data-add]")].map((el) => [el.dataset.add, el.value.trim()]));
  const qty = Number(v.qty);
  if (!(v.description || v.part_number) || !Number.isInteger(qty) || qty < 1) { toast("Give a description or part number, and a whole-number quantity"); return; }
  if (!S.reviewer.trim()) { toast("Type your name in Reviewer first"); document.querySelector("[data-reviewer]")?.focus(); return; }
  const edits = { part_number: v.part_number || null, description: v.description || null, qty, uom: v.uom, need_date: v.need_date || null };
  const row = { doc_id: S.docId, line: Math.max(0, ...itemsOf(S.docId).map((x) => x.n)) + 1, action: "add", sku: v.sku ? v.sku.toUpperCase() : null, edits, reviewer: S.reviewer.trim() };
  if (S.mode === "server") {
    const r = await fetch("api/reviews", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(row) });
    const body = await r.json();
    if (!r.ok) { toast(body.detail || "Could not save"); return; }
    row.line = body.line;
  }
  S.reviews[keyOf(S.docId, row.line)] = { ...row, at: new Date().toISOString() };
  if (S.mode === "static") store.set(`rfq-match:reviews:${S.run}`, S.reviews);
  S.adding = false;
  S.n = row.line;
  S.scrollTo = true;
  history.replaceState(null, "", `#/review/${S.docId}/${S.n}`);
  render();
}

function startAdd() {
  S.adding = true;
  S.editing = false;
  render();
  document.querySelector("[data-add]")?.focus();
}

function nextLine(onlyOpen, from) {
  const items = itemsOf(S.docId);
  const i = items.findIndex((x) => x.n === (from ?? S.n));
  const rest = items.slice(i + 1).find((x) => !onlyOpen || stateOf(S.docId, x).st === "review");
  if (rest) S.n = rest.n;
  else if (onlyOpen && todo(S.docId) === 0) { toast(`${S.docId} done`); }
  S.scrollTo = true;
  history.replaceState(null, "", `#/review/${S.docId}/${S.n}`);
  render();
}

function moveLine(delta) {
  const items = itemsOf(S.docId);
  const i = Math.max(0, Math.min(items.length - 1, items.findIndex((x) => x.n === S.n) + delta));
  S.n = items[i]?.n ?? null;
  S.scrollTo = true;
  history.replaceState(null, "", `#/review/${S.docId}/${S.n}`);
  render();
}

function moveDoc(delta) {
  const list = S.docs;
  const i = list.findIndex((d) => d.id === S.docId);
  const d = list[(i + delta + list.length) % list.length];
  location.hash = `#/review/${d.id}`;
}

function saveEdits() {
  const edits = {};
  const it = item(S.docId, S.n);
  for (const el of document.querySelectorAll("[data-edit]")) {
    const k = el.dataset.edit;
    let v = el.value.trim();
    if (k === "qty") v = v === "" ? null : Number(v);
    if (String(v ?? "") !== String(it.f[k].v ?? "")) edits[k] = v === "" ? null : v;
  }
  const { sku } = stateOf(S.docId, it);
  if (sku) decide(sku === it.pick.sku ? "accept" : "change", sku, edits);
  else decide("no_match", null, edits);
}

function onKey(e) {
  if (S.view !== "review") return;
  const typing = /INPUT|SELECT|TEXTAREA/.test(e.target.tagName);
  if (S.editing) {
    if (e.key === "Enter") { e.preventDefault(); saveEdits(); }
    if (e.key === "Escape") { S.editing = false; render(); }
    return;
  }
  if (S.adding) {
    if (e.key === "Enter") { e.preventDefault(); saveAdd(); }
    if (e.key === "Escape") { S.adding = false; render(); }
    return;
  }
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  const it = S.n != null ? item(S.docId, S.n) : null;
  const k = e.key.toLowerCase();
  if (k === "j" || e.key === "ArrowDown") { e.preventDefault(); moveLine(1); }
  else if (k === "k" || e.key === "ArrowUp") { e.preventDefault(); moveLine(-1); }
  else if (e.key === "]") moveDoc(1);
  else if (e.key === "[") moveDoc(-1);
  else if (e.key === "?") { S.help = !S.help; render(); }
  else if (e.key === "Escape" && S.help) { S.help = false; render(); }
  else if (e.key === "+") startAdd();
  else if (!it) return;
  else if (k === "a") { const { sku } = stateOf(S.docId, it); if (sku) decide("accept", sku); }
  else if (k === "n") decide("no_match", null);
  else if (k === "u") decide("reset", null);
  else if (k === "e") { S.editing = true; render(); document.querySelector("[data-edit]")?.focus(); }
  else if (/^[1-5]$/.test(e.key) && it.cands[Number(e.key) - 1]) {
    const sku = it.cands[Number(e.key) - 1].sku;
    decide(sku === it.pick.sku ? "accept" : "change", sku);
  }
}

function onClick(e) {
  const t = e.target.closest("[data-run],[data-filter],[data-n],[data-choose],[data-act],[data-export],[data-split],[data-critical]");
  if (!t) return;
  if (t.dataset.run) { selectRun(t.dataset.run).then(route); return; }
  if (t.dataset.filter) { S.filter = t.dataset.filter; render(); return; }
  if (t.dataset.split) { S.split = t.dataset.split; render(); return; }
  if (t.hasAttribute("data-critical")) { S.caseCritical = !S.caseCritical; render(); return; }
  if (t.dataset.export) { download(t.dataset.export); return; }
  if (t.dataset.choose) { const it = item(S.docId, S.n); decide(t.dataset.choose === it.pick.sku ? "accept" : "change", t.dataset.choose); return; }
  if (t.dataset.act) {
    const a = t.dataset.act;
    const it = item(S.docId, S.n);
    if (a === "help") { S.help = !S.help; render(); }
    else if (a === "add") startAdd();
    else if (a === "add-save") saveAdd();
    else if (a === "add-cancel") { S.adding = false; render(); }
    else if (a === "accept") decide("accept", stateOf(S.docId, it).sku);
    else if (a === "nomatch") decide("no_match", null);
    else if (a === "reset") decide("reset", null);
    else if (a === "edit") { S.editing = true; render(); }
    else if (a === "save") saveEdits();
    else if (a === "cancel") { S.editing = false; render(); }
    return;
  }
  if (t.dataset.n && S.view === "review" && !e.target.closest("button")) {
    S.n = Number(t.dataset.n);
    S.editing = false;
    if (t.tagName === "TR") S.scrollTo = true;
    history.replaceState(null, "", `#/review/${S.docId}/${S.n}`);
    render();
  }
}

function onChange(e) {
  if (e.target.matches("[data-reviewer]")) { S.reviewer = e.target.value; store.set("rfq-match:reviewer", S.reviewer); }
}

let toastTimer;
function toast(msg) {
  document.querySelector(".toast")?.remove();
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  document.body.append(el);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.remove(), 2200);
}

// ---------------------------------------------------------------------------------------------- export (static build)

function orderFor(qty, uom, sku) {
  const c = catTitle(sku);
  if (!c || typeof qty !== "number") return { qty, uom, note: "" };
  if (uom === c.uom || !uom) return { qty, uom: c.uom, note: "" };
  if ((uom === "EA" || uom === "FT") && c.pack > 1) {
    const n = Math.ceil(qty / c.pack);
    return { qty: n, uom: c.uom, note: `${qty} ${uom} = ${n} ${c.uom} of ${c.pack}${qty % c.pack ? ", rounded up" : ""}` };
  }
  return { qty, uom: c.uom, note: `asked for ${qty} ${uom}; sold per ${c.uom}: check the quantity` };
}

function finalLines() {
  const out = [];
  for (const d of B().docs) {
    for (const it of itemsOf(d.id)) {
      const { st, sku, r } = stateOf(d.id, it);
      out.push({ d, it, st, sku, v: fieldValues(d.id, it), by: r ? r.reviewer : st === "auto" ? `auto (confidence ${it.conf?.toFixed(2)})` : "" });
    }
  }
  return out;
}

function download(kind) {
  let blob;
  let name;
  if (kind === "csv") {
    const cols = ["rfq", "rfq_no", "line", "customer_part_number", "description", "qty", "uom", "need_date", "sku", "mfr", "mfr_pn", "catalog_description", "order_qty", "order_uom", "order_note", "confidence", "state", "decided_by"];
    const q = (s) => `"${String(s ?? "").replace(/"/g, '""')}"`;
    const rows = finalLines().map(({ d, it, st, sku, v, by }) => {
      const c = sku ? catTitle(sku) : null;
      const o = sku ? orderFor(v.qty, v.uom, sku) : { qty: "", uom: "", note: "" };
      const state = { auto: "auto", review: "pending review", accepted: "accepted", changed: "changed", added: "added", nomatch: "no match" }[st];
      return [d.id, d.rfq_no, it.n, v.part_number, v.description, v.qty, v.uom, v.need_date, sku, c?.mfr, c?.pn, c?.desc, o.qty, o.uom, o.note, it.conf, state, by].map(q).join(",");
    });
    blob = new Blob([[cols.join(","), ...rows].join("\r\n")], { type: "text/csv" });
    name = `${S.run}-lines.csv`;
  } else {
    const quotes = B().docs.map((d) => ({ rfq: d.id, rfq_no: d.rfq_no, lines: [], unmatched: [], pending_review: [], possibly_missed: d.warnings || [] }));
    const byId = Object.fromEntries(quotes.map((q) => [q.rfq, q]));
    for (const { d, it, st, sku, v, by } of finalLines()) {
      const q = byId[d.id];
      if (st === "review") q.pending_review.push(it.n);
      else if (st === "nomatch" || !sku) q.unmatched.push({ line: it.n, customer_part_number: v.part_number, description: v.description, qty: v.qty, uom: v.uom, reason: it.pick.why });
      else {
        const o = orderFor(v.qty, v.uom, sku);
        q.lines.push({ line: it.n, sku, qty: o.qty, uom: o.uom, need_date: v.need_date, customer_part_number: v.part_number, customer_description: v.description, customer_qty: v.qty, customer_uom: v.uom, conversion: o.note, decided_by: by });
      }
    }
    blob = new Blob([JSON.stringify({ generated_at: new Date().toISOString(), run: S.run, quotes }, null, 1)], { type: "application/json" });
    name = `${S.run}-erp.json`;
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

boot().catch((err) => { $app.innerHTML = `<p class="boot">Could not load the run: ${esc(err.message)}</p>`; });
