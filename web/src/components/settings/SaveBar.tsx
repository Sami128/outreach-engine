import { RotateCcw, Save, Undo2 } from "lucide-react";
import type { ReactNode } from "react";

import { Badge, Button, Notice, cx } from "../ui";

export type SaveMessage = { bad: boolean; text: string };

/** The row every editable section ends with: what state it is in, and what can be done. */
export function SaveBar({
  dirty,
  moved = false,
  saveAnyway = false,
  busy,
  canSave,
  canUndo,
  message,
  onSave,
  onDiscard,
  onUndo,
  children,
}: {
  dirty: boolean;
  /** The saved version changed on disk while this edit sat unsaved. */
  moved?: boolean;
  /** Allow Save with no edits: there is nothing readable on disk to compare with. */
  saveAnyway?: boolean;
  busy: "save" | "undo" | null;
  /** False while what is typed breaks a rule shown beside it. */
  canSave: boolean;
  canUndo: boolean;
  message: SaveMessage | null;
  onSave: () => void;
  onDiscard: () => void;
  onUndo: () => void;
  /** Extra actions for this section, shown before the standard ones. */
  children?: ReactNode;
}) {
  return (
    <div className="mt-5 border-t border-line pt-4">
      {moved && (
        <div className="mb-4">
          <Notice tone="warn" title="This changed on disk after you started editing">
            Your text is still here. Save to replace the newer version, which is backed up
            first, or discard your changes to see it.
          </Notice>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-h-6 items-center gap-2 text-sm">
          {dirty ? (
            <Badge tone="warn">Unsaved changes</Badge>
          ) : (
            <span className="text-muted">No unsaved changes</span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {children}
          <Button
            onClick={onUndo}
            disabled={!canUndo || dirty || busy !== null}
            busy={busy === "undo"}
            title={dirty ? "Save or discard your changes first" : undefined}
          >
            {busy !== "undo" && <Undo2 aria-hidden="true" className="size-4" />}
            Undo last save
          </Button>
          <Button onClick={onDiscard} disabled={!dirty || busy !== null}>
            <RotateCcw aria-hidden="true" className="size-4" />
            Discard changes
          </Button>
          <Button
            variant="primary"
            onClick={onSave}
            disabled={(!dirty && !saveAnyway) || !canSave || busy !== null}
            busy={busy === "save"}
          >
            {busy !== "save" && <Save aria-hidden="true" className="size-4" />}
            Save
          </Button>
        </div>
      </div>
      {message && (
        <p
          role="status"
          className={cx("mt-3 text-sm font-medium", message.bad ? "text-bad" : "text-ink")}
        >
          {message.text}
        </p>
      )}
    </div>
  );
}

export const INPUT =
  "h-10 w-full rounded-lg border bg-surface px-3 text-sm text-ink placeholder:text-muted";

/** A labelled form control with its help line and, when a rule is broken, the reason. */
export function Field({
  id,
  label,
  help,
  error,
  children,
}: {
  id: string;
  label: string;
  help?: ReactNode;
  error?: string;
  children: ReactNode;
}) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-ink">
        {label}
      </label>
      <div className="mt-1">{children}</div>
      {error ? (
        <p id={`${id}-note`} className="mt-1 text-[13px] font-medium text-bad">
          {error}
        </p>
      ) : (
        help && (
          <p id={`${id}-note`} className="mt-1 text-[13px] text-muted">
            {help}
          </p>
        )
      )}
    </div>
  );
}

export function inputClass(error: string | undefined, extra = ""): string {
  return cx(INPUT, error ? "border-bad" : "border-line-strong", extra);
}

/** Runs a save or an undo and reports how it went. A 409 means the file moved on. */
export async function attempt<T>(
  action: () => Promise<T>,
  done: (result: T) => void,
  setMessage: (message: SaveMessage | null) => void,
  success: string,
  onStale: () => void,
): Promise<void> {
  setMessage(null);
  try {
    done(await action());
    setMessage({ bad: false, text: success });
  } catch (reason) {
    const status = (reason as { status?: number }).status;
    const text = reason instanceof Error ? reason.message : "That did not work.";
    setMessage({ bad: true, text });
    if (status === 409) onStale();
  }
}
