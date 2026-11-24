'use client';

import { motion, type HTMLMotionProps } from 'motion/react';
import { DURATION, EASE_OUT_EXPO, REVEAL_VIEWPORT, fadeUp, staggerContainer } from './presets';

type RevealProps = HTMLMotionProps<'div'> & {
  /** Seconds before the entrance starts once in view. */
  delay?: number;
};

/** Fades and lifts its content in the first time it scrolls into view. */
export function Reveal({ delay = 0, children, ...props }: RevealProps) {
  return (
    <motion.div
      initial="hidden"
      whileInView="visible"
      viewport={REVEAL_VIEWPORT}
      variants={{
        hidden: fadeUp.hidden,
        visible: { opacity: 1, y: 0, transition: { duration: DURATION.slow, ease: EASE_OUT_EXPO, delay } },
      }}
      {...props}
    >
      {children}
    </motion.div>
  );
}

type StaggerProps = HTMLMotionProps<'div'> & {
  /** Seconds between children. */
  stagger?: number;
  delay?: number;
};

/** Container that reveals its <StaggerItem> children one after another. */
export function Stagger({ stagger = 0.06, delay = 0, children, ...props }: StaggerProps) {
  return (
    <motion.div
      initial="hidden"
      whileInView="visible"
      viewport={REVEAL_VIEWPORT}
      variants={staggerContainer(stagger, delay)}
      {...props}
    >
      {children}
    </motion.div>
  );
}

export function StaggerItem({ children, ...props }: HTMLMotionProps<'div'>) {
  return (
    <motion.div variants={fadeUp} {...props}>
      {children}
    </motion.div>
  );
}
