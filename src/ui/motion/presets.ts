import type { Transition, Variants } from 'motion/react';

/**
 * One motion grammar for the whole product.
 *
 * - Entrances use EASE_OUT_EXPO (fast start, long settle): things arrive.
 * - Exits and curtains use EASE_IN_OUT and are shorter: things get out of the way.
 * - Durations: `fast` for hover/press, `base` for small state changes,
 *   `slow` for content reveals, `cinematic` for hero/page-level moments.
 * - Reveals move 24px; stagger steps are 0.08s.
 */
export const EASE_OUT_EXPO = [0.16, 1, 0.3, 1] as const;
export const EASE_IN_OUT = [0.65, 0, 0.35, 1] as const;

/** Seconds — mirrors --m-duration-* in tokens.css. */
export const DURATION = {
  fast: 0.2,
  base: 0.35,
  slow: 0.7,
  cinematic: 1.1,
} as const;

export const REVEAL_DISTANCE = 24;
export const STAGGER = 0.08;

export const SPRING_SNAPPY: Transition = { type: 'spring', stiffness: 420, damping: 34, mass: 0.8 };
export const SPRING_SOFT: Transition = { type: 'spring', stiffness: 220, damping: 28 };
/**
 * Card ↔ dialog shared-element springs (App Store style): no bounce, the
 * collapse back into the card a little quicker than the expand.
 */
export const SPRING_EXPAND: Transition = { type: 'spring', stiffness: 200, damping: 30 };
export const SPRING_COLLAPSE: Transition = { type: 'spring', stiffness: 300, damping: 35 };

/** Fade + rise; the default entrance for sections, cards and rows. */
export const fadeUp: Variants = {
  hidden: { opacity: 0, y: REVEAL_DISTANCE },
  visible: { opacity: 1, y: 0, transition: { duration: DURATION.slow, ease: EASE_OUT_EXPO } },
};

export const fadeIn: Variants = {
  hidden: { opacity: 0 },
  visible: { opacity: 1, transition: { duration: DURATION.slow, ease: EASE_OUT_EXPO } },
};

/** Parent variant that staggers its children's `hidden → visible`. */
export function staggerContainer(stagger = STAGGER, delayChildren = 0): Variants {
  return {
    hidden: {},
    visible: { transition: { staggerChildren: stagger, delayChildren } },
  };
}

/** Viewport options for scroll reveals: play once, a little before fully in view. */
export const REVEAL_VIEWPORT = { once: true, margin: '0px 0px -12% 0px' } as const;
