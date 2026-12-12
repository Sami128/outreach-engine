// The agent loop against a mocked Messages API: no key, no network.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createClient, API_URL } from "../engine/claude.js";
import { runLeadFollowups, runCompetitiveBrief } from "../engine/pipeline.js";
import { leadsReport, briefReport } from "../engine/report.js";
import { SAMPLE } from "../sample/data.js";

const KEY = "sk-ant-test-key";
const lead = { name: "Lena Fischer", company: "Coastline HR", role: "Founder", source: "Startup pitch night", notes: "Just raised Series A", email: "lena@coastline.test" };
const SEARCHED = "https://coastline.test/news/series-a";

/** A fake fetch that replays scripted responses and records every request. */
function mockFetch(responses) {
  const calls = [];
  const fn = async (url, init) => {
    calls.push({ url, init, body: JSON.parse(init.body) });
    const next = responses.shift();
    if (!next) throw new Error("No more mocked responses");
    const status = next.status ?? 200;
    return {
      ok: status < 400, status,
      headers: { get: (h) => next.headers?.[h.toLowerCase()] ?? null },
      json: async () => next.body,
    };
  };
  fn.calls = calls;
  return fn;
}

const searchTurn = (query, url, stop = "end_turn") => [
  { type: "server_tool_use", id: "srvtoolu_1", name: "web_search", input: { query } },
  { type: "web_search_tool_result", tool_use_id: "srvtoolu_1", content: [{ type: "web_search_result", url, title: "News", encrypted_content: "x" }] },
];
const usage = { input_tokens: 1000, output_tokens: 200, cache_read_input_tokens: 800, cache_creation_input_tokens: 0, server_tool_use: { web_search_requests: 1 } };

const followup = (overrides = {}) => ({
  icp_match: "Yes", icp_reason: "Founder-led and just raised.", pain_point: "Needs growth numbers",
  research: [{ finding: "Coastline HR announced a Series A.", url: SEARCHED }],
  angle: "Congratulate the raise.", offer: "Marketing Strategy Sprint", offer_reason: "Positioning before hiring.",
  subject: "Congrats on the Series A",
  body: "Hey Lena - congrats on the Series A.\n\nI run 2-week Strategy Sprints for teams at this stage.\n\nWorth a 15-minute call?\n\nSami",
  ...overrides,
});
const submit = (input, id = "toolu_1") => ({ type: "tool_use", id, name: "submit_followup", input });

test("sends the browser-access header, the key, web search and the cached brand brain", async () => {
  const fetchFn = mockFetch([{ body: { content: [...searchTurn("Coastline HR Series A", SEARCHED), submit(followup())], stop_reason: "tool_use", usage } }]);
  const client = createClient({ apiKey: KEY, model: "claude-sonnet-5-5", fetchFn });
  const run = await runLeadFollowups({ leads: [lead], brandFiles: SAMPLE.brand, client, date: "2026-12-11" });

  const { url, init, body } = fetchFn.calls[0];
  assert.equal(url, API_URL);
  assert.equal(init.headers["anthropic-dangerous-direct-browser-access"], "true");
  assert.equal(init.headers["x-api-key"], KEY);
  assert.equal(body.model, "claude-sonnet-5-5");
  assert.equal(body.tools[0].type, "web_search_20250305");
  assert.equal(body.tools[0].max_uses, 5);
  assert.equal(body.tools[1].name, "submit_followup");
  assert.deepEqual(body.system[1].cache_control, { type: "ephemeral" });
  assert.match(body.messages[0].content, /Lena Fischer[\s\S]*Just raised Series A/);

  const r = run.results[0];
  assert.equal(r.attempts, 1);
  assert.ok(r.checks.every((c) => c.pass), JSON.stringify(r.checks.filter((c) => !c.pass)));
  assert.deepEqual(r.queries, ["Coastline HR Series A"]);
  assert.equal(run.usage.cache_read_input_tokens, 800);
  assert.equal(run.usage.web_search_requests, 1);
});

test("an invented link fails the source check, and Claude gets one chance to fix it", async () => {
  const fake = followup({ research: [{ finding: "Coastline HR is hiring a CMO.", url: "https://jobs.example/made-up" }] });
  const fetchFn = mockFetch([
    { body: { content: [...searchTurn("Coastline HR", SEARCHED), submit(fake)], stop_reason: "tool_use", usage } },
    { body: { content: [submit(followup(), "toolu_2")], stop_reason: "tool_use", usage } },
  ]);
  const client = createClient({ apiKey: KEY, model: "m", fetchFn });
  const run = await runLeadFollowups({ leads: [lead], brandFiles: SAMPLE.brand, client });

  const repair = fetchFn.calls[1].body;
  const last = repair.messages.at(-1);
  assert.equal(last.role, "user");
  assert.equal(last.content[0].type, "tool_result");
  assert.equal(last.content[0].tool_use_id, "toolu_1");
  assert.match(last.content[0].content, /jobs\.example\/made-up/);
  assert.deepEqual(repair.tool_choice, { type: "tool", name: "submit_followup" });

  const r = run.results[0];
  assert.equal(r.attempts, 2);
  assert.ok(r.checks.every((c) => c.pass));
});

test("a draft that still fails after the fix is shown with its failed checks, not hidden", async () => {
  const long = followup({ research: [], body: Array(160).fill("word").join(" ") + "?" });
  const fetchFn = mockFetch([
    { body: { content: [submit(long)], stop_reason: "tool_use", usage } },
    { body: { content: [submit(long, "toolu_2")], stop_reason: "tool_use", usage } },
  ]);
  const run = await runLeadFollowups({ leads: [lead], brandFiles: SAMPLE.brand, client: createClient({ apiKey: KEY, model: "m", fetchFn }) });
  const failed = run.results[0].checks.filter((c) => !c.pass).map((c) => c.id);
  assert.deepEqual(failed, ["word_limit"]);
  assert.match(leadsReport(run), /review: Body under 150 words/);
});

test("pause_turn is sent back to continue a long search", async () => {
  const fetchFn = mockFetch([
    { body: { content: searchTurn("Coastline HR", SEARCHED), stop_reason: "pause_turn", usage } },
    { body: { content: [submit(followup())], stop_reason: "tool_use", usage } },
  ]);
  const run = await runLeadFollowups({ leads: [lead], brandFiles: SAMPLE.brand, client: createClient({ apiKey: KEY, model: "m", fetchFn }) });
  assert.equal(fetchFn.calls.length, 2);
  assert.equal(fetchFn.calls[1].body.messages.at(-1).role, "assistant", "paused turn is resent unchanged");
  assert.ok(run.results[0].checks.every((c) => c.pass), "URL found in the paused turn still counts");
});

test("if Claude stops without submitting, it is told to submit once", async () => {
  const fetchFn = mockFetch([
    { body: { content: [{ type: "text", text: "Here is my draft..." }], stop_reason: "end_turn", usage } },
    { body: { content: [submit(followup({ research: [] }))], stop_reason: "tool_use", usage } },
  ]);
  const run = await runLeadFollowups({ leads: [lead], brandFiles: SAMPLE.brand, client: createClient({ apiKey: KEY, model: "m", fetchFn }) });
  assert.deepEqual(fetchFn.calls[1].body.tool_choice, { type: "tool", name: "submit_followup" });
  assert.ok(run.results[0].output);
});

test("a rejected key stops the batch with a plain-language message", async () => {
  const fetchFn = mockFetch([{ status: 401, body: { type: "error", error: { type: "authentication_error", message: "invalid x-api-key" } } }]);
  const run = await runLeadFollowups({ leads: [lead, { ...lead, name: "Second" }], brandFiles: SAMPLE.brand, client: createClient({ apiKey: KEY, model: "m", fetchFn }) });
  assert.equal(run.results.length, 1, "does not keep calling with a bad key");
  assert.match(run.results[0].error, /API key was rejected/);
});

test("rate limits are retried once after the Retry-After delay", async () => {
  const fetchFn = mockFetch([
    { status: 429, headers: { "retry-after": "0" }, body: { error: { type: "rate_limit_error", message: "slow down" } } },
    { body: { content: [submit(followup({ research: [] }))], stop_reason: "tool_use", usage } },
  ]);
  const run = await runLeadFollowups({ leads: [lead], brandFiles: SAMPLE.brand, client: createClient({ apiKey: KEY, model: "m", fetchFn, retryDelayMs: 1 }) });
  assert.equal(fetchFn.calls.length, 2);
  assert.ok(run.results[0].output);
});

test("web search disabled for the org gets a specific explanation", async () => {
  const fetchFn = mockFetch([{ status: 400, body: { error: { type: "invalid_request_error", message: "web search is not enabled for this organization" } } }]);
  const run = await runLeadFollowups({ leads: [lead], brandFiles: SAMPLE.brand, client: createClient({ apiKey: KEY, model: "m", fetchFn }) });
  assert.match(run.results[0].error, /Web search is turned off/);
});

test("keys that don't look like Anthropic keys are refused before any request", () => {
  assert.throws(() => createClient({ apiKey: "hello", model: "m", fetchFn: () => assert.fail("no request") }), /starts with sk-ant-/);
});

test("competitive brief: research per competitor, then a summary with no searches", async () => {
  const comp = (name, url) => ({
    content: [...searchTurn(`${name} news`, url), { type: "tool_use", id: "t", name: "submit_competitor", input: {
      recent_activity: [{ channel: "Blog", finding: `${name} published a study.`, date: "2026-12-03", url }],
      positioning_changes: "None found", content_themes: "AI search", audience_research: "None found this week",
      compared_to_us: "Similar: data. Different: buyer.", threat_level: "Low", threat_reason: "Different buyer.", checked: "site, blog, LinkedIn (blocked)",
    } }],
    stop_reason: "tool_use", usage,
  });
  const fetchFn = mockFetch([
    { body: comp("Siege Media", "https://www.siegemedia.com/research/google-ai-ctr") },
    { body: { content: [{ type: "tool_use", id: "s", name: "submit_brief_summary", input: {
      executive_summary: "Siege published a study.", opportunities: ["Post about it."], steal_worthy_ideas: ["Fast data drop."], recommended_actions: ["Write a LinkedIn post."],
    } }], stop_reason: "tool_use", usage } },
  ]);
  const run = await runCompetitiveBrief({ competitors: [{ name: "Siege Media", raw: "## Siege Media" }], brandFiles: SAMPLE.brand, client: createClient({ apiKey: KEY, model: "m", fetchFn }), date: "2026-12-11" });

  assert.ok(run.findings[0].checks.every((c) => c.pass));
  assert.equal(fetchFn.calls[1].body.tools.length, 1, "summary step has no web search tool");
  const md = briefReport(run);
  for (const h of ["## Executive Summary", "## Competitor 1 - Siege Media", "**Threat Level:** Low", "## Opportunities for Us", "## Steal-Worthy Ideas", "## Recommended Actions"]) {
    assert.ok(md.includes(h), h);
  }
});
