import { useCallback, useEffect, useState } from "react";

type Loaded<T> = { data: T | null; error: string | null; loading: boolean; reload: () => void };

/** Load something from the server, and load it again whenever `refreshKey` changes. */
export function useLoad<T>(load: () => Promise<T>, refreshKey: unknown = 0): Loaded<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let current = true;
    setLoading(true);
    load()
      .then((value) => {
        if (!current) return;
        setData(value);
        setError(null);
      })
      .catch((reason: unknown) => {
        if (current) setError(reason instanceof Error ? reason.message : "Something went wrong.");
      })
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => {
      current = false;
    };
    // `load` is expected to be a stable function such as api.dashboard.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshKey, tick]);

  const reload = useCallback(() => setTick((value) => value + 1), []);
  return { data, error, loading, reload };
}
