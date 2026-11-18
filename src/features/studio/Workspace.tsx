'use client';

import { useId, useState } from 'react';
import type { LucideIcon } from 'lucide-react';
import { ChevronDown, Loader2 } from 'lucide-react';
import { Collapse, cn } from '@/ui';

/**
 * Building blocks for the studio's stage workspaces (Script, Sheets, Direction, Storyboard,
 * Video, Final cut). Presentation only: labels arrive translated, actions are the caller's.
 * Surfaces sit on the studio's centre panel (`bg-surface`), so panels lift one step.
 */

/** Native `<select>` / `<input>` / `<textarea>` look, with dark native popups. */
export const fieldClass =
  'w-full rounded-xl border border-line-strong bg-surface-raised px-3 text-small text-ink outline-none transition-colors ' +
  'placeholder:text-ink-subtle hover:border-white/20 focus:border-brand-strong/60 focus:ring-2 focus:ring-brand-strong/25 ' +
  'disabled:cursor-not-allowed disabled:opacity-50 [color-scheme:dark]';

/** The workspace's top row: the stage's own title and pickers on the left, its main actions on the right. */
export function WorkspaceToolbar({ children, actions, className }: { children: React.ReactNode; actions?: React.ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        'flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-3xl border border-line bg-[linear-gradient(135deg,rgb(var(--m-brand)/0.10),rgb(var(--m-surface-raised)/0.55)_45%)] px-5 py-4 shadow-card',
        className,
      )}
    >
      <div className="flex min-w-0 flex-wrap items-center gap-x-5 gap-y-3">{children}</div>
      {actions && <div className="flex flex-wrap items-center gap-3">{actions}</div>}
    </div>
  );
}

/** Title block inside the toolbar. */
export function WorkspaceTitle({ icon: Icon, title, as: Tag = 'h2' }: { icon?: LucideIcon; title: string; as?: 'h2' | 'h3' }) {
  return (
    <div className="flex items-center gap-3">
      {Icon && (
        <span aria-hidden className="flex size-10 items-center justify-center rounded-2xl bg-brand-gradient text-white shadow-[0_8px_22px_-10px_rgb(var(--m-brand)/0.95)] [&_svg]:size-[18px]">
          <Icon />
        </span>
      )}
      <Tag className="text-title-md font-semibold tracking-[-0.01em] text-ink">{title}</Tag>
    </div>
  );
}

/** A labelled control in a toolbar or panel. */
export function FieldLabel({ label, hint, children, className }: { label: string; hint?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <label className={cn('flex flex-col gap-1.5', className)}>
      <span className="text-[12px] font-medium uppercase tracking-[0.08em] text-ink-subtle">{label}</span>
      {children}
      {hint && <span className="text-[12px] leading-snug text-ink-subtle">{hint}</span>}
    </label>
  );
}

/** A titled surface. `flush` drops the body padding for lists that draw their own rows. */
export function Panel({
  title,
  icon: Icon,
  aside,
  children,
  className,
  bodyClassName,
  flush = false,
}: {
  title?: string;
  icon?: LucideIcon;
  aside?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  bodyClassName?: string;
  flush?: boolean;
}) {
  return (
    <section className={cn('overflow-hidden rounded-3xl border border-line bg-surface-raised/40 shadow-card', className)}>
      {title && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-5 py-3.5">
          <h3 className="flex min-w-0 items-center gap-2 text-small font-semibold text-ink [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-brand-strong">
            {Icon && <Icon aria-hidden />}
            <span className="truncate">{title}</span>
          </h3>
          {aside}
        </header>
      )}
      <div className={cn(!flush && 'p-5', bodyClassName)}>{children}</div>
    </section>
  );
}

export type StatusTone = 'running' | 'ready' | 'blocked' | 'failed' | 'neutral';

const TONE: Record<StatusTone, { pill: string; dot: string }> = {
  running: { pill: 'border-brand-strong/30 bg-brand/15 text-brand-strong', dot: 'bg-brand-strong' },
  ready: { pill: 'border-status-completed/30 bg-status-completed/10 text-status-completed', dot: 'bg-status-completed' },
  blocked: { pill: 'border-status-draft/30 bg-status-draft/10 text-status-draft', dot: 'bg-status-draft' },
  failed: { pill: 'border-status-failed/30 bg-status-failed/10 text-status-failed', dot: 'bg-status-failed' },
  neutral: { pill: 'border-line-strong bg-white/[0.04] text-ink-muted', dot: 'bg-ink-subtle' },
};

/** A job or item status. Spins while running. */
export function StatusPill({ tone, children, className, testId }: { tone: StatusTone; children: React.ReactNode; className?: string; testId?: string }) {
  return (
    <span
      data-testid={testId}
      className={cn('inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold', TONE[tone].pill, className)}
    >
      {tone === 'running' ? (
        <Loader2 className="size-3 animate-spin motion-reduce:animate-none" aria-hidden />
      ) : (
        <span aria-hidden className={cn('size-1.5 rounded-full', TONE[tone].dot)} />
      )}
      {children}
    </span>
  );
}

/** The dot alone, for dense lists. */
export function StatusDot({ tone, className }: { tone: StatusTone; className?: string }) {
  return <span aria-hidden className={cn('size-2 shrink-0 rounded-full', TONE[tone].dot, tone === 'running' && 'animate-pulse', className)} />;
}

/** Joined toggle buttons (views of one document). Plain buttons with `aria-pressed`. */
export function SegmentTabs<T extends string>({
  items,
  value,
  onChange,
  label,
}: {
  items: { id: T; label: string; count?: number }[];
  value: T;
  onChange: (id: T) => void;
  label?: string;
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex items-center gap-1 rounded-full border border-line bg-white/[0.03] p-1">
      {items.map((item) => {
        const active = item.id === value;
        return (
          <button
            key={item.id}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(item.id)}
            className={cn(
              'h-8 rounded-full px-3.5 text-small font-medium outline-none transition-[background-color,color,box-shadow] duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/60',
              active ? 'bg-brand text-white shadow-[0_6px_16px_-8px_rgb(var(--m-brand)/0.95)]' : 'text-ink-muted hover:bg-white/[0.06] hover:text-ink',
            )}
          >
            {item.label}
            {item.count != null && (
              <span className={cn('ml-1.5 font-label text-[11px] tabular-nums', active ? 'text-white/75' : 'text-ink-subtle')}>{item.count}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** Long generated text (synopsis, screenplay) as a readable page. */
export function DocumentView({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <pre
      className={cn(
        'max-h-[38rem] overflow-auto whitespace-pre-wrap break-words rounded-2xl border border-line bg-canvas/60 px-6 py-5 font-ui text-[15px] leading-[1.8] text-ink',
        '[scrollbar-color:rgb(255_255_255/0.15)_transparent]',
        className,
      )}
    >
      {children}
    </pre>
  );
}

/**
 * A titled section that starts closed and eases open. Its content stays mounted while closed
 * (invisible), so nothing inside loses state or stops listening when it is folded away.
 * Pass `open` + `onOpenChange` to control it from outside.
 */
export function Disclosure({
  title,
  icon: Icon,
  aside,
  children,
  defaultOpen = false,
  open: openProp,
  onOpenChange,
  className,
  bodyClassName,
  variant = 'panel',
}: {
  title: string;
  icon?: LucideIcon;
  aside?: React.ReactNode;
  children: React.ReactNode;
  defaultOpen?: boolean;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  className?: string;
  /** Replaces the default body padding. */
  bodyClassName?: string;
  /** `panel`: its own card. `inline`: a quiet row inside another panel. */
  variant?: 'panel' | 'inline';
}) {
  const [openState, setOpenState] = useState(defaultOpen);
  const open = openProp ?? openState;
  const contentId = useId();
  const toggle = () => {
    const next = !open;
    if (openProp === undefined) setOpenState(next);
    onOpenChange?.(next);
  };
  return (
    <section
      className={cn(
        variant === 'panel' ? 'overflow-hidden rounded-3xl border border-line bg-surface-raised/40 shadow-card' : 'rounded-2xl border border-line bg-white/[0.02]',
        className,
      )}
    >
      <button
        type="button"
        aria-expanded={open}
        aria-controls={contentId}
        onClick={toggle}
        className={cn(
          'flex w-full items-center justify-between gap-3 text-left outline-none transition-colors duration-200 hover:bg-white/[0.03] focus-visible:bg-white/[0.05]',
          variant === 'panel' ? 'px-5 py-3.5' : 'px-3.5 py-2.5',
        )}
      >
        <span className="flex min-w-0 items-center gap-2 text-small font-semibold text-ink [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-brand-strong">
          {Icon && <Icon aria-hidden />}
          <span className="truncate">{title}</span>
        </span>
        <span className="flex items-center gap-2">
          {aside}
          <ChevronDown aria-hidden className={cn('size-4 text-ink-subtle transition-transform duration-300 ease-out-expo motion-reduce:transition-none', open && 'rotate-180')} />
        </span>
      </button>
      <Collapse open={open} id={contentId}>
        <div className={cn('border-t border-line', bodyClassName ?? (variant === 'inline' && 'px-3.5 py-3'))}>{children}</div>
      </Collapse>
    </section>
  );
}
