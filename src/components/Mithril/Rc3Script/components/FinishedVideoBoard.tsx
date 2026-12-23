'use client';

import { useRef, type ReactNode } from 'react';
import { Film, TriangleAlert, type LucideIcon } from 'lucide-react';
import { Badge, cn } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { useInViewport } from '@/features/app/hooks';
import { FollowColumn } from '@/features/studio/Workspace';
import { showBelow } from '@/lib/nav/useFixReveal';

/** D13: the video paused at one time, loaded only when it comes near the screen. */
export function FinishedVideoPicture({ url, time, label, className }: { url: string; time: number; label?: string; className?: string }) {
  const ref = useRef<HTMLVideoElement>(null);
  const near = useInViewport(ref, { rootMargin: '400px', once: true });
  return (
    <video
      ref={ref}
      src={near ? `${url}#t=${time.toFixed(3)}` : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      preload="metadata"
      muted
      playsInline
      className={className}
    />
  );
}

export interface FinishedVideoTile {
  name: string;
  /** For the tile's corner. */
  short: string;
  /** The time of its picture. */
  time: number;
  /** Its length, on the Video step. */
  length?: string;
  /** What needs a look, or nothing. */
  alert?: string;
}

/** #1186: the layout of the normal storyboard and video steps: every shot at a glance, and the open one beside them. */
export default function FinishedVideoBoard({
  icon: Icon,
  title,
  videoUrl,
  tiles,
  active,
  onOpen,
  children,
}: {
  icon: LucideIcon;
  title: string;
  videoUrl: string;
  tiles: FinishedVideoTile[];
  active: number;
  onOpen: (index: number) => void;
  /** The open shot. */
  children: ReactNode;
}) {
  const { t } = useLanguage();
  const open = tiles[active];
  return (
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_32rem]">
      <nav aria-label={title} className="rounded-3xl border border-line bg-surface-raised/30 p-3 shadow-card">
        <div className="flex items-center justify-between gap-3 px-2 pb-3 pt-1">
          <h3 className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-subtle">
            <Icon aria-hidden className="size-3.5 text-brand-strong" />
            {title}
          </h3>
          <Badge>{t('rc3_demo_uploaded_label')}</Badge>
        </div>
        <ul className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 2xl:grid-cols-4">
          {tiles.map((tile, i) => (
            <li key={i}>
              <button
                type="button"
                aria-pressed={i === active}
                aria-label={[tile.name, tile.length, tile.alert].filter(Boolean).join(', ')}
                onClick={() => {
                  onOpen(i);
                  showBelow('demo:open');
                }}
                className={cn(
                  'group relative block aspect-video w-full overflow-hidden rounded-2xl border bg-black/50 outline-none transition-[border-color,box-shadow] duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/60',
                  i === active ? 'border-brand-strong shadow-[0_0_0_2px_rgb(var(--m-brand-strong)/0.45)]' : 'border-line hover:border-white/25'
                )}
              >
                <FinishedVideoPicture url={videoUrl} time={tile.time} className="pointer-events-none h-full w-full object-cover" />
                {tile.length && (
                  <span className="absolute inset-x-0 bottom-0 flex items-center gap-1 bg-gradient-to-t from-black/80 to-transparent px-2 pb-1.5 pt-5 text-[11px] text-white/85">
                    <Film aria-hidden className="size-3" />
                    {tile.length}
                  </span>
                )}
                <span className="absolute left-2 top-2 rounded-md bg-canvas/75 px-1.5 py-0.5 font-label text-[11px] text-white backdrop-blur">
                  {tile.short}
                </span>
                {tile.alert && (
                  <span title={tile.alert} className="absolute right-2 top-2 flex size-6 items-center justify-center rounded-full bg-canvas/75 text-status-draft shadow">
                    <TriangleAlert aria-hidden className="size-3.5" />
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
      </nav>

      <FollowColumn from="xl" data-fix-also="demo:open">
        {open && (
          <section aria-label={open.name} className="min-w-0 overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card">
            <header className="flex flex-wrap items-center gap-2.5 border-b border-line px-5 py-4">
              <h4 className="text-title-md font-semibold text-ink">{open.name}</h4>
              {open.length && <span className="text-xs text-ink-muted">{open.length}</span>}
              {open.alert && <Badge>{open.alert}</Badge>}
            </header>
            <div className="space-y-5 p-5">{children}</div>
          </section>
        )}
      </FollowColumn>
    </div>
  );
}
