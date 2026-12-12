import { ArrowDownToLine } from "lucide-react";
import { useRef, useState } from "react";
import { flushSync } from "react-dom";

import type { SettingsFile } from "../../lib/api";
import { api } from "../../lib/api";
import { useDraft } from "../../lib/drafts";
import { count } from "../../lib/format";
import { Markdown } from "../Markdown";
import { Badge, Button, Notice, cx } from "../ui";
import { SaveBar, attempt } from "./SaveBar";
import type { SaveMessage } from "./SaveBar";

const MAX_CHARS = 200_000;
const REFINEMENTS = /^#{1,6}[ \t]+Refinements Log\b/im;

/** One brand-brain or agent file: the text on one side, how it reads on the other. */
export function FileEditor({
  file,
  backups,
  onSaved,
  onStale,
}: {
  file: SettingsFile;
  backups: string;
  onSaved: (file: SettingsFile) => void;
  onStale: () => void;
}) {
  const { value: text, set, dirty, moved, discard } = useDraft(
    `${file.area}/${file.name}`,
    file.text,
    file.revision,
  );
  const [view, setView] = useState<"edit" | "preview">("edit");
  const [busy, setBusy] = useState<"save" | "undo" | null>(null);
  const [message, setMessage] = useState<SaveMessage | null>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const preview = useRef<HTMLDivElement>(null);

  const isAgent = file.area === "agents";
  const log = REFINEMENTS.exec(text);
  let problem: string | undefined;
  if (!text.trim()) {
    problem = isAgent
      ? "The agent cannot run without its instructions."
      : "An empty file is left out of every prompt. Write something, or discard.";
  } else if (text.length > MAX_CHARS) {
    problem = `This is ${count(text.length)} characters. The limit is ${count(MAX_CHARS)}.`;
  }

  async function run(kind: "save" | "undo") {
    setBusy(kind);
    await attempt(
      () => (kind === "save" ? api.saveFile(file, text) : api.undoFile(file)),
      (saved) => {
        discard();
        onSaved(saved);
      },
      setMessage,
      kind === "save"
        ? `Saved. The version before it is kept in ${backups}/${file.area}.`
        : "The version from before your last save is back.",
      onStale,
    );
    setBusy(null);
  }

  /** Bring the Refinements Log into view in both panes, with the cursor on its heading. */
  function showLog() {
    // On a narrow screen the text box may be hidden behind the preview. Show it first,
    // at once, because a hidden box has no height to measure and cannot take the cursor.
    flushSync(() => setView("edit"));
    const box = editor.current;
    if (box && log) {
      // Measure how tall the text above the heading is by laying out just that much.
      const whole = box.value;
      box.value = whole.slice(0, log.index);
      const above = box.scrollHeight;
      box.value = whole;
      box.focus();
      box.setSelectionRange(log.index, log.index + log[0].length);
      box.scrollTop = Math.max(0, above - 48);
    }
    const pane = preview.current;
    const heading = [...(pane?.querySelectorAll("h4, h5") ?? [])].find((node) =>
      /^Refinements Log\b/i.test(node.textContent ?? ""),
    );
    if (pane && heading instanceof HTMLElement) pane.scrollTop = heading.offsetTop - 12;
  }

  function addLog() {
    set(`${text.trimEnd()}\n\n## Refinements Log\n\n- `);
    setView("edit");
    window.setTimeout(() => {
      const box = editor.current;
      if (!box) return;
      box.focus();
      box.setSelectionRange(box.value.length, box.value.length);
      box.scrollTop = box.scrollHeight;
    });
  }

  const words = text.trim() ? text.trim().split(/\s+/).length : 0;
  const pane = "h-[26rem] rounded-xl border border-line-strong";
  return (
    <div>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="break-words text-[19px] leading-snug">{file.title}</h3>
          <p className="text-[13px] text-muted">
            {file.note}
            {isAgent && ` File: agents/${file.name}`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!file.exists && <Badge tone="idle">Not created yet</Badge>}
          {isAgent &&
            (log ? (
              <Button size="sm" onClick={showLog}>
                <ArrowDownToLine aria-hidden="true" className="size-4" />
                Go to Refinements Log
              </Button>
            ) : (
              <Button size="sm" onClick={addLog}>
                Add a Refinements Log
              </Button>
            ))}
        </div>
      </div>

      {file.error && (
        <div className="mt-3">
          <Notice tone="bad" title="This file could not be read">
            {file.error}
          </Notice>
        </div>
      )}

      {/* Side by side needs a wide window: the card is much narrower than the screen. */}
      <div
        role="group"
        aria-label="Show"
        className="mt-4 inline-flex rounded-lg border border-line-strong p-0.5 xl:hidden"
      >
        {(["edit", "preview"] as const).map((choice) => (
          <button
            key={choice}
            type="button"
            aria-pressed={view === choice}
            onClick={() => setView(choice)}
            className={cx(
              "h-8 rounded-md px-3 text-[13px] font-medium",
              view === choice ? "bg-accent-soft text-accent-ink" : "text-muted hover:text-ink",
            )}
          >
            {choice === "edit" ? "Edit" : "Preview"}
          </button>
        ))}
      </div>

      <div className="mt-3 grid gap-4 xl:grid-cols-2">
        <div className={cx(view === "preview" && "max-xl:hidden")}>
          <label htmlFor={`text-${file.name}`} className="mb-1 block text-[13px] text-muted">
            Text, in Markdown
          </label>
          <textarea
            id={`text-${file.name}`}
            ref={editor}
            value={text}
            onChange={(event) => set(event.target.value)}
            spellCheck
            aria-invalid={problem ? true : undefined}
            aria-describedby={problem ? `problem-${file.name}` : undefined}
            className={cx(
              pane,
              "block w-full resize-y bg-surface p-3 font-mono text-[13px] leading-relaxed text-ink",
              problem && "border-bad",
            )}
          />
        </div>
        <div className={cx(view === "edit" && "max-xl:hidden")}>
          <p className="mb-1 text-[13px] text-muted">Preview</p>
          <div
            ref={preview}
            tabIndex={0}
            role="region"
            aria-label={`Preview of ${file.name}`}
            className={cx(pane, "relative overflow-y-auto bg-sunken/40 p-4")}
          >
            {text.trim() ? (
              <Markdown size="sm">{text}</Markdown>
            ) : (
              <p className="text-sm text-muted">Nothing to preview yet.</p>
            )}
          </div>
        </div>
      </div>

      <p className="mt-2 text-[13px] text-muted">
        {count(words)} words · {count(text.length)} characters
        {log && ` · Refinements Log at line ${count(text.slice(0, log.index).split("\n").length)}`}
      </p>
      {problem && (
        <p id={`problem-${file.name}`} className="mt-1 text-[13px] font-medium text-bad">
          {problem}
        </p>
      )}

      <SaveBar
        dirty={dirty}
        moved={moved}
        busy={busy}
        canSave={!problem}
        canUndo={file.can_undo}
        message={message}
        onSave={() => run("save")}
        onDiscard={() => {
          discard();
          setMessage(null);
        }}
        onUndo={() => run("undo")}
      />
    </div>
  );
}
