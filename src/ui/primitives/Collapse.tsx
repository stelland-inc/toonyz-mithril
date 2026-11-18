'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '../lib/cn';

/** The transition length (300ms) plus a little slack, for clearing the clip after opening. */
const SETTLE_MS = 330;

type CollapseProps = {
  open: boolean;
  children: ReactNode;
  id?: string;
  className?: string;
  /** Classes for the inner wrapper (padding, borders). */
  innerClassName?: string;
};

/**
 * Animated show/hide for a block of content: the height eases open and shut while the
 * content fades. Children stay mounted while closed (invisible and out of the tab order),
 * so forms inside keep their state. Static under reduced motion.
 */
export function Collapse({ open, children, id, className, innerClassName }: CollapseProps) {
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
    if (!open) return;
    const timer = window.setTimeout(() => setSettled(true), SETTLE_MS);
    return () => window.clearTimeout(timer);
  }, [open]);

  return (
    <div
      id={id}
      data-state={open ? 'open' : 'closed'}
      className={cn(
        'grid transition-[grid-template-rows,opacity,visibility] duration-300 ease-out-expo motion-reduce:transition-none',
        open ? 'visible grid-rows-[1fr] opacity-100' : 'invisible grid-rows-[0fr] opacity-0',
        className,
      )}
    >
      <div className={cn('min-h-0', open && settled ? 'overflow-visible' : 'overflow-hidden')}>
        <div className={innerClassName}>{children}</div>
      </div>
    </div>
  );
}
