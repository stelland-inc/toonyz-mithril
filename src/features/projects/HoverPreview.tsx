'use client';

import { ArrowUpRight, Copy, Play, Settings2, Trash2 } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { cn } from '@/ui';
import { useMediaQuery } from '@/features/app/hooks';
import { HoverContext, type HoverApi, type HoverTarget } from './hoverPreviewContext';
import { ProjectArtwork } from './ProjectItems';
import { MuteButton, formatDuration, playPreview, usePreviewMuted } from './media';
import { CATEGORY_UI, formatRelative, isCompleted, stageLabel, toDate } from './projectDisplay';

/**
 * Hovering a card for a moment lifts it into a larger preview, the way a streaming
 * catalogue does: the artwork grows out of the card, an action panel slides in under it,
 * and a finished project plays the first five seconds of its video. Mouse only — touch and
 * keyboard users get the same actions from the card itself (open, actions menu).
 */

const OPEN_DELAY_MS = 400;
// 0 still goes through a timeout: when the preview appears under the cursor, the card's
// mouseleave and the preview's mouseenter arrive in the same task, so the preview can
// cancel the close; leaving the preview itself closes it right away.
const CLOSE_DELAY_MS = 0;
/** How long after the last scroll event hovering stays off. */
const SCROLL_IDLE_MS = 180;
const PREVIEW_SECONDS = 5;
const SCALE = 1.25;
const MAX_WIDTH = 360;
const TOP_BAR = 72;

export function HoverPreviewProvider({ children }: { children: ReactNode }) {
  const canHover = useMediaQuery('(hover: hover) and (pointer: fine)');
  const [target, setHoverTarget] = useState<HoverTarget | null>(null);
  const openTimer = useRef<number>();
  const closeTimer = useRef<number>();

  const close = useCallback(() => {
    window.clearTimeout(openTimer.current);
    window.clearTimeout(closeTimer.current);
    setHoverTarget(null);
  }, []);

  const api = useMemo<HoverApi | null>(
    () =>
      canHover
        ? {
            enter(element, props, duration) {
              // Cards that slide under a still cursor while scrolling never open.
              if (scrolling.current) return;
              window.clearTimeout(closeTimer.current);
              window.clearTimeout(openTimer.current);
              openTimer.current = window.setTimeout(() => {
                if (!element.isConnected) return;
                const rect = element.getBoundingClientRect();
                // Not laid out (hidden, detached): nothing to grow from.
                if (rect.width < 1 || rect.height < 1) return;
                setHoverTarget({ rect, props, duration });
              }, OPEN_DELAY_MS);
            },
            leave() {
              window.clearTimeout(openTimer.current);
              closeTimer.current = window.setTimeout(() => setHoverTarget(null), CLOSE_DELAY_MS);
            },
          }
        : null,
    [canHover],
  );

  // Scrolling (the page or a row) turns hovering off: an open preview closes, a pending
  // one is dropped, and <html data-scrolling> lets the cards drop their hover look until
  // scrolling has been idle for a moment.
  const scrolling = useRef(false);
  useEffect(() => {
    let idle = 0;
    const root = document.documentElement;
    const onScroll = () => {
      if (!scrolling.current) {
        scrolling.current = true;
        root.dataset.scrolling = '';
        close();
      }
      window.clearTimeout(idle);
      idle = window.setTimeout(() => {
        scrolling.current = false;
        delete root.dataset.scrolling;
      }, SCROLL_IDLE_MS);
    };
    window.addEventListener('scroll', onScroll, { passive: true, capture: true });
    return () => {
      window.removeEventListener('scroll', onScroll, { capture: true });
      window.clearTimeout(idle);
      delete root.dataset.scrolling;
    };
  }, [close]);

  // The preview is placed where the card was: a resize or Escape closes it.
  useEffect(() => {
    if (!target) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && close();
    window.addEventListener('resize', close);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('resize', close);
      window.removeEventListener('keydown', onKey);
    };
  }, [target, close]);

  useEffect(() => () => close(), [close]);

  const keep = useCallback(() => window.clearTimeout(closeTimer.current), []);
  const leave = useCallback(() => {
    closeTimer.current = window.setTimeout(() => setHoverTarget(null), CLOSE_DELAY_MS);
  }, []);

  return (
    <HoverContext.Provider value={api}>
      {children}
      {typeof document !== 'undefined' &&
        createPortal(
          <AnimatePresence>
            {target && <PreviewCard key={target.props.project.id} target={target} onKeep={keep} onLeave={leave} onClose={close} />}
          </AnimatePresence>,
          document.body,
        )}
    </HoverContext.Provider>
  );
}

function PreviewCard({ target, onKeep, onLeave, onClose }: { target: HoverTarget; onKeep: () => void; onLeave: () => void; onClose: () => void }) {
  const { rect, props } = target;
  const { project, category, t, language } = props;
  const reduce = useReducedMotion();
  const completed = isCompleted(project);
  const [duration, setDuration] = useState(target.duration);

  // Final box: centred on the card, clamped to the viewport, below the top bar.
  // At least a little larger than the card, at most MAX_WIDTH (unless the card is already wider).
  const width = Math.min(rect.width * SCALE, Math.max(MAX_WIDTH, rect.width * 1.1));
  const mediaHeight = (width * 9) / 16;
  const left = Math.min(Math.max(rect.left + rect.width / 2 - width / 2, 12), window.innerWidth - width - 12);
  const top = Math.max(rect.top + rect.height / 2 - mediaHeight / 2, TOP_BAR);
  // Grow out of the card: start scaled so the media covers the card exactly.
  const s = rect.width / width;
  const originX = (rect.left - left) / (1 - s);
  const originY = (rect.top - top) / (1 - s);

  const run = (action: () => void) => () => {
    onClose();
    action();
  };
  const edited = toDate(project.updatedAt);
  const ui = category ? CATEGORY_UI[category] : undefined;
  const TypeIcon = ui?.icon;
  const round =
    'flex size-8 shrink-0 items-center justify-center rounded-full border border-white/35 text-white outline-none transition-colors hover:border-white hover:bg-white/10 [&_svg]:size-4';

  return (
    <motion.div
      aria-hidden
      onMouseEnter={onKeep}
      onMouseLeave={onLeave}
      initial={reduce ? { opacity: 0 } : { scale: s, opacity: 1 }}
      animate={reduce ? { opacity: 1 } : { scale: 1, opacity: 1 }}
      exit={reduce ? { opacity: 0, transition: { duration: 0.06 } } : { scale: s, opacity: 0, transition: { duration: 0.09, ease: [0.4, 0, 1, 1] } }}
      transition={{ type: 'spring', visualDuration: 0.26, bounce: 0.08 }}
      style={{ left, top, width, transformOrigin: `${originX}px ${originY}px` }}
      className="fixed z-[80] overflow-hidden rounded-xl bg-surface-raised font-ui text-ink shadow-[0_40px_90px_-24px_rgb(0_0_0/0.95),0_0_0_1px_rgb(255_255_255/0.08)]"
    >
      <div className="relative aspect-video overflow-hidden">
        <ProjectArtwork project={project} category={category} sizes={`${Math.round(width)}px`} onDuration={setDuration} />
        {completed && project.finalVideoUrl && !reduce && <PreviewVideo src={project.finalVideoUrl} />}
        <div aria-hidden className="pointer-events-none absolute inset-0 bg-[linear-gradient(180deg,transparent_55%,rgb(var(--m-surface-raised)/0.85)_92%,rgb(var(--m-surface-raised))_100%)]" />
        <p className="absolute inset-x-3 bottom-2 line-clamp-1 pr-9 text-body font-semibold text-ink [text-shadow:0_1px_14px_rgb(0_0_0/0.7)]">{project.name}</p>
        {completed && project.finalVideoUrl && !reduce && (
          <MuteButton size="sm" tabIndex={-1} labels={{ mute: t('mithril_projects_mute'), unmute: t('mithril_projects_unmute') }} className="absolute bottom-2 right-2.5 size-7 [&_svg]:size-3.5" />
        )}
      </div>

      <motion.div
        initial={{ opacity: 0, y: -6 }}
        animate={{ opacity: 1, y: 0, transition: { delay: reduce ? 0 : 0.06, duration: 0.2 } }}
        exit={{ opacity: 0, transition: { duration: 0.06 } }}
        className="space-y-2 px-3 pb-3 pt-1.5"
      >
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            tabIndex={-1}
            title={completed ? t('mithril_projects_play') : t('mithril_projects_hero_continue')}
            onClick={run(completed ? props.onWatch : props.onOpen)}
            className="flex size-8 shrink-0 items-center justify-center rounded-full bg-white text-canvas outline-none transition-colors hover:bg-white/85"
          >
            <Play className="ml-0.5 size-4" fill="currentColor" />
          </button>
          <button type="button" tabIndex={-1} title={t('mithril_projects_action_settings')} onClick={run(props.onSettings)} className={round}>
            <Settings2 />
          </button>
          <button type="button" tabIndex={-1} title={t('mithril_projects_action_copy')} onClick={run(props.onCopy)} disabled={props.busy === 'copying'} className={cn(round, 'disabled:opacity-40')}>
            <Copy />
          </button>
          <button
            type="button"
            tabIndex={-1}
            title={props.deleteUnavailable ? t('mithril_projects_delete_unavailable') : t('mithril_projects_action_delete')}
            onClick={run(props.onDelete)}
            disabled={props.deleteUnavailable || props.busy === 'deleting'}
            className={cn(round, 'hover:border-status-failed hover:bg-status-failed/15 hover:text-status-failed disabled:opacity-40')}
          >
            <Trash2 />
          </button>
          <button type="button" tabIndex={-1} title={t('mithril_projects_open_project')} onClick={run(props.onOpen)} className={cn(round, 'ml-auto')}>
            <ArrowUpRight />
          </button>
        </div>

        <div className="flex min-w-0 items-center gap-2 text-[12px]">
          {completed ? (
            <span className="shrink-0 font-semibold text-status-completed">{t('mithril_projects_progress_completed')}</span>
          ) : (
            <span className="truncate font-semibold text-brand-strong">{stageLabel(project.projectType, project.currentStage, language)}</span>
          )}
          {duration ? (
            <span className="shrink-0 rounded border border-white/30 px-1 font-medium leading-4 tabular-nums text-ink-muted">{formatDuration(duration)}</span>
          ) : null}
          <span className="truncate text-ink-muted">{formatRelative(edited, language)}</span>
          {ui && TypeIcon && (
            <span className="ml-auto inline-flex shrink-0 items-center gap-1 text-ink-subtle">
              <TypeIcon className="size-3" aria-hidden />
              {t(ui.labelKey)}
            </span>
          )}
        </div>
      </motion.div>
    </motion.div>
  );
}

/** Plays the first seconds of the final video over the cover, then fades back to it. */
function PreviewVideo({ src }: { src: string }) {
  const ref = useRef<HTMLVideoElement>(null);
  const muted = usePreviewMuted();
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    const video = ref.current;
    if (!video) return;
    let stop = 0;
    const start = window.setTimeout(() => {
      video.currentTime = 0;
      void playPreview(video).then((ok) => {
        if (!ok) return;
        setPlaying(true);
        stop = window.setTimeout(() => {
          if (!video.paused) video.pause();
          setPlaying(false);
        }, PREVIEW_SECONDS * 1000);
      });
    }, 120);
    return () => {
      window.clearTimeout(start);
      window.clearTimeout(stop);
      if (!video.paused) video.pause();
    };
  }, [src]);

  useEffect(() => {
    if (ref.current) ref.current.muted = muted;
  }, [muted]);

  return (
    <>
      <video
        ref={ref}
        src={src}
        muted={muted}
        playsInline
        preload="auto"
        tabIndex={-1}
        onEnded={() => setPlaying(false)}
        className={cn('absolute inset-0 size-full object-cover transition-opacity duration-500', playing ? 'opacity-100' : 'opacity-0')}
      />
      {/* Five-second progress line */}
      <span aria-hidden className="absolute inset-x-0 bottom-0 z-10 h-0.5 bg-white/10">
        <span
          className="block h-full origin-left bg-brand-gradient"
          style={{ transform: `scaleX(${playing ? 1 : 0})`, transition: playing ? `transform ${PREVIEW_SECONDS}s linear` : 'transform 0.3s ease-out' }}
        />
      </span>
    </>
  );
}
