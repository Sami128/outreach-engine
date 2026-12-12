// The name treatment: a round terracotta mark and a serif wordmark, "Engine" in italics.
export function Logo() {
  return (
    <span className="flex items-center gap-2.5">
      <span
        aria-hidden="true"
        className="flex size-8 items-center justify-center rounded-full bg-accent font-display text-[17px] font-semibold text-on-accent"
      >
        O
      </span>
      <span className="whitespace-nowrap font-display text-[19px] font-medium tracking-tight text-ink">
        Outreach <span className="italic">Engine</span>
      </span>
    </span>
  );
}
