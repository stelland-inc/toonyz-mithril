'use client';

import { Volume2, VolumeX } from 'lucide-react';
import { useRef, useSyncExternalStore } from 'react';
import { cn } from '@/ui';
import { useInViewport } from '@/features/app/hooks';

/* ───────────────────────────── Sound preference ───────────────────────────── */

// One "sound on/off" for every preview on the page (billboard and hover cards), like a
// streaming catalogue. Starts muted (browsers only autoplay muted video); not persisted.
let muted = true;
const listeners = new Set<() => void>();

export function setPreviewMuted(next: boolean) {
  muted = next;
  listeners.forEach((listener) => listener());
}

export function usePreviewMuted(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      listeners.add(onChange);
      return () => listeners.delete(onChange);
    },
    () => muted,
    () => true,
  );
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
