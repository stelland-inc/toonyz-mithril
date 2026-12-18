import { useEffect, useRef } from 'react';
import { onFixReveal } from './fixTarget';

/** How long a request waits for rows that are still loading; after that the producer has moved on. */
const WAIT_MS = 8000;

/**
 * Runs `show` when a "fix this" link asks for an item, so a step can open the tab or shot that holds it. Return false
 * while the item is not there yet (its records still load): it is tried again as the page fills in.
 */
export function useFixReveal(show: (id: string) => boolean | void): void {
  const latest = useRef(show);
  latest.current = show;
  const waiting = useRef<{ id: string; until: number } | null>(null);
  useEffect(
    () =>
      onFixReveal((id) => {
        waiting.current = latest.current(id) === false ? { id, until: Date.now() + WAIT_MS } : null;
      }),
    []
  );
  // On every render on purpose: whatever arrived may hold the item.
  useEffect(() => {
    const ask = waiting.current;
    if (!ask) return;
    if (Date.now() > ask.until || latest.current(ask.id) !== false) waiting.current = null;
  });
}

/** Below 1280 px the open item sits under the grid it was picked from, out of sight: bring it up. Beside it, nothing moves. */
export function showBelow(also: string): void {
  if (window.innerWidth >= 1280) return;
  window.setTimeout(() => document.querySelector(`[data-fix-also~="${also}"]`)?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }), 0);
}
