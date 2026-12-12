import {
  Circle,
  CircleAlert,
  CircleCheck,
  Globe,
  PenLine,
  Save,
  Search,
  User,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import type { RunEvent } from "../lib/api";
import { useApp } from "../lib/app";
import { count, elapsed, plural, shortUrl } from "../lib/format";
import { CopyButton } from "./CopyButton";
import { Markdown } from "./Markdown";
import { Badge, Card, Spinner, icpTone } from "./ui";

type Started = Extract<RunEvent, { type: "started" }>;
type Finished = Extract<RunEvent, { type: "finished" }>;
type LeadStarted = Extract<RunEvent, { type: "lead_started" }>;
type Unsaved = Extract<RunEvent, { type: "unsaved" }>;

function describe(event: RunEvent): string | null {
  switch (event.type) {
    case "search":
      return event.query ? `Searching: ${event.query}` : "Searching";
    case "fetch":
      return `Opening ${event.url}`;
    case "tool_error":
      return `A ${event.tool} call did not run (${event.code})`;
    case "lead_started":
      return `Lead ${event.number} of ${event.total}: ${event.name}`;
    case "lead_finished":
      return `Draft ready for ${event.name}`;
    case "lead_failed":
      return `Could not draft for ${event.name}`;
    case "saving":
      return "Saving";
    case "note":
      return event.message;
    default:
      return null;
  }
}

function useElapsed(startedAt: string | undefined, ticking: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!ticking) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [ticking]);
  return startedAt ? Math.max(0, (now - new Date(startedAt).getTime()) / 1000) : 0;
}

/** One line of the feed: an icon, and what the agent did. */
function feedLine(event: RunEvent): { icon: LucideIcon; text: ReactNode; bad?: boolean } | null {
  switch (event.type) {
    case "search":
      return { icon: Search, text: event.query || "A web search" };
    case "fetch":
      return {
        icon: Globe,
        text: /^https?:/i.test(event.url) ? (
          <a
            href={event.url}
            target="_blank"
            rel="noopener noreferrer"
            title={event.url}
            className="underline decoration-line-strong underline-offset-2 hover:decoration-accent"
          >
            {shortUrl(event.url)}
          </a>
        ) : (
          event.url
        ),
      };
    case "tool_error":
      return { icon: CircleAlert, text: describe(event), bad: true };
    case "lead_started":
      return { icon: User, text: `${describe(event)}, ${event.company}` };
    case "lead_finished":
      return { icon: PenLine, text: describe(event) };
    case "lead_failed":
      return { icon: CircleAlert, text: `${describe(event)}: ${event.error}`, bad: true };
    case "saving":
      return { icon: Save, text: "Saving to the outputs folder" };
    case "note":
      return { icon: PenLine, text: event.message };
    default:
      return null;
  }
}

/** Every step so far, newest at the bottom. Follows new lines unless the reader scrolled up. */
function Feed({ events }: { events: RunEvent[] }) {
  const box = useRef<HTMLOListElement>(null);
  const following = useRef(true);
  const lines = events.flatMap((event) => {
    const line = feedLine(event);
    return line ? [{ seq: event.seq, ...line }] : [];
  });

  useEffect(() => {
    const list = box.current;
    if (list && following.current) list.scrollTop = list.scrollHeight;
  }, [lines.length]);

  if (lines.length === 0) return null;
  return (
    <ol
      ref={box}
      tabIndex={0}
      aria-label="What the agent has done so far"
      aria-live="off"
      onScroll={(event) => {
        const list = event.currentTarget;
        following.current = list.scrollHeight - list.scrollTop - list.clientHeight < 24;
      }}
      className="mt-4 max-h-64 overflow-y-auto rounded-xl border border-line bg-sunken/60 p-2 text-[13px]"
    >
      {lines.map(({ seq, icon: Icon, text, bad }) => (
        <li key={seq} className={`flex items-start gap-2.5 px-2 py-1.5 ${bad ? "text-bad" : "text-ink"}`}>
          <Icon aria-hidden="true" className={`mt-0.5 size-4 shrink-0 ${bad ? "" : "text-muted"}`} />
          <span className="min-w-0 break-words">{text}</span>
        </li>
      ))}
    </ol>
  );
}

type Step = Extract<RunEvent, { type: "search" | "fetch" | "tool_error" }>;

function isStep(event: RunEvent): event is Step {
  return event.type === "search" || event.type === "fetch" || event.type === "tool_error";
}

/** What the agent is doing for a lead right now, from the last step it reported. */
function activity(step: Step | undefined, long = false): string {
  if (!step) return "starting";
  if (step.type === "search") return long && step.query ? `searching: ${step.query}` : "searching";
  if (step.type === "fetch") return long ? `reading ${shortUrl(step.url)}` : "reading a page";
  return "a call did not run";
}

/** The steps reported for one lead: after it started, before the next lead did. */
function stepsFor(events: RunEvent[], number: number): Step[] {
  const begun = events.find((event) => event.type === "lead_started" && event.number === number);
  if (!begun) return [];
  const next = events.find(
    (event) =>
      event.seq > begun.seq &&
      (event.type === "lead_started" ||
        event.type === "lead_finished" ||
        event.type === "lead_failed"),
  );
  return events.filter(
    (event): event is Step => isStep(event) && event.seq > begun.seq && (!next || event.seq < next.seq),
  );
}

/** One row per lead in the batch: waiting, being researched, drafted or failed. */
function LeadFeed({
  events,
  leads,
  running,
}: {
  events: RunEvent[];
  leads: { name: string; company: string }[];
  running: boolean;
}) {
  return (
    <ol
      aria-label="Progress for each lead"
      aria-live="off"
      className="mt-4 divide-y divide-line rounded-xl border border-line bg-sunken/60 text-[13px]"
    >
      {leads.map((who, index) => {
        const number = index + 1;
        const begun = events.some(
          (event) => event.type === "lead_started" && event.number === number,
        );
        const done = events.find(
          (event): event is Extract<RunEvent, { type: "lead_finished" }> =>
            event.type === "lead_finished" && event.number === number,
        );
        const failed = events.find(
          (event): event is Extract<RunEvent, { type: "lead_failed" }> =>
            event.type === "lead_failed" && event.number === number,
        );
        const steps = stepsFor(events, number);
        const searches = steps.filter((step) => step.type === "search").length;
        // A run can end with a lead still open: the app was restarted, or the job broke.
        const open = begun && !done && !failed;
        const active = running && open;
        const stopped = !running && open;
        return (
          <li key={number} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5">
            {done && <CircleCheck aria-hidden="true" className="size-4 shrink-0 text-ok" />}
            {(failed || stopped) && (
              <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-bad" />
            )}
            {active && <Spinner className="size-4 shrink-0 text-accent" />}
            {!begun && <Circle aria-hidden="true" className="size-4 shrink-0 text-muted" />}
            <span className="min-w-0 flex-1 basis-40">
              <span className="font-medium text-ink">
                {number}. {who.name}
              </span>
              {who.company && <span className="text-muted">, {who.company}</span>}
            </span>
            <span className="min-w-0 break-words text-muted">
              {!begun && (running ? "Waiting" : "Not reached")}
              {active && sentence(activity(steps.at(-1), true))}
              {stopped && <span className="text-bad">Not finished</span>}
              {failed && <span className="text-bad">{failed.error}</span>}
              {done && (
                <span className="flex flex-wrap items-center gap-2">
                  {plural(searches, "search", "searches")}
                  {done.lead?.word_count !== undefined && ` · ${count(done.lead.word_count)} words`}
                  {done.lead?.icp && <Badge tone={icpTone(done.lead.icp)}>ICP {done.lead.icp}</Badge>}
                </span>
              )}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function sentence(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Text a run wrote but could not save. It was paid for, so it is shown, not lost. */
function Unsaved({ body }: { body: string }) {
  return (
    <div className="mt-4 rounded-xl border border-bad p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-semibold text-ink">The text was written but not saved</p>
          <p className="text-[13px] text-muted">
            Copy it now. It is gone once you dismiss this, start another run or close the page.
          </p>
        </div>
        <CopyButton text={body} label="Copy the text" />
      </div>
      <div className="mt-3 max-h-80 overflow-y-auto rounded-lg bg-sunken/60 p-4">
        <Markdown>{body}</Markdown>
      </div>
    </div>
  );
}

/**
 * The run in flight, or the one that just ended. Hidden when there is neither.
 * With `feed`, every search and opened page is listed as it happens.
 */
export function NowRunning({ feed = false }: { feed?: boolean }) {
  const { run, events, running, dismissRun } = useApp();
  const seconds = useElapsed(run?.started_at, running);
  if (!run) return null;

  const started = events.find((event): event is Started => event.type === "started");
  const finished = events.find((event): event is Finished => event.type === "finished");
  const searches = events.filter((event) => event.type === "search").length;
  const fetches = events.filter((event) => event.type === "fetch").length;
  const refused = events.filter((event) => event.type === "tool_error").length;
  const lead = events.findLast((event): event is LeadStarted => event.type === "lead_started");
  const unsaved = events.find((event): event is Unsaved => event.type === "unsaved");
  const latest = events.map(describe).findLast((line) => line !== null);

  const isBrief = run.agent === "competitive_brief";
  const name = isBrief ? "competitive brief" : "lead follow-ups";
  const failed = finished?.status === "failed";
  // A brief has one budget for the whole run. Lead budgets are per lead, so no "of" there.
  const caps = isBrief ? started : undefined;

  let progress = 0;
  if (lead) progress = (lead.number - 1) / lead.total;
  else if (started && isBrief) progress = Math.min(searches / Math.max(started.search_cap, 1), 0.95);
  if (finished) progress = 1;

  return (
    <Card className="mb-8 p-5">
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-center gap-3">
          {running && <Spinner className="size-5 text-accent" />}
          {finished && !failed && <CircleCheck aria-hidden="true" className="size-5 text-ok" />}
          {failed && <CircleAlert aria-hidden="true" className="size-5 text-bad" />}
          <div>
            {/* Only the outcome is announced: the clock and the counts change every second. */}
            <h2 aria-live="polite" className="text-[19px] leading-snug">
              {running && `Running the ${name}`}
              {finished && !failed && `The ${name} finished`}
              {failed && `The ${name} did not finish`}
            </h2>
            <p className="text-[13px] text-muted">
              {running ? `${elapsed(seconds)} so far` : failed ? finished?.error : "Saved to outputs"}
            </p>
          </div>
        </div>
        {!running && (
          <button
            type="button"
            onClick={dismissRun}
            aria-label="Dismiss"
            className="rounded-lg p-1.5 text-muted hover:bg-sunken hover:text-ink"
          >
            <X aria-hidden="true" className="size-4" />
          </button>
        )}
      </div>

      <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-line">
        <div
          className={`h-full rounded-full transition-[width] duration-500 ${failed ? "bg-bad" : "bg-accent"}`}
          style={{ width: `${Math.round(progress * 100)}%` }}
        />
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[13px] text-muted">
        <span className="flex items-center gap-1.5">
          <Search aria-hidden="true" className="size-4" />
          {caps
            ? `${count(searches)} of ${count(caps.search_cap)} searches`
            : plural(searches, "search", "searches")}
        </span>
        <span className="flex items-center gap-1.5">
          <Globe aria-hidden="true" className="size-4" />
          {caps && caps.fetch_cap > 0
            ? `${count(fetches)} of ${count(caps.fetch_cap)} pages opened`
            : `${plural(fetches, "page")} opened`}
        </span>
        {refused > 0 && <span className="text-bad">{plural(refused, "call")} did not run</span>}
        {lead && (
          <span>
            Lead {lead.number} of {lead.total}
          </span>
        )}
      </div>

      {running && lead && (
        <p className="mt-3 truncate text-sm text-ink">
          Lead {lead.number} of {lead.total}: {lead.name} - {activity(stepsFor(events, lead.number).at(-1))}...
        </p>
      )}
      {unsaved && <Unsaved body={unsaved.body} />}
      {feed && isBrief && <Feed events={events} />}
      {feed && !isBrief && started?.leads && (
        <LeadFeed events={events} leads={started.leads} running={running} />
      )}
      {!feed && running && !lead && latest && (
        <p className="mt-3 truncate text-sm text-ink">{latest}</p>
      )}
    </Card>
  );
}
