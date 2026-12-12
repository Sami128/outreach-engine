import { LayoutDashboard, Mails, Monitor, Moon, Newspaper, Settings, Sun } from "lucide-react";
import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";

import { useApp } from "../lib/app";
import { useUnsaved } from "../lib/drafts";
import { useTheme } from "../lib/theme";
import { Logo } from "./Logo";
import { UnsavedDot } from "./ui";

const PAGES = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/brief", label: "Competitive Brief", icon: Newspaper },
  { to: "/leads", label: "Lead Follow-ups", icon: Mails },
  { to: "/settings", label: "Settings", icon: Settings },
];

const THEME_LABEL = { system: "Match system", light: "Light", dark: "Dark" };
const THEME_ICON = { system: Monitor, light: Sun, dark: Moon };

function KeyStatus() {
  const { status, statusError } = useApp();
  let dot = "bg-idle";
  let label = "Checking setup";
  if (statusError) {
    dot = "bg-bad";
    label = "Server not reachable";
  } else if (status?.hosted?.visitor_key) {
    dot = "bg-ok";
    label = "Using your API key";
  } else if (status?.hosted && !status.hosted.owner_runs.configured) {
    dot = "bg-warn";
    label = "Online demo: add your API key to run";
  } else if (status?.hosted) {
    const left = status.hosted.owner_runs.left;
    dot = left > 0 ? "bg-warn" : "bg-bad";
    label = `Online demo: ${left} of ${status.hosted.owner_runs.per_day} runs left today`;
  } else if (status?.api_key === "configured") {
    dot = "bg-ok";
    label = "API key configured";
  } else if (status?.api_key === "missing") {
    dot = "bg-bad";
    label = "API key missing";
  } else if (status?.api_key === "demo") {
    dot = "bg-warn";
    label = "Demo mode, nothing is spent";
  }
  return (
    <p className="flex items-center gap-2 text-[13px] text-muted">
      <span aria-hidden="true" className={`size-2 shrink-0 rounded-full ${dot}`} />
      {label}
    </p>
  );
}

function ThemeButton() {
  const { choice, cycle } = useTheme();
  const Icon = THEME_ICON[choice];
  return (
    <button
      type="button"
      onClick={cycle}
      aria-label={`Theme: ${THEME_LABEL[choice]}. Change theme`}
      className="flex h-11 items-center gap-2 rounded-lg px-2.5 text-[13px] text-muted hover:bg-sunken hover:text-ink md:h-9"
    >
      <Icon aria-hidden="true" className="size-4" />
      {THEME_LABEL[choice]}
    </button>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const unsaved = useUnsaved().length > 0;
  return (
    <div className="min-h-screen md:grid md:grid-cols-[232px_minmax(0,1fr)]">
      <aside className="flex flex-col border-line bg-sunken max-md:border-b md:sticky md:top-0 md:h-screen md:border-r">
        <div className="px-4 pb-4 pt-6">
          <Logo />
        </div>
        <nav aria-label="Main" className="flex gap-1 px-3 max-md:overflow-x-auto md:flex-col">
          {PAGES.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                [
                  "flex h-11 shrink-0 items-center gap-3 rounded-lg border px-3 text-sm md:h-10",
                  isActive
                    ? "border-line bg-surface font-semibold text-ink"
                    : "border-transparent font-medium text-muted hover:bg-surface/70 hover:text-ink",
                ].join(" ")
              }
            >
              <Icon aria-hidden="true" className="size-[18px]" />
              {label}
              {to === "/settings" && unsaved && <UnsavedDot />}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto flex flex-col gap-2 px-5 py-5 max-md:flex-row max-md:items-center max-md:justify-between">
          <KeyStatus />
          <ThemeButton />
        </div>
      </aside>
      <main className="mx-auto w-full max-w-[1120px] px-4 py-6 md:px-12 md:py-10">{children}</main>
    </div>
  );
}
