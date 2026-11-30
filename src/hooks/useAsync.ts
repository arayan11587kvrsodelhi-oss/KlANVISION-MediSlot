import { useEffect, useState } from "react";

export interface AsyncState<T> {
  data: T | undefined;
  loading: boolean;
  error: string | null;
  reload: () => void;
}

/**
 * Runs a service call and keeps the result. The call re-runs when `deps` change
 * or when `reload` is called.
 */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [tick, setTick] = useState(0);
  const [state, setLocal] = useState<{ data?: T; loading: boolean; error: string | null }>({
    loading: true,
    error: null,
  });

  useEffect(() => {
    let active = true;
    setLocal((s) => ({ ...s, loading: true, error: null }));
    fn()
      .then((data) => {
        if (active) setLocal({ data, loading: false, error: null });
      })
      .catch((err: unknown) => {
        if (active) {
          setLocal((s) => ({
            ...s,
            loading: false,
            error: err instanceof Error ? err.message : "Something went wrong. Please try again.",
          }));
        }
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);

  return { data: state.data, loading: state.loading, error: state.error, reload: () => setTick((t) => t + 1) };
}
