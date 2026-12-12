import { useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../lib/api";
import { useApp } from "../lib/app";
import { Button, Notice } from "./ui";

/** The online demo's rules, in one place at the top of every page. */
function HostedNotice() {
  const { status, refreshStatus } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const hosted = status?.hosted;
  if (!hosted) return null;
  const runs = hosted.owner_runs;

  async function reset() {
    setBusy(true);
    setError(null);
    try {
      await api.resetWorkspace();
      await refreshStatus();
      window.location.reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
      setBusy(false);
    }
  }

  return (
    <>
      <Notice tone="accent" title="This is the online demo">
        <p>
          {hosted.visitor_key ? (
            <>
              Runs use <strong className="text-ink">your own API key</strong>, at full size, until
              you remove it in Settings.
            </>
          ) : runs.configured ? (
            <>
              You can run it on the owner's key: {runs.left} of {runs.per_day} runs left today for
              all visitors, each a small one (one competitor or one lead, on a smaller model).
              For full runs, <Link to="/settings?tab=key" className="font-medium text-accent-ink underline underline-offset-2">add your own API key</Link>.
            </>
          ) : (
            <>
              To run the agents, <Link to="/settings?tab=key" className="font-medium text-accent-ink underline underline-offset-2">add your own API key</Link>.
            </>
          )}{" "}
          Drafts are never sent, and Google sign-in is off here.
        </p>
        {hosted.workspace === "private" ? (
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <span>
              You're working on your own copy of the data. Only you can see it, and it's deleted
              after {hosted.workspace_ttl_hours} idle hours.
            </span>
            <Button size="sm" onClick={reset} busy={busy}>
              Go back to the original data
            </Button>
          </div>
        ) : (
          <p className="mt-2">
            You're looking at the owner's data. To try your own, edit anything in Settings or
            upload a leads file: you get a private copy only you can see.
          </p>
        )}
        {error && <p className="mt-2 font-medium text-bad">{error}</p>}
      </Notice>
    </>
  );
}

/** What has to be fixed before anything can run. Shows nothing when all is well. */
export function SetupNotices() {
  const { status, statusError } = useApp();
  return (
    <div className="mb-6 flex flex-col gap-3 empty:hidden">
      <HostedNotice />
      {statusError && (
        <Notice tone="bad" title="The app's server is not answering">
          {statusError}
        </Notice>
      )}
      {status?.api_key === "missing" && !status.hosted && (
        <Notice tone="bad" title="No API key is configured">
          Add ANTHROPIC_API_KEY to the .env file in the project folder, then restart the app.
          Runs are switched off until then.
        </Notice>
      )}
      {status?.config_error && (
        <Notice tone="bad" title="A settings file needs fixing">
          {status.config_error}
        </Notice>
      )}
    </div>
  );
}
