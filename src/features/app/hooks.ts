'use client';

import { useCallback, useEffect, useState, useSyncExternalStore, type RefObject } from 'react';
import type { UiMode } from '@/components/Mithril/config/projectTypes';
import { useUiMode } from '@/components/Mithril/hooks/useUiMode';

/** True while the media query matches. False on the server and before hydration. */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      if (typeof window.matchMedia !== 'function') return () => {};
      const list = window.matchMedia(query);
      list.addEventListener('change', onChange);
      return () => list.removeEventListener('change', onChange);
    },
    () => typeof window.matchMedia === 'function' && window.matchMedia(query).matches,
    () => false,
  );
}

/**
 * Expert-mode switch for the app shell. Same behaviour as the studio header's
 * switch (MithrilHeader): localStorage + change event through `useUiMode`, then a
 * best-effort write of `{ uiMode }` to the user's preferences.
 */
export function useExpertMode() {
  const { uiMode, setUiMode } = useUiMode();
  const setExpert = useCallback(
    (checked: boolean) => {
      const next: UiMode = checked ? 'expert' : 'simple';
      setUiMode(next);
      void fetch('/api/mithril/user/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ uiMode: next }),
      }).catch(() => {
        // ignore — localStorage already persisted the change
      });
    },
    [setUiMode],
  );
  return { expert: uiMode === 'expert', setExpert };
}

/**
 * Whether the element is in the viewport (IntersectionObserver). `initial` is used until the
 * first observation and where IntersectionObserver is missing (tests, old browsers);
 * `once` stops observing after the first time it is seen.
 */
export function useInViewport<T extends Element>(
  ref: RefObject<T>,
  { rootMargin = '0px', initial = false, once = false }: { rootMargin?: string; initial?: boolean; once?: boolean } = {},
): boolean {
  const [inView, setInView] = useState(initial);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        setInView(entry.isIntersecting);
        if (once && entry.isIntersecting) observer.disconnect();
      },
      { rootMargin },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [ref, rootMargin, once]);
  return inView;
}
