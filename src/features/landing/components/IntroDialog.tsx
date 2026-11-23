'use client';

import { Fragment } from 'react';
import { Clapperboard, Layers, Play } from 'lucide-react';
import Image from 'next/image';
import { Dialog, DialogContent, DialogDescription, DialogTitle, cn } from '@/ui';
import { INTRO_SERIES_EPISODES, INTRO_VIDEOS } from '../data';
import type { LandingFlows } from '../hooks/useLandingFlows';
import type { PageT } from '../hooks/usePageLanguage';

/** "Choose your video format" — Trailer (quick-start) or Series (/mithril/video). */
export function IntroDialog({ t, intro }: { t: PageT; intro: LandingFlows['intro'] }) {
  const choices = [
    {
      key: 'trailer',
      video: INTRO_VIDEOS.trailer,
      icon: <Play className="ml-0.5" fill="currentColor" />,
      badgeIcon: <Play className="size-3" fill="currentColor" aria-hidden />,
      badge: t('mithril_home_intro_trailer_badge'),
      title: t('mithril_home_intro_trailer_title'),
      description: t('mithril_home_intro_trailer_desc'),
      episodes: false,
      onSelect: intro.chooseTrailer,
    },
    {
      key: 'series',
      video: INTRO_VIDEOS.series,
      icon: <Clapperboard />,
      badgeIcon: <Layers className="size-3" aria-hidden />,
      badge: t('mithril_home_intro_series_badge'),
      title: t('mithril_home_intro_series_title'),
      description: t('mithril_home_intro_series_desc'),
      episodes: true,
      onSelect: intro.chooseSeries,
    },
  ];

  return (
    <Dialog open={intro.open} onOpenChange={(open) => !open && intro.dismiss()}>
      <DialogContent size="lg" closeLabel={t('close')} className="sm:p-10">
        <div className="mb-6 flex items-center gap-3">
          <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" />
          <span className="font-label text-[10px] uppercase tracking-[0.22em] text-brand-strong">{t('mithril_home_start_with')}</span>
        </div>
        <DialogTitle>{t('mithril_home_intro_heading')}</DialogTitle>
        <DialogDescription>{t('mithril_home_intro_subheading')}</DialogDescription>

        <div className="mt-8 grid grid-cols-1 gap-5 sm:grid-cols-2">
          {choices.map((choice) => (
            <button
              key={choice.key}
              type="button"
              onClick={choice.onSelect}
              className="group overflow-hidden rounded-2xl border border-line-strong bg-surface text-left outline-none transition-[border-color,box-shadow,transform] duration-300 ease-out-expo hover:-translate-y-1 hover:border-brand-strong/60 hover:shadow-glow focus-visible:ring-2 focus-visible:ring-brand-strong/70 motion-reduce:hover:translate-y-0"
            >
              <div className="relative aspect-video overflow-hidden bg-[radial-gradient(ellipse_at_30%_20%,rgb(var(--m-brand)/0.35),transparent_60%),linear-gradient(135deg,rgb(var(--m-surface-raised)),rgb(var(--m-canvas)))]">
                <span className="absolute inset-0 flex items-center justify-center" aria-hidden>
                  <span className="flex size-14 items-center justify-center rounded-full border border-white/20 bg-canvas/40 text-white backdrop-blur-md [&_svg]:size-6">
                    {choice.icon}
                  </span>
                </span>
                {/* Covers the placeholder once the clip loads; a missing clip just leaves the placeholder. */}
                <video
                  src={choice.video.src}
                  poster={choice.video.poster}
                  preload="auto"
                  className="absolute inset-0 size-full object-cover"
                  autoPlay
                  muted
                  loop
                  playsInline
                />
                {/* Format badge (#1029). */}
                <span className="pointer-events-none absolute left-3 top-3 flex items-center gap-1.5 rounded-full border border-white/15 bg-canvas/60 px-3 py-1 text-[12px] font-medium text-white backdrop-blur-md">
                  {choice.badgeIcon}
                  {choice.badge}
                </span>
                {/* Series only: Ep 1 → Ep 2 → Ep 3 strip (#1029). */}
                {choice.episodes && (
                  <div className="pointer-events-none absolute inset-x-3 bottom-3 flex items-center justify-center gap-1.5 sm:gap-2">
                    {INTRO_SERIES_EPISODES.map((ep, i) => (
                      <Fragment key={ep.img}>
                        {i > 0 && (
                          <span className="text-[12px] text-white/80" aria-hidden="true">
                            →
                          </span>
                        )}
                        <span
                          className={cn(
                            'flex items-center gap-2 overflow-hidden rounded-lg border border-white/20 pr-2.5 backdrop-blur-md',
                            i === INTRO_SERIES_EPISODES.length - 1 ? 'bg-brand/40' : 'bg-canvas/60',
                          )}
                        >
                          {/* eslint-disable-next-line @next/next/no-img-element -- designer-supplied static thumbs; hide until the file exists */}
                          <img
                            src={ep.img}
                            alt=""
                            className="h-8 w-12 object-cover sm:h-9 sm:w-14"
                            onError={(e) => {
                              e.currentTarget.style.display = 'none';
                            }}
                          />
                          <span className="text-[11px] font-medium text-white sm:text-[12px]">{t(ep.label)}</span>
                        </span>
                      </Fragment>
                    ))}
                  </div>
                )}
              </div>
              <div className="p-6">
                <p className="font-display text-title-lg font-medium text-ink">{choice.title}</p>
                <p className="mt-1.5 text-small text-ink-muted">{choice.description}</p>
              </div>
            </button>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}
