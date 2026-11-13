'use client';

import { Clapperboard, Play } from 'lucide-react';
import Image from 'next/image';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/ui';
import { INTRO_VIDEOS } from '../data';
import type { LandingFlows } from '../hooks/useLandingFlows';
import type { PageT } from '../hooks/usePageLanguage';

/** "What would you like to create?" — Trailer (quick-start) or Series (/mithril/video). */
export function IntroDialog({ t, intro }: { t: PageT; intro: LandingFlows['intro'] }) {
  const choices = [
    {
      key: 'trailer',
      video: INTRO_VIDEOS.trailer,
      icon: <Play className="ml-0.5" fill="currentColor" />,
      title: t('mithril_home_intro_trailer_title'),
      description: t('mithril_home_intro_trailer_desc'),
      onSelect: intro.chooseTrailer,
    },
    {
      key: 'series',
      video: INTRO_VIDEOS.series,
      icon: <Clapperboard />,
      title: t('mithril_home_intro_series_title'),
      description: t('mithril_home_intro_series_desc'),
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
