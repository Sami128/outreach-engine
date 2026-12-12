import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";

import type { Competitor, CompetitorSettings } from "../../lib/api";
import { api } from "../../lib/api";
import { useDraft } from "../../lib/drafts";
import { Button, Notice } from "../ui";
import { Field, SaveBar, attempt, inputClass } from "./SaveBar";
import type { SaveMessage } from "./SaveBar";

const BLANK: Competitor = { name: "", website: "", positioning: "", linkedin: "" };
const LIMITS = { name: 80, website: 300, positioning: 400, linkedin: 300 };
const WEB_ADDRESS = /^https?:\/\/[^\s/]+\.[^\s]+$/i;

type Errors = Partial<Record<keyof Competitor, string>>;

/** The same rules the server applies, so a problem shows beside the box it is in. */
function check(item: Competitor, others: Competitor[]): Errors {
  const errors: Errors = {};
  const name = item.name.trim();
  if (!name) errors.name = "A name is needed.";
  else if (name.length > LIMITS.name) errors.name = `Keep it to ${LIMITS.name} characters.`;
  else if (others.some((other) => other.name.trim().toLowerCase() === name.toLowerCase())) {
    errors.name = "Another competitor has this name.";
  }
  for (const key of ["website", "linkedin"] as const) {
    const value = item[key].trim();
    if (!value) errors[key] = "A web address is needed.";
    else if (!WEB_ADDRESS.test(value)) errors[key] = "Start with https:// and give the full address.";
    else if (value.length > LIMITS[key]) errors[key] = `Keep it to ${LIMITS[key]} characters.`;
  }
  const positioning = item.positioning.trim();
  if (!positioning) errors.positioning = "One line on how they position themselves is needed.";
  else if (positioning.length > LIMITS.positioning) {
    errors.positioning = `This is ${positioning.length} characters. Keep it to ${LIMITS.positioning}.`;
  }
  return errors;
}

export function CompetitorsForm({
  data,
  backups,
  onSaved,
  onStale,
}: {
  data: CompetitorSettings;
  backups: string;
  onSaved: (data: CompetitorSettings) => void;
  onStale: () => void;
}) {
  const { value: items, set, dirty, moved, discard } = useDraft(
    "competitors",
    data.items,
    data.revision,
  );
  const [busy, setBusy] = useState<"save" | "undo" | null>(null);
  const [message, setMessage] = useState<SaveMessage | null>(null);

  const errors = items.map((item, index) =>
    check(
      item,
      items.filter((_, other) => other !== index),
    ),
  );
  const valid = items.length > 0 && errors.every((found) => Object.keys(found).length === 0);
  const full = items.length >= data.max;
  const each = Math.floor(data.searches / data.max);

  function change(index: number, key: keyof Competitor, value: string) {
    set(items.map((item, at) => (at === index ? { ...item, [key]: value } : item)));
  }

  async function run(kind: "save" | "undo") {
    setBusy(kind);
    await attempt(
      () => (kind === "save" ? api.saveCompetitors(items, data.revision) : api.undoCompetitors()),
      (saved) => {
        discard();
        onSaved(saved);
      },
      setMessage,
      kind === "save"
        ? `Saved. The list before it is kept in ${backups}/config.`
        : "The list from before your last save is back.",
      onStale,
    );
    setBusy(null);
  }

  return (
    <div>
      <h3 className="text-[19px] leading-snug">Competitors the brief watches</h3>
      <p className="mt-1 max-w-[72ch] text-sm text-muted">
        Up to {data.max}. All of them share one budget per brief: {data.searches} searches and{" "}
        {data.fetches} opened pages. With {data.max} that is about {each} searches each. One more
        would thin the research on every competitor and make each run longer and costlier.
      </p>

      {data.error && (
        <div className="mt-4">
          <Notice tone="bad" title="The saved list cannot be read">
            {data.error} Fill in the list below and save to replace it.
          </Notice>
        </div>
      )}

      <div className="mt-5 flex flex-col gap-4">
        {items.map((item, index) => {
          const found = errors[index];
          const id = (key: string) => `competitor-${index}-${key}`;
          return (
            <fieldset key={index} className="rounded-xl border border-line p-4 md:p-5">
              <legend className="sr-only">{item.name || `Competitor ${index + 1}`}</legend>
              <div className="mb-3 flex items-center justify-between gap-3">
                <p className="text-[13px] font-medium text-muted">Competitor {index + 1}</p>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => set(items.filter((_, at) => at !== index))}
                  aria-label={`Remove ${item.name || `competitor ${index + 1}`}`}
                >
                  <Trash2 aria-hidden="true" className="size-4" />
                  Remove
                </Button>
              </div>
              <div className="grid gap-4 md:grid-cols-2">
                <Field id={id("name")} label="Name" error={found.name}>
                  <input
                    id={id("name")}
                    value={item.name}
                    onChange={(event) => change(index, "name", event.target.value)}
                    aria-invalid={found.name ? true : undefined}
                    aria-describedby={found.name ? `${id("name")}-note` : undefined}
                    className={inputClass(found.name)}
                  />
                </Field>
                <Field id={id("website")} label="Website" error={found.website}>
                  <input
                    id={id("website")}
                    type="url"
                    inputMode="url"
                    placeholder="https://"
                    value={item.website}
                    onChange={(event) => change(index, "website", event.target.value)}
                    aria-invalid={found.website ? true : undefined}
                    aria-describedby={found.website ? `${id("website")}-note` : undefined}
                    className={inputClass(found.website)}
                  />
                </Field>
                <div className="md:col-span-2">
                  <Field id={id("linkedin")} label="LinkedIn page" error={found.linkedin}>
                    <input
                      id={id("linkedin")}
                      type="url"
                      inputMode="url"
                      placeholder="https://www.linkedin.com/company/"
                      value={item.linkedin}
                      onChange={(event) => change(index, "linkedin", event.target.value)}
                      aria-invalid={found.linkedin ? true : undefined}
                      aria-describedby={found.linkedin ? `${id("linkedin")}-note` : undefined}
                      className={inputClass(found.linkedin)}
                    />
                  </Field>
                </div>
                <div className="md:col-span-2">
                  <Field
                    id={id("positioning")}
                    label="Positioning"
                    error={found.positioning}
                    help={`How they describe themselves, in one line. ${item.positioning.trim().length} of ${LIMITS.positioning} characters.`}
                  >
                    <textarea
                      id={id("positioning")}
                      rows={2}
                      value={item.positioning}
                      onChange={(event) => change(index, "positioning", event.target.value)}
                      aria-invalid={found.positioning ? true : undefined}
                      aria-describedby={`${id("positioning")}-note`}
                      className={inputClass(found.positioning, "h-auto resize-y py-2 leading-relaxed")}
                    />
                  </Field>
                </div>
              </div>
            </fieldset>
          );
        })}
      </div>

      {items.length === 0 && (
        <p className="mt-4 text-sm font-medium text-bad">
          Keep at least one competitor. The brief has nothing to research without one.
        </p>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Button onClick={() => set([...items, { ...BLANK }])} disabled={full}>
          <Plus aria-hidden="true" className="size-4" />
          Add a competitor
        </Button>
        <p className="text-[13px] text-muted">
          {full
            ? `That is the limit of ${data.max}. Remove one to add another.`
            : `${items.length} of ${data.max} used.`}
        </p>
      </div>

      <SaveBar
        dirty={dirty}
        moved={moved}
        busy={busy}
        canSave={valid}
        canUndo={data.can_undo}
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
