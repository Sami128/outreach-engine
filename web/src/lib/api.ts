// The page's only door to the server. Every request carries a header that marks it
// as coming from this app; the server refuses changes without it. In the online demo
// it also carries a random id for this browser, so the server can keep a visitor's
// own copy of the data and their key apart from everyone else's.

/** Fired after every change the page sends, so whatever shows the app's state can ask again. */
export const CHANGED_EVENT = "outreach-engine:changed";

let pageSession: string | null = null;

function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(24));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** This browser's id for the online demo. Made once, kept in local storage. */
function sessionId(): string {
  try {
    let id = localStorage.getItem("oe-session");
    if (!id || !/^[A-Za-z0-9_-]{20,64}$/.test(id)) {
      id = newId();
      localStorage.setItem("oe-session", id);
    }
    return id;
  } catch {
    // Storage blocked (a private window, say): one id for as long as the page is open.
    pageSession ??= newId();
    return pageSession;
  }
}

export type Usage = {
  input_tokens: number;
  output_tokens: number;
  web_searches: number;
  cache_write_tokens: number;
  cache_read_tokens: number;
  web_fetches: number;
};

export type ThreatLevel = { competitor: string; level: "Low" | "Medium" | "High"; reason: string };

export type BriefCard = {
  id: string;
  file: string | null;
  finished_at: string;
  status: string;
  cost: number | null;
  model: string;
  usage: Partial<Usage>;
  executive_summary: string;
  threat_levels: ThreatLevel[];
  warnings: string[];
  search_cap: number | null;
  fetch_cap: number | null;
};

export type IcpCounts = Partial<Record<"Yes" | "Partial" | "No" | "Unclear", number>>;

export type BatchCard = {
  id: string;
  file: string | null;
  finished_at: string;
  status: string;
  cost: number | null;
  model: string;
  usage: Partial<Usage>;
  planned: number;
  processed: number;
  icp: IcpCounts;
  to_check: number;
  source: string;
};

/** One saved brief in the history list. The file is the record; the run log adds the cost. */
export type BriefItem = Omit<BriefCard, "file" | "finished_at" | "model"> & {
  file: string;
  /** Null when the run log does not know this brief. */
  finished_at: string | null;
  model: string | null;
  /** The date in the file name, as YYYY-MM-DD. */
  date: string;
  version: number;
  logged: boolean;
};

export type BriefSection = {
  kind: "summary" | "competitor" | "section";
  title: string;
  heading: string;
  threat: { level: ThreatLevel["level"]; reason: string } | null;
  body: string;
};

/** A saved brief split into the parts the page lays out. All text fields are Markdown. */
export type BriefDetail = BriefItem & {
  markdown: string;
  title: string;
  intro: string;
  sections: BriefSection[];
  checked: string;
  footer: string;
};

export type TypicalCost = { brief: number | null; per_lead: number | null };

export type BriefHistory = {
  briefs: BriefItem[];
  competitors: string[];
  competitors_error: string | null;
  typical_cost: TypicalCost;
};

/** A leads CSV in the data folder. */
export type LeadFile = {
  name: string;
  count: number;
  blank_notes: number;
  error: string | null;
  default: boolean;
  example: boolean;
};

export type LeadRow = { name: string; company: string; role: string; source: string; notes: string };

export type LeadPreview = LeadFile & { leads: LeadRow[] };

/** One saved batch in the history list. */
export type BatchItem = Omit<BatchCard, "file" | "finished_at" | "model"> & {
  file: string;
  finished_at: string | null;
  model: string | null;
  date: string;
  version: number;
  logged: boolean;
  reviewed_count: number;
};

/** One lead of a batch: what the agent concluded, and the email it drafted. */
export type Draft = {
  number: number;
  name: string;
  company: string;
  role: string;
} & (
  | { status: "failed"; error: string }
  | {
      status: "ok";
      icp: "Yes" | "Partial" | "No" | "Unclear";
      icp_reason: string;
      source: string;
      angle: string;
      offer: string;
      research: string;
      notes: { label: string; text: string }[];
      subject: string;
      body: string;
      subject_words: number;
      word_count: number;
      checks: string[];
      text: string;
      cost: number | null;
    }
);

export type BatchDetail = BatchItem & {
  title: string;
  facts: Record<string, string>;
  leads: Draft[];
  footer: string;
  markdown: string;
  /** The numbers of the drafts ticked as reviewed. */
  reviewed: number[];
  /** Drafts already put in Gmail, by lead number. */
  gmail: Record<string, GmailDraft>;
};

export type DraftLimits = { subject_words: number; body_words: number };

export type BatchHistory = { batches: BatchItem[]; typical_cost: TypicalCost; limits: DraftLimits };

/** A brand-brain or agent file, as the Settings page edits it. */
export type SettingsFile = {
  area: "brand-brain" | "agents";
  name: string;
  title: string;
  note: string;
  exists: boolean;
  text: string;
  /** A mark of the content on disk. A save sends it back, so a stale edit is caught. */
  revision: string;
  can_undo: boolean;
  error: string | null;
  has_refinements_log: boolean;
};

export type Competitor = { name: string; website: string; positioning: string; linkedin: string };

export type CompetitorSettings = {
  items: Competitor[];
  max: number;
  error: string | null;
  revision: string;
  can_undo: boolean;
  searches: number;
  fetches: number;
};

export type ModelValues = {
  model: string;
  brief_searches: number;
  brief_fetches: number;
  page_tokens: number;
  lead_searches: number;
  lead_fetches: number;
  prompt_caching: boolean;
  direct_tool_calls: boolean;
};

export type NumberSetting =
  | "brief_searches"
  | "brief_fetches"
  | "page_tokens"
  | "lead_searches"
  | "lead_fetches";

export type ModelOption = {
  id: string;
  known: boolean;
  default: boolean;
  brief_cost: number | null;
  lead_cost: number | null;
  input_per_mtok: number | null;
  output_per_mtok: number | null;
  note: string;
};

export type ModelSettings = {
  /** Null when settings.yaml cannot be read. */
  values: ModelValues | null;
  defaults: ModelValues;
  ranges: Record<NumberSetting, { min: number; max: number }>;
  options: ModelOption[];
  basis: { brief: boolean; brief_searches: number; leads: number };
  error: string | null;
  revision: string;
  can_undo: boolean;
};

export type SettingsOverview = {
  project_folder: string;
  backups_folder: string;
  brand_brain: SettingsFile[];
  agents: SettingsFile[];
  competitors: CompetitorSettings;
  model: ModelSettings;
};

/** Where the link to Google stands. The sign-in itself never reaches the page. */
export type GoogleStatus = {
  demo: boolean;
  /** "missing" when the sign-in file is not in the project folder, or is the wrong kind. */
  setup: "ready" | "missing";
  setup_message: string | null;
  state: "connected" | "connecting" | "disconnected";
  error: string | null;
  /** Which of the two permissions Google actually granted. */
  sheets: boolean;
  /** Set by the online demo, where Google is turned off. */
  hosted?: boolean;
  drafts: boolean;
  connected_at: string | null;
};

/** A draft that was put in Gmail's Drafts folder. */
export type GmailDraft = {
  id: string;
  url: string | null;
  saved_at: string;
  has_recipient: boolean;
  already?: boolean;
};

export type DayCost = { date: string; cost: number; runs: number };

export type Dashboard = {
  today: string;
  cost_week: number;
  cost_month: number;
  runs_week: number;
  runs_month: number;
  briefs_month: number;
  leads_month: number;
  by_day: DayCost[];
  last_brief: BriefCard | null;
  last_batch: BatchCard | null;
  typical_cost: TypicalCost;
  leads_file: { name: string; count: number; error: string | null };
};

export type AgentName = "competitive_brief" | "lead_followup";

export type RunSummary = {
  id: string;
  agent: AgentName;
  status: string;
  started_at: string;
  events: number;
  error: string | null;
  entry_id: string | null;
};

/** The online demo's own facts. Absent when the app runs on the owner's computer. */
export type HostedStatus = {
  owner_runs: { per_day: number; used: number; left: number; busy: boolean; configured: boolean };
  /** Whether this browser gave its own key. The key itself never comes back. */
  visitor_key: boolean;
  workspace: "shared" | "private";
  small_run: { model: string; brief_searches: number; lead_searches: number };
  key_ttl_minutes: number;
  workspace_ttl_hours: number;
};

export type Status = {
  api_key: "configured" | "missing" | "demo";
  model: string | null;
  provider: string | null;
  demo: boolean;
  config_error: string | null;
  run: RunSummary | null;
  hosted?: HostedStatus;
};

export type RunEvent = { seq: number } & (
  | {
      type: "started";
      agent: AgentName;
      model: string;
      search_cap: number;
      fetch_cap: number;
      competitors?: string[];
      baseline?: string | null;
      total?: number;
      leads?: { name: string; company: string }[];
    }
  | { type: "search"; query: string }
  | { type: "fetch"; url: string }
  | { type: "tool_error"; tool: string; code: string }
  | { type: "note"; message: string }
  | { type: "lead_started"; number: number; total: number; name: string; company: string }
  | {
      type: "lead_finished";
      number: number;
      name: string;
      company: string;
      lead?: { status: string; icp?: string; word_count?: number; problems?: string[] };
    }
  | { type: "lead_failed"; number: number; name: string; company: string; error: string }
  | { type: "saving" }
  | { type: "unsaved"; body: string }
  | { type: "finished"; status: string; error: string | null; entry?: { file?: string } | null }
);

export type StartRun = {
  agent: AgentName;
  use_baseline?: boolean;
  leads_file?: string | null;
  limit?: number | null;
  /** Online demo, owner's key: the one competitor a small brief researches. */
  competitor?: string | null;
};

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        "X-Marketing-Engine": "1",
        "X-Session": sessionId(),
      },
    });
  } catch {
    throw new ApiError("The app's server is not answering. Is it still running?", 0);
  }
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // Not JSON: keep the status text.
    }
    throw new ApiError(detail, response.status);
  }
  if (init?.method && init.method !== "GET") {
    // A change can move this browser onto its own copy of the data in the online demo.
    window.dispatchEvent(new Event(CHANGED_EVENT));
  }
  return (await response.json()) as T;
}

export const api = {
  status: () => request<Status>("/api/status"),
  dashboard: () => request<Dashboard>("/api/dashboard"),
  briefs: () => request<BriefHistory>("/api/briefs"),
  brief: (file: string) => request<BriefDetail>(`/api/briefs/${encodeURIComponent(file)}`),
  leadFiles: () => request<{ files: LeadFile[] }>("/api/leads/files"),
  leadFile: (name: string) =>
    request<LeadPreview>(`/api/leads/files/${encodeURIComponent(name)}`),
  uploadLeads: (name: string, content: string) =>
    request<LeadFile>("/api/leads/files", {
      method: "POST",
      body: JSON.stringify({ name, content }),
    }),
  settings: () => request<SettingsOverview>("/api/settings"),
  saveFile: (file: SettingsFile, text: string) =>
    request<SettingsFile>(`/api/settings/files/${file.area}/${encodeURIComponent(file.name)}`, {
      method: "PUT",
      body: JSON.stringify({ text, revision: file.revision }),
    }),
  undoFile: (file: SettingsFile) =>
    request<SettingsFile>(
      `/api/settings/files/${file.area}/${encodeURIComponent(file.name)}/undo`,
      { method: "POST" },
    ),
  saveCompetitors: (competitors: Competitor[], revision: string) =>
    request<CompetitorSettings>("/api/settings/competitors", {
      method: "PUT",
      body: JSON.stringify({ competitors, revision }),
    }),
  undoCompetitors: () =>
    request<CompetitorSettings>("/api/settings/competitors/undo", { method: "POST" }),
  saveModel: (values: ModelValues, revision: string) =>
    request<ModelSettings>("/api/settings/model", {
      method: "PUT",
      body: JSON.stringify({ values, revision }),
    }),
  undoModel: () => request<ModelSettings>("/api/settings/model/undo", { method: "POST" }),
  google: () => request<GoogleStatus>("/api/google"),
  googleConnect: () => request<GoogleStatus>("/api/google/connect", { method: "POST" }),
  googleDisconnect: (deleteImports: boolean) =>
    request<{ status: GoogleStatus; confirmed: boolean; removed: string[] }>(
      "/api/google/disconnect",
      { method: "POST", body: JSON.stringify({ delete_imports: deleteImports }) },
    ),
  importSheet: (link: string, tab: string | null) =>
    request<LeadFile & { cut_off: boolean }>("/api/google/sheets/import", {
      method: "POST",
      body: JSON.stringify({ link, tab }),
    }),
  saveGmailDraft: (file: string, number: number) =>
    request<GmailDraft>(`/api/batches/${encodeURIComponent(file)}/gmail/${number}`, {
      method: "POST",
    }),
  batches: () => request<BatchHistory>("/api/batches"),
  batch: (file: string) => request<BatchDetail>(`/api/batches/${encodeURIComponent(file)}`),
  setReviewed: (file: string, number: number, reviewed: boolean) =>
    request<{ reviewed: number[] }>(
      `/api/batches/${encodeURIComponent(file)}/reviewed/${number}`,
      { method: "PUT", body: JSON.stringify({ reviewed }) },
    ),
  startRun: (body: StartRun) =>
    request<RunSummary>("/api/runs", { method: "POST", body: JSON.stringify(body) }),
  run: (runId: string) => request<RunSummary>(`/api/runs/${runId}`),
  eventsUrl: (runId: string, after = 0) => `/api/runs/${runId}/events?after=${after}`,
  setKey: (key: string) =>
    request<HostedStatus>("/api/session/key", { method: "PUT", body: JSON.stringify({ key }) }),
  clearKey: () => request<HostedStatus>("/api/session/key", { method: "DELETE" }),
  resetWorkspace: () => request<HostedStatus>("/api/session/reset", { method: "POST" }),
};
