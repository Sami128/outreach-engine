// Minimal Claude Messages API client for the browser (bring your own key).
// The key is sent only to api.anthropic.com, straight from the visitor's browser.

export const API_URL = "https://api.anthropic.com/v1/messages";
export const MODELS = [
  { id: "claude-sonnet-5-5", label: "Sonnet 5.5 (recommended)" },
  { id: "claude-haiku-5-5", label: "Haiku 5.5 (cheapest)" },
  { id: "claude-opus-5-5", label: "Opus 5.5 (most capable)" },
];
export const WEB_SEARCH = (maxUses) => ({ type: "web_search_20250305", name: "web_search", max_uses: maxUses });

export class ApiError extends Error {
  constructor(message, { status, type, retryable } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.type = type;
    this.retryable = !!retryable;
  }
}

/** Turn an API error response into a message a visitor can act on. */
export function explainError(status, body) {
  const type = body?.error?.type;
  const msg = body?.error?.message ?? "";
  if (status === 401) return new ApiError("The API key was rejected. Check that you pasted the whole key (it starts with sk-ant-).", { status, type });
  if (status === 403) return new ApiError(`This key isn't allowed to do that: ${msg}`, { status, type });
  if (status === 400 && /web search/i.test(msg)) return new ApiError("Web search is turned off for this API organization. An admin can turn it on in the Claude Console under Settings → Privacy/Capabilities.", { status, type });
  if (status === 400 && /credit|balance/i.test(msg)) return new ApiError("This API account is out of credit. Add credit in the Claude Console under Billing.", { status, type });
  if (status === 404 && /model/i.test(msg)) return new ApiError(`That model isn't available to this key: ${msg}`, { status, type });
  if (status === 429) return new ApiError("Rate limit reached. Wait a minute and run again, or process fewer leads at once.", { status, type, retryable: true });
  if (status === 529 || status >= 500) return new ApiError("Claude's API is overloaded or having trouble. Try again in a minute.", { status, type, retryable: true });
  return new ApiError(`API error ${status}: ${msg || "unknown error"}`, { status, type });
}

const sleep = (ms, signal) => new Promise((res, rej) => {
  const t = setTimeout(res, ms);
  signal?.addEventListener("abort", () => { clearTimeout(t); rej(new DOMException("Stopped", "AbortError")); }, { once: true });
});

export function createClient({ apiKey, model, fetchFn = globalThis.fetch, retryDelayMs = 4000 }) {
  if (!apiKey || !/^sk-ant-/.test(apiKey.trim())) throw new ApiError("Paste an Anthropic API key. It starts with sk-ant-.");

  async function send(payload, signal, attempt = 0) {
    let res;
    try {
      res = await fetchFn(API_URL, {
        method: "POST",
        signal,
        headers: {
          "content-type": "application/json",
          "x-api-key": apiKey.trim(),
          "anthropic-version": "2023-06-01",
          // Required for calls made directly from a browser. The key never touches any other server.
          "anthropic-dangerous-direct-browser-access": "true",
        },
        body: JSON.stringify({ model, ...payload }),
      });
    } catch (e) {
      if (e?.name === "AbortError") throw e;
      throw new ApiError("Couldn't reach api.anthropic.com. Check your connection, or a browser extension may be blocking it.", { retryable: true });
    }
    let body = null;
    try { body = await res.json(); } catch { /* empty body */ }
    if (!res.ok) {
      const err = explainError(res.status, body);
      if (err.retryable && attempt < 1) {
        const retryAfter = Number(res.headers?.get?.("retry-after"));
        await sleep(Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter * 1000 : retryDelayMs, signal);
        return send(payload, signal, attempt + 1);
      }
      throw err;
    }
    return body;
  }

  /**
   * Run one agent task: Claude searches the web as needed, then calls `finalTool` with structured output.
   * Handles pause_turn (long searches) and nudges once if the model stops without calling the tool.
   * Returns the tool input plus everything needed to verify it.
   */
  async function runTask({ system, messages, finalTool, maxSearches = 5, maxTokens = 4096, signal, onEvent = () => {} }) {
    const tools = maxSearches > 0 ? [WEB_SEARCH(maxSearches), finalTool] : [finalTool];
    const convo = [...messages];
    const searchedUrls = new Set();
    const queries = [];
    const usage = { input_tokens: 0, output_tokens: 0, cache_read_input_tokens: 0, cache_creation_input_tokens: 0, web_search_requests: 0 };
    let nudged = false;
    let toolChoice = { type: "auto" };

    for (let turn = 0; turn < 8; turn++) {
      const resp = await send({ max_tokens: maxTokens, system, messages: convo, tools, tool_choice: toolChoice }, signal);
      addUsage(usage, resp.usage);

      for (const block of resp.content ?? []) {
        if (block.type === "server_tool_use" && block.name === "web_search") {
          queries.push(block.input?.query ?? "");
          onEvent({ type: "search", query: block.input?.query ?? "" });
        }
        if (block.type === "web_search_tool_result" && Array.isArray(block.content)) {
          for (const r of block.content) if (r?.url) searchedUrls.add(r.url);
        }
        if (block.type === "text" && Array.isArray(block.citations)) {
          for (const c of block.citations) if (c?.url) searchedUrls.add(c.url);
        }
      }
      convo.push({ role: "assistant", content: resp.content });

      const call = (resp.content ?? []).find((b) => b.type === "tool_use" && b.name === finalTool.name);
      if (call) return { input: call.input, toolUseId: call.id, messages: convo, searchedUrls, queries, usage };

      if (resp.stop_reason === "pause_turn") continue; // server tool still working: send the turn back unchanged
      if (resp.stop_reason === "max_tokens") throw new ApiError("Claude ran out of room before finishing. Try fewer leads, or a larger model.");
      if (nudged) throw new ApiError(`Claude stopped without submitting a result (stop reason: ${resp.stop_reason}).`);
      nudged = true;
      toolChoice = { type: "tool", name: finalTool.name };
      convo.push({ role: "user", content: `Now call ${finalTool.name} with your result.` });
    }
    throw new ApiError("Claude took too many turns without finishing. Try again.");
  }

  /** Continue a finished task with feedback (used for the one automatic repair). */
  async function repairTask({ system, previous, feedback, finalTool, maxTokens = 4096, signal }) {
    const convo = [
      ...previous.messages,
      { role: "user", content: [{ type: "tool_result", tool_use_id: previous.toolUseId, content: feedback, is_error: true }] },
    ];
    // web_search stays in the tool list because the history contains its results; the forced
    // tool_choice means no new searches happen during a repair.
    const tools = previous.queries?.length ? [WEB_SEARCH(1), finalTool] : [finalTool];
    const resp = await send({ max_tokens: maxTokens, system, messages: convo, tools, tool_choice: { type: "tool", name: finalTool.name } }, signal);
    const usage = { ...previous.usage };
    addUsage(usage, resp.usage);
    const call = (resp.content ?? []).find((b) => b.type === "tool_use" && b.name === finalTool.name);
    if (!call) throw new ApiError("Claude didn't return a corrected draft.");
    return { ...previous, input: call.input, toolUseId: call.id, messages: [...convo, { role: "assistant", content: resp.content }], usage };
  }

  return { runTask, repairTask, model };
}

export function addUsage(total, u) {
  if (!u) return total;
  total.input_tokens += u.input_tokens ?? 0;
  total.output_tokens += u.output_tokens ?? 0;
  total.cache_read_input_tokens += u.cache_read_input_tokens ?? 0;
  total.cache_creation_input_tokens += u.cache_creation_input_tokens ?? 0;
  // Raw API usage reports searches under server_tool_use; already-totaled usage has a flat field.
  total.web_search_requests += u.server_tool_use?.web_search_requests ?? u.web_search_requests ?? 0;
  return total;
}
