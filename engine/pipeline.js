// The two workflows: lead follow-ups and the weekly competitive brief.
// Pattern for every task: Claude researches and drafts → code checks the result →
// if a check fails, Claude gets the failures back and fixes them once → the final checks are shown as-is.

import {
  LEAD_INSTRUCTIONS, COMPETITOR_INSTRUCTIONS, SYNTHESIS_INSTRUCTIONS,
  SUBMIT_FOLLOWUP, SUBMIT_COMPETITOR, SUBMIT_BRIEF_SUMMARY,
  buildSystem, leadMessage, competitorMessage, synthesisMessage, repairMessage,
} from "./prompts.js";
import { checkEmail, checkSources, allPass } from "./rules.js";
import { addUsage } from "./claude.js";

export function today(d = new Date()) {
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function emptyUsage() {
  return { input_tokens: 0, output_tokens: 0, cache_read_input_tokens: 0, cache_creation_input_tokens: 0, web_search_requests: 0 };
}

export function checkLead(output, searchedUrls, brandFiles) {
  return [
    ...checkEmail({ subject: output.subject, body: output.body, icpMatch: output.icp_match }, brandFiles),
    checkSources(output.research, searchedUrls),
  ];
}

export async function runLeadFollowups({ leads, brandFiles, client, date = today(), signal, onProgress = () => {}, maxSearches = 5 }) {
  const system = buildSystem(LEAD_INSTRUCTIONS, brandFiles);
  const results = [];
  const usage = emptyUsage();

  for (const [i, lead] of leads.entries()) {
    onProgress({ index: i, total: leads.length, lead, stage: "researching" });
    try {
      let task = await client.runTask({
        system, finalTool: SUBMIT_FOLLOWUP, maxSearches, signal,
        messages: [{ role: "user", content: leadMessage(lead, date) }],
        onEvent: (e) => onProgress({ index: i, total: leads.length, lead, stage: "searching", query: e.query }),
      });
      let checks = checkLead(task.input, task.searchedUrls, brandFiles);
      let attempts = 1;
      if (!allPass(checks)) {
        onProgress({ index: i, total: leads.length, lead, stage: "fixing", failed: checks.filter((c) => !c.pass) });
        task = await client.repairTask({ system, previous: task, finalTool: SUBMIT_FOLLOWUP, signal, feedback: repairMessage(checks.filter((c) => !c.pass)) });
        checks = checkLead(task.input, task.searchedUrls, brandFiles);
        attempts = 2;
      }
      addUsage(usage, task.usage);
      results.push({ lead, output: task.input, checks, attempts, queries: task.queries, sources: [...task.searchedUrls] });
    } catch (error) {
      if (error?.name === "AbortError") throw error;
      results.push({ lead, error: error.message || String(error) });
      if (error?.status === 401 || error?.status === 403) break; // bad key: no point continuing
    }
    onProgress({ index: i, total: leads.length, lead, stage: "done", result: results[results.length - 1] });
  }
  return { date, results, usage };
}

export function checkCompetitor(output, searchedUrls) {
  return [
    checkSources(output.recent_activity, searchedUrls),
    { id: "threat_level", label: "Threat level is Low, Medium or High", pass: ["Low", "Medium", "High"].includes(output.threat_level), detail: output.threat_level ?? "missing" },
  ];
}

export async function runCompetitiveBrief({ competitors, brandFiles, client, date = today(), signal, onProgress = () => {}, maxSearches = 6 }) {
  const system = buildSystem(COMPETITOR_INSTRUCTIONS, brandFiles);
  const usage = emptyUsage();
  const findings = [];

  for (const [i, competitor] of competitors.entries()) {
    onProgress({ index: i, total: competitors.length + 1, name: competitor.name, stage: "researching" });
    try {
      let task = await client.runTask({
        system, finalTool: SUBMIT_COMPETITOR, maxSearches, signal,
        messages: [{ role: "user", content: competitorMessage(competitor, date) }],
        onEvent: (e) => onProgress({ index: i, total: competitors.length + 1, name: competitor.name, stage: "searching", query: e.query }),
      });
      let checks = checkCompetitor(task.input, task.searchedUrls);
      let attempts = 1;
      if (!allPass(checks)) {
        onProgress({ index: i, total: competitors.length + 1, name: competitor.name, stage: "fixing" });
        task = await client.repairTask({ system, previous: task, finalTool: SUBMIT_COMPETITOR, signal, feedback: repairMessage(checks.filter((c) => !c.pass)) });
        checks = checkCompetitor(task.input, task.searchedUrls);
        attempts = 2;
      }
      addUsage(usage, task.usage);
      findings.push({ name: competitor.name, output: task.input, checks, attempts, queries: task.queries });
    } catch (error) {
      if (error?.name === "AbortError") throw error;
      findings.push({ name: competitor.name, error: error.message || String(error) });
      if (error?.status === 401 || error?.status === 403) return { date, findings, summary: null, usage };
    }
  }

  const usable = findings.filter((f) => f.output);
  let summary = null;
  if (usable.length) {
    onProgress({ index: competitors.length, total: competitors.length + 1, name: "Summary", stage: "writing" });
    try {
      const task = await client.runTask({
        system: buildSystem(SYNTHESIS_INSTRUCTIONS, brandFiles), finalTool: SUBMIT_BRIEF_SUMMARY, maxSearches: 0, signal,
        messages: [{ role: "user", content: synthesisMessage(usable.map((f) => ({ name: f.name, ...f.output })), date) }],
      });
      addUsage(usage, task.usage);
      summary = task.input;
    } catch (error) {
      if (error?.name === "AbortError") throw error;
      summary = { error: error.message || String(error) };
    }
  }
  return { date, findings, summary, usage };
}
