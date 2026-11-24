'use client';

import { Play } from 'lucide-react';
import { motion } from 'motion/react';
import Image from 'next/image';
import Link from 'next/link';
import { useId, type ReactNode } from 'react';
import { cn } from '../lib/cn';
import { SPRING_SOFT } from '../motion/presets';
import { ProgressBar } from './ProgressBar';

const ASPECTS = {
  video: 'aspect-video',
  wide: 'aspect-[21/9]',
  portrait: 'aspect-[3/4]',
  square: 'aspect-square',
} as const;

type MediaCardProps = {
  title: ReactNode;
  /** Secondary line, e.g. "Fantasy · 2:45" or "Edited 2h ago". */
  meta?: ReactNode;
  /** Image URL. Local paths ("/…") are optimized by next/image; remote URLs are shown as-is. */
  image?: string;
  imageAlt?: string;
  /** Custom media instead of `image` (e.g. a muted <video> preview or an icon tile). */
  media?: ReactNode;
  aspect?: keyof typeof ASPECTS;
  /** `overlay`: text on the artwork (showcase, continue). `below`: text under it (grids). */
  layout?: 'overlay' | 'below';
  /** Top-left slot, e.g. a <StatusBadge surface="overlay">. */
  badge?: ReactNode;
  /** Top-right slot for secondary actions (kebab menu). Stays clickable above the card link. */
  actions?: ReactNode;
  /** 0–1. Shows a thin progress bar along the bottom of the artwork. */
  progress?: number;
  progressLabel?: string;
  /** Shows the round play glyph (decorative; the card itself is the action). */
  showPlay?: boolean;
  /** Primary action: navigate… */
  href?: string;
  /** …or run a callback. The whole card becomes clickable. */
  onSelect?: () => void;
  /** Accessible name of the primary action when the title alone is not enough. */
  actionLabel?: string;
  sizes?: string;
  className?: string;
};

export function MediaCard({
  title,
  meta,
  image,
  imageAlt = '',
  media,
  aspect = 'video',
  layout = 'overlay',
  badge,
  actions,
  progress,
  progressLabel = '',
  showPlay = false,
  href,
  onSelect,
  actionLabel,
  sizes = '(min-width: 1280px) 25vw, (min-width: 768px) 33vw, 100vw',
  className,
}: MediaCardProps) {
  const titleId = useId();
  const metaId = useId();
  // One full-card hit area, named by the title (or actionLabel). Badges/actions sit above it.
  const actionProps = {
    'aria-label': actionLabel,
    'aria-labelledby': actionLabel ? undefined : titleId,
    'aria-describedby': meta ? metaId : undefined,
    className:
      'absolute inset-0 z-[5] rounded-2xl outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/80 focus-visible:ring-offset-2 focus-visible:ring-offset-canvas',
  };
  const primaryAction = href ? (
    <Link href={href} {...actionProps} />
  ) : onSelect ? (
    <button type="button" onClick={onSelect} {...actionProps} />
  ) : null;

  const artwork = (
    <div className={cn('relative overflow-hidden bg-surface-raised', ASPECTS[aspect], layout === 'below' ? 'rounded-2xl' : '')}>
      <motion.div className="absolute inset-0" variants={{ rest: { scale: 1 }, hover: { scale: 1.045 } }} transition={SPRING_SOFT}>
        {media ??
          (image ? (
            <Image src={image} alt={imageAlt} fill sizes={sizes} unoptimized={!image.startsWith('/')} className="object-cover" />
          ) : null)}
      </motion.div>
      {layout === 'overlay' && <div className="absolute inset-0 bg-scrim-b" aria-hidden />}
      {showPlay && (
        <span
          aria-hidden
          className={cn(
            'absolute flex size-11 items-center justify-center rounded-full border border-white/25 bg-canvas/40 text-white backdrop-blur-md transition-[background-color,transform] duration-300 ease-out-expo group-hover:scale-110 group-hover:bg-brand motion-reduce:group-hover:scale-100',
            layout === 'overlay' ? 'bottom-4 right-4' : 'left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2',
          )}
        >
          <Play className="ml-0.5 size-[18px]" fill="currentColor" />
        </span>
      )}
      {badge && <div className="pointer-events-none absolute left-3 top-3 z-10">{badge}</div>}
      {progress !== undefined && (
        <ProgressBar value={progress} label={progressLabel} className="absolute inset-x-0 bottom-0 rounded-none bg-white/15" />
      )}
    </div>
  );

  return (
    <motion.article
      initial="rest"
      animate="rest"
      whileHover="hover"
      variants={{ rest: { y: 0 }, hover: { y: -4 } }}
      transition={SPRING_SOFT}
      className={cn(
        'group relative isolate',
        layout === 'overlay' && 'overflow-hidden rounded-2xl border border-line shadow-card',
        className,
      )}
    >
      {artwork}
      <div
        className={cn(
          'flex flex-col gap-1',
          layout === 'overlay' ? 'absolute inset-x-0 bottom-0 p-4 pr-16' : 'px-1 pt-3',
          progress !== undefined && layout === 'overlay' && 'pb-5',
        )}
      >
        <h3 id={titleId} className="line-clamp-1 text-body font-semibold text-ink">
          {title}
        </h3>
        {meta && (
          <p id={metaId} className="line-clamp-1 text-small text-ink-muted">
            {meta}
          </p>
        )}
      </div>
      {primaryAction}
      {actions && <div className="absolute right-2 top-2 z-10">{actions}</div>}
    </motion.article>
  );
}
