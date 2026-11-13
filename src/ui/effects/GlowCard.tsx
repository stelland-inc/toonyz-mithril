'use client';

import { forwardRef, useCallback, useRef, type HTMLAttributes, type PointerEvent } from 'react';
import { cn } from '../lib/cn';

/**
 * Aceternity-style card spotlight: a soft violet glow follows the pointer.
 * Writes CSS variables directly (no React re-render per move). Touch and
 * reduced-motion users get the static card.
 */
export const GlowCard = forwardRef<HTMLDivElement, HTMLAttributes<HTMLDivElement> & { active?: boolean }>(function GlowCard(
  { className, children, onPointerMove, active = false, ...props },
  forwardedRef,
) {
  const localRef = useRef<HTMLDivElement | null>(null);
  const setRefs = useCallback(
    (node: HTMLDivElement | null) => {
      localRef.current = node;
      if (typeof forwardedRef === 'function') forwardedRef(node);
      else if (forwardedRef) forwardedRef.current = node;
    },
    [forwardedRef],
  );

  function handleMove(e: PointerEvent<HTMLDivElement>) {
    onPointerMove?.(e);
    const el = localRef.current;
    if (!el || e.pointerType !== 'mouse') return;
    const rect = el.getBoundingClientRect();
    el.style.setProperty('--glow-x', `${e.clientX - rect.left}px`);
    el.style.setProperty('--glow-y', `${e.clientY - rect.top}px`);
  }

  return (
    <div
      ref={setRefs}
      onPointerMove={handleMove}
      data-active={active || undefined}
      className={cn(
        'group/glow relative isolate overflow-hidden rounded-2xl border border-line bg-surface shadow-card transition-colors duration-300',
        'hover:border-line-strong data-[active]:border-brand-strong/40',
        className,
      )}
      {...props}
    >
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 -z-10 opacity-0 transition-opacity duration-500 group-hover/glow:opacity-100 group-data-[active]/glow:opacity-100 motion-reduce:hidden"
        style={{
          background:
            'radial-gradient(420px circle at var(--glow-x, 50%) var(--glow-y, 0%), rgb(var(--m-brand) / 0.16), transparent 60%)',
        }}
      />
      {children}
    </div>
  );
});
