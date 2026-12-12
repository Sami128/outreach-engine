// Outreach Engine demo UI. No build step, no server: plain ES modules.
import { SAMPLE } from "./sample/data.js";
import { BRAND_FILES, checkBrandFiles } from "./engine/brand.js";
import { leadsFromCSV } from "./engine/csv.js";
import { parseCompetitors } from "./engine/prompts.js";
import { checkEmail, countWords } from "./engine/rules.js";
import { createClient, MODELS } from "./engine/claude.js";
import { runLeadFollowups, runCompetitiveBrief, today } from "./engine/pipeline.js";
import { leadsReport, briefReport } from "./engine/report.js";
import { marked } from "./vendor/marked.esm.js";
import DOMPurify from "./vendor/purify.es.mjs";

const $ = (id) => document.getElementById(id);
const el = (tag, attrs = {}, ...children) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null && c !== false) n.append(c.nodeType ? c : document.createTextNode(String(c)));
  return n;
};

const state = {
  mode: "sample",
  brand: { ...SAMPLE.brand },
  file: "voice-guide.md",
  key: "",
  running: null,
  lastLeads: null,
  lastBrief: null,
};

/* ---------- Mode ---------- */
const NOTES = {
  sample: "You're viewing a recorded run from Dec 8, 2026: five practice leads and three practice competitors, processed by the original version of these agents. The checks shown are run live, in your browser, on the recorded drafts. To run it on your own business, switch to “Run with your own data”.",
  live: "Live mode: the agents run on whatever is in the boxes, using your Anthropic API key. Start with the Setup guide if this is your first run. Drafts are never sent: you review them, then send them yourself.",
};

function setMode(mode) {
  state.mode = mode;
  document.querySelectorAll(".seg button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.mode === mode)));
  $("mode-note").textContent = NOTES[mode];
  $("keypanel").hidden = mode !== "live";
  $("run-leads").textContent = mode === "live" ? "Run lead follow-ups" : "Show the recorded run";
  $("run-brief").textContent = mode === "live" ? "Run competitor brief" : "Show the recorded brief";
  if (mode === "sample") { showRecordedLeads(); showRecordedBrief(); }
  else {
    $("leads-out").replaceChildren(el("p", { class: "fine", text: "Results from your run will appear here." }));
    $("brief-out").replaceChildren(el("p", { class: "fine", text: "Your brief will appear here." }));
  }
}

/* ---------- Tabs ---------- */
function showTab(name) {
  document.querySelectorAll(".tabs [role=tab]").forEach((t) => {
    const on = t.dataset.tab === name;
    t.setAttribute("aria-selected", String(on));
    t.tabIndex = on ? 0 : -1;
    $(t.getAttribute("aria-controls")).hidden = !on;
  });
}

/* ---------- Key + settings ---------- */
function loadSettings() {
  $("model").append(...MODELS.map((m) => el("option", { value: m.id, text: m.label })));
  try {
    const k = sessionStorage.getItem("oe-key");
    if (k) { $("api-key").value = k; $("remember-key").checked = true; }
  } catch { /* storage unavailable */ }
}
function currentKey() {
  const k = $("api-key").value.trim();
  try {
    if ($("remember-key").checked && k) sessionStorage.setItem("oe-key", k);
    else sessionStorage.removeItem("oe-key");
  } catch { /* storage unavailable */ }
  return k;
}

/* ---------- Brand brain editor ---------- */
function renderFileList() {
  const list = $("filelist");
  list.replaceChildren(...BRAND_FILES.map((f) => {
    const filled = String(state.brand[f.id] ?? "").trim().length > 0;
    return el("button", {
      type: "button", role: "option", "aria-selected": String(f.id === state.file),
      onclick: () => { state.file = f.id; renderFileList(); renderEditor(); },
    }, f.label, el("small", { text: `${f.id}${f.required ? " · required" : " · optional"}${filled ? "" : " · empty"}` }));
  }));
}
function renderEditor() {
  const meta = BRAND_FILES.find((f) => f.id === state.file);
  $("file-hint").textContent = `${meta.id}: ${meta.hint}`;
  $("file-text").value = state.brand[state.file] ?? "";
  renderBrandProblems();
}
function renderBrandProblems() {
  const problems = checkBrandFiles(state.brand);
  $("brand-problems").replaceChildren(...problems.map((p) => el("li", { text: p })));
}

/* ---------- Helpers ---------- */
function download(name, text, type = "text/markdown") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = el("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function copy(text, button) {
  try { await navigator.clipboard.writeText(text); flash(button, "Copied"); }
  catch { flash(button, "Copy failed"); }
}
function flash(button, msg) {
  const old = button.textContent; button.textContent = msg;
  setTimeout(() => { button.textContent = old; }, 1400);
}
function gmailUrl(to, subject, body) {
  const p = new URLSearchParams({ view: "cm", fs: "1", su: subject, body });
  if (to) p.set("to", to);
  return `https://mail.google.com/mail/?${p}`;
}
function usageLine(u) {
  if (!u) return "";
  const n = (x) => x.toLocaleString();
  return `Usage: ${n(u.input_tokens)} input tokens (${n(u.cache_read_input_tokens)} read from cache), ${n(u.output_tokens)} output tokens, ${u.web_search_requests} web searches.`;
}
function readFile(file) { return file.text(); }

DOMPurify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A") {
    const href = node.getAttribute("href") || "";
    if (!/^https:\/\//i.test(href)) node.removeAttribute("href");
    node.setAttribute("target", "_blank");
    node.setAttribute("rel", "noopener noreferrer");
  }
});
function renderMarkdown(md) {
  // Turn bare (https://…) URLs into links, then sanitize: model and web text is never trusted markup.
  const linked = md.replace(/\((https:\/\/[^\s)]+)\)/g, "([source]($1))");
  const html = marked.parse(linked, { gfm: true, breaks: true });
  const clean = DOMPurify.sanitize(html, { FORBID_TAGS: ["style", "form", "input", "button", "textarea", "select", "img", "iframe"], FORBID_ATTR: ["style"] });
  const div = el("div", { class: "md" });
  div.innerHTML = clean;
  return div;
}

/* ---------- Lead follow-ups ---------- */
function refreshLeadStatus() {
  const { leads, warnings } = leadsFromCSV($("leads-csv").value);
  const s = $("leads-status");
  s.className = "status" + (warnings.length && !leads.length ? " warn" : "");
  s.textContent = `${leads.length} lead${leads.length === 1 ? "" : "s"} ready${warnings.length ? ` · ${warnings.join(" ")}` : ""}`;
  return { leads, warnings };
}

function checksList(checks) {
  return el("ul", { class: "checks", "aria-label": "Code checks" }, checks.map((c) =>
    el("li", { class: c.pass ? "ok" : "bad" },
      el("span", { class: "ic", "aria-hidden": "true", text: c.pass ? "✓" : "✗" }),
      el("span", {}, el("span", { class: "sr-only", text: c.pass ? "Passed: " : "Failed: " }), c.label, " ", el("span", { class: "det", text: `(${c.detail})` })))));
}

function icpBadge(v) {
  return el("span", { class: `badge ${String(v).toLowerCase()}`, text: `ICP: ${v}` });
}

function leadCard(r, recorded) {
  if (r.error) {
    return el("article", { class: "lead" },
      el("header", {}, el("h3", { text: `${r.lead.name} · ${r.lead.company}` })),
      el("p", { class: "err", text: `Not processed: ${r.error}` }));
  }
  const o = r.output;
  const research = o.research?.length
    ? el("ul", { class: "research" }, o.research.map((x) => el("li", {}, x.finding, " ", el("a", { href: /^https:\/\//.test(x.url) ? x.url : null, target: "_blank", rel: "noopener noreferrer", text: "source" }))))
    : el("p", { text: o.research_note || "Nothing found publicly. Angle built from the lead's notes." });

  const subjBtn = el("button", { type: "button", class: "ghost", onclick: (e) => copy(`Subject: ${o.subject}\n\n${o.body}`, e.currentTarget) }, "Copy");
  const gmail = el("a", { class: "ghost-link", href: gmailUrl(r.lead.email, o.subject, o.body), target: "_blank", rel: "noopener noreferrer" }, "Open in Gmail");

  return el("article", { class: "lead" },
    el("header", {},
      el("h3", { text: `${r.lead.name} · ${r.lead.company}` }),
      icpBadge(o.icp_match),
      r.attempts > 1 ? el("span", { class: "badge", text: "Fixed once automatically" }) : null,
      el("span", { class: "src", text: r.lead.source })),
    el("div", { class: "grid" },
      el("dl", {},
        el("dt", { text: "Why this match" }), el("dd", { text: o.icp_reason }),
        el("dt", { text: "Research" }), el("dd", {}, research),
        el("dt", { text: "Angle" }), el("dd", { text: o.angle }),
        el("dt", { text: "Offer" }), el("dd", {}, el("strong", { text: o.offer }), o.offer_reason ? ` - ${o.offer_reason}` : "")),
      el("div", {},
        el("div", { class: "email" },
          el("p", { class: "subj", text: `Subject: ${o.subject}` }),
          el("p", { class: "body", text: o.body }),
          el("div", { class: "row" }, subjBtn, gmail, el("span", { class: "status", text: `${countWords(o.body)} words` }))),
        checksList(r.checks),
        r.queries?.length ? el("details", { class: "q" }, el("summary", { text: `${r.queries.length} web searches` }), el("ul", {}, r.queries.map((q) => el("li", { text: q })))) : null,
        recorded ? el("p", { class: "fine", text: "Recorded run: research came from the original Claude version, so link verification isn't shown here." }) : null)));
}

function renderLeads(run, recorded) {
  const ok = run.results.filter((r) => r.output);
  const count = (v) => ok.filter((r) => r.output.icp_match === v).length;
  const checks = ok.flatMap((r) => r.checks);
  const passedDrafts = ok.filter((r) => r.checks.every((c) => c.pass)).length;
  const hottest = ok.find((r) => r.output.icp_match === "Yes") ?? ok.find((r) => r.output.icp_match === "Partial");
  const report = recorded ? SAMPLE.recorded.leadsReport : leadsReport(run);

  $("leads-out").replaceChildren(
    el("div", { class: "summary" },
      el("strong", { text: `${run.results.length} leads · ${count("Yes")} Yes / ${count("Partial")} Partial / ${count("No")} No` }),
      el("span", { text: `${passedDrafts} of ${ok.length} drafts pass every check (${checks.filter((c) => c.pass).length}/${checks.length} checks)` }),
      hottest ? el("span", { text: `Hottest: ${hottest.lead.name} (${hottest.lead.company})` }) : null,
      el("button", { type: "button", class: "ghost", onclick: () => download(`lead-followups-${run.date}.md`, report) }, "Download report (.md)"),
      run.usage ? el("span", { class: "usage", text: usageLine(run.usage) }) : null),
    ...run.results.map((r) => leadCard(r, recorded)));
}

function showRecordedLeads() {
  const results = SAMPLE.recorded.leads.map((r) => ({
    ...r,
    checks: checkEmail({ subject: r.output.subject, body: r.output.body, icpMatch: r.output.icp_match }, SAMPLE.brand),
    attempts: 1,
  }));
  renderLeads({ date: SAMPLE.recorded.date, results }, true);
}

async function runLeads() {
  if (state.mode === "sample") { showRecordedLeads(); return; }
  const { leads } = refreshLeadStatus();
  const problems = checkBrandFiles(state.brand);
  const out = $("leads-out");
  if (!leads.length) { out.replaceChildren(el("p", { class: "err", text: "Add at least one lead first." })); return; }
  if (problems.length) { out.replaceChildren(el("p", { class: "err", text: `Fix the brand brain first: ${problems.join(" ")}` })); return; }
  let client;
  try { client = createClient({ apiKey: currentKey(), model: $("model").value }); }
  catch (e) { out.replaceChildren(el("p", { class: "err", text: e.message })); $("api-key").focus(); return; }

  const ctl = new AbortController();
  state.running = ctl;
  setRunning("leads", true);
  out.replaceChildren();
  try {
    const run = await runLeadFollowups({
      leads, brandFiles: state.brand, client, date: today(), signal: ctl.signal, maxSearches: Number($("searches").value),
      onProgress: (p) => {
        const what = { researching: "researching", searching: `searching: “${p.query}”`, fixing: "fixing a failed check", done: "done" }[p.stage];
        $("leads-progress").textContent = `Lead ${p.index + 1} of ${p.total} · ${p.lead.name} · ${what}`;
      },
    });
    state.lastLeads = run;
    renderLeads(run, false);
    $("leads-progress").textContent = "Finished.";
  } catch (e) {
    $("leads-progress").textContent = "";
    out.replaceChildren(el("p", { class: "err", text: e.name === "AbortError" ? "Stopped." : e.message }));
  } finally { setRunning("leads", false); }
}

/* ---------- Competitive brief ---------- */
function refreshCompStatus() {
  const comps = parseCompetitors($("competitors").value);
  const s = $("comp-status");
  s.className = "status" + (comps.length > 3 ? " warn" : "");
  s.textContent = `${comps.length} competitor${comps.length === 1 ? "" : "s"}${comps.length > 3 ? " · only the first 3 will be researched" : ""}`;
  return comps.slice(0, 3);
}

function showRecordedBrief() {
  $("brief-out").replaceChildren(
    el("div", { class: "summary" },
      el("strong", { text: "Recorded brief · week of 2026-12-08" }),
      el("button", { type: "button", class: "ghost", onclick: () => download("competitive-brief-2026-12-08.md", SAMPLE.recorded.briefReport) }, "Download (.md)")),
    renderMarkdown(SAMPLE.recorded.briefReport));
}

async function runBrief() {
  const out = $("brief-out");
  if (state.mode === "sample") { showRecordedBrief(); return; }
  const comps = refreshCompStatus();
  const problems = checkBrandFiles(state.brand);
  if (!comps.length) { out.replaceChildren(el("p", { class: "err", text: "Add at least one competitor first." })); return; }
  if (problems.length) { out.replaceChildren(el("p", { class: "err", text: `Fix the brand brain first: ${problems.join(" ")}` })); return; }
  let client;
  try { client = createClient({ apiKey: currentKey(), model: $("model").value }); }
  catch (e) { out.replaceChildren(el("p", { class: "err", text: e.message })); $("api-key").focus(); return; }

  const ctl = new AbortController();
  state.running = ctl;
  setRunning("brief", true);
  out.replaceChildren();
  try {
    const run = await runCompetitiveBrief({
      competitors: comps, brandFiles: state.brand, client, date: today(), signal: ctl.signal, maxSearches: Number($("searches").value),
      onProgress: (p) => {
        const what = { researching: "researching", searching: `searching: “${p.query}”`, fixing: "fixing a failed check", writing: "writing the summary" }[p.stage];
        $("brief-progress").textContent = `Step ${p.index + 1} of ${p.total} · ${p.name} · ${what}`;
      },
    });
    state.lastBrief = run;
    const md = briefReport(run);
    out.replaceChildren(
      el("div", { class: "summary" },
        el("strong", { text: `Brief · week of ${run.date}` }),
        el("button", { type: "button", class: "ghost", onclick: () => download(`competitive-brief-${run.date}.md`, md) }, "Download (.md)"),
        el("span", { class: "usage", text: usageLine(run.usage) })),
      ...run.findings.filter((f) => f.checks).map((f) => el("div", { class: "compchecks" }, el("strong", { text: `${f.name}:` }), checksList(f.checks))),
      renderMarkdown(md));
    $("brief-progress").textContent = "Finished.";
  } catch (e) {
    $("brief-progress").textContent = "";
    out.replaceChildren(el("p", { class: "err", text: e.name === "AbortError" ? "Stopped." : e.message }));
  } finally { setRunning("brief", false); }
}

function setRunning(which, on) {
  $(`run-${which}`).disabled = on;
  $(`stop-${which}`).hidden = !on;
  document.querySelectorAll(".seg button").forEach((b) => { b.disabled = on; });
  if (!on) state.running = null;
}

/* ---------- Wire up ---------- */
function init() {
  loadSettings();
  $("leads-csv").value = SAMPLE.leadsCsv;
  $("competitors").value = SAMPLE.competitors;
  refreshLeadStatus();
  refreshCompStatus();
  renderFileList();
  renderEditor();
  setMode("sample");

  document.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
  document.querySelectorAll(".tabs [role=tab]").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));
  $("panel-leads").closest("main").querySelector(".tabs").addEventListener("keydown", (e) => {
    const tabs = [...document.querySelectorAll(".tabs [role=tab]")];
    const i = tabs.indexOf(document.activeElement);
    if (i < 0 || !["ArrowRight", "ArrowLeft"].includes(e.key)) return;
    const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    next.focus(); showTab(next.dataset.tab);
  });
  document.addEventListener("click", (e) => {
    const link = e.target.closest("[data-tab-link]");
    if (link) { e.preventDefault(); showTab(link.dataset.tabLink); $("tab-" + link.dataset.tabLink).focus(); }
  });

  $("toggle-key").addEventListener("click", (e) => {
    const input = $("api-key"); const show = input.type === "password";
    input.type = show ? "text" : "password";
    e.currentTarget.textContent = show ? "Hide" : "Show";
    e.currentTarget.setAttribute("aria-pressed", String(show));
  });
  $("remember-key").addEventListener("change", currentKey);

  $("leads-csv").addEventListener("input", refreshLeadStatus);
  $("leads-file").addEventListener("change", async (e) => {
    const f = e.target.files?.[0]; if (!f) return;
    $("leads-csv").value = await readFile(f); refreshLeadStatus(); e.target.value = "";
  });
  $("leads-sample").addEventListener("click", () => { $("leads-csv").value = SAMPLE.leadsCsv; refreshLeadStatus(); });
  $("leads-template").addEventListener("click", () => download("lead-list-template.csv", SAMPLE.templateCsv, "text/csv"));
  $("run-leads").addEventListener("click", runLeads);
  $("stop-leads").addEventListener("click", () => state.running?.abort());

  $("competitors").addEventListener("input", refreshCompStatus);
  $("comp-sample").addEventListener("click", () => { $("competitors").value = SAMPLE.competitors; refreshCompStatus(); });
  $("run-brief").addEventListener("click", runBrief);
  $("stop-brief").addEventListener("click", () => state.running?.abort());

  $("file-text").addEventListener("input", (e) => { state.brand[state.file] = e.target.value; renderBrandProblems(); });
  $("file-text").addEventListener("change", renderFileList);
  $("brand-files").addEventListener("change", async (e) => {
    const unknown = [];
    for (const f of e.target.files ?? []) {
      const id = BRAND_FILES.find((b) => b.id === f.name.toLowerCase())?.id;
      if (id) state.brand[id] = await readFile(f); else unknown.push(f.name);
    }
    e.target.value = "";
    renderFileList(); renderEditor();
    if (unknown.length) $("brand-problems").prepend(el("li", { text: `Not used (name must match one of the files listed): ${unknown.join(", ")}` }));
  });
  $("brand-download").addEventListener("click", () => download(state.file, state.brand[state.file] ?? ""));
  $("brand-reset").addEventListener("click", () => { state.brand = { ...SAMPLE.brand }; renderFileList(); renderEditor(); });
  $("brand-clear").addEventListener("click", () => {
    state.brand = Object.fromEntries(BRAND_FILES.map((f) => [f.id, ""]));
    renderFileList(); renderEditor();
  });
}

init();
