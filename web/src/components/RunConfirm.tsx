import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api } from "../lib/api";
import type { AgentName, TypicalCost } from "../lib/api";
import { useApp } from "../lib/app";
import { money, plural } from "../lib/format";
import { Dialog } from "./Dialog";
import { Button } from "./ui";

/** Asks before anything is spent, and says what a run has cost lately. */
export function RunConfirm({
  agent,
  costs,
  leads,
  baseline,
  onClose,
}: {
  agent: AgentName | null;
  costs: TypicalCost;
  /** The leads file a lead run would read. */
  leads?: { name: string; count: number };
  /** The brief a new one would be compared with. Pass it to let the user turn that off. */
  baseline?: string | null;
  onClose: () => void;
}) {
  const { status, start } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [compare, setCompare] = useState(true);
  const [competitors, setCompetitors] = useState<string[]>([]);
  const [competitor, setCompetitor] = useState("");

  const isBrief = agent === "competitive_brief";
  const demo = status?.demo ?? false;
  const hosted = status?.hosted;
  // Online demo without a key of the visitor's own: a small run on the owner's key, when the
  // server has one; otherwise the visitor has to add a key before anything can run.
  const small = hosted !== undefined && !hosted.visitor_key && hosted.owner_runs.configured;
  const needsKey = hosted !== undefined && !hosted.visitor_key && !hosted.owner_runs.configured;
  const navigate = useNavigate();

  useEffect(() => {
    if (!small || !isBrief) return;
    let live = true;
    api
      .briefs()
      .then((found) => {
        if (!live) return;
        setCompetitors(found.competitors);
        setCompetitor((current) => current || found.competitors[0] || "");
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [small, isBrief]);

  let cost: string;
  if (needsKey) {
    cost =
      "To run the agents in the online demo, add your own Anthropic API key in Settings first. " +
      "It is held in memory for this browser only and never saved.";
  } else if (small && hosted) {
    const runs = hosted.owner_runs;
    const what = isBrief
      ? `researches one competitor with up to ${hosted.small_run.brief_searches} web searches`
      : `drafts a follow-up for the first lead in this file, with up to ${hosted.small_run.lead_searches} web searches`;
    cost =
      `This runs on the owner's key as a small demo run: it ${what}, using ${hosted.small_run.model}. ` +
      `${runs.left} of ${runs.per_day} runs are left today for all visitors. ` +
      "For full-size runs, add your own key in Settings first.";
  } else if (hosted?.visitor_key) {
    cost = isBrief
      ? "This runs a full brief on your own API key and uses your credit, usually under a dollar."
      : "This drafts every lead in the file on your own API key and uses your credit.";
  } else if (demo) {
    cost = "Demo mode replays a scripted run. Nothing is spent.";
  } else if (isBrief) {
    cost = costs.brief
      ? `The last brief cost ${money(costs.brief)}. This one calls the Anthropic API and uses your credit.`
      : "This calls the Anthropic API and uses your credit, usually under a dollar.";
  } else {
    const each = costs.per_lead;
    cost =
      each && leads
        ? `Recent drafts cost about ${money(each)} per lead, so roughly ${money(each * leads.count)} for this file.`
        : "This calls the Anthropic API once per lead and uses your credit.";
  }

  function close() {
    setError(null);
    setCompare(true);
    onClose();
  }

  async function confirm() {
    if (!agent) return;
    setBusy(true);
    setError(null);
    try {
      await start(
        isBrief
          ? { agent, use_baseline: compare, competitor: small ? competitor || null : null }
          : { agent, leads_file: leads?.name ?? null },
      );
      close();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The run could not start.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={agent !== null}
      title={isBrief ? "Run the competitive brief?" : "Draft the lead follow-ups?"}
      onClose={close}
      footer={
        <>
          <Button onClick={close} disabled={busy}>
            Cancel
          </Button>
          {needsKey ? (
            <Button
              variant="primary"
              onClick={() => {
                close();
                navigate("/settings?tab=key");
              }}
            >
              Add my API key
            </Button>
          ) : (
            <Button variant="primary" onClick={confirm} busy={busy}>
              {isBrief ? "Run brief" : "Draft follow-ups"}
            </Button>
          )}
        </>
      }
    >
      {!isBrief && leads && (
        <p className="mb-2 text-ink">
          {small
            ? `The first of ${plural(leads.count, "lead")} in ${leads.name}. Drafts only: nothing is sent.`
            : `${plural(leads.count, "lead")} in ${leads.name}. Drafts only: nothing is sent.`}
        </p>
      )}
      <p>{cost}</p>
      {isBrief && small && competitors.length > 0 && (
        <label className="mt-4 flex flex-col gap-1.5 text-sm font-medium text-ink">
          Competitor to research
          <select
            value={competitor}
            onChange={(event) => setCompetitor(event.target.value)}
            className="h-10 rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink"
          >
            {competitors.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
      )}
      {isBrief && baseline && !small && !needsKey && (
        <label className="mt-4 flex items-start gap-2.5">
          <input
            type="checkbox"
            checked={compare}
            onChange={(event) => setCompare(event.target.checked)}
            className="mt-0.5 size-4 shrink-0 accent-accent"
          />
          <span>
            <span className="font-medium text-ink">Compare with the last brief</span>
            <span className="block text-[13px]">
              The new brief reports what changed since {baseline}.
            </span>
          </span>
        </label>
      )}
      {error && <p className="mt-3 font-medium text-bad">{error}</p>}
    </Dialog>
  );
}
