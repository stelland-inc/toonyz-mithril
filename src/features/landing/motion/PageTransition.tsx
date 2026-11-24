'use client';

import { motion, useReducedMotion } from 'motion/react';
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ComponentProps,
  type MouseEvent,
  type ReactNode,
} from 'react';
import { DURATION, EASE_IN_OUT, EASE_OUT_EXPO, cn } from '@/ui';

/**
 * Page-level transition in the film idiom: letterbox bars part when the page
 * opens, and close before an in-app navigation leaves it. Reduced motion skips
 * both (navigation is immediate).
 */
type PageTransitionValue = {
  /** Navigate to an in-app route after the closing transition. */
  navigate: (href: string) => void;
  /** Seconds until the opening transition has revealed the page. */
  entranceDuration: number;
};

const PageTransitionContext = createContext<PageTransitionValue | null>(null);

const CLOSE_MS = 450;

/**
 * True when ``href`` points at the page already on screen (same path and query). Closing the bars
 * for it would wait forever: the router does not remount the page, so they would never reopen.
 */
export function isSamePage(href: string, current: Location = window.location): boolean {
  const target = new URL(href, current.href);
  return target.origin === current.origin && target.pathname === current.pathname && target.search === current.search;
}

export function PageTransitionProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const reduced = useReducedMotion();
  const [leaving, setLeaving] = useState(false);
  const leavingRef = useRef(false);

  // A route change that keeps this provider mounted reopens the bars, so they never stay shut.
  useEffect(() => {
    leavingRef.current = false;
    setLeaving(false);
  }, [pathname]);

  const navigate = useCallback(
    (href: string) => {
      // The page already on screen (the logo on the homepage): no transition, back to the top.
      if (isSamePage(href)) {
        const hash = new URL(href, window.location.href).hash;
        if (hash) router.push(href);
        else window.scrollTo({ top: 0, behavior: reduced ? 'auto' : 'smooth' });
        return;
      }
      if (reduced) {
        router.push(href);
        return;
      }
      if (leavingRef.current) return;
      leavingRef.current = true;
      setLeaving(true);
      window.setTimeout(() => router.push(href), CLOSE_MS);
    },
    [reduced, router],
  );

  const value = useMemo(() => ({ navigate, entranceDuration: reduced ? 0 : 0.9 }), [navigate, reduced]);

  return (
    <PageTransitionContext.Provider value={value}>
      {children}
      {!reduced && <Letterbox leaving={leaving} />}
    </PageTransitionContext.Provider>
  );
}

function Letterbox({ leaving }: { leaving: boolean }) {
  // The bars are server-rendered closed. Until React hydrates, a CSS fallback
  // opens them on its own so the page can never stay covered if JS fails.
  const [hydrated, setHydrated] = useState(false);
  useEffect(() => setHydrated(true), []);
  const bar = cn('fixed inset-x-0 z-[70] h-1/2 bg-canvas', !hydrated && 'animate-m-letterbox-fallback');
  const state = leaving ? 'closed' : 'open';
  const transition = leaving
    ? { duration: CLOSE_MS / 1000, ease: EASE_IN_OUT }
    : { duration: DURATION.cinematic, ease: EASE_OUT_EXPO, delay: 0.1 };
  return (
    <div aria-hidden className={leaving ? 'pointer-events-auto' : 'pointer-events-none'}>
      <motion.div
        className={`${bar} top-0 origin-top`}
        initial={{ scaleY: 1 }}
        animate={state}
        variants={{ open: { scaleY: 0 }, closed: { scaleY: 1 } }}
        transition={transition}
      />
      <motion.div
        className={`${bar} bottom-0 origin-bottom`}
        initial={{ scaleY: 1 }}
        animate={state}
        variants={{ open: { scaleY: 0 }, closed: { scaleY: 1 } }}
        transition={transition}
      />
      {/* Projector line at the seam */}
      <motion.div
        className="fixed inset-x-0 top-1/2 z-[71] h-px origin-center bg-brand-strong"
        initial={{ scaleX: 0, opacity: 1 }}
        animate={leaving ? { scaleX: 1, opacity: 1 } : { scaleX: [0, 1, 1], opacity: [1, 1, 0] }}
        transition={leaving ? { duration: CLOSE_MS / 1000, ease: EASE_IN_OUT } : { duration: 0.9, times: [0, 0.4, 1], ease: EASE_OUT_EXPO }}
      />
    </div>
  );
}

export function usePageTransition(): PageTransitionValue {
  const ctx = useContext(PageTransitionContext);
  if (!ctx) throw new Error('usePageTransition must be used inside <PageTransitionProvider>');
  return ctx;
}

/**
 * Next <Link> that plays the closing transition first. Modified clicks
 * (new tab/window) and non-primary buttons keep normal link behavior.
 */
export function TransitionLink({ href, onClick, ...props }: ComponentProps<typeof Link> & { href: string }) {
  const { navigate } = usePageTransition();
  return (
    <Link
      href={href}
      onClick={(e: MouseEvent<HTMLAnchorElement>) => {
        onClick?.(e);
        if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        navigate(href);
      }}
      {...props}
    />
  );
}
