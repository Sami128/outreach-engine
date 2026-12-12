// Markdown reports, in the same structure the Cowork version saves to outputs/.

import { countWords } from "./rules.js";

export function leadsReport({ date, results }) {
  const ok = results.filter((r) => r.output);
  const count = (v) => ok.filter((r) => r.output.icp_match === v).length;
  const lines = [
    `# Lead Follow-Ups - ${date}`,
    "",
    `${results.length} lead${results.length === 1 ? "" : "s"} processed. ICP Match: ${count("Yes")} Yes / ${count("Partial")} Partial / ${count("No")} No.`,
    "",
    "_Drafts only. Review and personalize before sending._",
    "",
    "---",
  ];
  for (const r of results) {
    lines.push("", `### ${r.lead.name} - ${r.lead.company}`);
    if (r.error) { lines.push(`**Not processed:** ${r.error}`, "", "---"); continue; }
    const o = r.output;
    lines.push(
      `**Source:** ${r.lead.source}`,
      `**ICP Match:** ${o.icp_match} - ${o.icp_reason}`,
      "**Research Summary:**",
      ...(o.research?.length ? o.research.map((x) => `- ${x.finding} (${x.url})`) : ["- Nothing found publicly - angle built from notes."]),
      "",
      `**Angle:** ${o.angle}`,
      `**Offer Match:** ${o.offer} - ${o.offer_reason}`,
      "**Draft Email:**",
      "",
      `Subject: ${o.subject}`,
      "",
      o.body.trim(),
      "",
      `_Word count: ${countWords(o.body)}_`,
      "",
      `_Checks: ${r.checks.filter((c) => c.pass).length}/${r.checks.length} passed${r.attempts > 1 ? " after one automatic fix" : ""}${r.checks.some((c) => !c.pass) ? ` - review: ${r.checks.filter((c) => !c.pass).map((c) => c.label).join("; ")}` : ""}_`,
      "",
      "---",
    );
  }
  return lines.join("\n") + "\n";
}

export function briefReport({ date, findings, summary }) {
  const s = summary && !summary.error ? summary : null;
  const lines = [`# Competitive Brief - Week of ${date}`, "", "## Executive Summary", s ? s.executive_summary : `_Summary not written${summary?.error ? `: ${summary.error}` : "."}_`];
  findings.forEach((f, i) => {
    lines.push("", `## Competitor ${i + 1} - ${f.name}`);
    if (f.error) { lines.push(`_Not researched: ${f.error}_`); return; }
    const o = f.output;
    lines.push(
      "**Recent Activity:**",
      ...(o.recent_activity?.length
        ? o.recent_activity.map((a) => `- ${a.channel}: ${a.finding}${a.date ? ` (${a.date})` : ""} (${a.url})`)
        : ["- No notable changes found this week."]),
      "",
      `**Positioning Changes:** ${o.positioning_changes}`,
      `**Content Themes:** ${o.content_themes}`,
      `**Audience Research:** ${o.audience_research}`,
      `**Compared to us:** ${o.compared_to_us}`,
      `**Threat Level:** ${o.threat_level} - ${o.threat_reason}`,
    );
  });
  if (s) {
    lines.push("", "## Opportunities for Us", ...s.opportunities.map((x) => `- ${x}`));
    lines.push("", "## Steal-Worthy Ideas", ...s.steal_worthy_ideas.map((x) => `- ${x}`));
    lines.push("", "## Recommended Actions", ...s.recommended_actions.map((x) => `- ${x}`));
  }
  lines.push("", "---", `_Checked: ${findings.filter((f) => f.output).map((f) => `${f.name} - ${f.output.checked}`).join(" ") || "nothing"}_`);
  return lines.join("\n") + "\n";
}
