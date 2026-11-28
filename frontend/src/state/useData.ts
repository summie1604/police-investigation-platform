import { DependencyList, useCallback, useEffect, useRef, useState } from "react";

/** Load async data with loading/error state; `reload` re-runs; optional polling while `pollWhile` is true. */
export function useData<T>(load: () => Promise<T>, deps: DependencyList, pollMs?: number, pollWhile?: (d: T) => boolean) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load);
  loadRef.current = load;

  const reload = useCallback(async () => {
    try {
      const d = await loadRef.current();
      setData(d); setError(null);
      return d;
    } catch (e: any) { setError(e.message || String(e)); return null; } finally { setLoading(false); }
  }, []);

  useEffect(() => {
    setLoading(true);
    let timer: number | undefined;
    let alive = true;
    const tick = async () => {
      const d = await reload();
      if (alive && pollMs && d !== null && (!pollWhile || pollWhile(d))) timer = window.setTimeout(tick, pollMs);
    };
    tick();
    return () => { alive = false; if (timer) window.clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, loading, reload, setData };
}
