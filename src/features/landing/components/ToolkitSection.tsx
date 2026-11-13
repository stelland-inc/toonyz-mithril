'use client';

import { ChevronLeft, ChevronRight, Clapperboard, Images, LayoutGrid, Sparkles } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion, type PanInfo } from 'motion/react';
import Image from 'next/image';
import { useState, type KeyboardEvent, type ReactNode } from 'react';
import {
  Button,
  DURATION,
  Dialog,
  DialogContent,
  DialogReveal,
  DialogTitle,
  EASE_OUT_EXPO,
  GlowCard,
  IconButton,
  SPRING_COLLAPSE,
  SPRING_EXPAND,
  SPRING_SOFT,
  Stagger,
  StaggerItem,
  cn,
  noLayoutCrossfade,
  useDialogShared,
} from '@/ui';
import { FEATURES, type Feature } from '../data';
import type { PageT } from '../hooks/usePageLanguage';
import { Eyebrow, ScrollWords } from '../motion/Kit';

/** Each tile expands into its gallery (App Store style): card, icon and title are shared. */
const MotionGlowCard = motion.create(GlowCard);
const sharedIds = (index: number) => ({ card: `feature-card-${index}`, icon: `feature-icon-${index}`, title: `feature-title-${index}` });

const ICONS: Record<Feature['icon'], ReactNode> = {
  structure: <LayoutGrid />,
  script: <Sparkles />,
  output: <Clapperboard />,
};

/**
 * SC.02 — What it does. A scroll-lit statement, then the three capabilities as
 * an asymmetric bento of real product screenshots. Every tile opens the full
 * preview gallery for its feature.
 */
export function ToolkitSection({ t }: { t: PageT }) {
  const [gallery, setGallery] = useState<number | null>(null);
  const [structure, script, output] = FEATURES;

  return (
    <section id="features" className="relative scroll-mt-24 px-4 pb-24 pt-28 sm:px-8 md:pb-36 md:pt-40">
      <div className="mx-auto max-w-[1280px]">
        <Eyebrow>{t('mithril_home_features_eyebrow')}</Eyebrow>
        <ScrollWords
          text={`${t('mithril_home_features_heading_1')} ${t('mithril_home_features_heading_2')}`}
          className="mt-8 max-w-5xl font-display text-[clamp(2.5rem,6vw,5.75rem)] font-medium leading-[1.02] tracking-[-0.03em] text-ink"
        />

        <Stagger className="mt-16 grid grid-cols-1 gap-4 md:mt-24 md:grid-cols-6">
          <StaggerItem className="md:col-span-4">
            <FeatureTile t={t} feature={structure} index={0} onOpen={() => setGallery(0)} className="md:min-h-[460px]">
              <FannedStack images={structure.previewImages} />
            </FeatureTile>
          </StaggerItem>
          <StaggerItem className="md:col-span-2">
            <FeatureTile t={t} feature={script} index={1} onOpen={() => setGallery(1)} className="md:min-h-[460px]" stacked>
              <StackedShots images={script.previewImages} />
            </FeatureTile>
          </StaggerItem>
          <StaggerItem className="md:col-span-6">
            <FeatureTile t={t} feature={output} index={2} onOpen={() => setGallery(2)} wide>
              <FilmStrip images={output.previewImages} />
            </FeatureTile>
          </StaggerItem>
        </Stagger>
      </div>

      <PreviewGallery t={t} featureIndex={gallery} onClose={() => setGallery(null)} />
    </section>
  );
}

function FeatureTile({
  t,
  feature,
  index,
  onOpen,
  children,
  className,
  stacked = false,
  wide = false,
}: {
  t: PageT;
  feature: Feature;
  index: number;
  onOpen: () => void;
  children: ReactNode;
  className?: string;
  stacked?: boolean;
  wide?: boolean;
}) {
  return (
    <MotionGlowCard
      layoutId={sharedIds(index).card}
      transition={{ layout: SPRING_COLLAPSE }}
      style={{ borderRadius: 16 }}
      className={cn('group/tile h-full', className)}
    >
      <motion.div
        initial="rest"
        whileHover="hover"
        animate="rest"
        className={cn('flex h-full flex-col', wide && 'md:flex-row')}
      >
        <div className={cn('relative z-10 flex flex-col p-7 md:p-8', wide ? 'md:w-[38%] md:shrink-0' : stacked ? '' : 'md:max-w-[52%]')}>
          <div className="flex items-center gap-3">
            <motion.span
              layoutId={sharedIds(index).icon}
              transition={{ layout: SPRING_COLLAPSE }}
              className="flex size-11 items-center justify-center rounded-2xl bg-brand-soft text-brand-strong [&_svg]:size-5"
              aria-hidden
            >
              {ICONS[feature.icon]}
            </motion.span>
            <span className="font-label text-[11px] uppercase tracking-[0.2em] text-ink-subtle">0{index + 1}</span>
          </div>
          <motion.h3
            layoutId={sharedIds(index).title}
            layout="position"
            transition={{ layout: SPRING_COLLAPSE }}
            className="mt-6 font-display text-display-md font-medium text-ink"
          >
            {t(feature.titleKey)}
          </motion.h3>
          <p className="mt-3 text-body text-ink-muted">{t(feature.descKey)}</p>
          <div className="mt-6 flex flex-wrap gap-1.5">
            {feature.formatKeys.map((key) => (
              <span key={key} className="rounded-full border border-line px-2.5 py-1 font-label text-[10px] uppercase tracking-[0.12em] text-ink-muted">
                {t(key)}
              </span>
            ))}
          </div>
          <div className="mt-auto pt-8">
            <Button variant="secondary" size="sm" onClick={onOpen}>
              <Images />
              {t('mithril_home_view_previews')}
            </Button>
          </div>
        </div>
        <div className={cn('relative min-h-[240px] flex-1 overflow-hidden', !wide && !stacked && 'md:absolute md:inset-y-0 md:right-0 md:w-[52%]')}>{children}</div>
      </motion.div>
    </MotionGlowCard>
  );
}

/** Four screenshots fanned like cards; they spread apart on hover. */
function FannedStack({ images }: { images: readonly string[] }) {
  const shots = images.slice(0, 4);
  return (
    <div aria-hidden className="absolute inset-0 flex items-center justify-center p-8 md:pr-10">
      {shots.map((src, i) => {
        const offset = i - (shots.length - 1) / 2;
        return (
          <motion.div
            key={src}
            className="absolute aspect-[16/10] w-[78%] overflow-hidden rounded-xl border border-line-strong shadow-overlay md:w-[86%]"
            style={{ zIndex: i }}
            variants={{
              rest: { rotate: offset * 4, x: offset * 14, y: offset * -10 },
              hover: { rotate: offset * 7, x: offset * 34, y: offset * -18 },
            }}
            transition={SPRING_SOFT}
          >
            <Image src={src} alt="" fill sizes="(min-width: 768px) 40vw, 80vw" className="object-cover" />
          </motion.div>
        );
      })}
    </div>
  );
}

/** Screenshots stacked with a slight offset; they slide up on hover. */
function StackedShots({ images }: { images: readonly string[] }) {
  return (
    <div aria-hidden className="relative h-full min-h-[240px] px-7 pb-7">
      {images.map((src, i) => (
        <motion.div
          key={src}
          className="absolute inset-x-7 aspect-[16/10] overflow-hidden rounded-xl border border-line-strong shadow-overlay"
          style={{ top: `${i * 18}%`, zIndex: i }}
          variants={{ rest: { y: 0 }, hover: { y: -i * 14 } }}
          transition={SPRING_SOFT}
        >
          <Image src={src} alt="" fill sizes="(min-width: 768px) 28vw, 80vw" className="object-cover" />
        </motion.div>
      ))}
    </div>
  );
}

/** Output frames drifting past like a film strip; pauses while hovered. */
function FilmStrip({ images }: { images: readonly string[] }) {
  const loop = [...images, ...images];
  return (
    <div aria-hidden className="relative flex h-full min-h-[240px] items-center overflow-hidden [mask-image:linear-gradient(to_right,transparent,black_12%,black_88%,transparent)]">
      <div
        className="flex w-max gap-4 py-8 animate-m-marquee-x group-hover/tile:[animation-play-state:paused] motion-reduce:animate-none"
        style={{ ['--m-marquee-duration' as string]: '70s' }}
      >
        {loop.map((src, i) => (
          <div key={i} className="relative aspect-[16/10] w-[300px] shrink-0 overflow-hidden rounded-xl border border-line-strong md:w-[360px]">
            <Image src={src} alt="" fill sizes="360px" className="object-cover" />
          </div>
        ))}
      </div>
    </div>
  );
}

/** How long each screenshot stays up before the gallery moves on (ms). */
const SLIDE_MS = 5000;

/**
 * Full-size gallery of a feature's screenshots: a framed product window with
 * a soft-focus crossfade between shots, a filmstrip that also shows the
 * autoplay progress, swipe/drag and arrow keys to browse.
 */
function PreviewGallery({ t, featureIndex, onClose }: { t: PageT; featureIndex: number | null; onClose: () => void }) {
  const [index, setIndex] = useState(0);
  const [direction, setDirection] = useState(1);
  const [hovering, setHovering] = useState(false);
  const reduced = useReducedMotion();
  // Keep showing the last feature while the dialog collapses back into its tile.
  const [shownIndex, setShownIndex] = useState(featureIndex);
  if (featureIndex !== null && featureIndex !== shownIndex) setShownIndex(featureIndex);
  const feature = shownIndex !== null ? FEATURES[shownIndex] : null;
  const images = feature?.previewImages ?? [];
  const count = images.length;
  const pad = (n: number) => String(n).padStart(2, '0');

  const show = (next: number, dir: number) => {
    setDirection(dir);
    setIndex(((next % count) + count) % count);
  };
  const go = (step: number) => show(index + step, step);
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'ArrowRight') go(1);
    if (e.key === 'ArrowLeft') go(-1);
  };
  const onSwipe = (_: unknown, info: PanInfo) => {
    if (info.offset.x < -48 || info.velocity.x < -400) go(1);
    else if (info.offset.x > 48 || info.velocity.x > 400) go(-1);
  };

  return (
    <Dialog
      open={featureIndex !== null}
      onOpenChange={(open) => {
        if (!open) {
          onClose();
          setIndex(0);
        }
      }}
    >
      <DialogContent
        size="lg"
        closeLabel={t('close')}
        layoutId={shownIndex !== null ? sharedIds(shownIndex).card : undefined}
        onKeyDown={onKeyDown}
        // Focus the panel itself (arrow keys browse) rather than ringing the first arrow button.
        onOpenAutoFocus={(e) => {
          e.preventDefault();
          (e.currentTarget as HTMLElement | null)?.focus();
        }}
        // The panel hugs the stage, which is sized from the viewport height so the whole gallery fits on screen.
        className="max-w-[min(72rem,calc((100dvh_-_19rem)_*_1.6_+_4rem))] p-0 sm:p-0"
      >
        {feature && shownIndex !== null && (
          <div className="relative">
            <DialogReveal aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-72 bg-[radial-gradient(ellipse_60%_100%_at_50%_0%,rgb(var(--m-brand)/0.16),transparent)]" />

            <GalleryHeading t={t} feature={feature} index={shownIndex} />

            {/* Stage: the product window */}
            <DialogReveal className="relative px-3 sm:px-8">
              <div className="relative overflow-hidden rounded-2xl border border-white/10 bg-canvas shadow-[0_48px_120px_-48px_rgb(var(--m-brand)/0.55)]">
                <div className="flex h-9 items-center border-b border-white/[0.06] bg-white/[0.025] px-4" aria-hidden>
                  <span className="flex w-12 gap-1.5">
                    <span className="size-2.5 rounded-full bg-white/15" />
                    <span className="size-2.5 rounded-full bg-white/15" />
                    <span className="size-2.5 rounded-full bg-white/15" />
                  </span>
                  <span className="mx-auto rounded-full border border-white/[0.06] bg-white/[0.03] px-3 py-0.5 font-label text-[10px] uppercase tracking-[0.2em] text-ink-subtle">
                    Mithril Studio
                  </span>
                  <span className="w-12" />
                </div>
                <motion.div
                  className="relative aspect-[16/10] cursor-grab touch-pan-y active:cursor-grabbing"
                  drag="x"
                  dragConstraints={{ left: 0, right: 0 }}
                  dragElastic={0.16}
                  onDragEnd={onSwipe}
                  onPointerEnter={() => setHovering(true)}
                  onPointerLeave={() => setHovering(false)}
                >
                  <AnimatePresence initial={false} custom={direction}>
                    <motion.div
                      key={images[index]}
                      custom={direction}
                      className="absolute inset-0"
                      variants={{
                        enter: (dir: number) => ({ opacity: 0, x: dir * 36, scale: 1.015, filter: 'blur(10px)' }),
                        center: { opacity: 1, x: 0, scale: 1, filter: 'blur(0px)' },
                        exit: (dir: number) => ({ opacity: 0, x: dir * -36, scale: 0.99, filter: 'blur(8px)' }),
                      }}
                      initial="enter"
                      animate="center"
                      exit="exit"
                      transition={{ duration: DURATION.slow, ease: EASE_OUT_EXPO }}
                    >
                      <Image
                        src={images[index]}
                        alt={`${t(feature.titleKey)} ${index + 1}`}
                        fill
                        priority={index === 0}
                        draggable={false}
                        sizes="(min-width: 1280px) 1100px, 100vw"
                        className="pointer-events-none select-none object-contain"
                      />
                    </motion.div>
                  </AnimatePresence>
                </motion.div>
              </div>

              <IconButton
                label={t('mithril_home_scroll_left')}
                onClick={() => go(-1)}
                className="absolute left-6 top-[calc(50%+18px)] hidden size-11 -translate-y-1/2 rounded-full border border-white/10 bg-canvas/60 text-ink backdrop-blur-xl hover:bg-canvas/80 sm:left-11 md:flex"
              >
                <ChevronLeft />
              </IconButton>
              <IconButton
                label={t('mithril_home_scroll_right')}
                onClick={() => go(1)}
                className="absolute right-6 top-[calc(50%+18px)] hidden size-11 -translate-y-1/2 rounded-full border border-white/10 bg-canvas/60 text-ink backdrop-blur-xl hover:bg-canvas/80 sm:right-11 md:flex"
              >
                <ChevronRight />
              </IconButton>
            </DialogReveal>

            {/* Filmstrip with autoplay progress */}
            <DialogReveal className="flex items-center gap-4 px-3 pb-5 pt-4 sm:px-8 sm:pb-7">
              <div className="-m-1 flex min-w-0 flex-1 gap-2 overflow-x-auto p-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
                {images.map((src, i) => {
                  const active = i === index;
                  return (
                    <button
                      key={src}
                      type="button"
                      aria-label={`${i + 1} / ${count}`}
                      aria-current={active ? 'true' : undefined}
                      onClick={() => show(i, i > index ? 1 : -1)}
                      className={cn(
                        'relative aspect-[16/10] w-20 shrink-0 overflow-hidden rounded-lg border outline-none transition-[opacity,border-color] duration-300 focus-visible:ring-2 focus-visible:ring-brand-strong/70 sm:w-24',
                        active ? 'border-brand-strong/70 opacity-100' : 'border-white/10 opacity-40 hover:opacity-75',
                      )}
                    >
                      <Image src={src} alt="" fill sizes="96px" className="object-cover object-top" />
                      {active && !reduced && (
                        <span className="absolute inset-x-0 bottom-0 h-[3px] bg-canvas/60">
                          <span
                            key={`${shownIndex}-${index}`}
                            className="block h-full origin-left bg-brand-strong animate-m-progress"
                            style={{ animationDuration: `${SLIDE_MS}ms`, animationPlayState: hovering ? 'paused' : 'running' }}
                            onAnimationEnd={() => go(1)}
                          />
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
              <span className="shrink-0 font-label text-[11px] tabular-nums text-ink-subtle">
                <span className="text-ink">{pad(index + 1)}</span> / {pad(count)}
              </span>
            </DialogReveal>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Gallery header; the icon and title are the tile's own, carried over when the tile expands. */
function GalleryHeading({ t, feature, index }: { t: PageT; feature: Feature; index: number }) {
  const shared = useDialogShared();
  const ids = sharedIds(index);
  return (
    <div className="relative flex items-center gap-4 px-5 pb-5 pt-5 pr-14 sm:px-8 sm:pb-6 sm:pt-7 sm:pr-16">
      <motion.span
        layoutId={shared ? ids.icon : undefined}
        {...noLayoutCrossfade}
        transition={{ layout: SPRING_EXPAND }}
        className="flex size-11 shrink-0 items-center justify-center rounded-2xl bg-brand-soft text-brand-strong [&_svg]:size-5"
        aria-hidden
      >
        {ICONS[feature.icon]}
      </motion.span>
      <div className="min-w-0">
        <DialogReveal>
          <p className="font-label text-[10px] uppercase tracking-[0.22em] text-ink-subtle">{t('preview')}</p>
        </DialogReveal>
        <DialogTitle asChild className="mt-1 truncate pr-0">
          <motion.h2
            layoutId={shared ? ids.title : undefined}
            layout={shared ? 'position' : undefined}
            {...noLayoutCrossfade}
            transition={{ layout: SPRING_EXPAND }}
          >
            {t(feature.titleKey)}
          </motion.h2>
        </DialogTitle>
      </div>
    </div>
  );
}
