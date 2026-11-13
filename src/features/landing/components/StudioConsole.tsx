'use client';

import { Check } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import Image from 'next/image';
import { useEffect, useState } from 'react';
import { DURATION, EASE_IN_OUT, cn } from '@/ui';
import { COVERS, STEPS } from '../data';
import type { PageT } from '../hooks/usePageLanguage';
import { useOnScreen } from '../motion/Kit';

/** One pipeline step; a full pass of the five steps renders one draft frame. */
const STEP_MS = 1100;
/** How long a new frame takes to render into OUT. */
const SWEEP_S = 0.9;
/** Covers shown as rendered drafts (the high-resolution ones). */
const OUTPUT_FRAMES = [6, 0, 3, 7, 1] as const;
const ENTITY_KEYS = ['mithril_home_feature1_fmt1', 'mithril_home_feature1_fmt2', 'mithril_home_feature1_fmt3', 'mithril_home_feature1_fmt4'] as const;
const mono = 'font-label text-[10px] uppercase tracking-[0.2em]';
const pad = (n: number) => String(n).padStart(2, '0');

/**
 * The pipeline at work, as a studio console: the manuscript is read (IN),
 * entities light up, steps 01–05 run one after another, and every pass renders
 * a new draft frame into OUT. Runs only while on screen; still under reduced
 * motion. Decorative — the same steps are told in words in SC.03.
 */
export function StudioConsole({ t, className }: { t: PageT; className?: string }) {
  const [ref, onScreen] = useOnScreen<HTMLDivElement>('0px');
  const reduced = useReducedMotion();
  const playing = onScreen && !reduced;
  const [tick, setTick] = useState(0);
  const step = tick % STEPS.length;
  // A new frame lands as step 05 starts.
  const frame = Math.floor((tick + 1) / STEPS.length) % OUTPUT_FRAMES.length;
  const reading = step <= 1;

  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => setTick((n) => n + 1), STEP_MS);
    return () => window.clearInterval(id);
  }, [playing]);

  return (
    <div ref={ref} aria-hidden className={cn('rounded-[28px] border border-white/12 bg-canvas/60 p-3 shadow-overlay backdrop-blur-2xl', className)}>
      <div className={cn('flex items-center justify-between px-2 pb-3 pt-1 text-ink-subtle', mono)}>
        <span className="flex items-center gap-2">
          <span className="size-1.5 rounded-full bg-status-failed animate-m-blink" style={{ animationPlayState: playing ? 'running' : 'paused' }} />
          REC
        </span>
        <span className="tabular-nums text-ink-muted">
          {pad(step + 1)} / {pad(STEPS.length)}
        </span>
      </div>

      {/* IN: the manuscript being read, entities extracted */}
      <div className="relative overflow-hidden rounded-2xl border border-white/10 bg-white/[0.03] p-4">
        <div className={cn('flex items-center justify-between text-ink-subtle', mono)}>
          <span className="flex items-center gap-2">
            <span className="text-brand-strong">IN</span>
            {t('mithril_home_step1_title')}
          </span>
          <span>EP.01</span>
        </div>
        <div className="relative mt-4 space-y-2">
          {['94%', '82%', '97%', '70%', '88%'].map((w, i) => (
            <span key={i} className="block h-[5px] rounded-full bg-white/[0.09]" style={{ width: w }} />
          ))}
          <span
            className={cn(
              'absolute inset-x-0 top-0 h-5 rounded-md bg-gradient-to-b from-transparent via-brand/40 to-transparent animate-m-scan transition-opacity duration-500',
              reading ? 'opacity-100' : 'opacity-0',
            )}
            style={{ animationPlayState: playing ? 'running' : 'paused', animationDuration: `${STEP_MS * 2}ms` }}
          />
        </div>
        <div className="mt-4 flex flex-wrap gap-1.5">
          {ENTITY_KEYS.map((key, i) => {
            const lit = step >= 2 || (step === 1 && playing) || reduced;
            return (
              <motion.span
                key={key}
                animate={{
                  backgroundColor: lit ? 'rgb(124 92 255 / 0.16)' : 'rgb(255 255 255 / 0)',
                  borderColor: lit ? 'rgb(168 147 255 / 0.5)' : 'rgb(255 255 255 / 0.1)',
                  color: lit ? 'rgb(168 147 255)' : 'rgb(110 104 132)',
                }}
                transition={{ duration: DURATION.base, delay: step === 1 ? i * 0.18 : 0 }}
                className="rounded-full border px-2.5 py-0.5 text-[11px]"
              >
                {t(key)}
              </motion.span>
            );
          })}
        </div>
      </div>

      {/* Pipeline steps */}
      <ol className="mt-1.5 flex flex-col">
        {STEPS.map((s, i) => {
          const state = i < step ? 'done' : i === step ? 'active' : 'pending';
          return (
            <li
              key={s.n}
              className={cn('relative flex items-center gap-3 rounded-xl px-2 py-1.5 transition-colors duration-500', state === 'active' && 'bg-white/[0.05]')}
            >
              <span
                className={cn(
                  'flex size-6 shrink-0 items-center justify-center rounded-full font-label text-[10px] transition-all duration-500',
                  state === 'done' && 'bg-brand-soft text-brand-strong',
                  state === 'active' && 'bg-brand text-white shadow-glow',
                  state === 'pending' && 'border border-white/10 text-ink-subtle',
                )}
              >
                {state === 'done' ? <Check className="size-3" strokeWidth={3} /> : s.n}
              </span>
              <span className={cn('min-w-0 flex-1 truncate text-small transition-colors duration-500', state === 'pending' ? 'text-ink-subtle' : 'text-ink')}>
                {t(s.titleKey)}
              </span>
              {state === 'active' && (
                <span className="absolute inset-x-11 bottom-0.5 h-px overflow-hidden rounded-full bg-white/10">
                  <span
                    key={`${tick}-${playing}`}
                    className="block h-full origin-left bg-gradient-to-r from-brand-strong to-brand animate-m-progress"
                    style={{ animationDuration: `${STEP_MS}ms`, animationPlayState: playing ? 'running' : 'paused' }}
                  />
                </span>
              )}
            </li>
          );
        })}
      </ol>

      {/* OUT: the draft frame this pass rendered */}
      <div className="mt-1.5 rounded-2xl border border-white/10 bg-white/[0.03] p-3">
        <div className={cn('flex items-center justify-between px-1 text-ink-subtle', mono)}>
          <span className="flex items-center gap-2">
            <span className="text-brand-strong">OUT</span>
            {t(STEPS[STEPS.length - 1].titleKey)}
          </span>
          <span className="tabular-nums">{pad(Math.round(((step + 1) / STEPS.length) * 100))}%</span>
        </div>
        <div className="relative mt-3 aspect-[16/6] overflow-hidden rounded-xl bg-canvas">
          <AnimatePresence initial={false}>
            <motion.div
              key={frame}
              className="absolute inset-0"
              initial={{ clipPath: 'inset(0% 100% 0% 0%)' }}
              animate={{ clipPath: 'inset(0% 0% 0% 0%)' }}
              exit={{ opacity: 0, transition: { delay: SWEEP_S, duration: 0.01 } }}
              transition={{ duration: SWEEP_S, ease: EASE_IN_OUT }}
            >
              <Image src={COVERS[OUTPUT_FRAMES[frame]]} alt="" fill sizes="460px" className="object-cover object-[50%_22%]" />
              <motion.span
                className="absolute inset-y-0 w-[2px] bg-white shadow-[0_0_18px_4px_rgb(var(--m-brand-strong)/0.7)]"
                initial={{ left: '0%', opacity: 1 }}
                animate={{ left: '100%', opacity: [1, 1, 0] }}
                transition={{ duration: SWEEP_S, ease: EASE_IN_OUT, opacity: { duration: SWEEP_S, times: [0, 0.85, 1] } }}
              />
            </motion.div>
          </AnimatePresence>
          <div className="absolute inset-0 bg-gradient-to-t from-canvas/70 via-transparent to-transparent" />
          <motion.span
            className="absolute bottom-0 left-0 h-[2px] bg-gradient-to-r from-brand-strong to-brand"
            animate={{ width: `${((step + 1) / STEPS.length) * 100}%` }}
            transition={{ duration: DURATION.base, ease: EASE_IN_OUT }}
          />
        </div>
      </div>
    </div>
  );
}
