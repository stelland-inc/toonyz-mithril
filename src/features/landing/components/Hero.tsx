'use client';

import { useGSAP } from '@gsap/react';
import gsap from 'gsap';
import { ArrowDown, ArrowRight, Clapperboard, Play } from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import Image from 'next/image';
import type { CSSProperties, ReactNode } from 'react';
import { useRef } from 'react';
import { Button, DURATION, EASE_OUT_EXPO, GradientText, Magnet, SPRING_COLLAPSE, cn } from '@/ui';
import { COVERS } from '../data';
import type { PageT } from '../hooks/usePageLanguage';
import { MaskedLines } from '../motion/Kit';
import { useGatedHref } from '../hooks/useGatedHref';
import { TransitionLink } from '../motion/PageTransition';
import { CoverColumns, type CoverColumn } from './CoverColumns';
import { TRAILER_LAYOUT } from './QuickstartDialog';

/**
 * Cover wall behind the title: each column cycles its covers at its own pace,
 * neighbours run in opposite directions. Columns 5–6 appear on wider screens.
 */
const WALL: CoverColumn[] = [
  { covers: [0, 3, 6, 9, 1, 4, 7], seconds: 64 },
  { covers: [2, 5, 8, 0, 3, 6, 9], seconds: 52, reverse: true },
  { covers: [1, 4, 7, 2, 5, 8, 0], seconds: 72 },
  { covers: [6, 9, 2, 5, 1, 4, 7], seconds: 58, reverse: true, className: 'hidden md:block' },
  { covers: [7, 1, 9, 4, 0, 8, 3], seconds: 68, className: 'hidden lg:block' },
  { covers: [3, 8, 0, 6, 2, 9, 5], seconds: 56, reverse: true, className: 'hidden xl:block' },
];

/** Enough copies that half the strip is always wider than the screen (seamless loop). */
const STRIP = Array.from({ length: 6 }, () => COVERS).flat();

/**
 * SC.01 — Title sequence. Laid out like the original Mithril hero: a dimmed
 * wall of covers scrolling behind a centred title, the two start paths as wide
 * cards, and a full-bleed cover strip carrying the main actions.
 */
export function Hero({ t, onTrailer, onSeries, entranceDelay }: { t: PageT; onTrailer: () => void; onSeries: () => void; entranceDelay: number }) {
  const studioHref = useGatedHref('/mithril');
  const sectionRef = useRef<HTMLElement>(null);
  const reduced = useReducedMotion();
  const d = entranceDelay;

  // Scrolling away: the title block lifts out and fades, the wall drifts slower.
  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add('(prefers-reduced-motion: no-preference)', () => {
        gsap
          .timeline({
            defaults: { ease: 'none' },
            scrollTrigger: { trigger: sectionRef.current, start: 'top top', end: 'bottom top', scrub: 0.5 },
          })
          .to('[data-hero-copy]', { y: 80, opacity: 0, duration: 0.8 }, 0)
          .to('[data-hero-wall]', { yPercent: -8, duration: 1 }, 0);
      });
      return () => mm.revert();
    },
    { scope: sectionRef },
  );

  return (
    <section ref={sectionRef} className="relative isolate flex min-h-[100svh] flex-col items-center justify-center overflow-hidden pb-16 pt-28 md:pb-20">
      {/* ── Cover wall ── */}
      <motion.div
        aria-hidden
        className="absolute inset-0 -z-10"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ duration: DURATION.cinematic * 1.6, ease: EASE_OUT_EXPO, delay: d }}
      >
        <CoverColumns
          data-hero-wall
          columns={WALL}
          sizes="(min-width: 1280px) 17vw, (min-width: 1024px) 20vw, (min-width: 768px) 25vw, 34vw"
          className="absolute -inset-y-[10%] inset-x-0 px-3 opacity-[0.32]"
        />
      </motion.div>

      {/* Grade: dark at the edges and behind the copy, violet light in the middle */}
      <div aria-hidden className="absolute inset-0 -z-10 bg-gradient-to-t from-canvas via-canvas/60 to-canvas/40" />
      <div aria-hidden className="absolute inset-0 -z-10 bg-gradient-to-r from-canvas via-transparent to-canvas" />
      <div aria-hidden className="absolute inset-x-0 top-0 -z-10 h-40 bg-gradient-to-b from-canvas/85 to-transparent" />
      <div aria-hidden className="absolute inset-0 -z-10 bg-[radial-gradient(ellipse_55%_45%_at_50%_42%,rgb(var(--m-canvas)/0.7),transparent)]" />
      <motion.div
        aria-hidden
        className="pointer-events-none absolute left-1/2 top-[42%] -z-10 h-[520px] w-[760px] max-w-[140vw] -translate-x-1/2 -translate-y-1/2 rounded-full bg-[radial-gradient(ellipse,rgb(var(--m-brand)/0.22),transparent_68%)]"
        initial={{ opacity: 0.6 }}
        animate={reduced ? { opacity: 0.8 } : { opacity: [0.6, 1, 0.6] }}
        transition={reduced ? { duration: 0 } : { duration: 7, ease: 'easeInOut', repeat: Infinity }}
      />

      <div data-hero-copy className="relative w-full">
        {/* ── Title ── */}
        <div className="mx-auto flex w-full max-w-6xl flex-col items-center px-4 text-center sm:px-8">
          <h1 className="sr-only">
            {t('mithril_home_hero_title_line1')} {t('mithril_home_hero_title_emphasis')}
          </h1>
          <MaskedLines
            immediate
            as="p"
            delay={d + 0.15}
            className="font-display text-[clamp(3.25rem,8.5vw,8.25rem)] font-medium leading-[0.92] tracking-[-0.035em] text-ink"
            lines={[
              t('mithril_home_hero_title_line1'),
              <GradientText key="out" className="italic">
                {t('mithril_home_hero_title_emphasis')}
              </GradientText>,
            ]}
          />
          <motion.p
            className="mx-auto mt-7 max-w-2xl text-balance text-body-lg text-ink-muted"
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: DURATION.slow, ease: EASE_OUT_EXPO, delay: d + 0.45 }}
          >
            {t('mithril_home_hero_subtitle')}
          </motion.p>

          {/* ── Start paths (same two choices as the intro dialog) ── */}
          <motion.div
            className="mt-10 flex w-full flex-col items-stretch justify-center gap-3 sm:flex-row sm:gap-4"
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: DURATION.slow, ease: EASE_OUT_EXPO, delay: d + 0.55 }}
          >
            <PathCard
              icon={<Play className="ml-0.5" fill="currentColor" />}
              title={t('mithril_home_intro_trailer_title')}
              description={t('mithril_home_intro_trailer_desc')}
              onClick={onTrailer}
              layoutIds={TRAILER_LAYOUT}
            />
            <PathCard
              icon={<Clapperboard />}
              title={t('mithril_home_intro_series_title')}
              description={t('mithril_home_intro_series_desc')}
              onClick={onSeries}
            />
          </motion.div>
        </div>

        {/* ── Cover strip, full bleed, with the main actions on top ── */}
        <motion.div
          className="relative mt-8 w-full"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: DURATION.slow, delay: d + 0.65 }}
        >
          <div aria-hidden className="overflow-hidden py-4 [mask-image:linear-gradient(to_right,transparent,black_14%,black_86%,transparent)]">
            <div className="flex w-max gap-2.5 will-change-transform animate-m-marquee-x motion-reduce:animate-none" style={{ '--m-marquee-duration': '90s' } as CSSProperties}>
              {STRIP.map((src, i) => (
                <div key={i} className="relative h-[116px] w-[86px] shrink-0 overflow-hidden rounded-xl border border-white/[0.06] md:h-[128px] md:w-[96px]">
                  <Image src={src} alt="" fill sizes="96px" quality={50} className="object-cover opacity-45" />
                </div>
              ))}
            </div>
          </div>
          <div aria-hidden className="pointer-events-none absolute inset-0 bg-gradient-to-b from-canvas/75 via-canvas/40 to-canvas/75" />

          {/* Phones: the two actions stack at full width (one row of both overflows ~375px).
              From sm up they sit side by side. The strip is tall enough for either. */}
          <motion.div
            className="absolute inset-0 mx-auto flex max-w-[360px] flex-col items-stretch justify-center gap-2.5 px-6 sm:max-w-none sm:flex-row sm:items-center sm:gap-3 sm:px-4"
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: DURATION.slow, ease: EASE_OUT_EXPO, delay: d + 0.75 }}
          >
            <Magnet className="w-full sm:w-auto">
              <Button asChild size="lg" className="w-full shadow-glow sm:w-auto">
                <TransitionLink href={studioHref}>
                  {t('mithril_home_cta_get_started')}
                  <ArrowRight />
                </TransitionLink>
              </Button>
            </Magnet>
            <Button asChild size="lg" variant="secondary" className="w-full bg-canvas/55 backdrop-blur-xl sm:w-auto">
              <a href="#how-it-works">
                {t('mithril_home_cta_how_it_works')}
                <ArrowDown />
              </a>
            </Button>
          </motion.div>
        </motion.div>
      </div>

      {/* Scroll cue */}
      <motion.div
        aria-hidden
        className="absolute bottom-6 left-1/2 hidden -translate-x-1/2 md:block"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ duration: DURATION.slow, delay: d + 1.4 }}
      >
        <motion.span
          className="block h-10 w-px bg-gradient-to-b from-brand-strong/60 to-transparent"
          animate={reduced ? undefined : { y: [0, 7, 0] }}
          transition={{ duration: 1.6, ease: 'easeInOut', repeat: Infinity }}
        />
      </motion.div>
    </section>
  );
}

/** One of the two start paths, as a wide card. With `layoutIds` it expands into the dialog it opens. */
function PathCard({
  icon,
  title,
  description,
  onClick,
  layoutIds,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  onClick: () => void;
  layoutIds?: { card: string; icon: string };
}) {
  return (
    <motion.button
      type="button"
      onClick={onClick}
      layoutId={layoutIds?.card}
      transition={{ layout: SPRING_COLLAPSE }}
      style={{ borderRadius: 16 }}
      className="group flex w-full items-center gap-4 border border-white/12 bg-canvas/55 px-5 py-4 text-left backdrop-blur-xl outline-none transition-colors duration-200 hover:border-brand-strong/45 hover:bg-brand/10 focus-visible:ring-2 focus-visible:ring-brand-strong/70 sm:w-[372px] sm:px-6 sm:py-5"
    >
      <motion.span
        layoutId={layoutIds?.icon}
        transition={{ layout: SPRING_COLLAPSE }}
        className="flex size-11 shrink-0 items-center justify-center rounded-full bg-brand-soft text-brand-strong [&_svg]:size-[18px]"
      >
        {icon}
      </motion.span>
      <span className="min-w-0 flex-1">
        <span className="block text-body font-semibold text-ink">{title}</span>
        <span className="mt-0.5 block text-small leading-snug text-ink-muted">{description}</span>
      </span>
      <ArrowRight className="size-4 shrink-0 text-ink-subtle transition-colors duration-200 group-hover:text-brand-strong" />
    </motion.button>
  );
}
