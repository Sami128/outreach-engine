import { CircleCheck, FolderOpen, Mail, Table2 } from "lucide-react";
import { useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { useGoogle } from "../../lib/google";
import { when } from "../../lib/format";
import { Dialog } from "../Dialog";
import { Badge, Button, Notice, Spinner } from "../ui";

function Card({
  icon,
  name,
  badge,
  children,
  action,
}: {
  icon: ReactNode;
  name: string;
  badge: ReactNode;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <li className="flex flex-col rounded-xl border border-line p-5">
      <div className="flex items-start justify-between gap-2">
        {icon}
        {badge}
      </div>
      <h3 className="mt-3 text-[19px] leading-snug">{name}</h3>
      <div className="mt-1 flex-1 text-sm text-muted">{children}</div>
      {action && <div className="mt-4">{action}</div>}
    </li>
  );
}

/** Settings: the link to Google. Sheets and Gmail are real; Drive is still to come. */
export function Integrations() {
  const { status, error, connect, disconnect } = useGoogle();
  const [asking, setAsking] = useState(false);
  const [deleteImports, setDeleteImports] = useState(true);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  // Why disconnecting failed. Shown inside the dialog, which covers the rest of the page.
  const [failure, setFailure] = useState<string | null>(null);

  if (!status) {
    return error ? (
      <Notice tone="bad" title="The Google link could not be checked">
        {error}
      </Notice>
    ) : (
      <p className="text-muted">Loading</p>
    );
  }

  const connected = status.state === "connected";
  const connecting = status.state === "connecting";
  const ready = status.setup === "ready";

  function closeDialog() {
    setFailure(null);
    setAsking(false);
  }

  async function confirmDisconnect() {
    setBusy(true);
    setNote(null);
    setFailure(null);
    try {
      const result = await disconnect(deleteImports);
      const removed = result.removed.length;
      setNote(
        (status?.demo
          ? "Disconnected. This was the demo stand-in, so there was nothing to cancel."
          : result.confirmed
            ? "Disconnected. Google has cancelled both permissions."
          : "The sign-in was removed from this computer, but Google did not confirm. Remove the app at myaccount.google.com/permissions as well.") +
          (removed > 0 ? ` ${removed} imported leads ${removed === 1 ? "file was" : "files were"} deleted.` : ""),
      );
      setAsking(false);
    } catch (reason) {
      setFailure(reason instanceof Error ? reason.message : "Disconnecting did not work.");
    } finally {
      setBusy(false);
    }
  }

  const connectButton = (
    <Button variant="primary" onClick={() => void connect()} disabled={!ready || connecting}>
      Connect
    </Button>
  );
  const state = (granted: boolean) =>
    connected && granted ? (
      <Badge tone="ok">Connected</Badge>
    ) : (
      <Badge tone="idle">Not connected</Badge>
    );

  return (
    <>
      <div className="rounded-xl border border-line bg-sunken/40 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-[19px] leading-snug">Google account</h3>
            <p className="mt-1 max-w-[64ch] text-sm text-muted">
              {connected &&
                `Connected${status.connected_at ? ` since ${when(status.connected_at)}` : ""}. ` +
                  (status.demo
                    ? "In demo mode nothing is kept and no real account is used."
                    : "The sign-in is kept in the macOS Keychain, not in the project folder.")}
              {connecting &&
                "Waiting for you on Google's page. A browser tab has opened: approve there, then come back. If you closed that tab, the wait ends by itself within 5 minutes and you can press Connect again."}
              {!connected &&
                !connecting &&
                "One sign-in covers both. Google will ask for two permissions: read your spreadsheets, and create Gmail drafts. The Gmail one cannot send email."}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {connecting && <Spinner className="size-5 text-accent" />}
            {connected ? (
              <Button onClick={() => setAsking(true)}>Disconnect Google</Button>
            ) : (
              <Button variant="primary" onClick={() => void connect()} disabled={!ready || connecting}>
                Connect Google
              </Button>
            )}
          </div>
        </div>
        {status.demo && (
          <p className="mt-3 text-sm font-medium text-ink">
            Demo mode: this is a stand-in. Nothing here contacts Google.
          </p>
        )}
        {(status.error || error) && (
          <p role="status" className="mt-3 text-sm font-medium text-bad">
            {status.error || error}
          </p>
        )}
        {note && (
          <p role="status" className="mt-3 text-sm font-medium text-ink">
            {note}
          </p>
        )}
      </div>

      {!ready && status.hosted && (
        <div className="mt-4">
          <Notice tone="warn" title="Google is off in the online demo">
            {status.setup_message}
          </Notice>
        </div>
      )}
      {!ready && !status.hosted && (
        <div className="mt-4">
          <Notice tone="warn" title="The Google sign-in file is not in place">
            {status.setup_message} It is the file you download once from your Google Cloud
            project when you create a Desktop app client.
          </Notice>
        </div>
      )}

      {/* Columns follow the card's own width, which is far less than the screen's. */}
      <ul className="mt-4 grid grid-cols-[repeat(auto-fit,minmax(13rem,1fr))] gap-4">
        <Card
          icon={<Table2 aria-hidden="true" className="size-6 text-muted" />}
          name="Google Sheets"
          badge={state(status.sheets)}
          action={
            connected && status.sheets ? (
              <Link
                to="/leads"
                className="text-sm font-medium text-accent-ink underline underline-offset-2"
              >
                Import a sheet on Lead Follow-ups
              </Link>
            ) : (
              !connected && connectButton
            )
          }
        >
          Import your leads from a sheet. It is saved as a file on this computer and checked
          like any other leads file before a run.
          {connected && !status.sheets && " This permission was not given. Disconnect, then connect again and tick it."}
        </Card>
        <Card
          icon={<Mail aria-hidden="true" className="size-6 text-muted" />}
          name="Gmail"
          badge={state(status.drafts)}
          action={
            connected && status.drafts ? (
              <p className="flex items-center gap-1.5 text-sm font-medium text-ink">
                <CircleCheck aria-hidden="true" className="size-4 text-ok" />
                Drafts only. It cannot send.
              </p>
            ) : (
              !connected && connectButton
            )
          }
        >
          Put a draft you have ticked Reviewed into your Gmail Drafts folder. Nothing is ever
          sent for you.
          {connected && !status.drafts && " This permission was not given. Disconnect, then connect again and tick it."}
        </Card>
        <Card
          icon={<FolderOpen aria-hidden="true" className="size-6 text-muted" />}
          name="Google Drive"
          badge={<Badge tone="idle">Coming soon</Badge>}
          action={
            <Button disabled aria-label="Connect Google Drive, coming soon">
              Connect
            </Button>
          }
        >
          Keep a copy of each brief and batch in a Drive folder. Not built yet.
        </Card>
      </ul>

      <Dialog
        open={asking}
        title="Disconnect Google?"
        onClose={closeDialog}
        footer={
          <>
            <Button onClick={closeDialog} disabled={busy}>
              Cancel
            </Button>
            <Button variant="primary" onClick={() => void confirmDisconnect()} busy={busy}>
              Disconnect
            </Button>
          </>
        }
      >
        <p>
          This cancels both permissions with Google and removes the sign-in from the Keychain.
          Drafts already in Gmail stay there.
        </p>
        <label className="mt-4 flex items-start gap-2.5">
          <input
            type="checkbox"
            checked={deleteImports}
            onChange={(event) => setDeleteImports(event.target.checked)}
            className="mt-0.5 size-4 shrink-0 accent-accent"
          />
          <span>
            <span className="font-medium text-ink">Also delete leads files imported from Sheets</span>
            <span className="block text-[13px]">
              {status.demo
                ? "Demo mode: only the made-up files named demo-google-sheet-… are deleted. Sheets you really imported are not touched."
                : "Files named google-sheet-… in the data folder. Your own files are not touched."}
            </span>
          </span>
        </label>
        {failure && (
          <p role="alert" className="mt-3 font-medium text-bad">
            {failure}
          </p>
        )}
      </Dialog>
    </>
  );
}
