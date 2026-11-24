'use client';

import { Check } from 'lucide-react';
import { AnimatePresence, animate, motion, useMotionValue, useReducedMotion, useTransform } from 'motion/react';
import Image from 'next/image';
import { useEffect, useState, type ReactNode } from 'react';
import type { Translate } from '@/lib/i18n';
import { GradientText, cn } from '@/ui';
import { COVERS } from '../landing/data';

/** Covers shown as the rendered draft (the high-resolution ones). */
const FRAMES = [6, 0, 3, 7, 1] as const;
const RENDER_S = 5;
const HOLD_MS = 1400;
const mono = 'font-label text-[10px] uppercase tracking-[0.18em]';

/**
 * Desktop brand side of the login page: a product stage rather than a cover
 * wall. Slow violet mesh light over a perspective floor that flows towards the
 * viewer; a glass project card renders draft after draft with two satellite
 * chips, the whole group swaying in 3D on its own. Decorative; static under
 * reduced motion.
 */
export function BrandStage({ t }: { t: Translate }) {
  const reduced = Boolean(useReducedMotion());

  return (
    <aside aria-hidden className="relative hidden p-3 lg:block">
      <div className="relative h-full overflow-hidden rounded-[32px] border border-line bg-canvas [perspective:1400px]">
        <MeshLight reduced={reduced} />
        <FlowingFloor reduced={reduced} />
        <div className="absolute inset-x-0 top-0 h-40 bg-gradient-to-b from-canvas/80 to-transparent" />
        <div className="absolute inset-x-0 bottom-0 h-[34%] bg-gradient-to-t from-canvas via-canvas/85 to-transparent" />

        {/* The floating composition */}
        <div className="absolute inset-x-0 top-[8%] flex h-[56%] items-center justify-center">
          <motion.div
            className="relative w-[min(440px,64%)] [transform-style:preserve-3d]"
            initial={{ rotateX: 10, rotateY: -12 }}
            animate={reduced ? undefined : { rotateX: [10, 6, 10], rotateY: [-12, 6, -12] }}
            transition={{ duration: 16, ease: 'easeInOut', repeat: Infinity }}
          >
            <RenderCard t={t} reduced={reduced} />
            <Float className="-right-[22%] -top-[12%]" depth={70} delay={0} reduced={reduced}>
              <CharactersChip t={t} />
            </Float>
            <Float className="-bottom-[14%] -left-[20%]" depth={110} delay={1.2} reduced={reduced}>
              <ScenesChip t={t} reduced={reduced} />
            </Float>
          </motion.div>
        </div>

        <div className="relative flex h-full flex-col justify-between p-10 xl:p-12">
          <Image src="/mithril.png" alt="" width={140} height={35} className="h-6 w-auto self-start" />
          <div>
            <p className="font-display text-[clamp(2.75rem,4.5vw,4.25rem)] font-medium leading-[0.92] tracking-[-0.035em] text-ink">
              {t('mithril_home_hero_title_line1')}
              <br />
              <GradientText className="italic">{t('mithril_home_hero_title_emphasis')}</GradientText>
            </p>
            <p className="mt-5 max-w-sm text-body text-ink-muted">{t('mithril_home_hero_subtitle')}</p>
          </div>
        </div>
      </div>
    </aside>
  );
}

/** Three soft lights drifting slowly. */
function MeshLight({ reduced }: { reduced: boolean }) {
  const blobs = [
    { className: 'left-[-15%] top-[-10%] size-[520px] bg-[rgb(var(--m-brand)/0.45)]', path: { x: [0, 60, 0], y: [0, 40, 0] }, duration: 22 },
    { className: 'right-[-20%] top-[20%] size-[460px] bg-[rgb(99_102_241/0.35)]', path: { x: [0, -50, 0], y: [0, 60, 0] }, duration: 26 },
    { className: 'bottom-[5%] left-[20%] size-[420px] bg-[rgb(217_70_239/0.22)]', path: { x: [0, 40, 0], y: [0, -40, 0] }, duration: 30 },
  ];
  return (
    <>
      {blobs.map((blob, i) => (
        <motion.span
          key={i}
          className={cn('absolute rounded-full blur-[90px]', blob.className)}
          animate={reduced ? undefined : blob.path}
          transition={{ duration: blob.duration, ease: 'easeInOut', repeat: Infinity }}
        />
      ))}
    </>
  );
}

/** A grid floor in perspective, its lines flowing towards the viewer. */
function FlowingFloor({ reduced }: { reduced: boolean }) {
  return (
    <div className="absolute inset-x-[-30%] bottom-[28%] h-[50%] origin-bottom [transform:perspective(700px)_rotateX(64deg)] [mask-image:linear-gradient(to_top,transparent,black_30%,black_55%,transparent_92%)]">
      <motion.div
        className="absolute inset-0 bg-[linear-gradient(rgb(168_147_255/0.16)_1px,transparent_1px),linear-gradient(90deg,rgb(168_147_255/0.16)_1px,transparent_1px)] bg-[size:56px_56px]"
        animate={reduced ? undefined : { backgroundPositionY: ['0px', '56px'] }}
        transition={{ duration: 2.8, ease: 'linear', repeat: Infinity }}
      />
    </div>
  );
}

/** A satellite that floats at its own depth and pace. */
function Float({ className, depth, delay, reduced, children }: { className: string; depth: number; delay: number; reduced: boolean; children: ReactNode }) {
  return (
    <motion.div
      className={cn('absolute', className)}
      style={{ z: depth }}
      animate={reduced ? undefined : { y: [0, -10, 0] }}
      transition={{ duration: 6, ease: 'easeInOut', repeat: Infinity, delay }}
    >
      {children}
    </motion.div>
  );
}

const glass = 'rounded-[20px] border border-white/12 bg-[rgb(255_255_255/0.05)] shadow-[inset_0_1px_0_rgb(255_255_255/0.1),0_30px_60px_-30px_rgb(0_0_0/0.8)] backdrop-blur-xl';

/**
 * The project card: the next draft is rendered across the previous one, left
 * to right in step with the progress bar (a glowing head marks the edge);
 * when it reaches 100% it is marked done, held, and the next one starts.
 */
function RenderCard({ t, reduced }: { t: Translate; reduced: boolean }) {
  const [frame, setFrame] = useState(0);
  const [done, setDone] = useState(reduced);
  const progress = useMotionValue(reduced ? 100 : 0);
  const width = useTransform(progress, (v) => `${v}%`);
  const label = useTransform(progress, (v) => `${Math.round(v)}%`);
  const reveal = useTransform(progress, (v) => `inset(0% ${100 - v}% 0% 0%)`);
  const headOpacity = useTransform(progress, [0, 2, 97, 100], [0, 1, 1, 0]);
  const previous = (frame + FRAMES.length - 1) % FRAMES.length;

  useEffect(() => {
    if (reduced) return;
    let hold: number | undefined;
    setDone(false);
    progress.set(0);
    const controls = animate(progress, 100, {
      duration: RENDER_S,
      ease: [0.45, 0.05, 0.55, 0.95],
      onComplete: () => {
        setDone(true);
        hold = window.setTimeout(() => setFrame((f) => (f + 1) % FRAMES.length), HOLD_MS);
      },
    });
    return () => {
      controls.stop();
      window.clearTimeout(hold);
    };
  }, [frame, reduced, progress]);

  return (
    <div className={cn(glass, 'p-3')}>
      <div className="relative aspect-[16/10] overflow-hidden rounded-[14px] bg-canvas">
        {/* Last draft, dimmed, under the one being rendered */}
        <Image src={COVERS[FRAMES[previous]]} alt="" fill sizes="440px" className="object-cover object-[50%_25%] opacity-30 saturate-50" />
        <motion.div className="absolute inset-0" style={{ clipPath: reveal }}>
          <Image src={COVERS[FRAMES[frame]]} alt="" fill sizes="440px" className="object-cover object-[50%_25%]" />
        </motion.div>
        <motion.span
          className="absolute inset-y-0 w-[2px] -translate-x-1/2 bg-white shadow-[0_0_20px_5px_rgb(var(--m-brand-strong)/0.75)]"
          style={{ left: width, opacity: headOpacity }}
        />
        <span className={cn('absolute left-3 top-3 rounded-full border border-white/15 bg-canvas/60 px-2.5 py-1 text-white/80 backdrop-blur-md', mono)}>
          EP.{String(frame + 1).padStart(2, '0')}
        </span>
      </div>
      <div className="flex items-center justify-between gap-3 px-1.5 pb-1 pt-3.5">
        <p className="truncate text-small font-medium text-ink">{t('mithril_home_step5_title')}</p>
        <AnimatePresence mode="wait" initial={false}>
          {done ? (
            <motion.span
              key="done"
              initial={{ scale: 0.6, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              exit={{ scale: 0.6, opacity: 0 }}
              className="flex size-6 shrink-0 items-center justify-center rounded-full bg-status-completed/15 text-status-completed"
            >
              <Check className="size-3.5" strokeWidth={3} />
            </motion.span>
          ) : (
            <motion.span key="pct" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className={cn('shrink-0 tabular-nums text-brand-strong', mono)}>
              {label}
            </motion.span>
          )}
        </AnimatePresence>
      </div>
      <div className="mx-1.5 mb-1.5 mt-2 h-1 overflow-hidden rounded-full bg-white/10">
        <motion.span className="block h-full rounded-full bg-gradient-to-r from-brand-strong to-brand" style={{ width }} />
      </div>
    </div>
  );
}

function CharactersChip({ t }: { t: Translate }) {
  return (
    <div className={cn(glass, 'flex items-center gap-3 px-3.5 py-3')}>
      <span className="flex -space-x-2.5">
        {[1, 4, 7].map((c) => (
          <span key={c} className="relative size-8 overflow-hidden rounded-full border-2 border-canvas">
            <Image src={COVERS[c]} alt="" fill sizes="32px" className="object-cover object-[50%_20%]" />
          </span>
        ))}
      </span>
      <span>
        <span className={cn('block text-ink-subtle', mono)}>{t('mithril_home_feature1_fmt1')}</span>
        <span className="block text-title-md font-semibold leading-tight text-ink">12</span>
      </span>
    </div>
  );
}

function ScenesChip({ t, reduced }: { t: Translate; reduced: boolean }) {
  const bars = [0.45, 0.8, 0.6, 1, 0.7, 0.9];
  return (
    <div className={cn(glass, 'flex items-end gap-4 px-4 py-3.5')}>
      <span>
        <span className={cn('block text-ink-subtle', mono)}>{t('mithril_home_feature1_fmt3')}</span>
        <span className="block text-title-md font-semibold leading-tight text-ink">48</span>
      </span>
      <span className="flex h-9 items-end gap-1">
        {bars.map((h, i) => (
          <motion.span
            key={i}
            className="w-1.5 origin-bottom rounded-full bg-gradient-to-t from-brand to-brand-strong"
            style={{ height: `${h * 100}%` }}
            animate={reduced ? undefined : { scaleY: [1, 0.55, 1] }}
            transition={{ duration: 1.8, ease: 'easeInOut', repeat: Infinity, delay: i * 0.15 }}
          />
        ))}
      </span>
    </div>
  );
}
