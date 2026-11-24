'use client';

import * as DialogPrimitive from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import {
  AnimatePresence,
  animate,
  motion,
  useDragControls,
  useMotionValue,
  usePresence,
  useReducedMotion,
  useTransform,
  type HTMLMotionProps,
  type PanInfo,
  type Transition,
} from 'motion/react';
import {
  createContext,
  forwardRef,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ComponentPropsWithoutRef,
  type ElementRef,
} from 'react';
import { cn } from '../lib/cn';
import { DURATION, EASE_IN_OUT, EASE_OUT_EXPO, SPRING_EXPAND } from '../motion/presets';

/**
 * Radix dialog (focus trap, Escape, outside click, aria) in two presentations:
 *
 * - ≥768px — a centred modal that grows out of whatever opened it (the button
 *   or card just pressed) and shrinks back into it on close. With no source
 *   (opened by code, e.g. on page load) it rises and settles instead.
 * - <768px — a bottom sheet with a grab handle: drag it down (or flick) to
 *   dismiss; the backdrop lightens as it goes.
 *
 * Every dialog in the new UI gets this from `DialogContent`; nothing to wire.
 * Mark a larger element with `data-dialog-origin` to grow from it instead of
 * the exact control that was pressed (e.g. a whole card around its button).
 *
 * Card → dialog (App Store style): give `DialogContent` a `layoutId` and the
 * source card a `motion` element with the same `layoutId`. The card itself
 * then expands into the dialog and collapses back into it on close; pieces
 * that exist on both sides (icon, title) can share their own `layoutId`s
 * (check `useDialogShared()` inside the dialog), and the rest of the content
 * goes in `DialogReveal` so it fades in once the card has grown.
 */

type DialogState = { open: boolean; close: () => void };
const DialogStateContext = createContext<DialogState>({ open: false, close: () => {} });

export function Dialog({ open: openProp, defaultOpen, onOpenChange, ...props }: DialogPrimitive.DialogProps) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen ?? false);
  const controlled = openProp !== undefined;
  const open = controlled ? openProp : uncontrolledOpen;
  const setOpen = useCallback(
    (next: boolean) => {
      if (!controlled) setUncontrolledOpen(next);
      onOpenChange?.(next);
    },
    [controlled, onOpenChange],
  );
  useEffect(() => trackPresses(), []);
  const state = useMemo(() => ({ open, close: () => setOpen(false) }), [open, setOpen]);

  return (
    <DialogStateContext.Provider value={state}>
      <DialogPrimitive.Root open={open} onOpenChange={setOpen} {...props} />
    </DialogStateContext.Provider>
  );
}

export const DialogTrigger = DialogPrimitive.Trigger;
export const DialogClose = DialogPrimitive.Close;

type DialogContentProps = ComponentPropsWithoutRef<typeof DialogPrimitive.Content> & {
  /** Accessible label for the ✕ button, already translated. Omit to hide the button. */
  closeLabel?: string;
  /** Modal width. The sheet is always full width. */
  size?: 'sm' | 'md' | 'lg';
};

/**
 * Spread on the dialog side of a shared element: the card is hidden as soon as
 * the dialog takes over instead of crossfading with it. (`layoutCrossfade` is
 * read by Motion at runtime but not yet in Motion 12.7's prop types.)
 */
export const noLayoutCrossfade = { layoutCrossfade: false } as unknown as Record<string, never>;

/** True while the open dialog is expanding from / collapsing into a shared card. */
const SharedContext = createContext(false);
export const useDialogShared = () => useContext(SharedContext);

export const DialogContent = forwardRef<
  ElementRef<typeof DialogPrimitive.Content>,
  DialogContentProps & {
    /** Shared-element source: a `motion` card elsewhere with this same `layoutId` (modal only). */
    layoutId?: string;
  }
>(function DialogContent({ layoutId, ...props }, ref) {
  const { open } = useContext(DialogStateContext);
  const sheet = useSheetLayout();
  const reduced = useReducedMotion();
  const shared = Boolean(layoutId) && !sheet && !reduced;
  return (
    <SharedContext.Provider value={shared}>
      <AnimatePresence>
        {open && (
          <DialogPrimitive.Portal forceMount>
            {sheet ? (
              <SheetPanel ref={ref} {...props} />
            ) : shared ? (
              <SharedPanel ref={ref} layoutId={layoutId!} {...props} />
            ) : (
              <ModalPanel ref={ref} {...props} />
            )}
          </DialogPrimitive.Portal>
        )}
      </AnimatePresence>
    </SharedContext.Provider>
  );
});

/**
 * Dialog content that is not shared with the source card: in a shared dialog
 * it keeps its true size while the card grows around it (scale-corrected),
 * waits a beat (0.14s) and fades in once the card has mostly opened, and
 * fades out quickly before the card collapses. Elsewhere it is a plain wrapper.
 */
export const DialogReveal = forwardRef<HTMLDivElement, HTMLMotionProps<'div'>>(function DialogReveal(props, ref) {
  const shared = useContext(SharedContext);
  if (!shared) return <motion.div ref={ref} {...props} />;
  return (
    <motion.div
      ref={ref}
      layout
      initial={{ opacity: 0 }}
      animate={{ opacity: 1, transition: { delay: 0.14, duration: DURATION.base, ease: EASE_OUT_EXPO } }}
      exit={{ opacity: 0, transition: { duration: 0.1 } }}
      {...props}
    />
  );
});

export const DialogTitle = forwardRef<
  ElementRef<typeof DialogPrimitive.Title>,
  ComponentPropsWithoutRef<typeof DialogPrimitive.Title>
>(function DialogTitle({ className, ...props }, ref) {
  return <DialogPrimitive.Title ref={ref} className={cn('pr-10 font-display text-display-md font-medium text-ink', className)} {...props} />;
});

export const DialogDescription = forwardRef<
  ElementRef<typeof DialogPrimitive.Description>,
  ComponentPropsWithoutRef<typeof DialogPrimitive.Description>
>(function DialogDescription({ className, ...props }, ref) {
  return <DialogPrimitive.Description ref={ref} className={cn('mt-2 text-body text-ink-muted', className)} {...props} />;
});

/* ───────────────────────────── Modal (≥768px) ───────────────────────────── */

const WIDTHS = { sm: 'max-w-md', md: 'max-w-lg', lg: 'max-w-3xl' } as const;
/** rounded-3xl */
const RADIUS = 24;
const OPEN_SPRING: Transition = { type: 'spring', visualDuration: 0.55, bounce: 0.12 };
const CLOSE_SPRING: Transition = { type: 'spring', visualDuration: 0.4, bounce: 0 };

/**
 * Where the panel is at progress 0. `source`: centred on the source, scaled so
 * it covers it, clipped to the source's exact box and corners. `rise`: just
 * below its place, slightly smaller.
 */
type Morph =
  | { kind: 'source'; dx: number; dy: number; scale: number; insetX: number; insetY: number; radius: number }
  | { kind: 'rise'; dy: number; scale: number };

const STILL: Morph = { kind: 'rise', dy: 0, scale: 1 };
const RISE_IN: Morph = { kind: 'rise', dy: 28, scale: 0.97 };
const RISE_OUT: Morph = { kind: 'rise', dy: 12, scale: 0.98 };

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

type Box = { left: number; top: number; width: number; height: number };

/**
 * The panel's starting point for a source: centred on it, scaled just enough
 * to cover it, and clipped (in the panel's own, unscaled units) to the
 * source's box and corner radius.
 */
export function sourceMorph(source: { rect: Box; radius: number }, panel: { cx: number; cy: number; width: number; height: number }): Morph {
  const { rect } = source;
  const scale = Math.min(1.5, Math.max(rect.width / panel.width, rect.height / panel.height, 0.04));
  return {
    kind: 'source',
    dx: rect.left + rect.width / 2 - panel.cx,
    dy: rect.top + rect.height / 2 - panel.cy,
    scale,
    insetX: Math.max(0, (panel.width - rect.width / scale) / 2),
    insetY: Math.max(0, (panel.height - rect.height / scale) / 2),
    radius: source.radius,
  };
}

const ModalPanel = forwardRef<ElementRef<typeof DialogPrimitive.Content>, DialogContentProps>(function ModalPanel(
  { className, children, closeLabel, size = 'md', ...props },
  ref,
) {
  const reduced = useReducedMotion();
  const [isPresent, safeToRemove] = usePresence();
  const shellRef = useRef<HTMLDivElement>(null);
  const veilRef = useRef<HTMLDivElement>(null);
  const sourceRef = useRef<HTMLElement | null>(null);
  const morph = useRef<Morph>(STILL);

  // One progress value (0 = at the source, 1 = open) drives the whole shape.
  const progress = useMotionValue(0);
  const scaleAt = (p: number) => {
    const m = morph.current;
    return m.scale + (1 - m.scale) * p;
  };
  const x = useTransform(progress, (p) => (morph.current.kind === 'source' ? (1 - p) * morph.current.dx : 0));
  const y = useTransform(progress, (p) => (1 - p) * morph.current.dy);
  const scale = useTransform(progress, scaleAt);
  const clipPath = useTransform(progress, (p) => {
    const m = morph.current;
    if (m.kind !== 'source' || p >= 1) return 'none';
    const k = 1 - Math.max(0, p);
    const radius = (m.radius + (RADIUS - m.radius) * clamp01(p)) / scaleAt(p);
    return `inset(${m.insetY * k}px ${m.insetX * k}px round ${radius}px)`;
  });
  const opacity = useTransform(progress, (p) => (morph.current.kind === 'source' ? clamp01(p / 0.12) : clamp01(p)));
  // A plain surface over the content while it is still source-sized, so the
  // panel reads as the source turning into a card before the content fades in.
  const veil = useTransform(progress, (p) => (morph.current.kind === 'source' ? 1 - clamp01((p - 0.3) / 0.4) : 0));

  /** Layout box of the panel, ignoring the transform currently applied. */
  const panelBox = () => {
    const shell = shellRef.current!;
    const rect = shell.getBoundingClientRect();
    return {
      cx: rect.left + rect.width / 2 - x.get(),
      cy: rect.top + rect.height / 2 - y.get(),
      width: shell.offsetWidth,
      height: shell.offsetHeight,
    };
  };

  const fromSource = (): Morph | null => {
    const source = measureSource(sourceRef.current);
    if (!source || !shellRef.current) return null;
    return sourceMorph(source, panelBox());
  };

  /**
   * Keep the veil over the visible part of the panel, even when it is scrolled.
   * Its height is 100% of the panel (never a fixed number), so it can never
   * outgrow the panel and add scroll when the content later gets shorter.
   */
  const placeVeil = () => {
    const shell = shellRef.current;
    const veilEl = veilRef.current;
    if (!shell || !veilEl) return;
    veilEl.style.top = `${shell.scrollTop}px`;
  };

  // Open: measure (the panel is untransformed and invisible on this frame), then grow.
  useLayoutEffect(() => {
    if (reduced) {
      morph.current = STILL;
      const controls = animate(progress, 1, { duration: DURATION.base, ease: EASE_OUT_EXPO });
      return () => controls.stop();
    }
    // Kept in a ref: effects can run twice on mount (React strict mode) and the press is taken once.
    if (!sourceRef.current) sourceRef.current = takeSource();
    morph.current = fromSource() ?? RISE_IN;
    placeVeil();
    const controls = animate(
      progress,
      1,
      morph.current.kind === 'source' ? OPEN_SPRING : { duration: DURATION.slow, ease: EASE_OUT_EXPO },
    );
    return () => controls.stop();
    // Mount only: the source is the press that opened this dialog.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Close: shrink back into the source if it is still on screen, else drop away.
  useEffect(() => {
    if (isPresent) return;
    if (reduced) morph.current = STILL;
    else morph.current = fromSource() ?? RISE_OUT;
    placeVeil();
    const transition: Transition = morph.current.kind === 'source' ? CLOSE_SPRING : { duration: DURATION.fast, ease: EASE_IN_OUT };
    const controls = animate(progress, 0, transition);
    controls.then(() => safeToRemove?.());
    return () => controls.stop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPresent]);

  return (
    <>
      <DialogPrimitive.Overlay asChild forceMount>
        <motion.div
          className="fixed inset-0 z-50 bg-canvas/75 backdrop-blur-md"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1, transition: { duration: DURATION.base, ease: EASE_OUT_EXPO } }}
          exit={{ opacity: 0, transition: { duration: DURATION.base, ease: EASE_IN_OUT } }}
        />
      </DialogPrimitive.Overlay>
      <DialogPrimitive.Content ref={ref} asChild forceMount {...props}>
        <motion.div
          ref={shellRef}
          // Centered with inset-0 + m-auto (not translate) so Motion owns the transform.
          className={cn(
            'm-scroll fixed inset-0 z-50 m-auto h-fit max-h-[calc(100dvh-2rem)] w-[calc(100vw-2rem)] overflow-y-auto overscroll-contain',
            'rounded-3xl border border-line-strong bg-surface-overlay p-6 text-ink shadow-overlay focus:outline-none sm:p-8',
            WIDTHS[size],
            className,
          )}
          style={{ x, y, scale, clipPath, opacity }}
        >
          {children}
          {closeLabel && <CloseButton label={closeLabel} className="absolute right-4 top-4" />}
          <motion.div ref={veilRef} aria-hidden className="pointer-events-none absolute inset-x-0 top-0 z-20 h-full bg-surface-overlay" style={{ opacity: veil }} />
        </motion.div>
      </DialogPrimitive.Content>
    </>
  );
});

/* ─────────────────────── Shared card → modal (≥768px) ─────────────────────── */

/**
 * The panel is the source card: Motion animates the shared `layoutId` from the
 * card's box to the dialog's and, as it exits, back again (the card's own
 * `transition.layout` sets the collapse). Borders stay crisp because the
 * radius is set through `style` (Motion corrects it while scaling).
 */
const SharedPanel = forwardRef<ElementRef<typeof DialogPrimitive.Content>, DialogContentProps & { layoutId: string }>(function SharedPanel(
  { className, children, closeLabel, size = 'md', layoutId, ...props },
  ref,
) {
  return (
    <>
      <DialogPrimitive.Overlay asChild forceMount>
        <motion.div
          className="fixed inset-0 z-50 bg-canvas/75 backdrop-blur-md"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1, transition: { duration: DURATION.base, ease: EASE_OUT_EXPO } }}
          exit={{ opacity: 0, transition: { duration: DURATION.base, ease: EASE_IN_OUT } }}
        />
      </DialogPrimitive.Overlay>
      {/* Fixed layout root: Motion then measures the panel in page coordinates,
          so it meets the card correctly even when the page is scrolled. */}
      <motion.div layoutRoot className="pointer-events-none fixed inset-0 z-50 flex items-center justify-center">
        <DialogPrimitive.Content ref={ref} asChild forceMount {...props}>
          <motion.div
            layoutId={layoutId}
            // Hide the card the moment the dialog takes over (no crossfade): the two
            // have different content and would show on top of each other.
            {...noLayoutCrossfade}
            layoutScroll
            className={cn(
              'm-scroll pointer-events-auto relative max-h-[calc(100dvh-2rem)] w-[calc(100vw-2rem)] overflow-y-auto overscroll-contain',
              'border border-line-strong bg-surface-overlay p-6 text-ink shadow-overlay focus:outline-none sm:p-8',
              WIDTHS[size],
              className,
            )}
            style={{ borderRadius: RADIUS }}
            transition={{ layout: SPRING_EXPAND }}
          >
            {children}
            {closeLabel && (
              <DialogReveal className="absolute right-4 top-4 z-10">
                <CloseButton label={closeLabel} />
              </DialogReveal>
            )}
          </motion.div>
        </DialogPrimitive.Content>
      </motion.div>
    </>
  );
});

/* ───────────────────────────── Sheet (<768px) ───────────────────────────── */

const SheetPanel = forwardRef<ElementRef<typeof DialogPrimitive.Content>, DialogContentProps>(function SheetPanel(
  // `size` only applies to the modal; keep it out of the DOM props.
  { className, children, closeLabel, size: _modalSize, ...props },
  ref,
) {
  const { close } = useContext(DialogStateContext);
  const dragControls = useDragControls();
  const shellRef = useRef<HTMLDivElement>(null);
  // Backdrop strength follows the drag.
  const dim = useMotionValue(1);

  const height = () => shellRef.current?.offsetHeight ?? 600;
  const onDrag = (_: unknown, info: PanInfo) => dim.set(1 - clamp01(info.offset.y / height()));
  const onDragEnd = (_: unknown, info: PanInfo) => {
    if (info.offset.y > Math.min(140, height() * 0.3) || info.velocity.y > 600) {
      close();
    } else {
      animate(dim, 1, { duration: DURATION.base, ease: EASE_OUT_EXPO });
    }
  };

  return (
    <>
      <DialogPrimitive.Overlay asChild forceMount>
        <motion.div
          className="fixed inset-0 z-50"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1, transition: { duration: DURATION.base, ease: EASE_OUT_EXPO } }}
          exit={{ opacity: 0, transition: { duration: DURATION.base, ease: EASE_IN_OUT } }}
        >
          <motion.div className="absolute inset-0 bg-canvas/80 backdrop-blur-sm" style={{ opacity: dim }} />
        </motion.div>
      </DialogPrimitive.Overlay>
      <DialogPrimitive.Content ref={ref} asChild forceMount {...props}>
        <motion.div
          ref={shellRef}
          className="fixed inset-x-0 bottom-0 z-50 flex max-h-[calc(100dvh-1.5rem)] flex-col rounded-t-[28px] border border-b-0 border-line-strong bg-surface-overlay text-ink shadow-overlay focus:outline-none"
          initial={{ y: '100%' }}
          animate={{ y: 0, transition: { type: 'spring', visualDuration: 0.5, bounce: 0.08 } }}
          exit={{ y: '100%', transition: { duration: DURATION.base, ease: EASE_IN_OUT } }}
          drag="y"
          dragControls={dragControls}
          dragListener={false}
          dragConstraints={{ top: 0, bottom: 0 }}
          dragElastic={{ top: 0.04, bottom: 1 }}
          onDrag={onDrag}
          onDragEnd={onDragEnd}
        >
          {/* Grab handle — the drag starts here so the content below can still scroll. */}
          <div
            aria-hidden
            className="flex h-7 shrink-0 cursor-grab touch-none items-end justify-center active:cursor-grabbing"
            onPointerDown={(e) => dragControls.start(e)}
          >
            <span className="h-1.5 w-10 rounded-full bg-white/25" />
          </div>
          <div className={cn('m-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 pb-[calc(1.5rem+env(safe-area-inset-bottom))] pt-3 sm:px-8', className)}>
            {children}
          </div>
          {closeLabel && <CloseButton label={closeLabel} className="absolute right-3 top-3" />}
        </motion.div>
      </DialogPrimitive.Content>
    </>
  );
});

function CloseButton({ label, className }: { label: string; className?: string }) {
  return (
    <DialogPrimitive.Close
      aria-label={label}
      className={cn(
        'z-10 flex size-9 items-center justify-center rounded-full text-ink-muted transition-colors duration-200 hover:bg-white/[0.06] hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70',
        className,
      )}
    >
      <X className="size-[18px]" aria-hidden />
    </DialogPrimitive.Close>
  );
}

/* ───────────────────────────── Helpers ───────────────────────────── */

const SHEET_QUERY = '(max-width: 767px)';

function subscribeSheet(onChange: () => void) {
  if (typeof window.matchMedia !== 'function') return () => {};
  const query = window.matchMedia(SHEET_QUERY);
  query.addEventListener('change', onChange);
  return () => query.removeEventListener('change', onChange);
}

/** True on phone-sized screens, where dialogs become bottom sheets. */
function useSheetLayout() {
  return useSyncExternalStore(
    subscribeSheet,
    () => typeof window.matchMedia === 'function' && window.matchMedia(SHEET_QUERY).matches,
    () => false,
  );
}

/** The control the visitor last pressed (pointer, Enter or Space). */
let lastPress: { target: Element; at: number } | null = null;
let tracking = false;

function trackPresses() {
  if (tracking || typeof window === 'undefined') return;
  tracking = true;
  const record = (event: Event) => {
    if (event.target instanceof Element) lastPress = { target: event.target, at: performance.now() };
  };
  window.addEventListener('pointerdown', record, true);
  window.addEventListener(
    'keydown',
    (event) => {
      if (event.key === 'Enter' || event.key === ' ') record(event);
    },
    true,
  );
}

/** A dialog opening this soon after a press grows out of what was pressed. */
const SOURCE_WINDOW_MS = 1500;

function takeSource(): HTMLElement | null {
  const press = lastPress;
  lastPress = null;
  if (!press || performance.now() - press.at > SOURCE_WINDOW_MS) return null;
  return (
    press.target.closest<HTMLElement>('[data-dialog-origin]') ??
    press.target.closest<HTMLElement>('button, a[href], [role="button"], [role="menuitem"], label, input, select')
  );
}

function measureSource(element: HTMLElement | null) {
  if (!element || !element.isConnected) return null;
  const rect = element.getBoundingClientRect();
  if (rect.width < 4 || rect.height < 4) return null;
  if (rect.bottom < 0 || rect.right < 0 || rect.top > window.innerHeight || rect.left > window.innerWidth) return null;
  const radius = parseFloat(getComputedStyle(element).borderTopLeftRadius) || 0;
  return { rect, radius: Math.min(radius, rect.width / 2, rect.height / 2) };
}
