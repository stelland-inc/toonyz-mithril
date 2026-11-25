'use client';

import { Volume2, VolumeX } from 'lucide-react';
import { useRef, useSyncExternalStore } from 'react';
import { cn } from '@/ui';
import { useInViewport } from '@/features/app/hooks';

/* ───────────────────────────── Sound ───────────────────────────── */

// One sound setting for every preview on the page (billboard and hover cards). Sound is on
// by default. Browsers refuse audible autoplay until the person has interacted with the
// page; when that happens the video plays muted and sound comes on by itself at the first
// click, tap or key press. Not persisted.
let muted = false;
let blocked = false;
let armed = false;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((listener) => listener());

/** The person's choice from the sound button. */
export function setPreviewMuted(next: boolean) {
  muted = next;
  blocked = false;
  emit();
}

/** Effective state: muted by choice, or until the browser allows sound. */
export function usePreviewMuted(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      listeners.add(onChange);
      return () => listeners.delete(onChange);
    },
    () => muted || blocked,
    () => true,
  );
}

/** Sound was refused: stay muted until the first interaction, then turn it back on. */
function soundBlockedUntilInteraction() {
  if (!blocked) {
    blocked = true;
    emit();
  }
  if (armed || typeof window === 'undefined') return;
  armed = true;
  const release = () => {
    armed = false;
    blocked = false;
    window.removeEventListener('pointerdown', release, true);
    window.removeEventListener('keydown', release, true);
    emit();
  };
  window.addEventListener('pointerdown', release, true);
  window.addEventListener('keydown', release, true);
}

/**
 * Starts a preview with the current sound setting. If the browser refuses sound, it plays
 * muted instead (and sound returns at the first interaction). Resolves whether it plays.
 */
export function playPreview(video: HTMLVideoElement): Promise<boolean> {
  video.muted = muted || blocked;
  const attempt = video.play();
  if (!attempt) return Promise.resolve(false);
  return attempt
    .then(() => true)
    .catch((error: unknown) => {
      if (video.muted || (error as { name?: string })?.name !== 'NotAllowedError') return false;
      soundBlockedUntilInteraction();
      video.muted = true;
      return video.play()?.then(() => true).catch(() => false) ?? false;
    });
}

/* ───────────────────────────── Covers ───────────────────────────── */

/** 75 → "1:15", 3725 → "1:02:05". Empty for unknown lengths. */
export function formatDuration(seconds: number | undefined): string {
  if (!seconds || !Number.isFinite(seconds)) return '';
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, '0');
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

/**
 * A still from a finished video, used as its cover: the browser fetches the video's
 * metadata and paints the frame at 1s. Loaded only once the card is near the viewport.
 * Reports the length so the card can show it.
 */
export function VideoFrame({
  src,
  onDuration,
  onError,
  className,
}: {
  src: string;
  onDuration?: (seconds: number) => void;
  onError?: () => void;
  className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const near = useInViewport(ref, { rootMargin: '300px', once: true });
  return (
    <div ref={ref} className={cn('absolute inset-0', className)}>
      {near && (
        <video
          src={`${src}#t=1`}
          preload="metadata"
          muted
          playsInline
          tabIndex={-1}
          aria-hidden
          onLoadedMetadata={(e) => onDuration?.(e.currentTarget.duration)}
          onError={onError}
          className="size-full object-cover"
        />
      )}
    </div>
  );
}

/* ───────────────────────────── Controls ───────────────────────────── */

export function MuteButton({
  labels,
  className,
  size = 'md',
  tabIndex,
}: {
  labels: { mute: string; unmute: string };
  className?: string;
  size?: 'sm' | 'md';
  tabIndex?: number;
}) {
  const isMuted = usePreviewMuted();
  const label = isMuted ? labels.unmute : labels.mute;
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={!isMuted}
      tabIndex={tabIndex}
      onClick={(e) => {
        e.stopPropagation();
        setPreviewMuted(!isMuted);
      }}
      className={cn(
        'flex items-center justify-center rounded-full border border-white/40 bg-canvas/30 text-white outline-none backdrop-blur-md transition-colors',
        'hover:border-white hover:bg-white/10 focus-visible:ring-2 focus-visible:ring-brand-strong/80',
        size === 'sm' ? 'size-8 [&_svg]:size-4' : 'size-11 [&_svg]:size-5',
        className,
      )}
    >
      {isMuted ? <VolumeX aria-hidden /> : <Volume2 aria-hidden />}
    </button>
  );
}
