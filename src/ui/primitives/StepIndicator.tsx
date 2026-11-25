'use client';

import { Check } from 'lucide-react';
import { motion } from 'motion/react';
import type { ReactNode } from 'react';
import { cn } from '../lib/cn';
import { SPRING_SOFT } from '../motion/presets';

export type Step = { key: string; label: ReactNode };

type StepIndicatorProps = {
  steps: ReadonlyArray<Step>;
  /** Index of the current step (0-based). Steps before it render as complete. */
  current: number;
  /** Accessible name for the list, already translated (e.g. "Progress"). */
  label: string;
  /** When given, steps become buttons (e.g. the studio lets you revisit any step). */
  onStepClick?: (index: number) => void;
  className?: string;
};

/**
 * Numbered steps joined by a line that fills as you progress.
 * On narrow screens only the current step keeps its label.
 */
export function StepIndicator({ steps, current, label, onStepClick, className }: StepIndicatorProps) {
  return (
    <ol aria-label={label} className={cn('flex w-full items-start', className)}>
      {steps.map((step, i) => {
        const state = i < current ? 'complete' : i === current ? 'current' : 'upcoming';
        const isLast = i === steps.length - 1;
        const node = (
          <span
            className={cn(
              'relative z-10 flex size-8 items-center justify-center rounded-full text-small font-semibold tabular-nums transition-colors duration-300',
              state === 'complete' && 'bg-brand text-white',
              state === 'current' && 'bg-brand-soft text-brand-strong ring-2 ring-brand shadow-glow',
              state === 'upcoming' && 'border border-line-strong bg-surface text-ink-subtle',
            )}
          >
            {state === 'complete' ? <Check className="size-4" strokeWidth={2.5} aria-hidden /> : i + 1}
          </span>
        );
        const text = (
          <span
            className={cn(
              'max-w-[8rem] text-center text-small leading-tight',
              state === 'current' ? 'font-medium text-ink' : 'hidden text-ink-subtle sm:block',
            )}
          >
            {step.label}
          </span>
        );
        return (
          <li
            key={step.key}
            aria-current={state === 'current' ? 'step' : undefined}
            className="relative flex min-w-0 flex-1 flex-col items-center gap-2"
          >
            {!isLast && (
              <span className="absolute left-[calc(50%+1.25rem)] right-[calc(-50%+1.25rem)] top-4 h-px bg-line-strong" aria-hidden>
                <motion.span
                  className="absolute inset-0 origin-left bg-brand"
                  initial={false}
                  animate={{ scaleX: i < current ? 1 : 0 }}
                  transition={SPRING_SOFT}
                />
              </span>
            )}
            {onStepClick ? (
              <button
                type="button"
                onClick={() => onStepClick(i)}
                className="flex flex-col items-center gap-2 rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70"
              >
                {node}
                {text}
              </button>
            ) : (
              <>
                {node}
                {text}
              </>
            )}
          </li>
        );
      })}
    </ol>
  );
}
