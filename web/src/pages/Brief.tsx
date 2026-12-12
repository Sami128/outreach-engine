import { ChevronDown, Play } from "lucide-react";
import { memo, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { CopyButton } from "../components/CopyButton";
import { HistoryList, HistoryPicker } from "../components/History";
import { Markdown } from "../components/Markdown";
import { NowRunning } from "../components/NowRunning";
import { RunConfirm } from "../components/RunConfirm";
import { SetupNotices } from "../components/SetupNotices";
import { Badge, Button, Card, Meta, Notice, PageHeader, RunHint, threatTone } from "../components/ui";
import { api } from "../lib/api";
import type { BriefDetail, BriefItem } from "../lib/api";
import { useApp } from "../lib/app";
import { count, longDay, money, plainText, timeOfDay } from "../lib/format";
import { useLoad } from "../lib/useLoad";

const NO_COSTS = { brief: null, per_lead: null };

function sectionId(index: number): string {
  return `brief-section-${index + 1}`;
}

function sentence(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function usedOf(used: number | undefined, cap: number | null): string {
  return cap ? `${count(used)} of ${count(cap)}` : count(used);
}

function Threats({ brief }: { brief: BriefItem }) {
  if (brief.threat_levels.length === 0) return null;
  return (
    <span className="mt-2 flex flex-wrap gap-1.5">
      {brief.threat_levels.map((threat) => (
        <span key={threat.competitor} title={threat.competitor}>
          <Badge tone={threatTone(threat.level)}>
            <span className="sr-only">{threat.competitor}: </span>
            {threat.level}
          </Badge>
        </span>
      ))}
    </span>
  );
}

/** One saved brief, laid out for reading. */
const BriefView = memo(function BriefView({ brief }: { brief: BriefDetail }) {
  const competitors = brief.sections.flatMap((section, index) =>
    section.threat ? [{ id: sectionId(index), name: section.title, ...section.threat }] : [],
  );
  const saved = [
    longDay(brief.date),
    brief.version > 1 && `version ${brief.version}`,
    brief.finished_at && timeOfDay(brief.finished_at),
  ];

  return (
    <article>
      <Card className="p-6 md:p-8">
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
          <div className="min-w-0">
            <p className="text-[13px] text-muted">{saved.filter(Boolean).join(" · ")}</p>
            <h2 className="mt-1 text-[26px] leading-tight">{brief.title || "Competitive brief"}</h2>
          </div>
          <div className="flex items-center gap-2">
            {brief.status !== "complete" && <Badge tone="warn">Incomplete</Badge>}
            <CopyButton text={brief.markdown} label="Copy as Markdown" />
          </div>
        </div>

        {brief.intro && (
          <div className="mt-4 max-w-[72ch]">
            <Markdown>{brief.intro}</Markdown>
          </div>
        )}

        {competitors.length > 0 && (
          <ul className="mt-6 grid grid-cols-[repeat(auto-fit,minmax(11rem,1fr))] gap-3">
            {competitors.map((competitor) => (
              <li key={competitor.id}>
                <a
                  href={`#${competitor.id}`}
                  className="flex h-full flex-col gap-2 rounded-xl border border-line bg-sunken/50 p-4 hover:border-line-strong"
                >
                  {/* The badge stays top right; a long name wraps beside it instead of pushing it down. */}
                  <span className="flex items-start justify-between gap-2">
                    <span className="min-w-0 font-medium text-ink">{competitor.name}</span>
                    <Badge tone={threatTone(competitor.level)}>{competitor.level}</Badge>
                  </span>
                  <span className="line-clamp-3 text-[13px] text-muted">
                    {plainText(competitor.reason)}
                  </span>
                </a>
              </li>
            ))}
          </ul>
        )}

        {brief.logged ? (
          <Meta
            items={[
              ["Cost", money(brief.cost)],
              ["Searches", usedOf(brief.usage.web_searches, brief.search_cap)],
              ["Pages opened", usedOf(brief.usage.web_fetches, brief.fetch_cap)],
              ["Model", brief.model ?? "–"],
              ["File", brief.file],
            ]}
          />
        ) : (
          <Meta items={[["File", brief.file], ["Cost", "Not in the run log"]]} />
        )}
      </Card>

      {brief.warnings.length > 0 && (
        <div className="mt-4">
          <Notice tone="warn" title="Worth knowing about this run">
            <ul className="list-disc space-y-1 pl-5">
              {brief.warnings.map((warning) => (
                <li key={warning}>{sentence(warning)}</li>
              ))}
            </ul>
          </Notice>
        </div>
      )}

      {brief.sections.length > 0 && (
        <Card className="mt-4 divide-y divide-line">
          {brief.sections.map((section, index) => (
            <section
              key={sectionId(index)}
              id={sectionId(index)}
              className="scroll-mt-6 p-6 md:p-8"
            >
              <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
                <h3 className="text-[22px] leading-snug">{section.title}</h3>
                {section.threat && (
                  <Badge tone={threatTone(section.threat.level)}>
                    {section.threat.level} threat
                  </Badge>
                )}
              </div>
              <div className="max-w-[72ch]">
                <Markdown
                  size={section.kind === "summary" ? "lg" : "md"}
                  highlightThreat={section.kind === "competitor"}
                >
                  {section.body}
                </Markdown>
              </div>
            </section>
          ))}
        </Card>
      )}

      {brief.checked && (
        <Card className="mt-4">
          <details className="group">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-xl px-6 py-4 md:px-8 [&::-webkit-details-marker]:hidden">
              <span className="font-medium text-ink">What the agent checked</span>
              <ChevronDown
                aria-hidden="true"
                className="size-4 text-muted transition-transform group-open:rotate-180"
              />
            </summary>
            <div className="max-w-[72ch] px-6 pb-6 text-muted md:px-8">
              <Markdown size="sm">{brief.checked}</Markdown>
            </div>
          </details>
        </Card>
      )}

      {brief.footer && (
        <div className="mt-4 px-1 text-muted">
          <Markdown size="sm">{brief.footer}</Markdown>
        </div>
      )}
    </article>
  );
});

export function Brief() {
  const { status, run, events, running, finishedCount } = useApp();
  const [params, setParams] = useSearchParams();
  const [confirming, setConfirming] = useState(false);
  const list = useLoad(api.briefs, finishedCount);

  const briefs = list.data?.briefs ?? [];
  const selected = params.get("file") ?? briefs[0]?.file ?? null;
  // Only a brief in the history is ever asked for, so a mistyped link makes no request.
  const known = briefs.some((item) => item.file === selected);
  const detail = useLoad(
    () => (selected && known ? api.brief(selected) : Promise.resolve(null)),
    known ? selected : null,
  );
  const shown = detail.data && detail.data.file === selected ? detail.data : null;

  const ours = run?.agent === "competitive_brief";

  // When a brief run that was watched from this page ends well, show the new brief.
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

  const competitors = list.data?.competitors ?? [];
  const blocked =
    running ||
    (status?.api_key === "missing" && !status.hosted) ||
    Boolean(status?.config_error) ||
    Boolean(list.data?.competitors_error);
  const runButton = (
    <Button variant="primary" onClick={() => setConfirming(true)} disabled={blocked}>
      <Play aria-hidden="true" className="size-4" />
      Run brief
    </Button>
  );

  return (
    <>
      <PageHeader
        title="Competitive Brief"
        kicker="Competitor research"
        subtitle={
          competitors.length > 0
            ? `Tracking ${competitors.join(" · ")}`
            : "What your tracked competitors did, and what to do about it"
        }
        action={
          <span className="flex flex-col items-start gap-1.5 md:items-end">
            {runButton}
            <RunHint cost={list.data?.typical_cost.brief} />
          </span>
        }
      />
      <SetupNotices />
      {list.data?.competitors_error && (
        <div className="mb-6">
          <Notice tone="bad" title="The competitor list needs fixing">
            {list.data.competitors_error}
          </Notice>
        </div>
      )}
      <NowRunning feed />

      {list.error && (
        <Notice tone="bad" title="The briefs could not load">
          {list.error}
        </Notice>
      )}
      {list.loading && !list.data && <p className="text-muted">Loading</p>}

      {list.data && briefs.length === 0 && (
        <Card className="p-8 text-center">
          <h2 className="text-[22px]">No briefs yet</h2>
          <p className="mx-auto mt-2 max-w-prose text-muted">
            Run the brief and the agent researches each tracked competitor, then writes up what
            changed, how much of a threat each one is, and what to do about it.
          </p>
          <div className="mt-5">{runButton}</div>
        </Card>
      )}

      {briefs.length > 0 && (
        <>
          <HistoryPicker
            items={briefs}
            selected={selected}
            onPick={(file) => setParams(file === briefs[0].file ? {} : { file })}
          />
          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_272px] lg:items-start">
            <div className="min-w-0">
              {shown && <BriefView brief={shown} />}
              {!known && (
                <Notice tone="bad" title="There is no saved brief with that name">
                  It may have been moved or deleted.{" "}
                  <Link to="/brief" className="font-medium text-accent-ink underline">
                    Show the latest brief
                  </Link>
                </Notice>
              )}
              {known && !shown && detail.loading && <p className="text-muted">Loading</p>}
              {known && !shown && !detail.loading && detail.error && (
                <Notice tone="bad" title="That brief could not be opened">
                  {detail.error}
                </Notice>
              )}
            </div>
            <HistoryList items={briefs} selected={selected} base="/brief">
              {(item) => <Threats brief={item} />}
            </HistoryList>
          </div>
        </>
      )}

      <RunConfirm
        agent={confirming ? "competitive_brief" : null}
        costs={list.data?.typical_cost ?? NO_COSTS}
        baseline={briefs[0]?.file ?? null}
        onClose={() => setConfirming(false)}
      />
    </>
  );
}
