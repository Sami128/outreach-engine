import { ChevronDown, MailPlus, Play, ShieldCheck, Table2, Upload } from "lucide-react";
import { memo, useEffect, useRef, useState } from "react";
import type { ChangeEvent, ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { CopyButton } from "../components/CopyButton";
import { Dialog } from "../components/Dialog";
import { HistoryList, HistoryPicker } from "../components/History";
import { Markdown } from "../components/Markdown";
import { NowRunning } from "../components/NowRunning";
import { RunConfirm } from "../components/RunConfirm";
import { SetupNotices } from "../components/SetupNotices";
import { Badge, Button, Card, Meta, Notice, PageHeader, RunHint, cx, icpTone } from "../components/ui";
import { api } from "../lib/api";
import type {
  BatchDetail,
  BatchItem,
  Draft,
  DraftLimits,
  GmailDraft,
  GoogleStatus,
  LeadFile,
  LeadPreview,
} from "../lib/api";
import { useApp } from "../lib/app";
import { count, longDay, money, plural, timeOfDay } from "../lib/format";
import { useGoogle } from "../lib/google";
import { useLoad } from "../lib/useLoad";

const NO_COSTS = { brief: null, per_lead: null };
const NO_LIMITS: DraftLimits = { subject_words: 6, body_words: 150 };
const ICP_ORDER = ["Yes", "Partial", "No", "Unclear"] as const;
const MAX_UPLOAD_BYTES = 1_000_000;

type OkDraft = Extract<Draft, { status: "ok" }>;

function sentence(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function IcpCounts({ icp }: { icp: BatchItem["icp"] }) {
  const shown = ICP_ORDER.filter((match) => (icp[match] ?? 0) > 0);
  if (shown.length === 0) return null;
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      {shown.map((match) => (
        <Badge key={match} tone={icpTone(match)}>
          {match} {icp[match]}
        </Badge>
      ))}
    </span>
  );
}

/** A fold-out: closed until asked for, so a card stays short enough to scan. */
function Fold({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="group mt-4 rounded-xl border border-line">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-xl px-4 py-2.5 text-sm font-medium text-ink [&::-webkit-details-marker]:hidden">
        {title}
        <ChevronDown
          aria-hidden="true"
          className="size-4 text-muted transition-transform group-open:rotate-180"
        />
      </summary>
      <div className="px-4 pb-4 text-muted">{children}</div>
    </details>
  );
}

// ----------------------------------------------------------------------- a new batch

/** The leads in the chosen file, so they can be checked before anything is spent. */
function PreviewTable({ preview }: { preview: LeadPreview }) {
  return (
    <div
      tabIndex={0}
      role="region"
      aria-label="Leads in this file"
      className="mt-4 max-h-80 overflow-auto rounded-xl border border-line"
    >
      <table className="w-full min-w-[640px] border-collapse text-left text-sm">
        <thead className="sticky top-0 bg-sunken text-[13px] text-muted">
          <tr>
            {["", "Name", "Company", "Role", "Source", "Notes"].map((heading) => (
              <th key={heading} scope="col" className="px-3 py-2 font-medium">
                {heading || <span className="sr-only">Number</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {preview.leads.map((lead, index) => (
            <tr key={index} className="border-t border-line align-top">
              <td className="px-3 py-2 text-muted">{index + 1}</td>
              <td className="px-3 py-2 font-medium text-ink">
                {lead.name}
                {/* Here, not under Notes: on a narrow screen that column is scrolled away. */}
                {!lead.notes && (
                  <span className="mt-1 block">
                    <Badge tone="warn">No notes</Badge>
                  </span>
                )}
              </td>
              <td className="px-3 py-2">{lead.company || "–"}</td>
              <td className="px-3 py-2">{lead.role || "–"}</td>
              <td className="px-3 py-2">{lead.source || "–"}</td>
              <td className="px-3 py-2">
                {lead.notes ? (
                  <span className="line-clamp-2" title={lead.notes}>
                    {lead.notes}
                  </span>
                ) : (
                  "–"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const FIELD =
  "mt-1 block h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink placeholder:text-muted";

/** Asks which sheet to bring in. The sheet is copied to a file here; it is not read live. */
function SheetImport({
  open,
  google,
  onClose,
  onImported,
}: {
  open: boolean;
  google: GoogleStatus | null;
  onClose: () => void;
  onImported: (file: LeadFile & { cut_off: boolean }) => void;
}) {
  const [link, setLink] = useState("");
  const [tab, setTab] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const linked = google?.state === "connected" && google.sheets;

  function close() {
    setError(null);
    onClose();
  }

  async function bringIn() {
    setBusy(true);
    setError(null);
    try {
      const saved = await api.importSheet(link.trim(), tab.trim() || null);
      setLink("");
      setTab("");
      onImported(saved);
      onClose();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The sheet could not be imported.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      title="Import from Google Sheets"
      onClose={close}
      footer={
        <>
          <Button onClick={close} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={() => void bringIn()}
            busy={busy}
            disabled={!linked || !link.trim()}
          >
            Import
          </Button>
        </>
      }
    >
      {!linked ? (
        <p>
          Google Sheets is not connected yet.{" "}
          <Link to="/settings?tab=integrations" className="font-medium text-accent-ink underline">
            Connect it in Settings
          </Link>
          , then come back here.
        </p>
      ) : (
        <>
          <p>
            Row 1 of the sheet must hold the column names: Name, Company, Role, Source and
            Notes. An Email column is optional and is only used to address a draft.
          </p>
          <label className="mt-4 block">
            <span className="font-medium text-ink">The sheet's address</span>
            <input
              value={link}
              onChange={(event) => setLink(event.target.value)}
              placeholder="https://docs.google.com/spreadsheets/d/…"
              className={FIELD}
            />
          </label>
          <label className="mt-3 block">
            <span className="font-medium text-ink">Tab name</span>
            <input
              value={tab}
              onChange={(event) => setTab(event.target.value)}
              placeholder="Leave blank for the first tab"
              className={FIELD}
            />
          </label>
          {google?.demo && (
            <p className="mt-3 text-[13px]">
              Demo mode: a made-up sheet of 3 leads is imported, as a file named
              demo-google-sheet-….
            </p>
          )}
        </>
      )}
      {error && <p className="mt-3 font-medium text-bad">{error}</p>}
    </Dialog>
  );
}

function NewBatch({
  files,
  chosen,
  preview,
  loading,
  error,
  blocked,
  google,
  onChoose,
  onUploaded,
  onRun,
}: {
  files: LeadFile[];
  chosen: string | null;
  preview: LeadPreview | null;
  loading: boolean;
  /** Why the chosen file could not be loaded, when it could not. */
  error: string | null;
  blocked: boolean;
  google: GoogleStatus | null;
  onChoose: (name: string) => void;
  onUploaded: (name: string) => void;
  onRun: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [importing, setImporting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState<{ bad: boolean; text: string } | null>(null);

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = ""; // so the same file can be chosen again after a fix
    if (!file) return;
    setMessage(null);
    if (file.size > MAX_UPLOAD_BYTES) {
      setMessage({ bad: true, text: "That file is too large. A leads file should be well under 1 MB." });
      return;
    }
    setUploading(true);
    try {
      const text = await file.text();
      if (text.includes("�")) {
        throw new Error("That file is not UTF-8 text. Save it as CSV UTF-8, then upload it again.");
      }
      const saved = await api.uploadLeads(file.name, text);
      setMessage({
        bad: false,
        text: `Saved as ${saved.name} in the data folder, with ${plural(saved.count, "lead")}.`,
      });
      onUploaded(saved.name);
    } catch (reason) {
      const text = reason instanceof Error ? reason.message : "The file could not be uploaded.";
      setMessage({ bad: true, text });
    } finally {
      setUploading(false);
    }
  }

  const ready = preview !== null && !preview.error && preview.count > 0;
  return (
    <Card className="mb-8 p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-[22px] leading-snug">New batch</h2>
          <p className="text-[13px] text-muted">
            One researched draft per lead. Drafts only: nothing is sent.
          </p>
        </div>
        <div className="flex min-w-0 max-w-full flex-wrap items-end gap-2">
          {files.length > 0 && (
            // The label may shrink: a long file name must not push the card past the screen.
            <label className="block min-w-0 flex-1 basis-56">
              <span className="text-[13px] text-muted">Leads file</span>
              <select
                value={chosen ?? ""}
                onChange={(event) => onChoose(event.target.value)}
                className="mt-1 block h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink"
              >
                {files.map((file) => (
                  <option key={file.name} value={file.name}>
                    {file.name}
                    {file.error ? " · needs fixing" : ` · ${plural(file.count, "lead")}`}
                    {file.example ? " · made-up example" : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
          <input
            ref={input}
            type="file"
            accept=".csv,text/csv"
            onChange={upload}
            className="sr-only"
            tabIndex={-1}
            aria-hidden="true"
          />
          <Button onClick={() => input.current?.click()} busy={uploading}>
            {!uploading && <Upload aria-hidden="true" className="size-4" />}
            Upload a CSV
          </Button>
          <Button onClick={() => setImporting(true)}>
            <Table2 aria-hidden="true" className="size-4" />
            Import from Google Sheets
          </Button>
        </div>
      </div>
      <SheetImport
        open={importing}
        google={google}
        onClose={() => setImporting(false)}
        onImported={(saved) => {
          setMessage({
            bad: false,
            text:
              `Imported ${plural(saved.count, "lead")} from Google Sheets as ${saved.name}.` +
              (saved.cut_off ? " Only the first 2,000 rows were read." : ""),
          });
          onUploaded(saved.name);
        }}
      />

      {message && (
        <p
          role="status"
          className={cx("mt-3 text-sm font-medium", message.bad ? "text-bad" : "text-ink")}
        >
          {message.text}
        </p>
      )}

      {files.length === 0 && !loading && (
        <p className="mt-4 text-muted">
          There is no leads file yet. Upload a CSV with the columns Name, Company, Role, Source
          and Notes. It is saved in the data folder on this computer and goes nowhere else.
        </p>
      )}
      {loading && !preview && files.length > 0 && <p className="mt-4 text-muted">Loading</p>}
      {!loading && !preview && error && (
        <div className="mt-4">
          <Notice tone="bad" title="This file could not be loaded">
            {error}
          </Notice>
        </div>
      )}

      {preview?.error && (
        <div className="mt-4">
          <Notice tone="bad" title="This file cannot be used yet">
            {preview.error}
          </Notice>
        </div>
      )}
      {preview && !preview.error && preview.blank_notes > 0 && (
        <div className="mt-4">
          <Notice
            tone="warn"
            title={`${plural(preview.blank_notes, "lead has", "leads have")} no Notes`}
          >
            Those drafts will rely on research alone. A line on how you met, or what they asked,
            makes a better email.
          </Notice>
        </div>
      )}
      {preview && !preview.error && <PreviewTable preview={preview} />}

      {preview && !preview.error && (
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted">
            {plural(preview.count, "lead")} in {preview.name}
          </p>
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <RunHint />
            <Button variant="primary" onClick={onRun} disabled={blocked || !ready}>
              <Play aria-hidden="true" className="size-4" />
              Draft follow-ups
            </Button>
          </span>
        </div>
      )}
    </Card>
  );
}

// -------------------------------------------------------------------------- one draft

function Fact({ label, children }: { label: string; children: string }) {
  if (!children) return null;
  return (
    <>
      <dt className="text-[13px] text-muted sm:pt-0.5">{label}</dt>
      <dd className="min-w-0 text-ink max-sm:mb-2">
        <Markdown size="sm">{children}</Markdown>
      </dd>
    </>
  );
}

function Email({ draft, limits }: { draft: OkDraft; limits: DraftLimits }) {
  const subjectOver = draft.subject_words > limits.subject_words;
  const bodyOver = draft.word_count >= limits.body_words;
  return (
    <div className="mt-5 rounded-xl border border-line bg-sunken/50 p-4 md:p-5">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <p className="text-[13px] text-muted">Subject</p>
          <p className="break-words font-semibold text-ink">{draft.subject || "No subject line"}</p>
        </div>
        <div className="flex items-center gap-2">
          {subjectOver ? (
            <Badge tone="bad">
              {plural(draft.subject_words, "word")}, limit {limits.subject_words}
            </Badge>
          ) : (
            <span className="text-[13px] text-muted">{plural(draft.subject_words, "word")}</span>
          )}
          {draft.subject && <CopyButton text={draft.subject} label="Copy subject" />}
        </div>
      </div>

      <div className="mt-4 whitespace-pre-wrap break-words border-t border-line pt-4 text-[15px] leading-relaxed text-ink">
        {draft.body || "No email body was found in this draft."}
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
        {bodyOver ? (
          <Badge tone="bad">
            {plural(draft.word_count, "word")}, should be under {limits.body_words}
          </Badge>
        ) : (
          <p className="text-sm text-ink">
            <span className="font-semibold">{plural(draft.word_count, "word")}</span>
            <span className="text-muted"> · the limit is under {limits.body_words}</span>
          </p>
        )}
        {draft.body && <CopyButton text={draft.body} label="Copy email" />}
      </div>
    </div>
  );
}

/** Where a draft stands with Gmail: already there, or what is needed to put it there. */
function GmailRow({
  saved,
  reviewed,
  linked,
  demo,
  busy,
  error,
  onSave,
}: {
  saved: GmailDraft | undefined;
  reviewed: boolean;
  linked: boolean;
  /** Demo mode: the "draft" is a stand-in and Gmail was never contacted. */
  demo: boolean;
  busy: boolean;
  error: string | undefined;
  onSave: () => void;
}) {
  if (saved && demo) {
    return (
      <p className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 text-sm text-ink">
        <Badge tone="ok">In Gmail drafts</Badge>
        <span>Demo mode: this shows how it looks. No real draft was made.</span>
      </p>
    );
  }
  if (saved) {
    return (
      <p className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 text-sm text-ink">
        <Badge tone="ok">In Gmail drafts</Badge>
        <span>
          {saved.has_recipient ? "Addressed to the lead." : "No address on file: add it in Gmail."}{" "}
          Not sent.
        </span>
        {saved.url ? (
          <a
            href={saved.url}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-accent-ink underline underline-offset-2"
          >
            Open in Gmail
          </a>
        ) : (
          <span className="text-muted">Look in your Gmail Drafts folder.</span>
        )}
      </p>
    );
  }
  let hint = "Creates a draft in your Gmail. Nothing is sent.";
  if (!linked) hint = "Connect Google in Settings to put this draft in Gmail.";
  else if (!reviewed) hint = "Tick Reviewed first. Only reviewed drafts go to Gmail.";
  return (
    <div className="mt-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted">{hint}</p>
        <Button onClick={onSave} disabled={!linked || !reviewed} busy={busy}>
          {!busy && <MailPlus aria-hidden="true" className="size-4" />}
          Save to Gmail drafts
        </Button>
      </div>
      {error && <p className="mt-2 text-sm font-medium text-bad">{error}</p>}
    </div>
  );
}

function DraftCard({
  draft,
  limits,
  reviewed,
  onReviewed,
  gmail,
  gmailLinked,
  gmailDemo,
  gmailBusy,
  gmailError,
  onSaveToGmail,
}: {
  draft: Draft;
  limits: DraftLimits;
  reviewed: boolean;
  onReviewed: (number: number, done: boolean) => void;
  gmail: GmailDraft | undefined;
  gmailLinked: boolean;
  gmailDemo: boolean;
  gmailBusy: boolean;
  gmailError: string | undefined;
  onSaveToGmail: (number: number) => void;
}) {
  const who = [draft.company, draft.role].filter(Boolean).join(" · ");
  return (
    <Card className="p-6 md:p-7">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
        <div className="min-w-0">
          <h3 className="text-[22px] leading-snug">{draft.name}</h3>
          {who && <p className="text-sm text-muted">{who}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {draft.status === "ok" ? (
            <Badge tone={icpTone(draft.icp)}>ICP {draft.icp}</Badge>
          ) : (
            <Badge tone="bad">Failed</Badge>
          )}
          {draft.status === "ok" && (
            <label className="flex cursor-pointer items-center gap-2 text-sm font-medium text-ink">
              <input
                type="checkbox"
                checked={reviewed}
                onChange={(event) => onReviewed(draft.number, event.target.checked)}
                className="size-4 accent-accent"
              />
              Reviewed
            </label>
          )}
        </div>
      </div>

      {draft.status === "failed" ? (
        <p className="mt-4 text-sm text-ink">
          No draft was written for this lead. <span className="text-muted">{draft.error}</span>
        </p>
      ) : (
        <>
          <dl className="mt-4 grid gap-x-5 gap-y-2 text-sm sm:grid-cols-[6.5rem_minmax(0,1fr)]">
            <Fact label="Source">{draft.source}</Fact>
            <Fact label="ICP match">{draft.icp_reason}</Fact>
            <Fact label="Angle">{draft.angle}</Fact>
            <Fact label="Offer match">{draft.offer}</Fact>
          </dl>

          {draft.notes.map((note, index) => (
            <div key={index} className="mt-4 rounded-xl border border-accent bg-accent-soft/40 px-4 py-3">
              {note.label && <p className="text-sm font-semibold text-ink">{note.label}</p>}
              <div className="text-ink">
                <Markdown size="sm">{note.text}</Markdown>
              </div>
            </div>
          ))}

          {draft.research && (
            <Fold title="Research summary">
              <Markdown size="sm">{draft.research}</Markdown>
            </Fold>
          )}

          <Email draft={draft} limits={limits} />
          <GmailRow
            saved={gmail}
            reviewed={reviewed}
            linked={gmailLinked}
            demo={gmailDemo}
            busy={gmailBusy}
            error={gmailError}
            onSave={() => onSaveToGmail(draft.number)}
          />

          {draft.checks.length > 0 && (
            <div className="mt-4">
              <Notice tone="warn" title="Check before you use this draft">
                <ul className="list-disc space-y-1 pl-5">
                  {draft.checks.map((check) => (
                    <li key={check}>{sentence(check)}.</li>
                  ))}
                </ul>
              </Notice>
            </div>
          )}

          <Fold title="Everything the agent wrote for this lead">
            <Markdown size="sm">{draft.text}</Markdown>
          </Fold>
        </>
      )}
    </Card>
  );
}

// -------------------------------------------------------------------------- one batch

/** One saved batch: its figures, then a card per lead. */
const BatchView = memo(function BatchView({
  batch,
  limits,
  gmailLinked,
  gmailDemo,
  onReviewedCount,
}: {
  batch: BatchDetail;
  limits: DraftLimits;
  /** Whether Google is connected with the permission to create drafts. */
  gmailLinked: boolean;
  gmailDemo: boolean;
  onReviewedCount: (file: string, count: number) => void;
}) {
  const [reviewed, setReviewed] = useState(batch.reviewed);
  const [gmail, setGmail] = useState(batch.gmail);
  // Every draft on its way to Gmail right now. Each card stays busy until its own answer
  // is back, even when another card is clicked meanwhile.
  const [sending, setSending] = useState<number[]>([]);
  const [gmailErrors, setGmailErrors] = useState<Record<number, string>>({});
  const [hideReviewed, setHideReviewed] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const drafted = batch.leads.filter((lead) => lead.status === "ok").length;
  const saved = [longDay(batch.date), batch.version > 1 && `version ${batch.version}`];
  if (batch.finished_at) saved.push(timeOfDay(batch.finished_at));
  const problems = ["Failed", "Not reached"].filter((label) => batch.facts[label]);

  async function mark(number: number, done: boolean) {
    const before = reviewed;
    const next = done ? [...before, number] : before.filter((n) => n !== number);
    setReviewed(next); // show the tick at once; put it back if the save fails
    setError(null);
    try {
      const kept = (await api.setReviewed(batch.file, number, done)).reviewed;
      setReviewed(kept);
      onReviewedCount(batch.file, kept.length);
    } catch (reason) {
      setReviewed(before);
      setError(reason instanceof Error ? reason.message : "The tick could not be saved.");
    }
  }

  async function saveToGmail(number: number) {
    setSending((current) => [...current, number]);
    setGmailErrors((current) => ({ ...current, [number]: "" }));
    try {
      const saved = await api.saveGmailDraft(batch.file, number);
      setGmail((current) => ({ ...current, [number]: saved }));
    } catch (reason) {
      const text = reason instanceof Error ? reason.message : "The draft could not be saved.";
      setGmailErrors((current) => ({ ...current, [number]: text }));
    } finally {
      setSending((current) => current.filter((item) => item !== number));
    }
  }

  const shown = batch.leads.filter((lead) => !(hideReviewed && reviewed.includes(lead.number)));
  return (
    <article>
      <Card className="p-6 md:p-8">
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
          <div className="min-w-0">
            <p className="text-[13px] text-muted">{saved.filter(Boolean).join(" · ")}</p>
            <h2 className="mt-1 text-[30px] leading-tight tracking-[-0.01em] [font-variant-numeric:tabular-nums_lining-nums]">
              {batch.processed} of {batch.planned} leads drafted
            </h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {batch.status !== "complete" && <Badge tone="warn">Incomplete</Badge>}
            <IcpCounts icp={batch.icp} />
          </div>
        </div>

        <p className="mt-5 flex items-center gap-2.5 rounded-lg bg-accent-soft px-4 py-3 font-display text-[18px] leading-snug text-ink">
          <ShieldCheck aria-hidden="true" className="size-5 shrink-0 text-accent-ink" />
          Drafts for review. Nothing was sent.
        </p>

        {drafted > 0 && (
          <div className="mt-5">
            <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
              <p className="font-medium text-ink">
                {reviewed.length} of {drafted} reviewed
              </p>
              <label className="flex cursor-pointer items-center gap-2 text-muted">
                <input
                  type="checkbox"
                  checked={hideReviewed}
                  onChange={(event) => setHideReviewed(event.target.checked)}
                  className="size-4 accent-accent"
                />
                Hide reviewed drafts
              </label>
            </div>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-line">
              <div
                className="h-full rounded-full bg-ok transition-[width] duration-300"
                style={{ width: `${Math.round((reviewed.length / drafted) * 100)}%` }}
              />
            </div>
          </div>
        )}
        {error && <p className="mt-3 text-sm font-medium text-bad">{error}</p>}

        <Meta
          items={[
            ["Cost", batch.logged ? money(batch.cost) : "Not in the run log"],
            ...(batch.logged
              ? ([
                  ["Searches", count(batch.usage.web_searches)],
                  ["Pages opened", count(batch.usage.web_fetches)],
                  ["Model", batch.model ?? "–"],
                ] as Array<[string, string]>)
              : []),
            ["Leads file", batch.source || "–"],
            ["File", batch.file],
          ]}
        />
      </Card>

      {problems.length > 0 && (
        <div className="mt-4">
          <Notice tone="warn" title="This batch is not complete">
            <ul className="list-disc space-y-1 pl-5">
              {problems.map((label) => (
                <li key={label}>
                  {label}: {batch.facts[label]}
                </li>
              ))}
            </ul>
          </Notice>
        </div>
      )}

      <div className="mt-4 flex flex-col gap-4">
        {shown.map((lead) => (
          <DraftCard
            key={lead.number}
            draft={lead}
            limits={limits}
            reviewed={reviewed.includes(lead.number)}
            onReviewed={mark}
            gmail={gmail[lead.number]}
            gmailLinked={gmailLinked}
            gmailDemo={gmailDemo}
            gmailBusy={sending.includes(lead.number)}
            gmailError={gmailErrors[lead.number] || undefined}
            onSaveToGmail={(number) => void saveToGmail(number)}
          />
        ))}
        {shown.length === 0 && (
          <Card className="p-6 text-center text-muted">Every draft in this batch is reviewed.</Card>
        )}
      </div>

      {batch.footer && (
        <div className="mt-4 px-1 text-muted">
          <Markdown size="sm">{batch.footer}</Markdown>
        </div>
      )}
    </article>
  );
});

// --------------------------------------------------------------------------- the page

export function Leads() {
  const { status, run, events, running, finishedCount } = useApp();
  const [params, setParams] = useSearchParams();
  const [confirming, setConfirming] = useState(false);
  const [fileName, setFileName] = useState<string | null>(null);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const google = useGoogle().status;

  const files = useLoad(api.leadFiles);
  const leadFiles = files.data?.files ?? [];
  const chosen =
    fileName && leadFiles.some((file) => file.name === fileName)
      ? fileName
      : (leadFiles[0]?.name ?? null);
  const preview = useLoad(
    () => (chosen ? api.leadFile(chosen) : Promise.resolve(null)),
    chosen,
  );
  const shownPreview = preview.data && preview.data.name === chosen ? preview.data : null;

  const list = useLoad(api.batches, finishedCount);
  const batches = list.data?.batches ?? [];
  const limits = list.data?.limits ?? NO_LIMITS;
  const selected = params.get("file") ?? batches[0]?.file ?? null;
  // Only a batch in the history is ever asked for, so a mistyped link makes no request.
  const known = batches.some((item) => item.file === selected);
  const detail = useLoad(
    () => (selected && known ? api.batch(selected) : Promise.resolve(null)),
    known ? selected : null,
  );
  const shown = detail.data && detail.data.file === selected ? detail.data : null;

  // When a lead run that was watched from this page ends well, show the new batch.
  const ours = run?.agent === "lead_followup";
  const watching = useRef(false);
  useEffect(() => {
    if (running) {
      watching.current = ours;
      return;
    }
    if (!watching.current) return;
    watching.current = false;
    const end = events.findLast((event) => event.type === "finished");
    if (end?.type === "finished" && end.status !== "failed") setParams({}, { replace: true });
  }, [running, ours, events, setParams]);

  const blocked =
    running ||
    (status?.api_key === "missing" && !status.hosted) ||
    Boolean(status?.config_error);

  return (
    <>
      <PageHeader
        title="Lead Follow-ups"
        kicker={
          <>
            <ShieldCheck aria-hidden="true" className="size-3.5" />
            Drafts only. Nothing is ever sent.
          </>
        }
        subtitle="Research each new lead and draft a follow-up email in your voice"
      />
      <SetupNotices />
      <NowRunning feed />

      {files.error && (
        <div className="mb-6">
          <Notice tone="bad" title="The leads files could not load">
            {files.error}
          </Notice>
        </div>
      )}
      {files.data && (
        <NewBatch
          files={leadFiles}
          chosen={chosen}
          preview={shownPreview}
          loading={preview.loading}
          error={preview.error}
          blocked={blocked}
          google={google}
          onChoose={setFileName}
          onUploaded={(name) => {
            setFileName(name);
            files.reload();
          }}
          onRun={() => setConfirming(true)}
        />
      )}

      {list.error && (
        <Notice tone="bad" title="The batches could not load">
          {list.error}
        </Notice>
      )}
      {list.loading && !list.data && <p className="text-muted">Loading</p>}
      {list.data && batches.length === 0 && (
        <Card className="p-8 text-center">
          <h2 className="text-[22px]">No batches yet</h2>
          <p className="mx-auto mt-2 max-w-prose text-muted">
            Draft follow-ups for a leads file and each lead gets a card here: the ICP match, the
            angle, the offer that fits, and an email ready to copy.
          </p>
        </Card>
      )}

      {batches.length > 0 && (
        <>
          <HistoryPicker
            items={batches}
            selected={selected}
            onPick={(file) => setParams(file === batches[0].file ? {} : { file })}
          />
          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_272px] lg:items-start">
            <div className="min-w-0">
              {shown && (
                <BatchView
                  key={shown.file}
                  batch={shown}
                  limits={limits}
                  gmailLinked={google?.state === "connected" && google.drafts}
                  gmailDemo={google?.demo ?? false}
                  onReviewedCount={(file, reviewed) =>
                    setCounts((current) => ({ ...current, [file]: reviewed }))
                  }
                />
              )}
              {!known && (
                <Notice tone="bad" title="There is no saved batch with that name">
                  It may have been moved or deleted.{" "}
                  <Link to="/leads" className="font-medium text-accent-ink underline">
                    Show the latest batch
                  </Link>
                </Notice>
              )}
              {known && !shown && detail.loading && <p className="text-muted">Loading</p>}
              {known && !shown && !detail.loading && detail.error && (
                <Notice tone="bad" title="That batch could not be opened">
                  {detail.error}
                </Notice>
              )}
            </div>
            <HistoryList items={batches} selected={selected} base="/leads">
              {(item) => (
                <>
                  <span className="mt-1 block text-[13px] text-muted">
                    {item.processed} of {item.planned} drafted ·{" "}
                    {counts[item.file] ?? item.reviewed_count} reviewed
                  </span>
                  <span className="mt-2 block">
                    <IcpCounts icp={item.icp} />
                  </span>
                </>
              )}
            </HistoryList>
          </div>
        </>
      )}

      <RunConfirm
        agent={confirming ? "lead_followup" : null}
        costs={list.data?.typical_cost ?? NO_COSTS}
        leads={shownPreview ? { name: shownPreview.name, count: shownPreview.count } : undefined}
        onClose={() => setConfirming(false)}
      />
    </>
  );
}
