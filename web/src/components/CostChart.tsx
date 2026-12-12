import type { DayCost } from "../lib/api";
import { money, plural, shortDay } from "../lib/format";

/** A round top for the scale, so the dashed guides land on readable amounts. */
function scaleTop(highest: number): number {
  for (const step of [0.1, 0.25, 0.5, 1, 2, 5, 10, 25, 50, 100]) {
    if (highest <= step * 2) return step * 2;
  }
  return Math.ceil(highest / 100) * 100;
}

function dayOfMonth(isoDate: string): string {
  return String(Number(isoDate.slice(8, 10)));
}

/**
 * One bar per day for the last two weeks, on a scale with two dashed guides. Each bar keeps
 * a tooltip with that day's figures; the whole chart is described for screen readers.
 */
export function CostChart({ days }: { days: DayCost[] }) {
  const highest = Math.max(...days.map((day) => day.cost), 0);
  const top = scaleTop(Math.max(highest, 0.01));
  const total = days.reduce((sum, day) => sum + day.cost, 0);
  const peak = days.find((day) => day.cost === highest && highest > 0);
  const guides = [top / 2, top];
  const description =
    `Cost per day over the last ${days.length} days, ${money(total)} in total` +
    (peak ? `. Highest on ${shortDay(peak.date)} at ${money(peak.cost)}.` : ".");

  return (
    <div className="flex flex-col gap-1.5">
      <div
        role="img"
        aria-label={description}
        className="relative flex h-[190px] items-end gap-[3px] border-b border-line-strong pl-11 sm:gap-2"
      >
        {guides.map((amount) => (
          <div
            key={amount}
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-0 pl-11"
            style={{ bottom: `${(amount / top) * 100}%` }}
          >
            <span className="absolute left-0 translate-y-1/2 text-[11px] text-faint">
              {money(amount)}
            </span>
            <div className="border-t border-dashed border-line" />
          </div>
        ))}
        {days.map((day) => (
          <div
            key={day.date}
            title={`${shortDay(day.date)}: ${money(day.cost)}, ${plural(day.runs, "run")}`}
            className="relative flex h-full flex-1 items-end justify-center"
          >
            <div
              className={
                day.cost > 0
                  ? "w-full max-w-[30px] rounded-t-sm bg-accent"
                  : "w-full max-w-[30px] bg-line-strong"
              }
              style={{ height: day.cost > 0 ? `${Math.max(3, (day.cost / top) * 100)}%` : 2 }}
            />
          </div>
        ))}
      </div>
      <div aria-hidden="true" className="flex gap-[3px] pl-11 sm:gap-2">
        {days.map((day, index) => (
          <span key={day.date} className="flex-1 text-center text-[11px] text-faint">
            {index === days.length - 1 ? "Today" : dayOfMonth(day.date)}
          </span>
        ))}
      </div>
    </div>
  );
}
