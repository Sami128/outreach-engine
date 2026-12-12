// The list of past runs beside a page: briefs on one page, lead batches on another.
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { mediumDay, money, timeOfDay } from "../lib/format";
import { Card, cx } from "./ui";

/** What every saved run has in common, whichever agent wrote it. */
export type HistoryEntry = {
  file: string;
  /** The date in the file name, as YYYY-MM-DD. */
  date: string;
  version: number;
  /** Null when the run log does not know this file. */
  finished_at: string | null;
  cost: number | null;
  status: string;
};

function day(item: HistoryEntry): string {
  return mediumDay(item.date) + (item.version > 1 ? ` v${item.version}` : "");
}

/**
 * Past runs, newest first, each a link that selects it. On a narrow screen this is
 * hidden and `HistoryPicker` takes its place. `children` adds a line of its own per run.
 */
export function HistoryList<T extends HistoryEntry>({
  items,
  selected,
  base,
  children,
}: {
  items: T[];
  selected: string | null;
  /** The page's own address, such as "/brief". The newest run lives there. */
  base: string;
  children?: (item: T) => ReactNode;
}) {
  return (
    <Card className="p-3 max-lg:hidden lg:sticky lg:top-6">
      <h2 className="px-3 pb-2 pt-2 text-[19px]">History</h2>
      <ul className="flex max-h-[70vh] flex-col gap-1 overflow-y-auto">
        {items.map((item, index) => {
          const current = item.file === selected;
          const facts = [index === 0 && "Latest", item.finished_at && timeOfDay(item.finished_at)];
          return (
            <li key={item.file}>
              <Link
                to={index === 0 ? base : `${base}?file=${encodeURIComponent(item.file)}`}
                aria-current={current ? "true" : undefined}
                className={cx(
                  // The focus ring is drawn inside the row: the scrolling list would clip it.
                  "block rounded-xl px-3 py-2.5 focus-visible:-outline-offset-2",
                  current ? "bg-accent-soft" : "hover:bg-sunken",
                )}
              >
                <span className="flex items-baseline justify-between gap-2">
                  <span className="font-medium text-ink">
                    {mediumDay(item.date)}
                    {item.version > 1 && (
                      <span className="ml-1.5 text-[13px] font-normal text-muted">
                        v{item.version}
                      </span>
                    )}
                  </span>
                  <span className="text-[13px] text-muted">{money(item.cost)}</span>
                </span>
                <span className="block text-[13px] text-muted">
                  {facts.filter(Boolean).join(" · ") || "Not in the run log"}
                </span>
                {children?.(item)}
                {item.status !== "complete" && (
                  <span className="mt-2 block text-[13px] font-medium text-ink">Incomplete</span>
                )}
              </Link>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

/** The same choice as a drop-down, for a narrow screen. */
export function HistoryPicker({
  items,
  selected,
  onPick,
}: {
  items: HistoryEntry[];
  selected: string | null;
  onPick: (file: string) => void;
}) {
  return (
    <label className="mb-4 block lg:hidden">
      <span className="text-[13px] text-muted">History</span>
      <select
        value={selected ?? ""}
        onChange={(event) => onPick(event.target.value)}
        className="mt-1 h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink"
      >
        {selected && !items.some((item) => item.file === selected) && (
          <option value={selected} disabled>
            Not a saved file
          </option>
        )}
        {items.map((item, index) => (
          <option key={item.file} value={item.file}>
            {[day(item), item.finished_at && timeOfDay(item.finished_at), index === 0 && "Latest"]
              .filter(Boolean)
              .join(" · ")}
          </option>
        ))}
      </select>
    </label>
  );
}
