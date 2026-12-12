// CSV parsing for lead lists. Works in the browser and in Node (tests).

/** Parse CSV text into an array of rows (arrays of strings). Handles quotes, escaped quotes and CRLF. */
export function parseCSV(text) {
  const rows = [];
  let row = [];
  let field = "";
  let inQuotes = false;
  const s = String(text ?? "").replace(/^﻿/, "");

  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (inQuotes) {
      if (c === '"') {
        if (s[i + 1] === '"') { field += '"'; i++; }
        else inQuotes = false;
      } else field += c;
      continue;
    }
    if (c === '"') inQuotes = true;
    else if (c === ",") { row.push(field); field = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && s[i + 1] === "\n") i++;
      row.push(field); field = "";
      rows.push(row); row = [];
    } else field += c;
  }
  if (field !== "" || row.length) { row.push(field); rows.push(row); }
  return rows.filter((r) => r.some((cell) => cell.trim() !== ""));
}

const REQUIRED = ["name", "company", "role", "source", "notes"];
const OPTIONAL = ["email", "status"];

/**
 * Turn CSV text into lead objects.
 * Required columns: Name, Company, Role, Source, Notes (any order, any case).
 * Optional: Email, Status. When a Status column exists, only rows with Status "New" are processed,
 * matching the Google Sheet workflow in the Cowork version.
 */
export function leadsFromCSV(text) {
  const rows = parseCSV(text);
  const warnings = [];
  if (rows.length === 0) return { leads: [], warnings: ["The lead list is empty."], skipped: 0 };

  const header = rows[0].map((h) => h.trim().toLowerCase());
  const missing = REQUIRED.filter((col) => !header.includes(col));
  if (missing.length) {
    return {
      leads: [],
      warnings: [`Missing column${missing.length > 1 ? "s" : ""}: ${missing.map(cap).join(", ")}. The first row must name the columns: Name, Company, Role, Source, Notes.`],
      skipped: 0,
    };
  }

  const idx = Object.fromEntries([...REQUIRED, ...OPTIONAL].map((c) => [c, header.indexOf(c)]));
  const hasStatus = idx.status >= 0;
  let skipped = 0;
  const leads = [];

  rows.slice(1).forEach((r, n) => {
    const get = (c) => (idx[c] >= 0 ? (r[idx[c]] ?? "").trim() : "");
    if (hasStatus && get("status") && get("status").toLowerCase() !== "new") { skipped++; return; }
    const lead = {
      name: get("name"), company: get("company"), role: get("role"),
      source: get("source"), notes: get("notes"), email: get("email"),
    };
    if (!lead.name && !lead.company) { skipped++; return; }
    if (looksLikeTemplate(lead)) { skipped++; warnings.push(`Row ${n + 2} still has template placeholders, so it was skipped.`); return; }
    if (!lead.notes) warnings.push(`${lead.name || "Row " + (n + 2)} has no Notes. Add one line of context for a sharper draft.`);
    leads.push(lead);
  });

  if (leads.length === 0 && warnings.length === 0) warnings.push("No leads to process. With a Status column, only rows marked New are used.");
  return { leads, warnings, skipped };
}

function looksLikeTemplate(lead) {
  return Object.values(lead).some((v) => /^\[.*\]$/.test(v));
}

function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1); }
