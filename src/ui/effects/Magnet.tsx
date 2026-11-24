'use client';

import { motion, useMotionValue, useReducedMotion, useSpring } from 'motion/react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '../lib/cn';

/**
 * React Bits-style magnet: the child drifts toward the pointer while it is
 * within `padding` px of the element. Fine pointers only; off for reduced motion.
 */
export function Magnet({
  children,
  padding = 60,
  strength = 4,
  className,
}: {
  children: ReactNode;
  padding?: number;
  /** Higher = weaker pull (offset is divided by this). */
  strength?: number;
  className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const reduced = useReducedMotion();
  const [enabled, setEnabled] = useState(false);
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const sx = useSpring(x, { stiffness: 260, damping: 22, mass: 0.6 });
  const sy = useSpring(y, { stiffness: 260, damping: 22, mass: 0.6 });

  useEffect(() => {
    setEnabled(!reduced && window.matchMedia('(pointer: fine)').matches);
  }, [reduced]);

  useEffect(() => {
    if (!enabled) return;
    function onMove(e: PointerEvent) {
      const el = ref.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      const inside =
        e.clientX > r.left - padding && e.clientX < r.right + padding && e.clientY > r.top - padding && e.clientY < r.bottom + padding;
      x.set(inside ? (e.clientX - cx) / strength : 0);
      y.set(inside ? (e.clientY - cy) / strength : 0);
    }
    window.addEventListener('pointermove', onMove, { passive: true });
    return () => window.removeEventListener('pointermove', onMove);
  }, [enabled, padding, strength, x, y]);

  return (
    <motion.div ref={ref} style={enabled ? { x: sx, y: sy } : undefined} className={cn('inline-flex', className)}>
      {children}
    </motion.div>
  );
}
