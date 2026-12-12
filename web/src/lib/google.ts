// The link to Google, as a page sees it: where it stands, and how to change that.
import { useCallback, useEffect, useState } from "react";

import { api } from "./api";
import type { GoogleStatus } from "./api";

export function useGoogle() {
  const [status, setStatus] = useState<GoogleStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setStatus(await api.google());
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not ask about Google.");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Sign-in happens on Google's page, in another tab. Ask until it has ended.
  const connecting = status?.state === "connecting";
  useEffect(() => {
    if (!connecting) return;
    const timer = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(timer);
  }, [connecting, refresh]);

  const connect = useCallback(async () => {
    setError(null);
    try {
      setStatus(await api.googleConnect());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not start the sign-in.");
    }
  }, []);

  const disconnect = useCallback(async (deleteImports: boolean) => {
    const result = await api.googleDisconnect(deleteImports);
    setStatus(result.status);
    return result;
  }, []);

  return { status, error, connect, disconnect, refresh };
}
