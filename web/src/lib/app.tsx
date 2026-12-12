// What every page needs to know: whether the app is set up, and what is running.
// One run can be in flight at a time, so its progress lives here, above the pages.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import { ApiError, CHANGED_EVENT, api } from "./api";
import type { RunEvent, RunSummary, StartRun, Status } from "./api";

type AppState = {
  status: Status | null;
  statusError: string | null;
  run: RunSummary | null;
  events: RunEvent[];
  running: boolean;
  /** Goes up by one each time a run ends, so pages know to reload what they show. */
  finishedCount: number;
  start: (body: StartRun) => Promise<void>;
  dismissRun: () => void;
  /** Ask the server again whether the app is set up, after a settings file changed. */
  refreshStatus: () => Promise<Status | null>;
};

const AppContext = createContext<AppState | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [run, setRun] = useState<RunSummary | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [running, setRunning] = useState(false);
  const [finishedCount, setFinishedCount] = useState(0);
  const source = useRef<EventSource | null>(null);
  const seen = useRef(0);

  const refreshStatus = useCallback(async () => {
    try {
      const next = await api.status();
      setStatus(next);
      setStatusError(null);
      return next;
    } catch (error) {
      setStatusError(error instanceof Error ? error.message : "Could not reach the server.");
      return null;
    }
  }, []);

  const follow = useCallback((runId: string) => {
    source.current?.close();
    const stream = new EventSource(api.eventsUrl(runId, seen.current));
    source.current = stream;
    stream.onmessage = (message) => {
      const event = JSON.parse(message.data) as RunEvent;
      if (event.seq < seen.current) return;
      seen.current = event.seq + 1;
      setEvents((current) => [...current, event]);
      if (event.type === "finished") {
        stream.close();
        setRunning(false);
        setRun((current) => (current ? { ...current, status: event.status } : current));
        setFinishedCount((value) => value + 1);
        void refreshStatus(); // the online demo's runs-left count, among others
      }
    };
    stream.onerror = () => {
      // The browser would reconnect from the start; reconnect from where we are instead.
      stream.close();
      window.setTimeout(async () => {
        if (source.current !== stream) return;
        try {
          await api.run(runId);
        } catch (error) {
          if (error instanceof ApiError && error.status === 404) {
            // The server was restarted, so it no longer knows this run. Stop waiting for it.
            const lost: RunEvent = {
              seq: seen.current,
              type: "finished",
              status: "failed",
              error:
                "The app was restarted while this was running, so its progress was lost. " +
                "Check the outputs folder before running it again.",
            };
            setEvents((current) => [...current, lost]);
            setRunning(false);
            setRun((current) => (current ? { ...current, status: "failed" } : current));
            setFinishedCount((value) => value + 1);
            return;
          }
          // The server is not answering at all: keep trying until it is back.
        }
        follow(runId);
      }, 1500);
    };
  }, [refreshStatus]);

  useEffect(() => {
    void refreshStatus().then((current) => {
      const active = current?.run;
      if (active && active.status === "running") {
        seen.current = 0;
        setRun(active);
        setEvents([]);
        setRunning(true);
        follow(active.id);
      }
    });
    return () => source.current?.close();
  }, [follow, refreshStatus]);

  useEffect(() => {
    const changed = () => void refreshStatus();
    window.addEventListener(CHANGED_EVENT, changed);
    return () => window.removeEventListener(CHANGED_EVENT, changed);
  }, [refreshStatus]);

  const start = useCallback(
    async (body: StartRun) => {
      const started = await api.startRun(body);
      seen.current = 0;
      setEvents([]);
      setRun(started);
      setRunning(true);
      follow(started.id);
      void refreshStatus();
    },
    [follow, refreshStatus],
  );

  const dismissRun = useCallback(() => {
    if (!running) {
      setRun(null);
      setEvents([]);
    }
  }, [running]);

  return (
    <AppContext.Provider
      value={{
        status,
        statusError,
        run,
        events,
        running,
        finishedCount,
        start,
        dismissRun,
        refreshStatus,
      }}
    >
      {children}
    </AppContext.Provider>
  );
}

export function useApp(): AppState {
  const value = useContext(AppContext);
  if (!value) throw new Error("useApp must be used inside AppProvider");
  return value;
}
