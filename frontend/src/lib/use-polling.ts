"use client";

// Checks something again and again while `enabled`: one check at a time (the next starts `intervalMs`
// after the last one finished, so a slow reply never piles up requests), stopped and its request
// cancelled when it's no longer wanted or the page is left (`signal` is aborted then).

import { useEffect, useRef } from "react";

export function usePolling(
  poll: (signal: AbortSignal) => Promise<unknown>,
  intervalMs: number,
  enabled: boolean,
  { immediate = false }: { immediate?: boolean } = {},
) {
  // The latest check, so a re-render doesn't restart the timer.
  const latest = useRef(poll);
  useEffect(() => {
    latest.current = poll;
  });

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        await latest.current(controller.signal);
      } catch {
        // A failed check is tried again next time; a cancelled one is over.
      }
      if (!controller.signal.aborted) timer = setTimeout(tick, intervalMs);
    };
    timer = setTimeout(tick, immediate ? 0 : intervalMs);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [enabled, intervalMs, immediate]);
}
