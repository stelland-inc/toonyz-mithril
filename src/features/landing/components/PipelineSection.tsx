'use client';

import { motion, useReducedMotion, useScroll, useTransform } from 'motion/react';
import Image from 'next/image';
import { useEffect, useRef, useState } from 'react';
import { Reveal, cn } from '@/ui';
import { STEP_IMAGES, STEPS } from '../data';
import type { PageT } from '../hooks/usePageLanguage';
import { Eyebrow, MaskedLines } from '../motion/Kit';
import { DemoPlayer } from './DemoPlayer';

/**
 * The process: the five steps read top to bottom beside the walkthrough video.
 * Desktop: screenshot cards with parallax (shots drift inside their frames,
 * numbers float against the card), the video held sticky on the right, the
 * card being read lit. Mobile: no screenshots, a compact timeline whose rail
 * fills as you scroll, under the video.
 */
export function PipelineSection({ t }: { t: PageT }) {
  const { refs, active } = useActiveStep(STEPS.length);
  const sectionRef = useRef<HTMLElement>(null);
  const listRef = useRef<HTMLOListElement>(null);
  const reduced = useReducedMotion();

  // Heading drifts up a little slower than the page.
  const { scrollYProgress: sectionProgress } = useScroll({ target: sectionRef, offset: ['start end', 'start start'] });
  const headingY = useTransform(sectionProgress, [0, 1], [60, 0]);
  // Mobile timeline rail fills with reading progress.
  const { scrollYProgress: listProgress } = useScroll({ target: listRef, offset: ['start 55%', 'end 55%'] });

  return (
    <section ref={sectionRef} id="how-it-works" className="relative scroll-mt-24 px-4 py-24 sm:px-8 md:py-32">
      <div className="mx-auto max-w-[1280px]">
        <motion.div className="max-w-2xl" style={reduced ? undefined : { y: headingY }}>
          <Eyebrow>{t('mithril_home_process_eyebrow')}</Eyebrow>
          <MaskedLines
            className="mt-6 font-display text-display-lg font-medium text-ink"
            lines={[t('mithril_home_process_heading_1'), t('mithril_home_process_heading_2')]}
          />
        </motion.div>

        <div className="mt-12 grid gap-12 lg:mt-20 lg:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)] lg:gap-14">
          {/* Steps, read top to bottom */}
          <ol ref={listRef} className="relative flex flex-col gap-9 lg:gap-6">
            {/* Mobile rail behind the step numbers */}
            <div aria-hidden className="absolute bottom-10 left-5 top-5 w-px bg-white/10 lg:hidden">
              <motion.span className="block h-full w-full origin-top bg-gradient-to-b from-brand-strong to-brand" style={{ scaleY: listProgress }} />
            </div>

            {STEPS.map((step, i) => (
              <li
                key={step.n}
                ref={(el) => {
                  refs.current[i] = el;
                }}
                className="relative pl-16 lg:pl-0"
              >
                <StepMarker n={step.n} state={i < active ? 'done' : i === active ? 'active' : 'pending'} />
                <Reveal>
                  <StepCard t={t} index={i} lit={i === active} reduced={Boolean(reduced)} />
                </Reveal>
              </li>
            ))}
          </ol>

          {/* The walkthrough, held in view while the steps scroll past (above them on small screens) */}
          <div className="order-first lg:order-none">
            <Reveal className="lg:sticky lg:top-[max(7rem,calc(50svh-15rem))]">
              <DemoPlayer t={t} />
              <ol aria-hidden className="mt-5 hidden items-center gap-2 lg:flex">
                {STEPS.map((step, i) => (
                  <li
                    key={step.n}
                    className={cn(
                      'h-1 flex-1 rounded-full transition-colors duration-500',
                      i < active ? 'bg-brand-strong/50' : i === active ? 'bg-brand-strong' : 'bg-white/10',
                    )}
                  />
                ))}
              </ol>
            </Reveal>
          </div>
        </div>
      </div>
    </section>
  );
}

/** Mobile: the numbered dot on the timeline rail (done / reading / ahead). */
function StepMarker({ n, state }: { n: string; state: 'done' | 'active' | 'pending' }) {
  return (
    <span
      aria-hidden
      className={cn(
        'absolute left-0 top-0 z-10 flex size-10 items-center justify-center rounded-full border font-label text-[11px] tabular-nums transition-all duration-500 lg:hidden',
        state === 'done' && 'border-brand-strong/50 bg-canvas text-brand-strong',
        state === 'active' && 'scale-110 border-brand bg-brand text-white shadow-glow',
        state === 'pending' && 'border-line-strong bg-canvas text-ink-subtle',
      )}
    >
      {n}
    </span>
  );
}

/**
 * One step. On desktop a card: the screenshot drifts against its frame and the
 * outlined number floats the other way as the card crosses the screen.
 * On mobile just the words, set beside the timeline marker.
 */
function StepCard({ t, index, lit, reduced }: { t: PageT; index: number; lit: boolean; reduced: boolean }) {
  const step = STEPS[index];
  const ref = useRef<HTMLElement>(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start end', 'end start'] });
  const shotY = useTransform(scrollYProgress, [0, 1], ['-9%', '9%']);
  const numberY = useTransform(scrollYProgress, [0, 1], [28, -28]);

  return (
    <article
      ref={ref}
      className={cn(
        'pt-1.5 lg:overflow-hidden lg:rounded-[28px] lg:border lg:pt-0 lg:shadow-card lg:transition-[opacity,border-color,background-color] lg:duration-500 lg:ease-out-expo',
        lit ? 'lg:border-brand-strong/40 lg:bg-surface-raised' : 'lg:border-line lg:bg-surface lg:opacity-50',
      )}
    >
      <div className="relative hidden aspect-[16/9] overflow-hidden border-b border-line lg:block">
        <motion.div className="absolute inset-x-0 -inset-y-[12%]" style={reduced ? undefined : { y: shotY }}>
          <Image src={STEP_IMAGES[index]} alt="" fill sizes="560px" className="object-cover object-top" />
        </motion.div>
        <div aria-hidden className="absolute inset-0 bg-gradient-to-t from-surface/80 via-transparent to-transparent" />
      </div>
      <div className="flex gap-5 lg:p-6">
        <motion.span
          aria-hidden
          style={reduced ? undefined : { y: numberY }}
          className="hidden font-display text-[3.5rem] font-medium italic leading-[0.8] text-transparent [-webkit-text-stroke:1px_rgb(var(--m-brand-strong)/0.6)] lg:block"
        >
          {step.n}
        </motion.span>
        <div>
          <h3 className={cn('text-lg font-semibold leading-snug transition-colors duration-500 lg:text-title-lg lg:text-ink', lit ? 'text-ink' : 'text-ink-muted')}>
            {t(step.titleKey)}
          </h3>
          <p className="mt-1.5 text-small leading-relaxed text-ink-muted lg:mt-2 lg:text-body">{t(step.descKey)}</p>
        </div>
      </div>
    </article>
  );
}

/** Which step is being read: the last one whose top has passed 55% of the viewport. */
function useActiveStep(count: number) {
  const refs = useRef<(HTMLElement | null)[]>([]);
  const [active, setActive] = useState(0);

  useEffect(() => {
    let raf = 0;
    const measure = () => {
      raf = 0;
      const line = window.innerHeight * 0.55;
      let next = 0;
      refs.current.slice(0, count).forEach((el, i) => {
        if (el && el.getBoundingClientRect().top <= line) next = i;
      });
      setActive(next);
    };
    const onScroll = () => {
      if (!raf) raf = requestAnimationFrame(measure);
    };
    measure();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onScroll);
    };
  }, [count]);

  return { refs, active };
}
