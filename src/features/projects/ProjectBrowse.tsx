'use client';

import { ChevronLeft, ChevronRight, Play, Plus, Settings2, type LucideIcon } from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import Image from 'next/image';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import type { TypeCategory } from '@/components/Mithril/ProjectListPage';
import type { ProjectMetadata } from '@/components/Mithril/services/firestore';
import type { Language } from '@/components/Types';
import { interpolate, type Translate } from '@/lib/i18n';
import { Button, Skeleton, cn } from '@/ui';
import { GUTTER } from '@/features/app/AppShell';
import { ProjectArtwork, ProjectCard, type ProjectItemProps } from './ProjectItems';
import { CATEGORY_UI, formatRelative, isCompleted, stageLabel, toDate } from './projectDisplay';

/* ───────────────────────────── Billboard ───────────────────────────── */

type BillboardProps = {
  project: ProjectMetadata;
  category?: TypeCategory;
  t: Translate;
  language: Language;
  onOpen: () => void;
  onSettings: () => void;
  onWatch: () => void;
};

const BILLBOARD_FRAME =
  'relative isolate overflow-hidden rounded-3xl border border-white/[0.06] bg-surface shadow-[0_40px_90px_-40px_rgb(0_0_0/0.95)] aspect-[4/5] min-h-[420px] max-h-[76vh] w-full sm:aspect-[16/9] lg:aspect-[21/9] lg:min-h-[460px]';

/**
 * The most recently edited project, large: its artwork full bleed with a slow push-in,
 * the name as a title, where it stands, and the actions to pick it back up.
 */
export function ProjectBillboard({ project, category, t, language, onOpen, onSettings, onWatch }: BillboardProps) {
  const reduce = useReducedMotion();
  const titleId = useId();
  const completed = isCompleted(project);
  const edited = toDate(project.updatedAt);
  const ui = category ? CATEGORY_UI[category] : undefined;
  const meta = [
    ui ? t(ui.labelKey) : null,
    completed ? t('mithril_projects_progress_completed') : stageLabel(project.projectType, project.currentStage, language),
    interpolate(t('mithril_projects_edited'), { time: formatRelative(edited, language) }),
  ].filter(Boolean);

  return (
    <section aria-labelledby={titleId} className={GUTTER}>
      <div className={BILLBOARD_FRAME}>
        <motion.div
          key={project.id}
          className="absolute inset-0"
          initial={reduce ? false : { scale: 1.08, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          transition={reduce ? { duration: 0 } : { scale: { duration: 14, ease: [0.16, 1, 0.3, 1] }, opacity: { duration: 0.8 } }}
        >
          <ProjectArtwork project={project} category={category} variant="hero" sizes="100vw" priority />
        </motion.div>
        {/* Grade: dark from the left for the copy, dark at the bottom for the next row */}
        <div aria-hidden className="absolute inset-0 bg-[linear-gradient(90deg,rgb(var(--m-canvas)/0.92)_0%,rgb(var(--m-canvas)/0.55)_38%,transparent_70%)]" />
        <div aria-hidden className="absolute inset-0 bg-[linear-gradient(0deg,rgb(var(--m-canvas)/0.95)_0%,rgb(var(--m-canvas)/0.35)_35%,transparent_60%)]" />

        <motion.div
          key={`${project.id}-copy`}
          className="absolute inset-x-0 bottom-0 flex max-w-3xl flex-col gap-4 p-6 sm:p-10 lg:p-14"
          initial={reduce ? false : { opacity: 0, y: 18 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.7, ease: [0.16, 1, 0.3, 1], delay: 0.1 }}
        >
          <p className="font-label text-[11px] uppercase tracking-[0.24em] text-brand-strong">{t('mithril_projects_hero_eyebrow')}</p>
          <h2 id={titleId} className="line-clamp-2 text-balance font-display text-[clamp(2rem,4.6vw,4.25rem)] font-medium leading-[1.02] tracking-[-0.02em] text-ink [text-shadow:0_2px_30px_rgb(0_0_0/0.5)]">
            {project.name}
          </h2>
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-small font-medium text-ink">
            {meta.map((item, i) => (
              <span key={i} className="inline-flex items-center gap-2">
                {i > 0 && <span aria-hidden className="text-ink-subtle">•</span>}
                {item}
              </span>
            ))}
          </p>
          <div className="mt-1 flex flex-wrap items-center gap-2.5">
            <Button onClick={onOpen} className="h-11 bg-none bg-white px-6 text-canvas shadow-[0_8px_30px_-8px_rgb(255_255_255/0.45)] hover:bg-white/90 hover:brightness-100">
              <Play fill="currentColor" />
              {t('mithril_projects_hero_continue')}
            </Button>
            {completed && (
              <Button variant="secondary" onClick={onWatch} className="h-11 bg-canvas/50 px-5 backdrop-blur-xl">
                <Play />
                {t('mithril_projects_action_watch')}
              </Button>
            )}
            <Button variant="secondary" onClick={onSettings} className="h-11 bg-canvas/50 px-5 backdrop-blur-xl">
              <Settings2 />
              {t('mithril_projects_action_settings')}
            </Button>
          </div>
        </motion.div>
      </div>
    </section>
  );
}

/** No project in this view yet: the same frame, inviting the first one. */
export function EmptyBillboard({ t, title, onCreate }: { t: Translate; title: string; onCreate: () => void }) {
  return (
    <section className={GUTTER}>
      <div className={BILLBOARD_FRAME}>
        <Image src="/samples/thumbnails/리더-읽는 자.webp" alt="" fill sizes="100vw" priority className="object-cover opacity-50" />
        <div aria-hidden className="absolute inset-0 bg-[linear-gradient(90deg,rgb(var(--m-canvas)/0.95)_0%,rgb(var(--m-canvas)/0.6)_45%,rgb(var(--m-canvas)/0.2)_100%)]" />
        <div aria-hidden className="absolute -left-20 bottom-0 size-[480px] rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand)/0.35),transparent)] blur-2xl" />
        <div className="absolute inset-x-0 bottom-0 flex max-w-2xl flex-col gap-4 p-6 sm:p-10 lg:p-14">
          <p className="font-label text-[11px] uppercase tracking-[0.24em] text-brand-strong">{t('mithril_app_promo_eyebrow')}</p>
          <h2 className="font-display text-[clamp(2.25rem,5vw,4.25rem)] font-medium leading-[0.95] tracking-[-0.02em] text-ink">{title}</h2>
          <p className="max-w-lg text-body-lg text-ink-muted">{t('mithril_app_promo_body')}</p>
          <div className="mt-1">
            {/* Label stays English everywhere (product request). */}
            <Button onClick={onCreate} className="group h-11 px-6 shadow-glow">
              <Plus className="transition-transform duration-300 ease-out-expo group-hover:rotate-90" />
              New Project
            </Button>
          </div>
        </div>
      </div>
    </section>
  );
}

/* ───────────────────────────── Rows ───────────────────────────── */

const ROW_ITEM = 'w-[74vw] shrink-0 snap-start sm:w-[44vw] md:w-[31vw] lg:w-[23.6vw] xl:w-[18.9vw] 2xl:w-[15.7vw]';

/**
 * A titled, horizontally scrolling row of poster cards. Arrow buttons page through it
 * on wide screens (shown on hover or focus); touch and trackpads scroll it directly.
 */
export function ProjectCarousel({
  title,
  icon: Icon,
  projects,
  itemProps,
  onSeeAll,
  t,
}: {
  title: string;
  icon?: LucideIcon;
  projects: ProjectMetadata[];
  itemProps: (project: ProjectMetadata) => ProjectItemProps;
  /** "See all": opens the full, filterable list scoped to this row. */
  onSeeAll?: () => void;
  t: Translate;
}) {
  const id = useId();
  const reduce = useReducedMotion();
  const scroller = useRef<HTMLUListElement>(null);
  const [edges, setEdges] = useState({ start: true, end: true });

  const measure = useCallback(() => {
    const el = scroller.current;
    if (!el) return;
    setEdges({ start: el.scrollLeft <= 4, end: el.scrollLeft + el.clientWidth >= el.scrollWidth - 4 });
  }, []);

  useEffect(() => {
    measure();
    const el = scroller.current;
    el?.addEventListener('scroll', measure, { passive: true });
    window.addEventListener('resize', measure);
    return () => {
      el?.removeEventListener('scroll', measure);
      window.removeEventListener('resize', measure);
    };
  }, [measure, projects.length]);

  const page = (direction: 1 | -1) => {
    const el = scroller.current;
    if (!el || typeof el.scrollBy !== 'function') return;
    el.scrollBy({ left: direction * el.clientWidth * 0.85, behavior: reduce ? 'auto' : 'smooth' });
  };

  const arrow = 'absolute inset-y-4 z-20 hidden w-12 items-center justify-center text-ink opacity-0 outline-none transition-opacity duration-200 group-hover/row:opacity-100 focus-visible:opacity-100 md:flex lg:w-14 [&_svg]:size-7 [&_svg]:transition-transform hover:[&_svg]:scale-125';

  return (
    <section aria-labelledby={id} className="relative">
      <div className={cn('flex items-center justify-between gap-4', GUTTER)}>
        <h2 id={id} className="flex min-w-0 items-center gap-2.5 text-title-md font-semibold text-ink">
          {Icon && (
            <span aria-hidden className="flex size-8 shrink-0 items-center justify-center rounded-xl border border-white/[0.08] bg-white/[0.05] text-brand-strong [&_svg]:size-4">
              <Icon />
            </span>
          )}
          <span className="truncate">{title}</span>
          <span className="shrink-0 rounded-full bg-white/[0.06] px-2 py-0.5 text-[12px] font-medium tabular-nums text-ink-muted">{projects.length}</span>
        </h2>
        {onSeeAll && (
          <button
            type="button"
            onClick={onSeeAll}
            aria-label={`${t('mithril_projects_see_all')}: ${title}`}
            className="group inline-flex h-8 shrink-0 items-center gap-1 rounded-full px-3 text-small font-medium text-ink-muted outline-none transition-colors hover:bg-white/[0.06] hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70"
          >
            {t('mithril_projects_see_all')}
            <ChevronRight className="size-4 transition-transform duration-200 group-hover:translate-x-0.5" aria-hidden />
          </button>
        )}
      </div>
      <div className="group/row relative">
        <ul ref={scroller} className={cn('no-scrollbar flex snap-x snap-mandatory gap-3 overflow-x-auto py-4 scroll-px-4 sm:scroll-px-8 lg:scroll-px-12', GUTTER)}>
          {projects.map((project) => (
            <li key={project.id} className={ROW_ITEM}>
              {/* Rows are for picking a project up; selecting happens in "All projects". */}
              <ProjectCard {...itemProps(project)} selectMode={false} selected={false} />
            </li>
          ))}
        </ul>
        {!edges.start && (
          <button type="button" aria-label={t('mithril_projects_row_prev')} onClick={() => page(-1)} className={cn(arrow, 'left-0 rounded-r-xl bg-gradient-to-r from-canvas/90 to-canvas/0')}>
            <ChevronLeft aria-hidden />
          </button>
        )}
        {!edges.end && (
          <button type="button" aria-label={t('mithril_projects_row_next')} onClick={() => page(1)} className={cn(arrow, 'right-0 rounded-l-xl bg-gradient-to-l from-canvas/90 to-canvas/0')}>
            <ChevronRight aria-hidden />
          </button>
        )}
      </div>
    </section>
  );
}

export function BrowseSkeleton() {
  return (
    <div aria-hidden className="space-y-10">
      <div className={GUTTER}>
        <Skeleton className="aspect-[4/5] min-h-[420px] max-h-[76vh] w-full rounded-3xl sm:aspect-[16/9] lg:aspect-[21/9]" />
      </div>
      {[0, 1].map((row) => (
        <div key={row} className="space-y-4">
          <div className={GUTTER}>
            <Skeleton className="h-5 w-48 rounded-md" />
          </div>
          <div className={cn('flex gap-3 overflow-hidden', GUTTER)}>
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className={cn('aspect-video rounded-xl', ROW_ITEM)} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
