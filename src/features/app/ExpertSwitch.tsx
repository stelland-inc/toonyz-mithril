'use client';

import { cn } from '@/ui';

/** Expert mode as a labelled switch pill (role="switch"). */
export function ExpertSwitch({
  checked,
  onChange,
  label,
  className,
  disabled = false,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  className?: string;
  /** Shown but not switchable. */
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'group h-9 shrink-0 items-center whitespace-nowrap gap-2.5 rounded-full border px-3 text-small font-medium outline-none transition-colors duration-200',
        'focus-visible:ring-2 focus-visible:ring-brand-strong/70 disabled:cursor-not-allowed disabled:opacity-50',
        checked ? 'border-brand-strong/35 bg-brand/[0.12] text-ink' : 'border-line-strong bg-white/[0.03] text-ink-muted hover:text-ink',
        className,
      )}
    >
      {label}
      <span
        aria-hidden
        className={cn(
          'flex h-5 w-9 items-center rounded-full p-0.5 transition-colors duration-200',
          checked ? 'bg-brand-gradient shadow-[0_2px_10px_-2px_rgb(var(--m-brand)/0.8)]' : 'bg-white/[0.12]',
        )}
      >
        <span className={cn('size-4 rounded-full bg-white shadow transition-transform duration-200 ease-out-expo', checked ? 'translate-x-4' : 'translate-x-0')} />
      </span>
    </button>
  );
}
