/* IPOLens front end: plain JavaScript, no libraries, no external requests.
   Every piece of text is inserted with textContent (never innerHTML), so document text cannot inject HTML. */
"use strict";

// ------------------------------------------------------------------ helpers
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
// element.put(...nodes): like replaceChildren, but skips null/false (replaceChildren would print "null").
Element.prototype.put = function (...nodes) {
  this.replaceChildren(...nodes.flat(Infinity).filter(n => n !== null && n !== undefined && n !== false));
};
const svgNS = "http://www.w3.org/2000/svg";
function s(tag, attrs, text) {
  const el = document.createElementNS(svgNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  if (text !== undefined) el.textContent = text;
  return el;
}

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.json !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.json); }
  if (opts.form) init.body = opts.form;
  const r = await fetch("/api" + path, init);
  const ctype = r.headers.get("content-type") || "";
  const data = ctype.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    let msg = typeof data === "string" ? data : (data.detail || "Request failed");
    if (Array.isArray(msg)) msg = msg.map(m => m.msg).join("; ");
    throw new Error(msg);
  }
  return data;
}

const fmt = n => (n === null || n === undefined) ? "-" : Number(n).toLocaleString("en-IN", { maximumFractionDigits: 2 });
const state = { companies: [], companyId: null, status: null };
const FX = window.FX || {}; // optional motion effects (app/web/fx.js)
const view = document.getElementById("view");

function loading() { view.put(h("p", { class: "loading", text: "Loading" })); }
function errBox(e) { return h("p", { class: "err", role: "alert", text: "Error: " + e.message }); }
function empty(text) { return h("div", { class: "empty", text }); }

function field(label, input, cls) {
  const id = "f" + Math.random().toString(36).slice(2, 8);
  input.id = id;
  return h("div", { class: "field " + (cls || "") }, h("label", { for: id, text: label }), input);
}
function companySelect(onchange, withAll) {
  const sel = h("select", { onchange: () => { state.companyId = sel.value ? Number(sel.value) : null; onchange(); } },
    withAll ? h("option", { value: "", text: "All companies" }) : null,
    state.companies.map(c => h("option", { value: c.id, text: c.name })));
  if (state.companyId && state.companies.some(c => c.id === state.companyId)) sel.value = state.companyId;
  else if (!withAll && state.companies.length) { state.companyId = state.companies[0].id; sel.value = state.companyId; }
  return sel;
}
async function refreshCompanies() { state.companies = await api("/companies"); }

// ------------------------------------------------------------ side drawer
const drawer = document.getElementById("drawer");
document.getElementById("drawer-close").addEventListener("click", () => { drawer.hidden = true; });
document.addEventListener("keydown", e => { if (e.key === "Escape") drawer.hidden = true; });
function openDrawer(title, ...nodes) {
  document.getElementById("drawer-title").textContent = title;
  document.getElementById("drawer-body").put(...nodes);
  drawer.hidden = false;
  document.getElementById("drawer-close").focus();
}
async function showSource(docId, page, passage, company, extraNodes) {
  try {
    const src = await api("/source", { method: "POST", json: { doc_id: docId, page, passage: passage || "" } });
    openDrawer(`${company || src.company}, p.${page}`,
      ...(extraNodes || []),
      h("p", { class: "notice", text: src.match ? "The cited passage is highlighted." : "Full text of the cited page." }),
      h("div", { class: "drawer-text" }, src.before, src.match ? h("mark", { text: src.match }) : null, src.after));
    FX.focusMark?.();
  } catch (e) { openDrawer("Source", errBox(e)); }
}
function citationChip(c) {
  if (!c.doc_id) return h("button", { class: "chip data", type: "button", title: "Recorded on the IPO & GMP page", onclick: () => { location.hash = "#/ipo"; } },
    `[${c.company}, IPO & GMP data]`);
  return h("button", { class: "chip", type: "button", title: c.section || "", onclick: () => showSource(c.doc_id, c.page, c.passage, c.company) },
    `[${c.company}, ${c.doc_type}, p.${c.page}]`);
}

// ------------------------------------------- answer text -> safe rich DOM
// Paragraphs, "- " / "1. " lists, **bold**, [n] citation markers and the DRHP
// placeholder [●]. Built with h() and text nodes only (no innerHTML), so
// nothing in an answer can inject markup.
function inlineNodes(line, cites) {
  const out = [];
  const re = /\*\*(.+?)\*\*|\[●\]|\[(\d+(?:\s*,\s*\d+)*)\]/g;
  let last = 0, m;
  while ((m = re.exec(line))) {
    if (m.index > last) out.push(line.slice(last, m.index));
    if (m[1] !== undefined) out.push(h("strong", { text: m[1] }));
    else if (m[0] === "[●]") out.push(h("span", { class: "tbd", title: "Not decided yet: the DRHP leaves this blank, shown as [●]", text: "not yet disclosed" }));
    else for (const n of m[2].split(",").map(Number)) {
      const c = cites.find(x => x.id === n);
      if (c) out.push(h("button", { class: "cite", type: "button", title: c.doc_id ? `${c.company}, ${c.doc_type}, p.${c.page}` : "IPO & GMP data", onclick: () => c.doc_id ? showSource(c.doc_id, c.page, c.passage, c.company) : (location.hash = "#/ipo"), text: String(n) }));
    }
    last = re.lastIndex;
  }
  if (last < line.length) out.push(line.slice(last));
  return out;
}
function renderAnswer(text, cites = []) {
  const box = h("div", { class: "answer" });
  const blocks = String(text).replace(/\r/g, "").split(/\n\s*\n/);
  for (const block of blocks) {
    const lines = block.split("\n").map(l => l.trim()).filter(Boolean);
    let list = null, para = [];
    const flush = () => { if (para.length) { box.append(h("p", {}, para.flatMap((l, i) => i ? [" ", ...inlineNodes(l, cites)] : inlineNodes(l, cites)))); para = []; } };
    for (const l of lines) {
      const b = l.match(/^(?:[-*•]|(\d+)[.)])\s+(.*)$/);
      if (b) {
        flush();
        const tag = b[1] ? "ol" : "ul";
        if (!list || list.tagName.toLowerCase() !== tag) { list = h(tag); box.append(list); }
        list.append(h("li", {}, inlineNodes(b[2], cites)));
      } else { list = null; para.push(l.replace(/^#+\s*/, "")); }
    }
    flush();
  }
  return box;
}

// -------------------------------------------------------------- tiny charts
function lineChart(points, ariaLabel) {
  const W = 600, H = 220, L = 46, B = 28, T = 12, R = 14;
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": ariaLabel });
  if (!points.length) return svg;
  const ys = points.map(p => p.y), lo = Math.min(0, ...ys), hi = Math.max(1, ...ys);
  const X = i => L + (points.length === 1 ? (W - L - R) / 2 : i * (W - L - R) / (points.length - 1));
  const Y = v => T + (hi - v) * (H - T - B) / (hi - lo || 1);
  for (let g = 0; g <= 4; g++) {
    const v = lo + (hi - lo) * g / 4;
    svg.append(s("line", { class: "grid-l", x1: L, x2: W - R, y1: Y(v), y2: Y(v) }), s("text", { x: 4, y: Y(v) + 3 }, v.toFixed(0)));
  }
  svg.append(s("line", { class: "axis", x1: L, x2: L, y1: T, y2: H - B }), s("line", { class: "axis", x1: L, x2: W - R, y1: Y(0), y2: Y(0) }));
  svg.append(s("polyline", { class: "line", pathLength: 1, points: points.map((p, i) => `${X(i)},${Y(p.y)}`).join(" ") }));
  points.forEach((p, i) => {
    const dot = s("circle", { class: "dot-ok", cx: X(i), cy: Y(p.y), r: 3 });
    dot.style.setProperty("--i", i);
    svg.append(dot);
    if (points.length <= 8 || i % Math.ceil(points.length / 8) === 0) svg.append(s("text", { x: X(i) - 18, y: H - 8 }, p.x.slice(5)));
  });
  return svg;
}
function scatterChart(points) {
  const W = 420, H = 320, M = 40;
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Scatter plot: GMP-implied % versus actual listing gain %" });
  const all = points.flatMap(p => [p.predicted_pct, p.actual_pct]);
  const lo = Math.floor(Math.min(0, ...all) / 10) * 10 - 5, hi = Math.ceil(Math.max(0, ...all) / 10) * 10 + 5;
  const X = v => M + (v - lo) * (W - M - 14) / (hi - lo), Y = v => H - M - (v - lo) * (H - M - 14) / (hi - lo);
  svg.append(s("line", { class: "axis", x1: X(0), x2: X(0), y1: 14, y2: H - M }), s("line", { class: "axis", x1: M, x2: W - 14, y1: Y(0), y2: Y(0) }));
  svg.append(s("line", { class: "diag", x1: X(lo), y1: Y(lo), x2: X(hi), y2: Y(hi) }));
  svg.append(s("text", { x: W / 2 - 60, y: H - 8 }, "GMP-implied % (predicted)"), s("text", { x: 4, y: 12 }, "actual %"));
  for (const [i, p] of points.entries()) {
    const c = s("circle", { class: p.direction_ok ? "dot-ok" : "dot-bad", cx: X(p.predicted_pct), cy: Y(p.actual_pct), r: 4 });
    c.style.setProperty("--i", i);
    c.append(s("title", {}, `${p.name}: predicted ${p.predicted_pct}%, actual ${p.actual_pct}%`));
    svg.append(c);
  }
  return svg;
}

// ------------------------------------------------------------- markdown (small)
function inline(text) {
  const out = []; const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\[[^\]]+\]\([^)\s]+\))/g; let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    if (t.startsWith("`")) out.push(h("code", { text: t.slice(1, -1) }));
    else if (t.startsWith("**")) out.push(h("strong", { text: t.slice(2, -2) }));
    else {
      const [, label, url] = /\[([^\]]+)\]\(([^)]+)\)/.exec(t);
      out.push(/^(https?:\/\/|#)/.test(url) ? h("a", { href: url, text: label, rel: "noopener noreferrer", target: url.startsWith("#") ? null : "_blank" }) : label);
    }
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

// ------------------------------------------------------------------- pages
const pages = {};

pages.dashboard = async () => {
  const st = await api("/status"); const c = st.counts;
  const stat = (n, l, cls) => h("div", { class: "panel stat " + (cls || "") }, h("div", { class: "lbl", text: l }), h("div", { class: "num", text: n }));
  const out = [h("h1", { text: "Dashboard" }), h("p", { class: "sub", text: "Read IPO filings, check the numbers, keep notes on GMP." }),
    h("div", { class: "grid" }, stat(c.companies, "Companies", "accent"), stat(c.documents, "Documents"),
      stat(c.numbers_verified, "Verified numbers"), stat(c.numbers_auto, "Unverified numbers", "warnc")),
    h("h2", { text: "Quick actions" }),
    h("div", { class: "cards" }, [["#/ask", "Ask a question", "Answers with page citations from your filings."], ["#/financials", "Verify numbers", "Check auto-extracted figures against the source page."], ["#/ipo", "IPO & GMP", "Terms, GMP notes, listing outcomes and the backtest."], ["#/upload", "Upload a filing", "Add a DRHP, RHP, annual report or results PDF."]]
      .map(([href, t, d]) => h("a", { class: "card-link", href }, h("strong", { text: t }), h("span", { text: d }))))];
  if (!c.companies) {
    out.push(h("div", { class: "empty" }, "Nothing loaded yet. Load the FAKE demo company to explore every page, or upload a real filing.",
      h("div", { class: "row" }, h("button", { class: "btn primary", type: "button", onclick: async ev => { ev.target.disabled = true; ev.target.textContent = "Loading demo..."; try { await api("/demo/load", { method: "POST" }); await refreshCompanies(); route(); } catch (e) { ev.target.textContent = e.message; } } }, "Load demo data"),
        h("a", { class: "btn ghost", href: "#/upload", text: "Upload a PDF" }))));
  } else {
    out.push(h("h2", { text: "Companies" }), h("div", { class: "tablewrap" }, h("table", {},
      h("tr", {}, ["Company", "Documents", "Demo?"].map(t => h("th", { text: t }))),
      state.companies.map(co => h("tr", {}, h("td", { text: co.name }), h("td", { text: co.documents.map(d => `${d.doc_type.toUpperCase()} ${d.fiscal_year} (${d.status})`).join(", ") || "none" }), h("td", { text: co.is_demo ? "FAKE demo" : "" }))))));
  }
  view.put(...out);
};

pages.upload = async () => {
  const msg = h("p", { role: "status" });
  const file = h("input", { type: "file", accept: "application/pdf,.pdf", required: true });
  const company = h("input", { type: "text", required: true, maxlength: 200, placeholder: "e.g. Acme Limited", list: "companies-list" });
  const dl = h("datalist", { id: "companies-list" }, state.companies.map(c => h("option", { value: c.name })));
  const type = h("select", {}, [["drhp", "DRHP (draft prospectus)"], ["rhp", "RHP (red herring prospectus)"], ["annual_report", "Annual report"], ["results", "Quarterly results"]].map(([v, t]) => h("option", { value: v, text: t })));
  const fy = h("input", { type: "text", maxlength: 6, placeholder: "FY2024", pattern: "(FY20[0-9][0-9])?" });
  const list = h("div", { class: "no-fx" });
  async function refreshList() {
    const docs = await api("/documents");
    list.put(docs.length ? h("div", { class: "tablewrap" }, h("table", {}, h("tr", {}, ["Company", "Type", "FY", "Status", "Progress", "Details"].map(t => h("th", { text: t }))),
      docs.map(d => { const bar = h("div", { class: "progress", role: "progressbar", "aria-valuenow": d.progress, "aria-valuemin": 0, "aria-valuemax": 100 }, h("div")); bar.firstChild.style.width = d.progress + "%";
        return h("tr", {}, h("td", { text: d.company }), h("td", { text: d.doc_type }), h("td", { text: d.fiscal_year }), h("td", {}, h("span", { class: "tag " + (d.status === "done" ? "ok" : d.status === "failed" ? "bad" : ""), text: d.status })), h("td", {}, bar), h("td", { text: d.message })); }))) : empty("No documents yet. Choose a PDF above."));
    return docs.some(d => d.status === "queued" || d.status === "running");
  }
  let timer = null;
  async function poll() { clearTimeout(timer); try { if (await refreshList() && location.hash.startsWith("#/upload")) timer = setTimeout(poll, 1500); else { await refreshCompanies(); } } catch (e) { list.put(errBox(e)); } }
  const form = h("form", { class: "panel", onsubmit: async ev => {
    ev.preventDefault(); msg.className = ""; msg.textContent = "Uploading...";
    const fd = new FormData(); fd.append("file", file.files[0]); fd.append("company_name", company.value); fd.append("doc_type", type.value); fd.append("fiscal_year", fy.value);
    try { await api("/documents", { method: "POST", form: fd }); msg.textContent = "Uploaded. Ingestion is running in the background."; form.reset(); poll(); } catch (e) { msg.className = "err"; msg.textContent = e.message; } } },
    h("div", { class: "row" }, field("PDF file", file), field("Company name", company, "grow"), dl, field("Document type", type), field("Fiscal year (optional)", fy)),
    h("button", { class: "btn primary", type: "submit", text: "Upload and index" }), msg,
    h("p", { class: "notice", text: "Text-based PDFs only. Scanned/image PDFs are not supported in v1 (no OCR). Large filings can take a few minutes." }));
  const manage = h("div", { class: "no-fx" });
  function renderManage() {
    manage.put(state.companies.length ? h("div", { class: "tablewrap" }, h("table", {}, h("tr", {}, ["Company", "Documents", ""].map(t => h("th", { text: t }))),
      state.companies.map(c => h("tr", {}, h("td", { text: c.name }), h("td", { text: String(c.documents.length) }),
        h("td", {}, h("button", { class: "btn danger", type: "button", text: "Delete", onclick: async () => {
          if (!confirm(`Delete "${c.name}" and everything stored for it (filings, numbers, IPO terms, GMP)? This cannot be undone.`)) return;
          try { await api("/companies/" + c.id, { method: "DELETE" }); if (state.companyId === c.id) state.companyId = null; await refreshCompanies(); renderManage(); refreshList(); }
          catch (e) { manage.put(errBox(e)); } } })))))) : empty("No companies yet."));
  }
  view.put(h("h1", { text: "Upload" }), h("p", { class: "sub", text: "Add a DRHP, RHP, annual report or results PDF." }), form, h("h2", { text: "Documents" }), list,
    h("h2", { text: "Companies" }), manage);
  renderManage();
  poll();
};

pages.ask = async () => {
  const out = h("div"); const q = h("textarea", { maxlength: 500, placeholder: "Ask about the uploaded filings..." });
  const sel = companySelect(() => {}, true);
  async function ask(text) {
    q.value = text; out.put(h("p", { class: "loading", text: "Searching the filings" }));
    try {
      const a = await api("/ask", { method: "POST", json: { question: text, company_id: state.companyId } });
      out.put(h("div", { class: "panel answer-card" },
        a.refused_advice ? h("p", { class: "banner", text: "IPOLens cannot give investment advice. Neutral information is shown below." }) : null,
        renderAnswer(a.answer, a.citations),
        a.citations.length ? h("h3", { text: "Sources (click to open the page)" }) : null,
        h("div", {}, a.citations.map(citationChip)),
        h("p", { class: "notice", text: a.confidence_note + (a.flags.length ? "  |  safety: " + a.flags.join(", ") : "") })));
    } catch (e) { out.put(errBox(e)); }
  }
  const examples = ["What are the main risk factors?", "How will the proceeds of the issue be used?", "What does the company do?", "What is the price band and lot size?", "What is the latest GMP?", "When does the IPO open?", "Should I subscribe to this IPO?"];
  view.put(h("h1", { text: "Ask" }), h("p", { class: "sub", text: "Answers come from your uploaded filings (with page citations) and, for IPO terms and GMP, from what is recorded on the IPO & GMP page." }),
    state.companies.length ? null : empty("No filings yet. Load the demo on the Dashboard or upload a PDF."),
    h("div", { class: "panel" }, h("div", { class: "row" }, field("Company", sel)), field("Question", q),
      h("div", { class: "row" }, h("button", { class: "btn primary", type: "button", onclick: () => q.value.trim().length >= 3 && ask(q.value.trim()), text: "Ask" })),
      h("div", {}, h("span", { class: "label", text: "Try: " }), examples.map(t => h("button", { class: "chip ghost", type: "button", onclick: () => ask(t), text: t })))),
    out);
};

pages.financials = async () => {
  const body = h("div"); const sel = companySelect(load, false);
  view.put(h("h1", { text: "Financials" }), h("p", { class: "sub", text: "Amber = auto-extracted, not yet verified. Green = verified by you. Click a number to see its source page." }), h("div", { class: "row" }, field("Company", sel)), body);
  async function load() {
    if (!state.companyId) { body.put(empty("No companies yet.")); return; }
    body.put(h("p", { class: "loading", text: "Loading" }));
    try {
      const d = await api("/financials?company_id=" + state.companyId);
      if (!d.rows.length) { body.put(empty("No numbers found yet. Upload a filing with a financial section, or check that ingestion finished.")); return; }
      const yearly = d.rows.filter(r => r.fiscal_year), facts = d.rows.filter(r => !r.fiscal_year);
      const years = [...new Set(yearly.map(r => r.fiscal_year))].sort(); const metrics = [...new Set(yearly.map(r => r.metric))];
      const cell = r => h("button", { class: "cellbtn v-" + r.status, type: "button", title: `${r.display} | page ${r.source_page} | ${r.status}`, onclick: () => openNumber(r) }, fmt(r.value), r.status === "verified" ? " ✓" : "");
      const t1 = h("div", { class: "tablewrap" }, h("table", {}, h("tr", {}, h("th", { text: "Metric (unit)" }), years.map(y => h("th", { class: "num", text: y }))),
        metrics.map(m => { const any = yearly.find(r => r.metric === m); return h("tr", {}, h("td", { text: any.unit === "%" ? any.label : `${any.label} (${any.unit})` }), years.map(y => { const r = yearly.find(x => x.metric === m && x.fiscal_year === y); return h("td", { class: "num" }, r ? cell(r) : "-"); })); })));
      const t2 = facts.length ? h("div", { class: "tablewrap" }, h("table", {}, h("tr", {}, ["Fact", "Value", "Page", "Status"].map(t => h("th", { text: t }))),
        facts.map(r => h("tr", {}, h("td", { text: r.label }), h("td", {}, cell(r), " ", h("span", { class: "notice", text: r.unit })), h("td", { text: "p." + r.source_page }), h("td", { text: r.status }))))) : null;
      const t3 = d.derived.length ? h("div", { class: "tablewrap" }, h("table", {}, h("tr", {}, ["Derived metric", "Value", "Year", "Formula (computed in code, not by the AI)"].map(t => h("th", { text: t }))),
        d.derived.map(x => h("tr", { title: `${x.formula}  |  inputs: ${JSON.stringify(x.inputs)}` }, h("td", { text: x.name }), h("td", { text: x.value === null ? "-" : x.value + (x.unit === "x" ? "x" : x.unit) }), h("td", { text: x.fiscal_year }), h("td", { class: "notice", text: x.formula }))))) : null;
      body.put(h("h2", { text: "Reported figures" }), h("div", { class: "legend" }, h("span", { class: "l-auto", text: "auto (unverified)" }), h("span", { class: "l-ver", text: "verified" }), h("span", { text: "click any number to see its source page" })), t1, facts.length ? h("h2", { text: "Issue facts" }) : null, t2, h("h2", { text: "Derived" }), t3 || empty("Not enough data to derive ratios."),
        h("p", { class: "notice", text: "Amounts keep the unit written in the filing (often INR lakh; 100 lakh = 1 crore)." }));
    } catch (e) { body.put(errBox(e)); }
  }
  function openNumber(r) {
    const edit = h("input", { type: "number", step: "any", value: r.value, "aria-label": "Corrected value" });
    const msg = h("p", { role: "status", class: "notice" });
    const act = async (fn) => { try { await fn(); msg.textContent = "Saved."; drawer.hidden = true; load(); } catch (e) { msg.className = "err"; msg.textContent = e.message; } };
    showSource(r.doc_id, r.source_page, "", null, [
      h("h3", { text: `${r.label} ${r.fiscal_year}` }), h("p", { text: r.display }),
      h("p", { class: "v-" + r.status, text: r.status === "verified" ? "Verified" : "Auto-extracted: please compare with the page text below." }),
      h("div", { class: "row" }, h("button", { class: "btn small", type: "button", onclick: () => act(() => api(`/financials/${r.id}/verify`, { method: "POST" })), text: "Mark verified" }),
        field("Edit value", edit), h("button", { class: "btn small warn", type: "button", onclick: () => act(() => api(`/financials/${r.id}`, { method: "PUT", json: { value: Number(edit.value) } })), text: "Save edit + verify" })), msg]);
  }
  load();
};

pages.ipo = async () => {
  const autoTried = new Set();
  const body = h("div"); const sel = companySelect(load, false);
  view.put(h("h1", { text: "IPO & GMP" }), h("p", { class: "sub", text: "IPO terms, grey-market premium notes and listing outcomes." }), h("div", { class: "row" }, field("Company", sel)), body);
  const inp = (type, val, extra) => h("input", Object.assign({ type, value: val ?? "" }, extra || {}));
  async function load() {
    if (!state.companyId) { body.put(empty("No companies yet.")); return; }
    const id = state.companyId;
    try {
      const [ipo, gmp, listing, bt, st] = await Promise.all([api("/ipo/" + id), api("/gmp/" + id), api("/listing/" + id), api("/backtest"), api("/settings")]);
      const f = {}; const mk = (k, label, type, extra) => { f[k] = inp(type, ipo[k], extra || { step: "any" }); return field(label, f[k]); };
      const cat = h("select", {}, ["mainboard", "sme"].map(v => h("option", { value: v, text: v }))); cat.value = ipo.category || "mainboard";
      const stat = h("select", {}, ["upcoming", "open", "closed", "listed"].map(v => h("option", { value: v, text: v }))); stat.value = ipo.status || "upcoming";
      const msg1 = h("p", { role: "status", class: "notice" });
      const ipoForm = h("form", { class: "panel", onsubmit: async ev => { ev.preventDefault(); const p = {}; for (const [k, el] of Object.entries(f)) p[k] = el.value === "" ? null : (el.type === "date" ? el.value : Number(el.value)); p.category = cat.value; p.status = stat.value;
        try { await api("/ipo/" + id, { method: "PUT", json: p }); msg1.textContent = "Saved."; load(); } catch (e) { msg1.className = "err"; msg1.textContent = e.message; } } },
        h("div", { class: "row" }, mk("price_lower", "Price band lower (INR)", "number"), mk("price_upper", "Price band upper (INR)", "number"), mk("lot_size", "Lot size (shares)", "number", { step: 1 }), mk("issue_size_cr", "Issue size (INR crore)", "number")),
        h("div", { class: "row" }, mk("open_date", "Opens", "date", {}), mk("close_date", "Closes", "date", {}), mk("allotment_date", "Allotment", "date", {}), mk("listing_date", "Listing", "date", {}), field("Category", cat), field("Status", stat)),
        h("button", { class: "btn primary", type: "submit", text: "Save IPO details" }), msg1,
        ipo.source ? h("p", { class: "notice", text: ipo.source === "manual" ? "Source: entered by you." : `Source: fetched from ${ipo.source}. Saving here keeps your values until the next auto-fetch, which overwrites the fields the site gives.` }) : null);

      const banner = h("div", { class: "banner", role: "note", text: gmp.warning });
      const gDate = inp("date", new Date().toISOString().slice(0, 10), { required: true }), gVal = inp("number", "", { step: "any", required: true }), gSrc = inp("text", "", { placeholder: "source label", maxlength: 100 }), gNote = inp("text", "", { maxlength: 500, placeholder: "optional note" });
      const msg2 = h("p", { role: "status", class: "notice" });
      const fetchOut = h("p", { role: "status", class: "notice" });
      const on = st.enable_gmp_fetch && st.gmp_source;
      const fetchBox = h("div", { class: "panel" },
        h("div", { class: "row" }, on ? h("button", { class: "btn", type: "button", text: "Refresh now from " + st.gmp_source, onclick: async () => {
          fetchOut.textContent = "Reading " + st.gmp_source + "...";
          try { const r = await api("/ipo/" + id + "/refresh?force=true", { method: "POST" }); if (r.refreshed) load(); else fetchOut.textContent = r.message; }
          catch (e) { fetchOut.className = "err"; fetchOut.textContent = e.message; } } }) : null,
          h("span", { class: "notice", text: on ? "Auto-fetch is on: IPO details and GMP update from " + st.gmp_source + " when you open this page or ask about them (at most every 5 minutes). Unofficial data: check it against the exchange." : "Auto-fetch is off. To use it, set ENABLE_GMP_FETCH=true and GMP_SOURCE_URL in .env, then restart." })),
        fetchOut);
      const gForm = h("form", { class: "panel", onsubmit: async ev => { ev.preventDefault(); try { await api("/gmp/" + id, { method: "POST", json: { on_date: gDate.value, gmp: Number(gVal.value), source: gSrc.value || "manual", note: gNote.value } }); load(); } catch (e) { msg2.className = "err"; msg2.textContent = e.message; } } },
        h("div", { class: "row" }, field("Date", gDate), field("GMP (INR per share)", gVal), field("Source", gSrc), field("Note", gNote, "grow")), h("button", { class: "btn primary", type: "submit", text: "Add GMP entry" }), msg2);
      const latest = gmp.latest ? h("p", {}, `Latest GMP: INR ${gmp.latest.gmp} on ${gmp.latest.on_date}`, gmp.latest.implied_listing_price != null ? ` | implied listing price INR ${gmp.latest.implied_listing_price} (${gmp.latest.implied_pct}% vs upper band)` : " | set the upper price band to see the implied price", h("br"), h("span", { class: "notice", text: "Implied values are arithmetic on an unofficial number, not a forecast." })) : h("p", { class: "notice", text: "No GMP entries yet. Add one above (manual entry is the primary method)." });
      const hist = gmp.history || [];
      const gTable = hist.length ? h("div", { class: "tablewrap" }, h("table", {}, h("tr", {}, ["Date", "GMP", "% of upper band", "Source", "Note", ""].map(t => h("th", { text: t }))),
        hist.slice().reverse().map(e => h("tr", {}, h("td", { text: e.on_date }), h("td", { class: "num", text: e.gmp }), h("td", { class: "num", text: e.implied_pct ?? "-" }), h("td", { text: e.source }), h("td", { text: e.note }), h("td", {}, h("button", { class: "btn small warn", type: "button", "aria-label": "Delete entry", onclick: async () => { await api("/gmp/entry/" + e.id, { method: "DELETE" }); load(); }, text: "x" })))))) : null;

      const lp = inp("number", listing.listing_price, { step: "any", required: true }), lc = inp("number", listing.day1_close, { step: "any" }); const msg3 = h("p", { role: "status", class: "notice" });
      const lForm = h("form", { class: "panel", onsubmit: async ev => { ev.preventDefault(); try { await api("/listing/" + id, { method: "PUT", json: { listing_price: Number(lp.value), day1_close: lc.value === "" ? null : Number(lc.value) } }); msg3.textContent = "Saved."; load(); } catch (e) { msg3.className = "err"; msg3.textContent = e.message; } } },
        h("div", { class: "row" }, field("Actual listing price (INR)", lp), field("Day-1 close (INR)", lc)), h("button", { class: "btn primary", type: "submit", text: "Save listing outcome" }), msg3);

      const csv = h("input", { type: "file", accept: ".csv,text/csv" }); const msg4 = h("p", { role: "status", class: "notice" });
      const imp = h("div", { class: "panel" }, h("div", { class: "row" }, field("Import past IPOs (CSV)", csv), h("button", { class: "btn", type: "button", text: "Import", onclick: async () => { if (!csv.files[0]) return; const fd = new FormData(); fd.append("file", csv.files[0]); try { const r = await api("/listing/import", { method: "POST", form: fd }); msg4.textContent = `Imported ${r.imported} row(s). ${r.errors.join(" ")}`; await refreshCompanies(); load(); } catch (e) { msg4.className = "err"; msg4.textContent = e.message; } } }), h("a", { class: "btn ghost", href: "/api/listing/template", text: "Download template" })), msg4);

      const btBlock = bt.status === "ok" ? h("div", {}, h("div", { class: "grid" },
        h("div", { class: "panel stat" }, h("div", { class: "num", text: Math.round(bt.direction_accuracy * 100) + "%" }), h("div", { class: "lbl", text: `direction accuracy (n=${bt.n})` })),
        h("div", { class: "panel stat" }, h("div", { class: "num", text: bt.mae_pp }), h("div", { class: "lbl", text: "mean absolute error (percentage points)" }))),
        scatterChart(bt.points), h("p", { class: "notice", text: "Green = GMP direction matched the listing result. Amber = it did not. Dashed line = perfect prediction." }),
        h("div", { class: "tablewrap" }, h("table", {}, h("tr", {}, ["IPO", "GMP-implied %", "Actual %", "Error (pp)", "Direction"].map(t => h("th", { text: t }))), bt.points.map(p => h("tr", {}, h("td", { text: p.name }), h("td", { class: "num", text: p.predicted_pct }), h("td", { class: "num", text: p.actual_pct }), h("td", { class: "num", text: p.error_pp }), h("td", {}, h("span", { class: "tag " + (p.direction_ok ? "ok" : "bad"), text: p.direction_ok ? "match" : "miss" })))))))
        : h("div", { class: "empty", text: bt.message || "Need more data." });

      body.put(fetchBox, h("h2", { text: "IPO details" }), ipoForm, h("h2", { text: "Grey market premium (GMP)" }), banner, latest,
        hist.length ? lineChart(hist.map(e => ({ x: e.on_date, y: e.gmp })), "GMP history line chart") : null, gTable, gForm,
        h("h2", { text: "Listing outcome" }), lForm, h("h2", { text: "GMP backtest (all stored IPOs)" }), banner.cloneNode(true), btBlock, imp);
      if (on && !autoTried.has(id)) {  // once per visit; the server also waits 5 minutes between fetches
        autoTried.add(id); fetchOut.textContent = "Checking " + st.gmp_source + " for updates...";
        api("/ipo/" + id + "/refresh", { method: "POST" }).then(r => { if (r.refreshed) load(); else fetchOut.textContent = ""; }).catch(() => { fetchOut.textContent = ""; });
      }
    } catch (e) { body.put(errBox(e)); }
  }
  load();
};

pages.compare = async () => {
  const METRICS = [["revenue", "Revenue"], ["ebitda", "EBITDA"], ["pat", "PAT"], ["net_worth", "Net worth"], ["total_borrowings", "Borrowings"], ["eps", "EPS"], ["roe", "ROE"], ["roce", "ROCE"], ["pe_at_upper", "P/E at upper band"], ["debt_to_equity", "Debt-to-equity"], ["pat_margin", "PAT margin"], ["revenue_growth", "Revenue growth"]];
  const out = h("div"); const msg = h("p", { role: "status", class: "err" });
  const cc = state.companies.map(c => h("label", {}, h("input", { type: "checkbox", value: c.id }), " " + c.name));
  const mm = METRICS.map(([k, l]) => h("label", {}, h("input", { type: "checkbox", value: k, checked: ["revenue", "pat", "pe_at_upper"].includes(k) }), " " + l));
  const picked = list => list.map(l => l.firstChild).filter(i => i.checked).map(i => i.value);
  async function go() {
    msg.textContent = ""; const ids = picked(cc), ms = picked(mm);
    if (ids.length < 2 || ids.length > 4) { msg.textContent = "Pick 2 to 4 companies."; return; } if (!ms.length) { msg.textContent = "Pick at least one metric."; return; }
    try {
      const d = await api(`/compare?company_ids=${ids.join(",")}&metrics=${ms.join(",")}`);
      out.put(h("div", { class: "tablewrap" }, h("table", {}, h("tr", {}, h("th", { text: "Metric" }), d.companies.map(c => h("th", { text: c.name }))),
        d.rows.map(r => h("tr", {}, h("td", { text: r.label }), d.companies.map(c => { const v = r.values[String(c.id)]; return h("td", { class: v ? "v-" + (v.status === "verified" ? "verified" : v.status === "auto" ? "auto" : "") : "", title: v ? `FY ${v.fiscal_year} | ${v.status}${v.source_page ? " | p." + v.source_page : ""}${v.formula ? " | " + v.formula : ""}` : "" }, v ? `${v.display} (${v.fiscal_year}${v.status === "auto" ? ", auto" : ""})` : "not found"); })))),
        h("p", { class: "notice", text: d.note + " Green = verified, amber = auto (unverified), white = computed." })));
    } catch (e) { msg.textContent = e.message; }
  }
  view.put(h("h1", { text: "Compare" }), h("p", { class: "sub", text: "Side by side, 2 to 4 companies." }),
    state.companies.length < 2 ? empty("You need at least two companies. Load the demo (it includes two) or upload more filings.") : null,
    h("div", { class: "panel" }, h("h3", { text: "Companies" }), h("div", { class: "row checks" }, cc), h("h3", { text: "Metrics" }), h("div", { class: "row checks" }, mm), h("button", { class: "btn primary", type: "button", onclick: go, text: "Compare" }), msg), out);
};

// ------------------------------------------------------------------ router
const NAV_GROUPS = [["Research", [["dashboard", "Dashboard"], ["upload", "Upload"], ["ask", "Ask"], ["financials", "Financials"]]],
  ["Market", [["ipo", "IPO & GMP"], ["compare", "Compare"]]]];
const nav = document.getElementById("nav");
nav.put(NAV_GROUPS.map(([g, items]) => [h("div", { class: "nav-group", text: g }), items.map(([k, l]) => h("a", { href: "#/" + k, "data-page": k, text: l }))]));

async function route() {
  const key = (location.hash.replace(/^#\//, "") || "dashboard"); const page = pages[key] ? key : "dashboard";
  nav.querySelectorAll("a").forEach(a => a.getAttribute("data-page") === page ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  drawer.hidden = true;
  if (FX.leave) await FX.leave(view);
  loading();
  try { await refreshCompanies(); await pages[page](); FX.enter?.(view); } catch (e) { view.put(errBox(e)); }
  view.focus({ preventScroll: true });
}
window.addEventListener("hashchange", route);
route();
