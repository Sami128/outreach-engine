// Unsaved edits on the Settings page. They live above the pages, so moving to another
// page and back does not lose them, and the browser warns before a reload would.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

/** An edit, and the revision of the saved thing it was started from. */
type Entry = { value: unknown; revision: string };

type Drafts = {
  entries: Record<string, Entry>;
  put: (key: string, entry: Entry) => void;
  drop: (key: string) => void;
};

const DraftContext = createContext<Drafts | null>(null);

function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function DraftsProvider({ children }: { children: ReactNode }) {
  const [entries, setEntries] = useState<Record<string, Entry>>({});

  const put = useCallback((key: string, entry: Entry) => {
    setEntries((current) => ({ ...current, [key]: entry }));
  }, []);
  const drop = useCallback((key: string) => {
    setEntries((current) => {
      if (!(key in current)) return current;
      const { [key]: _gone, ...rest } = current;
      return rest;
    });
  }, []);

  const unsaved = Object.keys(entries).length > 0;
  useEffect(() => {
    if (!unsaved) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsaved]);

  const drafts = useMemo(() => ({ entries, put, drop }), [entries, put, drop]);
  return <DraftContext.Provider value={drafts}>{children}</DraftContext.Provider>;
}

function useDrafts(): Drafts {
  const drafts = useContext(DraftContext);
  if (!drafts) throw new Error("useDraft must be used inside DraftsProvider");
  return drafts;
}

/**
 * An editable copy of something saved. `value` is the draft when there is one, else what
 * is saved. A draft that is edited back to the saved value stops being a draft.
 *
 * `revision` marks the saved version on screen. `moved` is true when the draft was started
 * from an older one: the thing changed on disk while the edit sat unsaved.
 */
export function useDraft<T>(key: string, saved: T, revision: string) {
  const { entries, put, drop } = useDrafts();
  const entry = entries[key];
  const dirty = entry !== undefined && !same(entry.value, saved);
  const value = dirty ? (entry.value as T) : saved;
  const started = dirty ? entry.revision : revision;
  const moved = dirty && started !== revision;

  // An entry that has come to match what is saved is no longer an unsaved change.
  const settled = entry !== undefined && !dirty;
  useEffect(() => {
    if (settled) drop(key);
  }, [settled, key, drop]);

  const set = useCallback(
    (next: T) => (same(next, saved) ? drop(key) : put(key, { value: next, revision: started })),
    [key, saved, started, put, drop],
  );
  const discard = useCallback(() => drop(key), [key, drop]);
  return { value, set, dirty, moved, discard };
}

/** The keys with unsaved edits, such as "brand-brain/offers.md" or "competitors". */
export function useUnsaved(): string[] {
  return Object.keys(useDrafts().entries);
}
