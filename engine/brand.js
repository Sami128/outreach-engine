// Reads the "brand brain": the Markdown files that tell the agents who the business is,
// what it sells, who it sells to and how it writes.

export const BRAND_FILES = [
  { id: "voice-guide.md", label: "Voice guide", required: true, hint: "Tone, vocabulary (with an Avoid: line), writing rules, a sample email." },
  { id: "offers.md", label: "Offers", required: true, hint: "One ## heading per offer: what it is, price, who it's for, key result." },
  { id: "ideal-client-profile.md", label: "Ideal client profile", required: true, hint: "Who you sell to, their situation, pain points and buying signals." },
  { id: "content-examples.md", label: "Content examples", required: false, hint: "Past posts and emails that worked. Proof points are reused from here." },
  { id: "lead-followup-refinements.md", label: "Lead follow-up refinements", required: false, hint: "One line per standing correction to the drafts." },
  { id: "competitive-intel-refinements.md", label: "Competitive brief refinements", required: false, hint: "One line per standing change to the weekly brief." },
];

/** The words listed after "Avoid:" in the voice guide. */
export function parseAvoidWords(voiceGuide) {
  const m = String(voiceGuide ?? "").match(/^[\s>*-]*\**avoid\**\s*:\s*(.+)$/im);
  if (!m) return [];
  return m[1]
    .split(/[,;]/)
    .map((w) => w.replace(/["'“”*_.]/g, "").trim())
    .filter(Boolean);
}

/**
 * Offers are the ## headings in offers.md, e.g. "## Offer 1: Marketing Strategy Sprint".
 * Each offer gets keywords that are unique to it, so the checker can tell which offers an email pitches.
 */
export function parseOffers(offersMd) {
  const headings = [...String(offersMd ?? "").matchAll(/^##\s+(.+)$/gm)].map((m) => m[1].trim());
  const names = headings.map((h) => h.replace(/^offer\s*\d+\s*[:.-]\s*/i, "").trim());
  const generic = new Set(["offer", "marketing", "package", "service", "monthly", "program"]);
  const wordsOf = (n) => n.toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length >= 5 && !generic.has(w));
  const all = names.map(wordsOf);
  return names.map((name, i) => {
    const others = new Set(all.filter((_, j) => j !== i).flat());
    const keywords = all[i].filter((w) => !others.has(w));
    return { name, keywords: keywords.length ? keywords : all[i] };
  });
}

/** Validate the brand files before a run. Returns human-readable problems (empty = good to go). */
export function checkBrandFiles(files) {
  const problems = [];
  for (const f of BRAND_FILES) {
    if (f.required && !String(files[f.id] ?? "").trim()) problems.push(`${f.label} (${f.id}) is empty.`);
  }
  if (files["voice-guide.md"] && parseAvoidWords(files["voice-guide.md"]).length === 0) {
    problems.push('The voice guide has no "Avoid:" line, so banned words can\'t be checked. Add a line like "- Avoid: synergy, utilize".');
  }
  if (files["offers.md"] && parseOffers(files["offers.md"]).length === 0) {
    problems.push("offers.md has no ## headings, so offers can't be matched. Give each offer its own ## heading.");
  }
  return problems;
}

/** All brand files as one block of text for the system prompt (stable order, so it caches well). */
export function brandBlock(files) {
  return BRAND_FILES
    .filter((f) => String(files[f.id] ?? "").trim())
    .map((f) => `<file name="brand-brain/${f.id}">\n${String(files[f.id]).trim()}\n</file>`)
    .join("\n\n");
}
