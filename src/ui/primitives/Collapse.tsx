'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '../lib/cn';

/** The transition length (300ms) plus a little slack, for clearing the clip after opening. */
const SETTLE_MS = 330;

/** No motion wanted, or no way to ask (server, tests): open and close without animating. */
function prefersReducedMotion() {
  return typeof window === 'undefined' || typeof window.matchMedia !== 'function' || window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

type CollapseProps = {
  open: boolean;
  children: ReactNode;
  id?: string;
  className?: string;
  /** Classes for the inner wrapper (padding, borders). */
  innerClassName?: string;
  /**
   * Take the content out of the page once it has closed (after the closing animation; at once
   * when motion is reduced) and put it back when it opens. Default: it stays mounted, invisible.
   */
  unmountOnExit?: boolean;
};

/**
 * Animated show/hide for a block of content: the height eases open and shut while the
 * content fades. By default children stay mounted while closed (invisible and out of the tab
 * order), so forms inside keep their state. Static under reduced motion.
 */
export function Collapse({ open, children, id, className, innerClassName, unmountOnExit = false }: CollapseProps) {
  // `shown` drives the CSS; `present` keeps the content in the page while it animates shut.
  const [shown, setShown] = useState(open);
  const [present, setPresent] = useState(open || !unmountOnExit);
  const presentRef = useRef(present);
  presentRef.current = present;
  // The inner wrapper clips while it animates; once fully open it stops clipping so focus
  // rings and shadows at the edges are not cut off.
  const [settled, setSettled] = useState(open);
  const first = useRef(true);

  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    setSettled(false);
    if (open) {
      let frame = 0;
      if (presentRef.current) {
        setShown(true);
      } else {
        // Just mounted closed: let that paint once, then open, so the height grows from zero.
        setPresent(true);
        frame = requestAnimationFrame(() => {
          frame = requestAnimationFrame(() => setShown(true));
        });
      }
      const timer = window.setTimeout(() => setSettled(true), SETTLE_MS + 40);
      return () => {
        cancelAnimationFrame(frame);
        window.clearTimeout(timer);
      };
    }
    setShown(false);
    if (!unmountOnExit) return;
    if (prefersReducedMotion()) {
      setPresent(false);
      return;
    }
    const timer = window.setTimeout(() => setPresent(false), SETTLE_MS);
    return () => window.clearTimeout(timer);
  }, [open, unmountOnExit]);

  if (!present && !open) return null;
  const visible = shown && open;

  return (
    <div
      id={id}
      data-state={open ? 'open' : 'closed'}
      className={cn(
        'grid transition-[grid-template-rows,opacity,visibility] duration-300 ease-out-expo motion-reduce:transition-none',
        visible ? 'visible grid-rows-[1fr] opacity-100' : 'invisible grid-rows-[0fr] opacity-0',
        className,
      )}
    >
      <div className={cn('min-h-0', visible && settled ? 'overflow-visible' : 'overflow-hidden')}>
        <div className={innerClassName}>{children}</div>
      </div>
    </div>
  );
}
