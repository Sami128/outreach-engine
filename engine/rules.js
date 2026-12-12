// Deterministic checks on what the model produced. The model writes; code verifies.
// Every draft and every research link goes through these before it is shown as "passed".

import { parseAvoidWords, parseOffers } from "./brand.js";

export const LIMITS = { maxWords: 150, maxSubjectWords: 6 };

export function countWords(text) {
  return String(text ?? "").split(/\s+/).filter((t) => /[\p{L}\p{N}]/u.test(t)).length;
}

/** Normalize a URL so http/https, "www." and trailing slashes don't cause false mismatches. */
export function normalizeUrl(u) {
  try {
    const url = new URL(String(u).trim());
    const host = url.hostname.replace(/^www\./, "").toLowerCase();
    const path = url.pathname.replace(/\/+$/, "");
    return `${host}${path}${url.search}`;
  } catch {
    return String(u ?? "").trim().toLowerCase();
  }
}

function escapeRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }

function mentions(text, word) {
  return new RegExp(`(^|[^\\p{L}])${escapeRe(word)}([^\\p{L}]|$)`, "iu").test(text);
}

/** Paragraphs of an email body, without a short sign-off line like "Sami" or "- Sami". */
function paragraphs(body) {
  const ps = String(body ?? "").split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  while (ps.length > 1 && countWords(ps[ps.length - 1]) <= 3 && !/\?/.test(ps[ps.length - 1])) ps.pop();
  return ps;
}

/**
 * Check one draft email against the voice guide and the follow-up rules.
 * Returns a list of { id, label, pass, detail }.
 */
export function checkEmail({ subject, body, icpMatch }, brandFiles, limits = LIMITS) {
  const avoid = parseAvoidWords(brandFiles["voice-guide.md"]);
  const offers = parseOffers(brandFiles["offers.md"]);
  const text = `${subject ?? ""}\n${body ?? ""}`;
  const words = countWords(body);
  const subjectWords = countWords(subject);
  const ps = paragraphs(body);
  const closing = ps[ps.length - 1] ?? "";
  const closingQuestions = (closing.match(/\?/g) || []).length;
  const pitched = offers.filter((o) => o.keywords.some((k) => mentions(text, k)));
  const usedAvoid = avoid.filter((w) => mentions(text, w));
  const opener = ps[0] ?? "";

  const checks = [
    { id: "word_limit", label: `Body under ${limits.maxWords} words`, pass: words > 0 && words < limits.maxWords, detail: `${words} words` },
    { id: "subject_length", label: `Subject ${limits.maxSubjectWords} words or fewer`, pass: subjectWords > 0 && subjectWords <= limits.maxSubjectWords, detail: `${subjectWords} words` },
    { id: "avoid_words", label: "No words from the voice guide's Avoid list", pass: usedAvoid.length === 0, detail: usedAvoid.length ? `Uses: ${usedAvoid.join(", ")}` : `Checked ${avoid.length} words` },
    { id: "specific_opener", label: 'Opens with an observation, not "hope this finds you well"', pass: !/hope (this|you|it)[^.?!]{0,30}(find|well|great)/i.test(opener), detail: truncate(opener, 48) },
    { id: "one_cta", label: "Ends with one call to action", pass: closingQuestions <= 1 && closing.length > 0, detail: closingQuestions > 1 ? `${closingQuestions} questions in the closing` : truncate(closing, 48) },
  ];

  if (icpMatch === "No") {
    checks.push({ id: "no_pitch", label: "No pitch for a non-ICP lead", pass: pitched.length === 0, detail: pitched.length ? `Pitches: ${pitched.map((o) => o.name).join(", ")}` : "No offer named" });
  } else {
    checks.push({ id: "one_offer", label: "Pitches one offer only", pass: pitched.length <= 1, detail: pitched.length ? pitched.map((o) => o.name).join(", ") : "No offer named" });
  }
  return checks;
}

/**
 * Every research link must come from a page the web search tool actually returned in this run.
 * Catches invented or misremembered URLs. "Nothing found publicly" with no links passes.
 */
export function checkSources(items, searchedUrls) {
  const seen = new Set([...(searchedUrls ?? [])].map(normalizeUrl));
  const withUrl = (items ?? []).filter((i) => i && i.url);
  const unknown = withUrl.filter((i) => !seen.has(normalizeUrl(i.url)));
  return {
    id: "sources_verified",
    label: "Every link came from this run's web search",
    pass: unknown.length === 0,
    detail: unknown.length
      ? `Not in search results: ${unknown.map((i) => i.url).join(", ")}`
      : withUrl.length ? `${withUrl.length} link${withUrl.length > 1 ? "s" : ""} verified` : "No links claimed",
  };
}

export function allPass(checks) { return checks.every((c) => c.pass); }

function truncate(s, n) { s = String(s ?? "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "…" : s; }
