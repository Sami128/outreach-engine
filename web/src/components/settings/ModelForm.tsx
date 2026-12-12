import { useState } from "react";
import type { ReactNode } from "react";

import type { ModelSettings, ModelValues, NumberSetting } from "../../lib/api";
import { api } from "../../lib/api";
import { useDraft } from "../../lib/drafts";
import { count, money } from "../../lib/format";
import { Badge, Button, Notice, cx } from "../ui";
import { Field, SaveBar, attempt, inputClass } from "./SaveBar";
import type { SaveMessage } from "./SaveBar";

const NUMBERS: Array<{ key: NumberSetting; group: string; label: string; help: string }> = [
  {
    key: "brief_searches",
    group: "Competitive brief",
    label: "Searches per brief",
    help: "Shared by all competitors. Each search is billed.",
  },
  {
    key: "brief_fetches",
    group: "Competitive brief",
    label: "Pages opened per brief",
    help: "How many pages the agent may read in full. 0 turns this off.",
  },
  {
    key: "lead_searches",
    group: "Lead follow-ups",
    label: "Searches per lead",
    help: "For one lead. A file of 10 leads can use 10 times this.",
  },
  {
    key: "lead_fetches",
    group: "Lead follow-ups",
    label: "Pages opened per lead",
    help: "For one lead. 0 turns this off.",
  },
  {
    key: "page_tokens",
    group: "Reading a page",
    label: "Most text read from one page",
    help: "In tokens, for both agents. It caps what one opened page can cost.",
  },
];

const SWITCHES: Array<{ key: "prompt_caching" | "direct_tool_calls"; label: string; help: string }> = [
  {
    key: "prompt_caching",
    label: "Prompt caching",
    help: "During a run the model re-reads what it has gathered at every step. On bills those re-reads at a small fraction of the price.",
  },
  {
    key: "direct_tool_calls",
    label: "Direct tool calls",
    help: "On has the model run each search itself, so the app sees every failed or refused one. Off can use fewer tokens, but those failures go unseen.",
  },
];

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-7">
      <h3 className="text-[19px] leading-snug">{title}</h3>
      <div className="mt-3">{children}</div>
    </section>
  );
}

export function ModelForm({
  data,
  backups,
  onSaved,
  onStale,
}: {
  data: ModelSettings;
  backups: string;
  onSaved: (data: ModelSettings) => void;
  onStale: () => void;
}) {
  // With an unreadable settings file there is nothing saved to start from but the defaults.
  const saved = data.values ?? data.defaults;
  const { value: values, set, dirty, moved, discard } = useDraft<ModelValues>(
    "model",
    saved,
    data.revision,
  );
  const [busy, setBusy] = useState<"save" | "undo" | null>(null);
  const [message, setMessage] = useState<SaveMessage | null>(null);

  const errors: Partial<Record<NumberSetting, string>> = {};
  for (const { key } of NUMBERS) {
    const { min, max } = data.ranges[key];
    const value = values[key];
    if (!Number.isInteger(value) || value < min || value > max) {
      errors[key] = `A whole number from ${count(min)} to ${count(max)}.`;
    }
  }
  const valid = Object.keys(errors).length === 0;
  const atDefaults = JSON.stringify(values) === JSON.stringify(data.defaults);

  async function run(kind: "save" | "undo") {
    setBusy(kind);
    await attempt(
      () => (kind === "save" ? api.saveModel(values, data.revision) : api.undoModel()),
      (next) => {
        discard();
        onSaved(next);
      },
      setMessage,
      kind === "save"
        ? `Saved. It applies from the next run. The file before it is kept in ${backups}/config.`
        : "The settings from before your last save are back.",
      onStale,
    );
    setBusy(null);
  }

  const { basis } = data;
  const based = [
    basis.brief && `your last brief (${count(basis.brief_searches)} searches)`,
    basis.leads > 0 && `your last batch of ${count(basis.leads)} leads`,
  ].filter(Boolean);

  return (
    <div>
      {data.error && (
        <Notice tone="bad" title="settings.yaml cannot be read">
          {data.error} The form below shows the defaults. Press Save to write them over the
          bad values. Runs are off until the file reads again.
        </Notice>
      )}

      <section className={cx(data.error && "mt-6")}>
        <h3 className="text-[19px] leading-snug">Model</h3>
        <p className="mt-1 max-w-[72ch] text-sm text-muted">
          {based.length > 0
            ? `Rough cost per run, worked out from what ${based.join(" and ")} used. Another model may search more or less, so treat these as a guide.`
            : "Run each agent once and a rough cost per run will show here for every model."}
        </p>
        <div role="radiogroup" aria-label="Model" className="mt-3 flex flex-col gap-2">
          {data.options.map((option) => {
            const chosen = values.model === option.id;
            return (
              <label
                key={option.id}
                className={cx(
                  "flex cursor-pointer items-start gap-3 rounded-xl border p-4",
                  chosen ? "border-accent bg-accent-soft/40" : "border-line hover:border-line-strong",
                )}
              >
                <input
                  type="radio"
                  name="model"
                  checked={chosen}
                  onChange={() => set({ ...values, model: option.id })}
                  className="mt-1 size-4 shrink-0 accent-accent"
                />
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="break-all font-semibold text-ink">{option.id}</span>
                    {option.default && <Badge tone="idle">Default</Badge>}
                    {saved.model === option.id && <Badge tone="ok">In use</Badge>}
                  </span>
                  <span className="mt-1 block text-sm text-ink">
                    {option.brief_cost !== null && `About ${money(option.brief_cost)} per brief`}
                    {option.brief_cost !== null && option.lead_cost !== null && " · "}
                    {option.lead_cost !== null && `about ${money(option.lead_cost)} per lead`}
                    {option.brief_cost === null && option.lead_cost === null && !option.known &&
                      "No price on file, so no cost can be shown."}
                  </span>
                  {option.known && (
                    <span className="mt-0.5 block text-[13px] text-muted">
                      List price per million tokens: {money(option.input_per_mtok)} in,{" "}
                      {money(option.output_per_mtok)} out.
                    </span>
                  )}
                  {option.note && (
                    <span className="mt-1 block text-[13px] text-muted">{option.note}</span>
                  )}
                </span>
              </label>
            );
          })}
        </div>
      </section>

      {[...new Set(NUMBERS.map((field) => field.group))].map((group) => (
        <Group key={group} title={group}>
          <div className="grid gap-4 sm:grid-cols-2">
            {NUMBERS.filter((field) => field.group === group).map((field) => {
              const id = `setting-${field.key}`;
              const value = values[field.key];
              return (
                <Field
                  key={field.key}
                  id={id}
                  label={field.label}
                  error={errors[field.key]}
                  help={`${field.help} Default: ${count(data.defaults[field.key])}.`}
                >
                  <input
                    id={id}
                    type="number"
                    inputMode="numeric"
                    min={data.ranges[field.key].min}
                    max={data.ranges[field.key].max}
                    step={1}
                    value={Number.isNaN(value) ? "" : value}
                    onChange={(event) =>
                      set({
                        ...values,
                        [field.key]: event.target.value === "" ? NaN : Number(event.target.value),
                      })
                    }
                    aria-invalid={errors[field.key] ? true : undefined}
                    aria-describedby={`${id}-note`}
                    className={inputClass(errors[field.key], "max-w-40")}
                  />
                </Field>
              );
            })}
          </div>
        </Group>
      ))}

      <Group title="How a run is billed and watched">
        <div className="flex flex-col gap-3">
          {SWITCHES.map((item) => (
            <label key={item.key} className="flex cursor-pointer items-start gap-3 rounded-xl border border-line p-4">
              <input
                type="checkbox"
                checked={values[item.key]}
                onChange={(event) => set({ ...values, [item.key]: event.target.checked })}
                className="mt-1 size-4 shrink-0 accent-accent"
              />
              <span className="min-w-0">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-ink">{item.label}</span>
                  <Badge tone={values[item.key] ? "ok" : "idle"}>{values[item.key] ? "On" : "Off"}</Badge>
                </span>
                <span className="mt-1 block max-w-[72ch] text-sm text-muted">
                  {item.help} Default: {data.defaults[item.key] ? "on" : "off"}.
                </span>
              </span>
            </label>
          ))}
        </div>
      </Group>

      <SaveBar
        dirty={dirty}
        moved={moved}
        saveAnyway={data.values === null}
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
      >
        <Button
          onClick={() => {
            set(data.defaults);
            setMessage({ bad: false, text: "The form now shows the defaults. Save to apply them." });
          }}
          disabled={atDefaults || busy !== null}
        >
          Reset to defaults
        </Button>
      </SaveBar>
    </div>
  );
}
