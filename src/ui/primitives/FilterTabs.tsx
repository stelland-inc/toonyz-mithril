'use client';

import { LayoutGroup, motion } from 'motion/react';
import { useId, type ReactNode } from 'react';
import { cn } from '../lib/cn';
import { SPRING_SNAPPY } from '../motion/presets';

export type FilterItem<V extends string> = {
  value: V;
  label: ReactNode;
  /** Optional count shown after the label. */
  count?: number;
};

type FilterTabsProps<V extends string> = {
  items: ReadonlyArray<FilterItem<V>>;
  value: V;
  onChange: (value: V) => void;
  /** Accessible name for the group, already translated (e.g. "Filter by status"). */
  label: string;
  size?: 'sm' | 'md';
  className?: string;
};

/**
 * Single-select filter chips. The active pill slides between chips.
 * Buttons use aria-pressed (a filter, not a tab panel switcher).
 */
export function FilterTabs<V extends string>({ items, value, onChange, label, size = 'md', className }: FilterTabsProps<V>) {
  const groupId = useId();
  return (
    <LayoutGroup id={groupId}>
      <div role="group" aria-label={label} className={cn('flex flex-wrap items-center gap-2', className)}>
        {items.map((item) => {
          const active = item.value === value;
          return (
            <button
              key={item.value}
              type="button"
              aria-pressed={active}
              onClick={() => onChange(item.value)}
              className={cn(
                'relative inline-flex items-center gap-1.5 rounded-full font-medium outline-none transition-colors duration-200',
                'focus-visible:ring-2 focus-visible:ring-brand-strong/70 focus-visible:ring-offset-2 focus-visible:ring-offset-canvas',
                size === 'sm' ? 'h-8 px-3.5 text-small' : 'h-9 px-4 text-small',
                active ? 'text-white' : 'border border-line text-ink-muted hover:border-line-strong hover:text-ink',
              )}
            >
              {active && (
                <motion.span
                  layoutId="active-pill"
                  transition={SPRING_SNAPPY}
                  className="absolute inset-0 rounded-full bg-brand shadow-glow"
                  aria-hidden
                />
              )}
              <span className="relative">{item.label}</span>
              {item.count !== undefined && (
                <span
                  className={cn(
                    'relative min-w-5 rounded-full px-1.5 text-micro tracking-normal tabular-nums',
                    active ? 'bg-white/20 text-white' : 'bg-white/[0.06] text-ink-subtle',
                  )}
                >
                  {item.count}
                </span>
              )}
            </button>
          );
        })}
      </div>
    </LayoutGroup>
  );
}
