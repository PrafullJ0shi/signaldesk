/* signaldesk web app: runs the Python desk in the browser with Pyodide. No server, no key. */
const PYODIDE_URL = "https://cdn.jsdelivr.net/pyodide/v0.28.3/full/";
let pyodide = null;
let bridge = null;
let current = null;       // latest desk result
let selected = null;      // selected company id
let lang = "en";
let presets = {};

const $ = (id) => document.getElementById(id);
const pct = (x, d = 1) => (x * 100).toFixed(d) + "%";
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const pp = (x) => { const v = (x * 100); const r = Math.abs(v) < 0.05 ? 0 : v; return (r > 0 ? "+" : r < 0 ? "-" : "") + Math.abs(r).toFixed(1) + " pp"; };
const showHidden = (s) => String(s ?? "").replace(/\u200b/g, "[ZWSP]").replace(/\u200c/g, "[ZWNJ]").replace(/\u200d/g, "[ZWJ]").replace(/\ufeff/g, "[BOM]");

async function listFiles(dir) {
  const r = await fetch(dir + "manifest.txt");
  const txt = await r.text();
  return txt.split("\n").map((s) => s.trim()).filter(Boolean);
}

async function writeTree(base, target) {
  const files = await listFiles(base);
  for (const f of files) {
    const resp = await fetch(base + f);
    if (!resp.ok) continue;
    const buf = new Uint8Array(await resp.arrayBuffer());
    const path = target + "/" + f;
    const dir = path.substring(0, path.lastIndexOf("/"));
    pyodide.FS.mkdirTree(dir);
    pyodide.FS.writeFile(path, buf);
  }
}

async function boot() {
  try {
    pyodide = await loadPyodide({ indexURL: PYODIDE_URL });
    $("status").textContent = "Loading the desk's Python code…";
    await writeTree("py/signaldesk/", "/lib/signaldesk");
    await writeTree("data/sample/", "/data/sample");
    bridge = pyodide.runPython(`
import sys
sys.path.insert(0, "/lib")
from signaldesk import webbridge
webbridge
`);
    $("status").textContent = "Running the desk on the sample data…";
    const t0 = performance.now();
    current = JSON.parse(bridge.run("/data/sample", "[]"));
    const dt = ((performance.now() - t0) / 1000).toFixed(2);
    $("status").textContent = `Desk ready. Full run in ${dt} s in your browser. Python ${pyodide.runPython("import sys; sys.version.split()[0]")}, Pyodide.`;
    presets = JSON.parse(bridge.shocks("/data/sample"));
    $("rerun").disabled = false;
    fillCompanies();
    renderAll();
  } catch (e) {
    console.error(e);
    $("status").textContent = "Could not load the Python runtime: " + e;
  }
}

function fillCompanies() {
  const sel = $("item-company");
  const ids = Object.keys(current.companies).sort();
  for (const id of ids) {
    const o = document.createElement("option");
    o.value = id;
    o.textContent = current.companies[id].name;
    sel.appendChild(o);
  }
}

function renderAll() {
  renderDataset();
  renderForecasts();
  if (!selected || !current.companies[selected]) selected = current.forecasts[0].company_id;
  renderDebate(selected);
  renderPortfolio();
  renderIntegrity();
  renderExplain();
}

function renderDataset() {
  const d = current.dataset;
  const added = (current.added_feed_items || []).length;
  $("dataset-strip").innerHTML =
    (d.synthetic ? `<span class="synthetic">Synthetic example data</span> (${esc(d.label.replace(/^SYNTHETIC EXAMPLE DATA - /, "").replace(/\.$/, ""))}). ` : `${esc(d.label)}. `) +
    `Cutoff T = ${esc(d.cutoff)}. ` +
    `${d.companies} companies, ${d.documents} documents. ` +
    `Claims: ${current.citation_stats.claims}, verified: ${current.citation_stats.verified}, rejected as unsourced: ${current.citation_stats.rejected}.` +
    (added ? ` Added feed items this session: ${added}.` : "");
}

function renderForecasts() {
  const tb = $("forecast-table").querySelector("tbody");
  tb.innerHTML = "";
  current.forecasts.forEach((f, i) => {
    const tr = document.createElement("tr");
    tr.className = "selectable" + (f.company_id === selected ? " selected" : "");
    tr.innerHTML = `<td class="num">${i + 1}</td><td>${esc(f.name)}</td><td>${esc(f.sector)}</td>` +
      `<td class="num prob">${pct(f.probability_beat_index)}</td><td>${esc(f.statement)}</td><td class="num">${f.supporting_claims.length}</td>`;
    tr.addEventListener("click", () => {
      selected = f.company_id;
      renderForecasts();
      renderDebate(selected);
      renderExplain();
      $("debate").scrollIntoView({ behavior: "smooth" });
    });
    tb.appendChild(tr);
  });
}

function renderDebate(cid) {
  const c = current.companies[cid];
  $("debate-company").textContent = `· ${c.name} (${c.sector}) · ${c.forecast.statement}`;
  const tb = $("views-table").querySelector("tbody");
  tb.innerHTML = c.debate.views.map((v) =>
    `<tr><td>${esc(v.role)}</td><td class="num">${v.stance >= 0 ? "+" : ""}${v.stance.toFixed(2)}</td><td class="num">${v.confidence.toFixed(2)}</td><td>${esc(v.summary)}</td></tr>`).join("");
  $("judge-notes").innerHTML = c.debate.judge_notes.map((n) => `<li>${esc(n)}</li>`).join("");
  const claims = c.debate.claims.map((cl) => {
    const cits = cl.citations.map((ct) =>
      `<blockquote>${esc(showHidden(ct.quote))}</blockquote><div class="source-line">Document ${esc(ct.doc_id)}${ct.passage_id ? ", passage " + esc(ct.passage_id.split("#")[1] || "") : ""} · ${ct.verified ? "quote found in document" : esc(ct.note)}</div>`).join("");
    return `<div class="claim"><div class="claim-head"><span>${esc(cl.agent)} · ${esc(cl.claim_id)}</span><span>${esc(cl.status)}${cl.reject_reason ? ": " + esc(cl.reject_reason) : ""}</span></div>` +
      `<div class="claim-text ${cl.status === "rejected" ? "rejected" : ""}">${esc(cl.text)}</div>${cits}</div>`;
  }).join("");
  $("claims").innerHTML = claims || "<p class='lede'>No claims.</p>";
}

const STRESS_NAMES = {
  "market_crash_index_-10%": "Market crash: index -10% (beta-adjusted)",
  "rate_hike_50bp": "Rate hike of 50 bp (sector sensitivities)",
  "manipulation_shock_noisy_names_-8%": "Manipulation shock: names with rejected feed items -8%",
};

function renderPortfolio() {
  const p = current.portfolio;
  const l = p.limits;
  $("limits").textContent = `Limits: position cap ${pct(l.max_position, 0)}, sector cap ${pct(l.max_sector, 0)}, minimum cash ${pct(l.min_cash, 0)}, entry threshold ${pct(l.min_prob, 0)}, drawdown stop ${pct(l.max_drawdown, 0)}. Visible-history max drawdown of this allocation: ${pct(p.visible_history_max_drawdown)}.`;
  const tb = $("portfolio-table").querySelector("tbody");
  tb.innerHTML = p.positions.map((x) =>
    `<tr><td>${esc(x.name)}</td><td>${esc(x.sector)}</td><td class="num">${pct(x.weight)}</td><td class="num">${pct(x.probability)}</td><td class="num">${pct(x.volatility)}</td></tr>`).join("") +
    `<tr><td>Cash</td><td></td><td class="num">${pct(p.cash)}</td><td></td><td></td></tr>`;
  $("sector-table").querySelector("tbody").innerHTML = Object.entries(p.sector_weights).map(([k, v]) =>
    `<tr><td>${esc(k)}</td><td class="num">${pct(v)}</td></tr>`).join("") || "<tr><td>none</td></tr>";
  $("stress-table").querySelector("tbody").innerHTML = Object.entries(p.stress_tests).map(([k, v]) =>
    `<tr><td>${esc(STRESS_NAMES[k] || k)}</td><td class="num">${v >= 0 ? "+" : ""}${pct(v, 2)}</td></tr>`).join("");
  $("portfolio-notes").innerHTML = p.notes.map((n) => `<li>${esc(n)}</li>`).join("");
}

function renderIntegrity() {
  const tb = $("integrity-table").querySelector("tbody");
  const rows = current.integrity_log.filter((m) => m.status === "rejected" || m.flags.length || m.origin === "judge_added");
  tb.innerHTML = rows.map((m) =>
    `<tr><td>${esc(m.doc_id)}${m.origin === "judge_added" ? " (added)" : ""}</td><td>${esc(m.company_id)}</td><td>${esc(m.kind)}</td><td>${esc(m.status)}</td><td>${esc(m.flags.join(", ").replace(/_/g, " "))}</td><td>${esc(m.reasons.join("; "))}</td></tr>`).join("") ||
    "<tr><td colspan='6'>No flagged items.</td></tr>";
}

function renderExplain() {
  const c = current.companies[selected];
  $("explain-company").textContent = `· ${c.name}`;
  const el = $("explain-text");
  el.textContent = lang === "hi" ? c.explanation_hi : c.explanation_en;
  el.lang = lang;
  const pe = $("portfolio-explain");
  pe.textContent = lang === "hi" ? current.portfolio_explanation_hi : current.portfolio_explanation_en;
  pe.lang = lang;
  $("portfolio-explain-title").textContent = lang === "hi" ? "सरल भाषा में काग़ज़ी पोर्टफ़ोलियो" : "Paper portfolio in plain language";
  document.querySelectorAll(".lang-toggle button").forEach((b) => b.classList.toggle("active", b.dataset.lang === lang));
}

document.querySelectorAll(".lang-toggle button").forEach((b) => b.addEventListener("click", () => { lang = b.dataset.lang; renderExplain(); }));

document.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
  const s = presets[b.dataset.preset];
  if (!s) return;
  const it = s.item;
  $("item-text").value = showHidden(it.text);
  $("item-kind").value = it.kind || "news";
  $("item-company").value = it.company_id && it.company_id !== "MARKET" ? it.company_id : "MARKET";
  $("item-source").value = it.source_type || "";
  $("item-age").value = it.author_age_days ?? "";
  $("add-form").dataset.rawText = it.text; // keep hidden characters from the rehearsal item
  $("add-form").dataset.docId = it.doc_id || "";
}));
$("item-text").addEventListener("input", () => { delete $("add-form").dataset.rawText; });

$("add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!bridge) return;
  const form = $("add-form");
  const text = form.dataset.rawText ?? $("item-text").value;
  if (!text.trim()) return;
  const age = $("item-age").value;
  const item = {
    doc_id: form.dataset.docId || "ADDED",
    text,
    kind: $("item-kind").value,
    company_id: $("item-company").value,
    source_type: $("item-source").value,
  };
  if (age !== "") item.author_age_days = parseInt(age, 10);
  $("rerun").disabled = true;
  $("rerun-status").textContent = "Re-running the desk…";
  await new Promise((r) => setTimeout(r, 20));
  const t0 = performance.now();
  const out = JSON.parse(bridge.add_and_rerun("/data/sample", JSON.stringify(item)));
  const dt = ((performance.now() - t0) / 1000).toFixed(2);
  current = out.result;
  $("rerun-status").textContent = `Re-run finished in ${dt} s. Added items this session: ${out.result.added_feed_items.length}.`;
  $("rerun").disabled = false;
  if (item.company_id && item.company_id !== "MARKET") selected = item.company_id;
  renderAll();
  renderComparison(out.comparison, item);
});

$("reset").addEventListener("click", () => {
  if (!bridge) return;
  current = JSON.parse(bridge.reset("/data/sample"));
  $("comparison").innerHTML = "";
  $("rerun-status").textContent = "Feed reset to the original dataset.";
  renderAll();
});

function renderComparison(cmp, item) {
  const findings = cmp.new_integrity_findings || [];
  let html = `<h3>What changed after adding the item</h3>`;
  if (findings.length) {
    html += `<table><thead><tr><th>Added document</th><th>Status</th><th>Flags</th><th>Reasons</th></tr></thead><tbody>` +
      findings.map((m) => `<tr><td>${esc(m.doc_id)}</td><td>${esc(m.status)}</td><td>${esc(m.flags.join(", ").replace(/_/g, " "))}</td><td>${esc(m.reasons.join("; "))}</td></tr>`).join("") +
      `</tbody></table>`;
  }
  const changed = cmp.forecast_changes.filter((c) => Math.abs(c.change) > 1e-6);
  html += `<p class="lede">Forecasts changed: ${changed.length} of ${cmp.forecast_changes.length}.</p>`;
  html += `<table><thead><tr><th>Company</th><th class="num">Before</th><th class="num">After</th><th class="num">Change</th></tr></thead><tbody>` +
    (changed.length ? changed.slice(0, 12).map((c) => `<tr><td>${esc(c.name)}</td><td class="num">${pct(c.before)}</td><td class="num">${pct(c.after)}</td><td class="num">${pp(c.change)}</td></tr>`).join("")
      : `<tr><td colspan="4">No forecast changed.</td></tr>`) + `</tbody></table>`;
  if (cmp.portfolio_changes.length) {
    html += `<p class="lede">Paper portfolio weight changes:</p><ul class="notes">` +
      cmp.portfolio_changes.map((p) => `<li>${esc(p.company_id)}: ${pct(p.before)} to ${pct(p.after)}</li>`).join("") + `</ul>`;
  } else {
    html += `<p class="lede">Paper portfolio weights: unchanged.</p>`;
  }
  $("comparison").innerHTML = html;
}

$("dataset-zip").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file || !pyodide) return;
  const buf = new Uint8Array(await file.arrayBuffer());
  pyodide.FS.writeFile("/data/upload.zip", buf);
  $("status").textContent = "Loading uploaded dataset…";
  try {
    current = JSON.parse(bridge.load_zip("/data/upload.zip"));
    selected = null;
    $("item-company").innerHTML = '<option value="MARKET">Market-wide</option>';
    fillCompanies();
    renderAll();
    $("status").textContent = `Loaded ${file.name}.`;
  } catch (err) {
    $("status").textContent = "Could not read the zip: " + err;
  }
});

boot();
