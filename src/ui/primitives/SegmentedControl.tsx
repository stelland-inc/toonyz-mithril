'use client';

import { LayoutGroup, motion } from 'motion/react';
import { useId, type ReactNode } from 'react';
import { cn } from '../lib/cn';
import { SPRING_SNAPPY } from '../motion/presets';

export type SegmentOption<V extends string> = { value: V; label: ReactNode; title?: string };

type SegmentedControlProps<V extends string> = {
  options: ReadonlyArray<SegmentOption<V>>;
  value: V;
  onChange: (value: V) => void;
  /** Accessible name of the group, already translated. */
  label: string;
  size?: 'sm' | 'md';
  /** Stretch segments to fill the container width. */
  fullWidth?: boolean;
  className?: string;
};

/** Joined single-select control (e.g. Monthly | Yearly, EN | KO, 30s | 60s | 90s). */
export function SegmentedControl<V extends string>({
  options,
  value,
  onChange,
  label,
  size = 'md',
  fullWidth = false,
  className,
}: SegmentedControlProps<V>) {
  const groupId = useId();
  return (
    <LayoutGroup id={groupId}>
      <div
        role="group"
        aria-label={label}
        className={cn(
          'inline-flex items-center rounded-full border border-line-strong bg-white/[0.03] p-1',
          fullWidth && 'flex w-full',
          className,
        )}
      >
        {options.map((option) => {
          const active = option.value === value;
          return (
            <button
              key={option.value}
              type="button"
              title={option.title}
              aria-pressed={active}
              onClick={() => onChange(option.value)}
              className={cn(
                'relative inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-full font-medium outline-none transition-colors duration-200',
                'focus-visible:ring-2 focus-visible:ring-brand-strong/70',
                size === 'sm' ? 'h-7 px-3 text-small' : 'h-9 px-4 text-small',
                fullWidth && 'flex-1',
                active ? 'text-white' : 'text-ink-muted hover:text-ink',
              )}
            >
              {active && (
                <motion.span
                  layoutId="segment"
                  transition={SPRING_SNAPPY}
                  className="absolute inset-0 rounded-full bg-brand shadow-[0_4px_16px_-4px_rgb(var(--m-brand)/0.7)]"
                  aria-hidden
                />
              )}
              <span className="relative inline-flex items-center gap-1.5">{option.label}</span>
            </button>
          );
        })}
      </div>
    </LayoutGroup>
  );
}
