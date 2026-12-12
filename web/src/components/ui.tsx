// The small building blocks every page uses. Text and numbers here are IBM Plex Sans;
// the serif is reserved for page titles and headings.
import { LoaderCircle } from "lucide-react";
import type { ButtonHTMLAttributes, HTMLAttributes, ReactNode } from "react";

import { money } from "../lib/format";

export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(" ");
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost";
  size?: "md" | "sm";
  busy?: boolean;
};

const BUTTON_VARIANTS = {
  primary: "bg-accent text-on-accent hover:bg-accent-hover border-transparent",
  secondary: "bg-surface text-ink border-line-strong hover:bg-sunken",
  ghost: "bg-transparent text-muted border-transparent hover:bg-sunken hover:text-ink",
};

export function Button({
  variant = "secondary",
  size = "md",
  busy = false,
  className,
  children,
  disabled,
  ...rest
}: ButtonProps) {
  return (
    <button
      {...rest}
      disabled={disabled || busy}
      className={cx(
        "inline-flex items-center justify-center gap-2 rounded-lg border font-semibold",
        "transition-colors disabled:cursor-not-allowed disabled:opacity-55",
        size === "md" ? "h-10 px-4 text-sm" : "h-8 px-3 text-[13px]",
        BUTTON_VARIANTS[variant],
        className,
      )}
    >
      {busy && <Spinner className="size-4" />}
      {children}
    </button>
  );
}

export function Spinner({ className }: { className?: string }) {
  return (
    <LoaderCircle
      aria-hidden="true"
      className={cx("animate-[spin-slow_0.9s_linear_infinite]", className)}
    />
  );
}

export function Card({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      {...rest}
      className={cx("rounded-xl border border-line bg-surface", className)}
    >
      {children}
    </div>
  );
}

export type Tone = "ok" | "warn" | "bad" | "idle" | "accent";

// Solid fills, so a status reads at a glance on the warm backgrounds in both themes.
// The word is always shown too: color is never the only signal.
const TONES: Record<Tone, string> = {
  ok: "bg-ok text-on-ok",
  warn: "bg-warn text-on-warn",
  bad: "bg-bad text-on-bad",
  idle: "bg-idle text-on-idle",
  accent: "bg-accent-soft text-accent-ink",
};

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span
      className={cx(
        "inline-flex h-6 shrink-0 items-center whitespace-nowrap rounded-full px-2.5 text-xs font-semibold",
        "tracking-wide",
        TONES[tone],
      )}
    >
      {children}
    </span>
  );
}

/**
 * Marks a link or a file that has unsaved edits. The dark edge keeps the amber visible on
 * the pale backgrounds, and `relative` keeps its hidden label inside a scrolling bar.
 */
export function UnsavedDot() {
  return (
    <span className="relative size-2 shrink-0 rounded-full bg-warn ring-1 ring-on-warn">
      <span className="sr-only">, unsaved changes</span>
    </span>
  );
}

export function threatTone(level: string): Tone {
  if (level === "High") return "bad";
  if (level === "Medium") return "warn";
  return "ok";
}

export function icpTone(match: string): Tone {
  if (match === "Yes") return "ok";
  if (match === "Partial") return "warn";
  return "idle";
}

/** A figure set like a newspaper stat: a small label, a large serif number, a hint. */
export function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="flex flex-col gap-1">
      <p className="text-[13px] font-medium text-muted">{label}</p>
      <p className="font-display text-[44px] font-medium leading-[1.1] tracking-[-0.02em] text-ink [font-variant-numeric:tabular-nums_lining-nums]">
        {value}
      </p>
      {hint && <p className="text-[13px] text-faint">{hint}</p>}
    </div>
  );
}

/** Says beside a Run button that a run asks first, and what the last one cost. */
export function RunHint({ cost }: { cost?: number | null }) {
  const last = cost === null || cost === undefined ? "" : ` · last run ${money(cost)}`;
  return <span className="text-xs text-faint">Asks before it runs{last}</span>;
}

/** A row of small labelled facts, such as a run's cost and how much it searched. */
export function Meta({ items }: { items: Array<[string, string]> }) {
  return (
    <dl className="mt-5 flex flex-wrap gap-x-6 gap-y-2 border-t border-line pt-4 text-[13px]">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt className="text-faint">{label}</dt>
          <dd className="font-medium text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The masthead of a page: a small kicker line, a large serif title, a heavy rule below. */
export function PageHeader({
  title,
  kicker,
  subtitle,
  action,
}: {
  title: string;
  kicker?: ReactNode;
  subtitle?: string;
  action?: ReactNode;
}) {
  return (
    <div className="mb-10 border-b-2 border-ink pb-[18px]">
      {kicker && (
        <p className="mb-1.5 flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.08em] text-muted">
          {kicker}
        </p>
      )}
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <h1 className="text-[40px] leading-[1.05] tracking-[-0.02em] text-ink md:text-[56px]">
          {title}
        </h1>
        {(subtitle || action) && (
          <div className="flex flex-col items-start gap-3 md:items-end">
            {subtitle && <p className="max-w-[440px] text-sm text-muted md:text-right">{subtitle}</p>}
            {action}
          </div>
        )}
      </div>
    </div>
  );
}

export function Notice({
  tone,
  title,
  children,
}: {
  tone: "bad" | "warn" | "accent";
  title: string;
  children?: ReactNode;
}) {
  const edge = { bad: "border-bad", warn: "border-warn", accent: "border-accent" }[tone];
  return (
    <div role="status" className={cx("rounded-xl border bg-surface p-4", edge)}>
      <p className="font-semibold text-ink">{title}</p>
      {children && <div className="mt-1 text-sm text-muted">{children}</div>}
    </div>
  );
}
