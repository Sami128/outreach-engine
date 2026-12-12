import { Play, ShieldCheck, TriangleAlert } from "lucide-react";
import { useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { CostChart } from "../components/CostChart";
import { NowRunning } from "../components/NowRunning";
import { RunConfirm } from "../components/RunConfirm";
import { SetupNotices } from "../components/SetupNotices";
import {
  Badge,
  Button,
  Notice,
  PageHeader,
  RunHint,
  Stat,
  cx,
  icpTone,
  threatTone,
} from "../components/ui";
import { api } from "../lib/api";
import type { AgentName, BatchCard, BriefCard, Dashboard as Board } from "../lib/api";
import { useApp } from "../lib/app";
import { count, money, plural, shortDay, when } from "../lib/format";
import { useLoad } from "../lib/useLoad";

function RunStatus({ status }: { status: string }) {
  return status === "complete" ? null : <Badge tone="warn">Incomplete</Badge>;
}

/** "$0.62 · 14 searches · 6 pages opened" for one run. */
function RunFacts({ cost, usage }: { cost: number | null; usage: BriefCard["usage"] }) {
  return (
    <p className="text-[13px] text-muted">
      {money(cost)} · {plural(usage.web_searches ?? 0, "search", "searches")} ·{" "}
      {count(usage.web_fetches)} {usage.web_fetches === 1 ? "page" : "pages"} opened
    </p>
  );
}

/** One of the two columns under the chart: a ruled heading, its story, then its actions. */
function Column({
  id,
  title,
  when: finished,
  badge,
  children,
  run,
  runLabel,
  lastCost,
  openTo,
  disabled,
}: {
  id: string;
  title: string;
  when: string | null;
  badge?: ReactNode;
  children: ReactNode;
  run: () => void;
  runLabel: string;
  lastCost: number | null | undefined;
  openTo: string;
  disabled: boolean;
}) {
  return (
    <article aria-labelledby={id} className="flex flex-col gap-[18px] border-t border-line pt-[18px]">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id={id} className="text-[22px] leading-snug">
          {title}
        </h2>
        <span className="flex items-center gap-2">
          {badge}
          <span className="text-[13px] text-muted">{finished ?? "Not run yet"}</span>
        </span>
      </div>
      {children}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2.5">
        <Button variant="primary" onClick={run} disabled={disabled}>
          <Play aria-hidden="true" className="size-3.5 fill-current" />
          {runLabel}
        </Button>
        <Link
          to={openTo}
          className="inline-flex h-10 items-center rounded-lg border border-line-strong bg-surface px-4 text-sm font-semibold text-ink hover:bg-sunken"
        >
          Open
        </Link>
        <RunHint cost={lastCost} />
      </div>
    </article>
  );
}

function LastBrief({ brief, run, disabled }: { brief: BriefCard | null; run: () => void; disabled: boolean }) {
  return (
    <Column
      id="last-brief"
      title="Last brief"
      when={brief ? when(brief.finished_at) : null}
      badge={brief ? <RunStatus status={brief.status} /> : undefined}
      run={run}
      runLabel="Run brief"
      lastCost={brief?.cost}
      openTo="/brief"
      disabled={disabled}
    >
      {!brief && (
        <p className="text-muted">
          Run the brief to see this week's competitor moves and how much of a threat each one is.
        </p>
      )}
      {brief && (
        <>
          {brief.threat_levels.length > 0 && (
            <ul aria-label="Threat level by competitor" className="flex flex-col">
              {brief.threat_levels.map((threat) => (
                <li
                  key={threat.competitor}
                  className="flex items-center justify-between gap-3 border-b border-line py-2.5"
                >
                  <span className="min-w-0 font-medium text-ink">{threat.competitor}</span>
                  <Badge tone={threatTone(threat.level)}>{threat.level} threat</Badge>
                </li>
              ))}
            </ul>
          )}
          <p className="line-clamp-3 font-display text-[17px] leading-normal text-ink">
            {brief.executive_summary}
          </p>
          <RunFacts cost={brief.cost} usage={brief.usage} />
        </>
      )}
    </Column>
  );
}

const MATCHES = ["Yes", "Partial", "No", "Unclear"] as const;

function LastBatch({ batch, run, disabled }: { batch: BatchCard | null; run: () => void; disabled: boolean }) {
  const failed = batch ? batch.planned - batch.processed : 0;
  return (
    <Column
      id="last-batch"
      title="Last lead batch"
      when={batch ? when(batch.finished_at) : null}
      badge={batch ? <RunStatus status={batch.status} /> : undefined}
      run={run}
      runLabel="Draft follow-ups"
      lastCost={batch?.cost}
      openTo="/leads"
      disabled={disabled}
    >
      {!batch && (
        <p className="text-muted">
          Draft follow-ups to get one email per lead, each matched to the right offer.
        </p>
      )}
      {batch && (
        <>
          <div className="flex flex-col gap-2.5">
            <p className="font-display text-[30px] leading-tight tracking-[-0.01em] text-ink [font-variant-numeric:tabular-nums_lining-nums]">
              {batch.processed} of {plural(batch.planned, "lead")} drafted
            </p>
            {batch.planned > 0 && (
              <div aria-hidden="true" className="flex gap-1">
                {batch.planned <= 20 ? (
                  Array.from({ length: batch.planned }, (_, index) => (
                    <span
                      key={index}
                      className={cx(
                        "h-1.5 flex-1 rounded-sm",
                        index < batch.processed ? "bg-ink" : "bg-line-strong",
                      )}
                    />
                  ))
                ) : (
                  <span className="h-1.5 flex-1 overflow-hidden rounded-sm bg-line-strong">
                    <span
                      className="block h-full bg-ink"
                      style={{ width: `${(batch.processed / batch.planned) * 100}%` }}
                    />
                  </span>
                )}
              </div>
            )}
            {failed > 0 && (
              <p className="text-[13px] text-muted">{plural(failed, "lead")} not drafted.</p>
            )}
          </div>
          <div className="flex flex-col gap-2">
            <p className="text-[13px] font-medium text-muted">ICP match</p>
            <ul className="flex flex-wrap gap-x-5 gap-y-2">
              {MATCHES.map((match) => (
                <li key={match} className="flex items-center gap-2">
                  <Badge tone={icpTone(match)}>{match}</Badge>
                  <span className="font-semibold text-ink">{count(batch.icp[match])}</span>
                </li>
              ))}
            </ul>
          </div>
          {batch.to_check > 0 && (
            <p className="flex items-center gap-2 text-sm font-medium text-ink">
              <TriangleAlert aria-hidden="true" className="size-4 shrink-0 text-accent-ink" />
              {plural(batch.to_check, "draft needs", "drafts need")} checking before you use{" "}
              {batch.to_check === 1 ? "it" : "them"}
            </p>
          )}
          <RunFacts cost={batch.cost} usage={batch.usage} />
          <p className="flex items-center gap-2 text-[13px] text-muted">
            <ShieldCheck aria-hidden="true" className="size-4 shrink-0" />
            Drafts only. Nothing was sent.
          </p>
        </>
      )}
    </Column>
  );
}

function Loaded({ board }: { board: Board }) {
  const { status, running } = useApp();
  const [confirming, setConfirming] = useState<AgentName | null>(null);
  const blocked =
    running ||
    (status?.api_key === "missing" && !status.hosted) ||
    Boolean(status?.config_error);
  const first = board.by_day[0]?.date;
  const total = board.by_day.reduce((sum, day) => sum + day.cost, 0);

  return (
    <div className="flex flex-col gap-10">
      <section
        aria-label="This week and this month"
        className="grid grid-cols-[repeat(auto-fit,minmax(min(200px,100%),1fr))] gap-x-8 gap-y-7"
      >
        <Stat
          label="Cost this week"
          value={money(board.cost_week)}
          hint={plural(board.runs_week, "run")}
        />
        <Stat
          label="Cost this month"
          value={money(board.cost_month)}
          hint={plural(board.runs_month, "run")}
        />
        <Stat label="Briefs this month" value={count(board.briefs_month)} />
        <Stat label="Leads drafted this month" value={count(board.leads_month)} />
      </section>

      <section aria-labelledby="spend" className="flex flex-col gap-[18px] border-t border-line pt-[18px]">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 id="spend" className="text-[22px] leading-snug">
            Spend, last {board.by_day.length} days
          </h2>
          <p className="text-[13px] text-muted">
            {first ? `${shortDay(first)} to today · ` : ""}
            {money(total)} in all, at list prices
          </p>
        </div>
        <CostChart days={board.by_day} />
      </section>

      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(420px,100%),1fr))] gap-x-12 gap-y-10">
        <LastBrief
          brief={board.last_brief}
          run={() => setConfirming("competitive_brief")}
          disabled={blocked}
        />
        <LastBatch
          batch={board.last_batch}
          run={() => setConfirming("lead_followup")}
          disabled={blocked || board.leads_file.count === 0}
        />
      </div>
      {board.leads_file.error && (
        <p className="-mt-6 text-[13px] text-muted">Leads file: {board.leads_file.error}</p>
      )}

      <RunConfirm
        agent={confirming}
        costs={board.typical_cost}
        leads={board.leads_file}
        onClose={() => setConfirming(null)}
      />
    </div>
  );
}

export function Dashboard() {
  const { finishedCount } = useApp();
  const { data, error, loading } = useLoad(api.dashboard, finishedCount);
  const today = new Date().toLocaleDateString("en-US", {
    weekday: "long",
    month: "long",
    day: "numeric",
    year: "numeric",
  });

  return (
    <>
      <PageHeader
        title="Dashboard"
        kicker={today}
        subtitle="Spend, and the latest work from both agents."
      />
      <SetupNotices />
      <NowRunning />
      {error && <Notice tone="bad" title="The dashboard could not load">{error}</Notice>}
      {loading && !data && <p className="text-muted">Loading</p>}
      {data && <Loaded board={data} />}
    </>
  );
}
