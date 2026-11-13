'use client';

import { motion } from 'motion/react';
import { cn } from '../lib/cn';
import { SPRING_SOFT } from '../motion/presets';

type ProgressBarProps = {
  /**
   * Fraction 0–1, the same scale job documents use for `progress`.
   * Omit for an indeterminate bar (work started, amount unknown).
   */
  value?: number;
  /** Accessible name, already translated (e.g. "Generating video"). */
  label: string;
  tone?: 'brand' | 'completed' | 'failed' | 'draft';
  size?: 'sm' | 'md';
  className?: string;
};

const FILL: Record<NonNullable<ProgressBarProps['tone']>, string> = {
  brand: 'bg-brand-gradient',
  completed: 'bg-status-completed',
  failed: 'bg-status-failed',
  draft: 'bg-status-draft',
};

export function ProgressBar({ value, label, tone = 'brand', size = 'sm', className }: ProgressBarProps) {
  const indeterminate = value === undefined || Number.isNaN(value);
  const clamped = indeterminate ? 0 : Math.min(1, Math.max(0, value));
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={indeterminate ? undefined : Math.round(clamped * 100)}
      className={cn(
        'relative w-full overflow-hidden rounded-full bg-white/[0.08]',
        size === 'sm' ? 'h-1' : 'h-1.5',
        className,
      )}
    >
      {indeterminate ? (
        <span
          className={cn(
            'absolute inset-y-0 left-0 w-2/5 rounded-full animate-m-indeterminate motion-reduce:w-full motion-reduce:animate-none motion-reduce:opacity-40',
            FILL[tone],
          )}
        />
      ) : (
        <motion.span
          className={cn('absolute inset-0 origin-left rounded-full', FILL[tone])}
          initial={false}
          animate={{ scaleX: clamped }}
          transition={SPRING_SOFT}
        />
      )}
    </div>
  );
}
