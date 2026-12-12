const money2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const whole = new Intl.NumberFormat("en-US");

/** "$0.53". A cost the price table could not work out shows as a dash. */
export function money(value: number | null | undefined): string {
  if (value === null || value === undefined) return "–";
  if (value > 0 && value < 0.005) return "<$0.01";
  return money2.format(value);
}

export function count(value: number | null | undefined): string {
  return whole.format(value ?? 0);
}

/** "Today, 10:26 PM", "Yesterday, 9:05 AM" or "Dec 8, 10:26 PM". */
export function when(iso: string): string {
  const date = new Date(iso);
  const time = date.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOfDay(new Date()) - startOfDay(date)) / 86_400_000);
  if (days === 0) return `Today, ${time}`;
  if (days === 1) return `Yesterday, ${time}`;
  const day = date.toLocaleDateString("en-US", { month: "short", day: "numeric" });
  return `${day}, ${time}`;
}

/** "Dec 8" from "2026-12-08", read as a local date. */
export function shortDay(isoDate: string): string {
  return localDate(isoDate).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function localDate(isoDate: string): Date {
  const [year, month, day] = isoDate.split("-").map(Number);
  return new Date(year, month - 1, day);
}

/** "December 8, 2026" from "2026-12-08", read as a local date. */
export function longDay(isoDate: string): string {
  return localDate(isoDate).toLocaleDateString("en-US", {
    month: "long",
    day: "numeric",
    year: "numeric",
  });
}

/** "Dec 8, 2026" from "2026-12-08", read as a local date. */
export function mediumDay(isoDate: string): string {
  return localDate(isoDate).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

/** "7:51 PM" from a full timestamp. */
export function timeOfDay(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
}

/** "animalz.co/blog" from a full address, for a line that has to stay short. */
export function shortUrl(url: string): string {
  try {
    const parsed = new URL(url);
    return (parsed.host.replace(/^www\./, "") + parsed.pathname).replace(/\/$/, "");
  } catch {
    return url;
  }
}

/** Markdown reduced to its words, for a one-line summary: no emphasis marks, links as text. */
export function plainText(markdown: string): string {
  return markdown
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\*+|`+/g, "")
    .replace(/(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9])/g, "")
    .trim();
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${count(n)} ${n === 1 ? one : many}`;
}

export function elapsed(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const rest = Math.floor(seconds % 60);
  return minutes > 0 ? `${minutes}m ${String(rest).padStart(2, "0")}s` : `${rest}s`;
}
