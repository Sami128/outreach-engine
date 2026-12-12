import { CalendarClock } from "lucide-react";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { CompetitorsForm } from "../components/settings/CompetitorsForm";
import { FileEditor } from "../components/settings/FileEditor";
import { Integrations } from "../components/settings/Integrations";
import { ModelForm } from "../components/settings/ModelForm";
import { SetupNotices } from "../components/SetupNotices";
import { Badge, Button, Card, Notice, PageHeader, UnsavedDot, cx } from "../components/ui";
import { api } from "../lib/api";
import type { SettingsFile, SettingsOverview } from "../lib/api";
import { useApp } from "../lib/app";
import { useUnsaved } from "../lib/drafts";
import { useLoad } from "../lib/useLoad";

const TABS = [
  { id: "brand-brain", label: "Brand Brain", drafts: "brand-brain/" },
  { id: "agents", label: "Agent instructions", drafts: "agents/" },
  { id: "competitors", label: "Competitors", drafts: "competitors" },
  { id: "model", label: "Model and budgets", drafts: "model" },
  { id: "key", label: "API key", drafts: null },
  { id: "integrations", label: "Integrations", drafts: null },
  { id: "schedule", label: "Schedule", drafts: null },
] as const;

type TabId = (typeof TABS)[number]["id"];

/** A set of files with one open at a time: the brand brain, or the agent instructions. */
function Files({
  files,
  intro,
  backups,
  onSaved,
  onStale,
}: {
  files: SettingsFile[];
  intro: ReactNode;
  backups: string;
  onSaved: (file: SettingsFile) => void;
  onStale: () => void;
}) {
  const unsaved = useUnsaved();
  const [open, setOpen] = useState<string | null>(null);
  const file = files.find((item) => item.name === open) ?? files[0];
  if (!file) return <p className="text-muted">There are no files here to edit.</p>;
  return (
    <>
      <p className="max-w-[72ch] text-sm text-muted">{intro}</p>
      <div role="group" aria-label="File" className="mt-4 flex flex-wrap gap-2">
        {files.map((item) => {
          const current = item.name === file.name;
          const edited = unsaved.includes(`${item.area}/${item.name}`);
          return (
            <button
              key={item.name}
              type="button"
              aria-pressed={current}
              onClick={() => setOpen(item.name)}
              className={cx(
                "inline-flex h-9 items-center gap-2 rounded-full border px-3.5 text-[13px] font-medium",
                current
                  ? "border-accent bg-accent-soft text-accent-ink"
                  : "border-line-strong text-ink hover:bg-sunken",
              )}
            >
              {item.name}
              {edited && <UnsavedDot />}
            </button>
          );
        })}
      </div>
      <div className="mt-5 border-t border-line pt-5">
        <FileEditor key={file.name} file={file} backups={backups} onSaved={onSaved} onStale={onStale} />
      </div>
    </>
  );
}

/** Online demo only: a visitor can lend the server their own key for this session. */
function HostedKey() {
  const { status, refreshStatus } = useApp();
  const hosted = status?.hosted;
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!hosted) return null;

  async function act(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      setKey("");
      await refreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  const runs = hosted.owner_runs;
  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-[19px] leading-snug">Anthropic API key</h3>
        {hosted.visitor_key ? (
          <Badge tone="ok">Your key, this session</Badge>
        ) : runs.configured ? (
          <Badge tone="warn">Owner's key, small runs</Badge>
        ) : (
          <Badge tone="warn">No key yet</Badge>
        )}
      </div>
      <p className="mt-2 max-w-[72ch] text-sm text-muted">
        {hosted.visitor_key
          ? "Runs use your key, at the size set in Model and budgets, with no daily limit. The server holds the key in memory for this browser only. It is never saved, logged or shown again, and it is forgotten after " +
            `${hosted.key_ttl_minutes} idle minutes.`
          : runs.configured
            ? `Without a key of your own, runs use the owner's key: ${runs.left} of ${runs.per_day} left today for all visitors, each researching one competitor or one lead with ${hosted.small_run.model} and a few searches.`
            : "Add your own key to run the agents. The server holds it in memory for this browser only. It is never saved, logged or shown again, and it is forgotten after " +
              `${hosted.key_ttl_minutes} idle minutes.`}
      </p>

      {hosted.visitor_key ? (
        <div className="mt-4">
          <Button onClick={() => void act(api.clearKey)} busy={busy}>
            Remove my key
          </Button>
        </div>
      ) : (
        <form
          className="mt-4 flex max-w-[72ch] flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (key.trim()) void act(() => api.setKey(key));
          }}
        >
          <label className="flex min-w-[18rem] flex-1 flex-col gap-1.5 text-sm font-medium text-ink">
            Your API key
            <input
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={key}
              onChange={(event) => setKey(event.target.value)}
              placeholder="sk-ant-…"
              className="h-10 rounded-lg border border-line-strong bg-surface px-3 font-mono text-[13px] text-ink"
            />
          </label>
          <Button variant="primary" type="submit" busy={busy} disabled={!key.trim()}>
            Use my key
          </Button>
        </form>
      )}
      {error && <p className="mt-3 text-sm font-medium text-bad">{error}</p>}

      <h3 className="mt-7 text-[19px] leading-snug">Before you paste a key</h3>
      <ol className="mt-2 max-w-[72ch] list-decimal space-y-2 pl-5 text-sm text-ink marker:text-muted">
        <li>
          In the Anthropic console, under Settings, then API keys, create a new key just for this
          demo.
        </li>
        <li>Set a monthly spend limit on that key's workspace, so a run can never cost more than you expect.</li>
        <li>Delete the key when you're done trying the demo.</li>
      </ol>
      <p className="mt-4 max-w-[72ch] text-[13px] text-muted">
        To keep a key on your own computer instead, run the app locally: it reads the key from a
        file and never shows a box like this one.
      </p>
    </>
  );
}

function ApiKey({ folder }: { folder: string }) {
  const { status } = useApp();
  const state = status?.api_key;
  if (status?.hosted) return <HostedKey />;
  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-[19px] leading-snug">Anthropic API key</h3>
        {state === "configured" && <Badge tone="ok">Configured</Badge>}
        {state === "missing" && <Badge tone="bad">Missing</Badge>}
        {state === "demo" && <Badge tone="warn">Demo mode: not used</Badge>}
      </div>
      <p className="mt-2 max-w-[72ch] text-sm text-muted">
        {state === "configured" &&
          "A key was found when the app started. This page only ever learns whether one is set. It never receives the key and cannot show it."}
        {state === "missing" &&
          "No key was found when the app started, so runs are switched off. Add one as below, then restart the app."}
        {state === "demo" &&
          "Demo mode replays scripted runs and never calls the API, so no key is needed while it is on."}
      </p>

      <h3 className="mt-7 text-[19px] leading-snug">Where the key goes</h3>
      <ol className="mt-2 max-w-[72ch] list-decimal space-y-2 pl-5 text-sm text-ink marker:text-muted">
        <li>
          Create a key in the Anthropic console, under Settings, then API keys.
        </li>
        <li>
          Open the project folder:
          <span className="mt-1 block break-all rounded-lg bg-sunken px-3 py-2 font-mono text-[13px]">
            {folder}
          </span>
        </li>
        <li>
          Copy the file <code className="rounded bg-sunken px-1 font-mono text-[13px]">.env.example</code>{" "}
          and name the copy <code className="rounded bg-sunken px-1 font-mono text-[13px]">.env</code>.
          Files that start with a dot are hidden in Finder. Press Cmd, Shift and the full stop key
          together to show them.
        </li>
        <li>
          In <code className="rounded bg-sunken px-1 font-mono text-[13px]">.env</code>, put your key
          after <code className="rounded bg-sunken px-1 font-mono text-[13px]">ANTHROPIC_API_KEY=</code>{" "}
          and save.
        </li>
        <li>Stop the app with Ctrl-C in its terminal and start it again.</li>
      </ol>
      <p className="mt-4 max-w-[72ch] text-[13px] text-muted">
        The key stays in that one file on this computer. The file is git-ignored, and there is no
        box here to type a key into, so it cannot leak from this page.
      </p>
    </>
  );
}

const PLANNED = [
  { agent: "Competitive brief", when: "Monday, 8:00 AM" },
  { agent: "Lead follow-ups", when: "Wednesday, 9:00 AM" },
];

function Schedule() {
  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <CalendarClock aria-hidden="true" className="size-6 text-muted" />
        <h3 className="text-[19px] leading-snug">Weekly schedule</h3>
        <Badge tone="idle">Coming soon</Badge>
      </div>
      <p className="mt-2 max-w-[72ch] text-sm text-muted">
        Nothing runs on its own yet. These are the planned times. Until this is built, use the
        Run buttons on the other pages.
      </p>
      <dl className="mt-4 max-w-md divide-y divide-line rounded-xl border border-line">
        {PLANNED.map(({ agent, when }) => (
          <div key={agent} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
            <dt className="font-medium text-ink">{agent}</dt>
            <dd className="text-sm text-ink">{when}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

export function Settings() {
  const { status, refreshStatus } = useApp();
  const [params] = useSearchParams();
  const unsaved = useUnsaved();
  const loaded = useLoad(api.settings);
  const [data, setData] = useState<SettingsOverview | null>(null);
  useEffect(() => {
    if (loaded.data) setData(loaded.data);
  }, [loaded.data]);

  const wanted = params.get("tab");
  const tab: TabId = TABS.some((item) => item.id === wanted) ? (wanted as TabId) : "brand-brain";

  /** Put one saved file back into what the page holds, without loading everything again. */
  function keep(file: SettingsFile) {
    setData((current) => {
      if (!current) return current;
      const key = file.area === "agents" ? "agents" : "brand_brain";
      return {
        ...current,
        [key]: current[key].map((item) => (item.name === file.name ? file : item)),
      };
    });
  }

  return (
    <>
      <PageHeader
        title="Settings"
        kicker={status?.hosted ? "Online demo" : "Stored on this computer"}
        subtitle="What the agents know, who they watch, and what a run may spend"
      />

      {status?.hosted && <SetupNotices />}

      {status?.demo && !status.hosted && (
        <div className="mb-6">
          <Notice tone="warn" title="These are your real files">
            Demo mode only replaces the paid API calls. Saving here changes the same brand brain,
            instructions and settings that real runs use. Every save keeps the version before it.
          </Notice>
        </div>
      )}

      {/* The tabs wrap onto a second row when they do not fit, so none is ever hidden. */}
      <nav aria-label="Settings sections" className="mb-6 flex flex-wrap gap-x-1 border-b border-line">
        {TABS.map((item) => {
          const current = item.id === tab;
          const prefix = item.drafts;
          const edited = prefix !== null && unsaved.some((key) => key.startsWith(prefix));
          return (
            <Link
              key={item.id}
              to={`/settings?tab=${item.id}`}
              aria-current={current ? "page" : undefined}
              className={cx(
                "-mb-px inline-flex h-11 items-center gap-2 border-b-2 px-3 text-sm font-medium",
                current
                  ? "border-accent text-ink"
                  : "border-transparent text-muted hover:text-ink",
              )}
            >
              {item.label}
              {edited && <UnsavedDot />}
            </Link>
          );
        })}
      </nav>

      {loaded.error && !data && (
        <Notice tone="bad" title="The settings could not load">
          {loaded.error}
        </Notice>
      )}
      {loaded.loading && !data && <p className="text-muted">Loading</p>}

      {data && (
        <Card className="p-6 md:p-8">
          {tab === "brand-brain" && (
            <Files
              files={data.brand_brain}
              backups={data.backups_folder}
              onSaved={keep}
              onStale={loaded.reload}
              intro={
                status?.hosted
                  ? "Who the business is, in its own words. Every one of these files is sent in full with each request, so the agents write and judge as it would. In the online demo, saving puts your version in a private copy only you can see."
                  : "Who you are, in your own words. Every one of these files is sent in full with each request, so the agents write and judge as you would. They stay on this computer and are never committed."
              }
            />
          )}
          {tab === "agents" && (
            <Files
              files={data.agents}
              backups={data.backups_folder}
              onSaved={keep}
              onStale={loaded.reload}
              intro="What each agent does and how it reports. After a run, note what you would change in the Refinements Log at the end of the file, then fold it into the instructions."
            />
          )}
          {tab === "competitors" && (
            <CompetitorsForm
              data={data.competitors}
              backups={data.backups_folder}
              onSaved={(competitors) =>
                setData((current) => current && { ...current, competitors })
              }
              onStale={loaded.reload}
            />
          )}
          {tab === "model" && (
            <ModelForm
              data={data.model}
              backups={data.backups_folder}
              onSaved={(model) => {
                // The competitor note quotes the brief's budget, and other pages block
                // runs while the settings file is unreadable: both follow this save.
                const budget = model.values;
                setData(
                  (current) =>
                    current && {
                      ...current,
                      model,
                      competitors: budget
                        ? {
                            ...current.competitors,
                            searches: budget.brief_searches,
                            fetches: budget.brief_fetches,
                          }
                        : current.competitors,
                    },
                );
                void refreshStatus();
              }}
              onStale={loaded.reload}
            />
          )}
          {tab === "key" && <ApiKey folder={data.project_folder} />}
          {tab === "integrations" && <Integrations />}
          {tab === "schedule" && <Schedule />}
        </Card>
      )}
    </>
  );
}
