'use client';

import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { LucideIcon } from 'lucide-react';
import { Check, ChevronDown, Loader2, Lock } from 'lucide-react';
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

/**
 * The workspace's top row: the stage's own title and pickers on the left, its main actions on
 * the right. From tablet width it stays pinned to the top while the stage scrolls, so the
 * stage's main actions are always in reach. It publishes its height as `--ws-sticky-top` on
 * its parent, so lists that stick below it (`top-[var(--ws-sticky-top)]`) clear it.
 */
export function WorkspaceToolbar({
  children,
  actions,
  className,
  slot = false,
}: {
  children: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
  /** Room in the same row for a `ToolbarRow` rendered further down, so a step has one toolbar and not two. */
  slot?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    const parent = el?.parentElement;
    if (!el || !parent || typeof ResizeObserver === 'undefined') return;
    const publish = () => parent.style.setProperty('--ws-sticky-top', `calc(var(--studio-top, 0px) + ${el.offsetHeight + 16}px)`);
    publish();
    const observer = new ResizeObserver(publish);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return (
    <div
      ref={ref}
      className={cn(
        'z-30 flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-2xl border border-line px-4 py-2.5 shadow-card md:sticky md:top-[var(--studio-top,0px)]',
        // While pinned, mask the strip of the scroll area's padding above it so content scrolling
        // underneath does not show between the toolbar and the top edge.
        "md:before:pointer-events-none md:before:absolute md:before:-inset-x-6 md:before:-top-7 md:before:h-7 md:before:bg-surface md:before:content-['']",
        // On a page that scrolls with the window (data-studio-page) a ring of the page colour does that, only while pinned.
        '[[data-studio-page]_&]:before:hidden [html[data-studio-stuck]_&]:shadow-[0_0_0_0.5rem_rgb(var(--m-canvas)),0_1.25rem_1.5rem_-0.5rem_rgb(var(--m-canvas))]',
        // Opaque enough to read over content scrolling underneath, with the brand wash on top.
        '[background:linear-gradient(135deg,rgb(var(--m-brand)/0.10),rgb(var(--m-surface-raised)/0.55)_45%),rgb(var(--m-surface)/0.92)] md:backdrop-blur-xl',
        className,
      )}
    >
      <div className="flex min-w-0 flex-wrap items-center gap-x-5 gap-y-3">{children}</div>
      {actions && <div className="flex flex-wrap items-center gap-3">{actions}</div>}
      {slot && <div data-toolbar-slot className="contents" />}
    </div>
  );
}

// The steps are drawn in the browser only; the plain effect keeps a server render quiet.
const useBrowserLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

/** A section's own controls: in the step's toolbar when it has room for them (`slot`), else a row of their own here. */
export function ToolbarRow({ children }: { children: React.ReactNode }) {
  const [slot, setSlot] = useState<Element | null>(null);
  useBrowserLayoutEffect(() => setSlot(document.querySelector('[data-toolbar-slot]')), []);
  if (slot) return createPortal(<div className="flex min-w-0 max-w-full flex-auto flex-wrap items-center justify-between gap-x-5 gap-y-2.5">{children}</div>, slot);
  return <div className="flex flex-wrap items-center justify-between gap-3 rounded-3xl border border-line bg-surface-raised/30 px-5 py-3.5 shadow-card">{children}</div>;
}

/**
 * A side column that follows the page without a scroll of its own. When it fits the screen it stays below the pinned
 * toolbar; when it is taller, it scrolls with the page until its last row shows and stays there, and scrolls back up the
 * same way. From `from` up; below that it is an ordinary block.
 */
export function FollowColumn({ children, className, from = 'lg', ...rest }: { from?: 'lg' | 'xl' } & React.HTMLAttributes<HTMLDivElement>) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const gap = 16;
    let lastY = window.scrollY;
    let top = Number.POSITIVE_INFINITY;
    const place = () => {
      const pinned = parseFloat(getComputedStyle(el).scrollMarginTop) || gap;
      const lowest = Math.min(pinned, window.innerHeight - el.offsetHeight - gap);
      const y = window.scrollY;
      // Down: move towards the bottom edge; up: back towards the top edge, by as much as the page moved.
      top = Math.max(lowest, Math.min(pinned, top - (y - lastY)));
      lastY = y;
      el.style.setProperty('--follow-top', `${top}px`);
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(el);
    window.addEventListener('scroll', place, { passive: true });
    window.addEventListener('resize', place);
    return () => {
      observer.disconnect();
      window.removeEventListener('scroll', place);
      window.removeEventListener('resize', place);
    };
  }, []);
  return (
    <div
      ref={ref}
      {...rest}
      className={cn(
        // scroll-margin carries the pinned offset (a calc) so the script can read it in pixels.
        'min-w-0 self-start scroll-mt-[var(--ws-sticky-top,1rem)]',
        from === 'lg' ? 'lg:sticky lg:top-[var(--follow-top,var(--ws-sticky-top,0px))]' : 'xl:sticky xl:top-[var(--follow-top,var(--ws-sticky-top,0px))]',
        className,
      )}
    >
      {children}
    </div>
  );
}

/** Title block inside the toolbar. */
export function WorkspaceTitle({ icon: Icon, title, as: Tag = 'h2' }: { icon?: LucideIcon; title: string; as?: 'h2' | 'h3' }) {
  return (
    // Where the page already shows the step's title above (data-studio-page), this stays for screen readers only.
    <div className="flex items-center gap-3 [[data-studio-page]_&]:sr-only">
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
  step,
  ...rest
}: {
  /** The place a "fix this" link opens (lib/nav/fixTarget.ts). */
  'data-fix-id'?: string;
  title?: string;
  icon?: LucideIcon;
  /** Its place in the step's order, in front of the title; a check once that part is done. */
  step?: { n: number; done: boolean };
  aside?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  bodyClassName?: string;
  flush?: boolean;
}) {
  return (
    <section data-fix-id={rest['data-fix-id']} className={cn('overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card scroll-mt-[var(--ws-sticky-top,1rem)]', className)}>
      {title && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-5 py-3.5">
          <h3 className="flex min-w-0 items-center gap-2 text-small font-semibold text-ink [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-brand-strong">
            {step ? (
              <span
                aria-hidden
                className={cn(
                  'flex size-6 shrink-0 items-center justify-center rounded-full text-[12px] font-semibold tabular-nums transition-colors duration-300 [&_svg]:!size-3.5',
                  step.done ? 'bg-status-completed/15 [&_svg]:!text-status-completed' : 'bg-brand/20 text-brand-strong',
                )}
              >
                {step.done ? <Check strokeWidth={3} /> : step.n}
              </span>
            ) : (
              Icon && <Icon aria-hidden />
            )}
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
  /** `disabled` with `hint`: not yet, and why (its tooltip). */
  items: { id: T; label: string; count?: number | string; /** Nothing left to do there. */ done?: boolean; disabled?: boolean; hint?: string }[];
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
            disabled={item.disabled}
            title={item.hint}
            onClick={() => onChange(item.id)}
            className={cn(
              'disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent h-8 rounded-full px-3.5 text-small font-medium outline-none transition-[background-color,color,box-shadow] duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/60',
              active ? 'bg-brand text-white shadow-[0_6px_16px_-8px_rgb(var(--m-brand)/0.95)]' : 'text-ink-muted hover:bg-white/[0.06] hover:text-ink',
            )}
          >
            {item.disabled && item.hint && <Lock aria-hidden className="-ml-0.5 mr-1.5 inline size-3.5 align-[-0.15em]" />}
            {item.label}
            {item.done && <Check aria-hidden strokeWidth={3} className={cn('ml-1.5 inline size-3.5 align-[-0.15em]', active ? 'text-white' : 'text-status-completed')} />}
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

/** Results of the checks: open while there is something to act on, folded to one line when there is only something to read. */
export function ReviewPanel({ quiet, title, icon, aside, children }: { quiet: boolean; title: string; icon?: LucideIcon; aside?: React.ReactNode; children: React.ReactNode }) {
  const [picked, setPicked] = useState<boolean | null>(null);
  return (
    <Disclosure title={title} icon={icon} aside={aside} open={picked ?? !quiet} onOpenChange={setPicked} bodyClassName="p-5">
      {children}
    </Disclosure>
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
        variant === 'panel' ? 'overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card' : 'rounded-2xl border border-line bg-white/[0.02]',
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

/** A titled group of fields inside a form: a small heading with a hairline, then the fields. */
export function FieldGroup({
  title,
  description,
  children,
  className,
}: {
  title: string;
  description?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn('space-y-4', className)}>
      <div className="space-y-1">
        <div className="flex items-center gap-3">
          <h5 className="shrink-0 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle">{title}</h5>
          <span aria-hidden className="h-px flex-1 bg-line" />
        </div>
        {description && <p className="text-[12px] leading-snug text-ink-subtle">{description}</p>}
      </div>
      {children}
    </div>
  );
}

/**
 * The save row of one form. It sits at the end of its form and floats at the bottom of the
 * screen while the form is in view, so the buttons that act on these fields are always in reach
 * and clearly belong to them. `status` explains the state on the left ("Unsaved changes").
 * On phones it clears the pinned stage navigation (`--studio-bottom-inset`).
 */
export function FormActions({ children, status, className }: { children: React.ReactNode; status?: React.ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        'sticky bottom-[calc(0.75rem+var(--studio-bottom-inset,0px))] z-20 mt-2 flex flex-wrap items-center justify-end gap-2 rounded-2xl border border-brand-strong/25 px-4 py-3',
        '[background:linear-gradient(180deg,rgb(var(--m-brand)/0.10),transparent_70%),rgb(var(--m-surface-overlay)/0.97)] backdrop-blur-xl',
        'shadow-[0_18px_40px_-12px_rgb(0_0_0/0.85),0_0_0_1px_rgb(0_0_0/0.35)]',
        className,
      )}
    >
      {status && <div className="mr-auto flex min-w-0 items-center gap-2 text-small text-ink-muted">{status}</div>}
      {children}
    </div>
  );
}

/** "Unsaved changes" with a pulsing amber dot, for `FormActions` status. */
export function UnsavedNote({ children }: { children: React.ReactNode }) {
  return (
    <>
      <span aria-hidden className="size-2 shrink-0 animate-pulse rounded-full bg-status-draft motion-reduce:animate-none" />
      <span className="truncate">{children}</span>
    </>
  );
}
