'use client';

import { AlertTriangle, Info, X } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion, type PanInfo } from 'motion/react';
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useOptionalLanguage } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { cn } from '@/ui';

export type ToastVariant = 'default' | 'destructive' | 'success';

export type ToastRecord = {
  id: string;
  variant: ToastVariant;
  title?: string;
  description?: string;
  /** ms before it closes by itself; 0 / undefined = stays until dismissed. */
  duration?: number;
  action?: ReactNode;
  altText?: string;
  /** How many identical toasts were folded into this one. */
  count: number;
  /** Changes each time an identical toast arrives (restarts its timer). */
  bump: number;
};

/** How far each card behind the front one peeks out, collapsed. */
const PEEK = 12;
const GAP = 10;
/** Cards drawn while collapsed (the rest wait behind, invisible). */
const COLLAPSED_VISIBLE = 3;
/** Cards listed while expanded; older ones wait in a queue ("+N more"). */
const MAX_EXPANDED = 5;
const FALLBACK_HEIGHT = 76;

const KEYFRAMES = '@keyframes m-toast-progress{from{transform:scaleX(1)}to{transform:scaleX(0)}}';

const VARIANT = {
  success: {
    kindKey: 'toast_kind_success',
    rgb: 'var(--m-status-completed)',
    label: 'text-status-completed',
    border: 'border-status-completed/25',
    orb: 'bg-[linear-gradient(140deg,rgb(74_222_128),rgb(var(--m-status-completed))_45%,rgb(5_150_105))] shadow-[0_8px_22px_-6px_rgb(var(--m-status-completed)/0.85)]',
    bar: 'bg-status-completed',
  },
  destructive: {
    kindKey: 'toast_kind_error',
    rgb: 'var(--m-status-failed)',
    label: 'text-status-failed',
    border: 'border-status-failed/30',
    orb: 'bg-[linear-gradient(140deg,rgb(252_129_129),rgb(var(--m-status-failed))_45%,rgb(185_28_28))] shadow-[0_8px_22px_-6px_rgb(var(--m-status-failed)/0.85)]',
    bar: 'bg-status-failed',
  },
  default: {
    kindKey: 'toast_kind_info',
    rgb: 'var(--m-brand)',
    label: 'text-brand-strong',
    border: 'border-brand-strong/25',
    orb: 'bg-brand-gradient shadow-[0_8px_22px_-6px_rgb(var(--m-brand)/0.85)]',
    bar: 'bg-brand-strong',
  },
} as const satisfies Record<ToastVariant, { kindKey: TranslationKey; rgb: string; label: string; border: string; orb: string; bar: string }>;

/**
 * App-wide notifications as a stack: the newest card in front, two older ones peeking
 * behind it. Hovering (or focusing) fans the stack out into a list and pauses every
 * timer; cards beyond five wait in a queue shown as "+N more" with Clear all. Identical
 * toasts fold into one card with a repeat count. Success, failure and notices differ
 * in colour, icon motion, kind label and how they are announced (status vs alert).
 * Cards can be swiped sideways to dismiss.
 */
export function ToastStack({
  toasts,
  onDismiss,
  onClear,
}: {
  toasts: ToastRecord[];
  onDismiss: (id: string) => void;
  onClear: () => void;
}) {
  const language = useOptionalLanguage()?.language ?? 'ko';
  const t = (key: TranslationKey) => translate(key, language);
  const [hovered, setHovered] = useState(false);
  const [heights, setHeights] = useState<Record<string, number>>({});
  // Newest first.
  const ordered = useMemo(() => [...toasts].reverse(), [toasts]);
  const expanded = hovered && ordered.length > 1;
  const mounted = ordered.slice(0, MAX_EXPANDED);
  const queued = Math.max(ordered.length - MAX_EXPANDED, 0);

  // Leaving the stack empty (last one dismissed while hovered) resets the hover state.
  useEffect(() => {
    if (ordered.length === 0) setHovered(false);
  }, [ordered.length]);

  const frontHeight = heights[mounted[0]?.id] ?? FALLBACK_HEIGHT;
  let offset = 0;
  const layout = mounted.map((toast, index) => {
    const height = heights[toast.id] ?? FALLBACK_HEIGHT;
    const expandedY = offset;
    offset += height + GAP;
    const behind = Math.min(index, COLLAPSED_VISIBLE - 1);
    return expanded
      ? { y: expandedY, scale: 1, opacity: 1, height: height, front: true }
      : {
          y: behind * PEEK,
          scale: 1 - behind * 0.05,
          opacity: index < COLLAPSED_VISIBLE ? 1 - index * 0.2 : 0,
          // Cards behind take the front card's height so only their edge shows.
          height: index === 0 ? height : frontHeight,
          front: index === 0,
        };
  });
  const listHeight =
    mounted.length === 0
      ? 0
      : expanded
        ? offset - GAP + (queued > 0 ? 46 : 0)
        : frontHeight + PEEK * (Math.min(mounted.length, COLLAPSED_VISIBLE) - 1);

  return (
    <section
      aria-label={t('toast_region')}
      className="pointer-events-none fixed inset-x-3 top-3 z-[999] font-ui sm:inset-x-auto sm:right-5 sm:top-[76px] sm:w-[380px]"
    >
      <style>{KEYFRAMES}</style>
      <motion.ol
        animate={{ height: listHeight }}
        transition={{ type: 'spring', stiffness: 380, damping: 34 }}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        onFocus={() => setHovered(true)}
        onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setHovered(false);
        }}
        // Touch: a tap on a collapsed stack fans it out.
        onPointerDown={(e) => {
          if (e.pointerType !== 'mouse' && !hovered && ordered.length > 1) setHovered(true);
        }}
        className={cn('relative', mounted.length > 0 && 'pointer-events-auto')}
      >
        <AnimatePresence initial={false}>
          {mounted.map((toast, index) => (
            <ToastCard
              key={toast.id}
              toast={toast}
              index={index}
              target={layout[index]}
              expanded={expanded}
              paused={hovered}
              t={t}
              onHeight={(id, height) => setHeights((prev) => (prev[id] === height ? prev : { ...prev, [id]: height }))}
              onDismiss={onDismiss}
            />
          ))}
        </AnimatePresence>

        <AnimatePresence>
          {expanded && queued > 0 && (
            <motion.li
              key="queue"
              initial={{ opacity: 0, y: offset - 8 }}
              animate={{ opacity: 1, y: offset }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.2 }}
              className="absolute inset-x-0 top-0 flex h-9 items-center justify-between rounded-full border border-line bg-surface-overlay/90 px-4 text-small text-ink-muted shadow-overlay backdrop-blur-xl"
            >
              <span className="tabular-nums">{interpolate(t('toast_more'), { count: queued })}</span>
              <button
                type="button"
                onClick={onClear}
                className="rounded-full px-2 py-0.5 font-semibold text-ink outline-none transition-colors hover:bg-white/[0.08] focus-visible:ring-2 focus-visible:ring-brand-strong/70"
              >
                {t('toast_clear_all')}
              </button>
            </motion.li>
          )}
        </AnimatePresence>
      </motion.ol>
    </section>
  );
}

function ToastCard({
  toast,
  index,
  target,
  expanded,
  paused,
  t,
  onHeight,
  onDismiss,
}: {
  toast: ToastRecord;
  index: number;
  target: { y: number; scale: number; opacity: number; height: number; front: boolean };
  expanded: boolean;
  paused: boolean;
  t: (key: TranslationKey) => string;
  onHeight: (id: string, height: number) => void;
  onDismiss: (id: string) => void;
}) {
  const reduce = useReducedMotion();
  const style = VARIANT[toast.variant] ?? VARIANT.default;
  const failed = toast.variant === 'destructive';
  const content = useRef<HTMLDivElement>(null);

  // Natural height of the card, for the expanded list and the collapsed stack.
  useLayoutEffect(() => {
    const el = content.current;
    if (!el) return;
    // +2: the card's 1px border above and below the content.
    const report = () => onHeight(toast.id, el.offsetHeight + 2);
    report();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(report);
    observer.observe(el);
    return () => observer.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [toast.id]);

  // Auto-dismiss that pauses while the stack is hovered and restarts on a repeat.
  const remaining = useRef(toast.duration ?? 0);
  const startedAt = useRef(0);
  useEffect(() => {
    remaining.current = toast.duration ?? 0;
  }, [toast.bump, toast.duration]);
  useEffect(() => {
    if (!toast.duration || paused) return;
    startedAt.current = Date.now();
    const timer = window.setTimeout(() => onDismiss(toast.id), Math.max(remaining.current, 0));
    return () => {
      window.clearTimeout(timer);
      remaining.current -= Date.now() - startedAt.current;
    };
  }, [paused, toast.bump, toast.duration, toast.id, onDismiss]);

  const onDragEnd = (_: unknown, info: PanInfo) => {
    if (Math.abs(info.offset.x) > 90 || Math.abs(info.velocity.x) > 600) onDismiss(toast.id);
  };

  return (
    <motion.li
      role={failed ? 'alert' : 'status'}
      aria-live={failed ? 'assertive' : 'polite'}
      aria-atomic
      initial={reduce ? { opacity: 0 } : { opacity: 0, y: -28, scale: 0.9, filter: 'blur(6px)' }}
      animate={{ opacity: target.opacity, y: target.y, scale: target.scale, height: target.height, filter: 'blur(0px)' }}
      exit={reduce ? { opacity: 0 } : { opacity: 0, scale: 0.94, x: 40, filter: 'blur(4px)', transition: { duration: 0.22, ease: [0.4, 0, 1, 1] } }}
      transition={{ type: 'spring', stiffness: 420, damping: 34, mass: 0.8 }}
      drag={reduce ? false : 'x'}
      dragConstraints={{ left: 0, right: 0 }}
      dragElastic={0.55}
      onDragEnd={onDragEnd}
      style={{ zIndex: 100 - index, transformOrigin: 'bottom center' }}
      className={cn('absolute inset-x-0 top-0 cursor-grab touch-pan-y select-none active:cursor-grabbing', index >= COLLAPSED_VISIBLE && !expanded && 'pointer-events-none')}
    >
      <div
        className={cn(
          'group/toast relative h-full overflow-hidden rounded-2xl border bg-surface-overlay/90 text-ink backdrop-blur-xl',
          'shadow-[0_24px_60px_-20px_rgb(0_0_0/0.9),inset_0_1px_0_rgb(255_255_255/0.06)]',
          style.border,
        )}
      >
        {/* Variant light from the left edge */}
        <span
          aria-hidden
          className="pointer-events-none absolute inset-0"
          style={{ backgroundImage: `radial-gradient(90% 140% at 0% 0%, rgb(${style.rgb} / 0.18), transparent 55%)` }}
        />
        <span aria-hidden className="absolute inset-y-3 left-0 w-[3px] rounded-r-full" style={{ backgroundColor: `rgb(${style.rgb})`, boxShadow: `0 0 14px rgb(${style.rgb} / 0.9)` }} />

        <motion.div
          ref={content}
          animate={{ opacity: target.front ? 1 : 0 }}
          transition={{ duration: 0.18 }}
          className="relative flex items-start gap-3 py-3.5 pl-4 pr-11"
        >
          <ToastOrb variant={toast.variant} className={style.orb} reduce={Boolean(reduce)} />
          <div className="min-w-0 flex-1 pt-0.5">
            <p className="flex items-center gap-2">
              <span className={cn('font-label text-[10px] uppercase tracking-[0.18em]', style.label)}>{t(style.kindKey)}</span>
              {toast.count > 1 && (
                <span
                  aria-label={interpolate(t('toast_repeat'), { count: toast.count })}
                  className="rounded-full bg-white/[0.08] px-1.5 text-[10px] font-semibold tabular-nums text-ink-muted"
                >
                  ×{toast.count}
                </span>
              )}
            </p>
            {toast.title && <p className="mt-0.5 text-body font-semibold leading-snug text-ink">{toast.title}</p>}
            {toast.description && <p className="mt-0.5 line-clamp-3 text-small leading-snug text-ink-muted">{toast.description}</p>}
            {toast.action != null && toast.altText && (
              <button
                type="button"
                onClick={() => onDismiss(toast.id)}
                className="mt-2.5 inline-flex h-8 items-center rounded-full border border-line-strong bg-white/[0.04] px-3.5 text-small font-semibold text-ink outline-none transition-colors hover:bg-white/[0.09] focus-visible:ring-2 focus-visible:ring-brand-strong/70"
              >
                {toast.altText}
              </button>
            )}
          </div>
        </motion.div>

        <button
          type="button"
          aria-label={t('toast_close')}
          onClick={() => onDismiss(toast.id)}
          className="absolute right-2.5 top-2.5 flex size-7 items-center justify-center rounded-full text-ink-subtle opacity-60 outline-none transition-[opacity,background-color,color] hover:bg-white/[0.08] hover:text-ink hover:opacity-100 focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-brand-strong/70 group-hover/toast:opacity-100"
        >
          <X className="size-3.5" aria-hidden />
        </button>

        {/* Time left, paused together with the timer */}
        {toast.duration ? (
          <span aria-hidden className="absolute inset-x-0 bottom-0 h-[2px] bg-white/[0.06]">
            <span
              key={toast.bump}
              className={cn('block h-full origin-left opacity-80', style.bar)}
              style={{
                animationName: 'm-toast-progress',
                animationDuration: `${toast.duration}ms`,
                animationTimingFunction: 'linear',
                animationFillMode: 'forwards',
                animationPlayState: paused ? 'paused' : 'running',
              }}
            />
          </span>
        ) : null}
      </div>
    </motion.li>
  );
}

/** The round mark: a check that draws itself, a warning that shakes once, or an info dot. */
function ToastOrb({ variant, className, reduce }: { variant: ToastVariant; className: string; reduce: boolean }) {
  return (
    <motion.span
      aria-hidden
      initial={reduce ? false : variant === 'destructive' ? { x: 0 } : { scale: 0.6 }}
      animate={variant === 'destructive' ? { x: reduce ? 0 : [0, -3, 3, -2, 2, 0] } : { scale: 1 }}
      transition={variant === 'destructive' ? { duration: 0.45, delay: 0.12 } : { type: 'spring', stiffness: 500, damping: 18, delay: 0.05 }}
      className={cn('relative flex size-9 shrink-0 items-center justify-center rounded-full text-white ring-1 ring-white/20', className)}
    >
      {variant === 'success' ? (
        <svg viewBox="0 0 24 24" className="size-[18px]" fill="none" stroke="currentColor" strokeWidth={3} strokeLinecap="round" strokeLinejoin="round">
          <motion.path d="M5 12.5l4.5 4.5L19 7.5" initial={reduce ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.4, delay: 0.15, ease: 'easeOut' }} />
        </svg>
      ) : variant === 'destructive' ? (
        <AlertTriangle className="size-[18px]" strokeWidth={2.5} />
      ) : (
        <Info className="size-[18px]" strokeWidth={2.5} />
      )}
    </motion.span>
  );
}
