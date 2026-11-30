import { useEffect, useRef } from "react";

/** Runs `fn` now and every `ms` (0: once). Skips a tick while the previous run is still going. */
export function usePoll(fn: () => Promise<void>, ms: number, key: unknown): void {
  const latest = useRef(fn);
  useEffect(() => {
    latest.current = fn;
  });
  useEffect(() => {
    let running = false;
    const tick = () => {
      if (running) return;
      running = true;
      void latest.current().finally(() => {
        running = false;
      });
    };
    tick();
    if (ms <= 0) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) tick();
    }, ms);
    return () => window.clearInterval(timer);
  }, [ms, key]);
}
