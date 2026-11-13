import type { Transition, Variants } from 'motion/react';

/** Same curve as the CSS token --m-ease-out-expo and Tailwind `ease-out-expo`. */
export const EASE_OUT_EXPO = [0.16, 1, 0.3, 1] as const;

/** Seconds — mirrors --m-duration-* in tokens.css. */
export const DURATION = {
  fast: 0.15,
  base: 0.24,
  slow: 0.48,
  cinematic: 0.9,
} as const;

export const SPRING_SNAPPY: Transition = { type: 'spring', stiffness: 420, damping: 34, mass: 0.8 };
export const SPRING_SOFT: Transition = { type: 'spring', stiffness: 220, damping: 28 };

/** Fade + rise; the default entrance for sections, cards and rows. */
export const fadeUp: Variants = {
  hidden: { opacity: 0, y: 16 },
  visible: { opacity: 1, y: 0, transition: { duration: DURATION.slow, ease: EASE_OUT_EXPO } },
};

export const fadeIn: Variants = {
  hidden: { opacity: 0 },
  visible: { opacity: 1, transition: { duration: DURATION.slow, ease: EASE_OUT_EXPO } },
};

/** Parent variant that staggers its children's `hidden → visible`. */
export function staggerContainer(stagger = 0.06, delayChildren = 0): Variants {
  return {
    hidden: {},
    visible: { transition: { staggerChildren: stagger, delayChildren } },
  };
}

/** Viewport options for scroll reveals: play once, a little before fully in view. */
export const REVEAL_VIEWPORT = { once: true, margin: '0px 0px -80px 0px' } as const;
