'use client';

import { MotionConfig } from 'motion/react';
import type { ReactNode } from 'react';
import { DURATION, EASE_OUT_EXPO } from './presets';

/**
 * App-wide defaults for `motion/react`.
 * - reducedMotion="user": when the OS asks for reduced motion, transform and
 *   layout animations are skipped (opacity fades still run).
 * - Only affects components built on `motion` v12. Carried-over screens use the
 *   separate `framer-motion` v11 package and are not affected.
 */
export function MotionProvider({ children }: { children: ReactNode }) {
  return (
    <MotionConfig reducedMotion="user" transition={{ duration: DURATION.base, ease: EASE_OUT_EXPO }}>
      {children}
    </MotionConfig>
  );
}
