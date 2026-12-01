'use client';

import { ArrowUpRight, Check, CircleCheck, Copy, MoreHorizontal, Play, Settings2, Trash2 } from 'lucide-react';
import Image from 'next/image';
import { useId, useState, type CSSProperties } from 'react';
import type { TypeCategory } from '@/components/Mithril/ProjectListPage';
import type { ProjectMetadata } from '@/components/Mithril/services/firestore';
import type { Language } from '@/components/Types';
import { interpolate, type Translate } from '@/lib/i18n';
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger, Skeleton, Spinner, cn } from '@/ui';
import { CATEGORY_UI, formatDate, formatDateTime, formatRelative, isCompleted, stageLabel, toDate } from './projectDisplay';
import { useHoverPreview } from './hoverPreviewContext';
import { VideoFrame, formatDuration } from './media';

export type ProjectItemProps = {
  project: ProjectMetadata;
  category?: TypeCategory;
  t: Translate;
  language: Language;
  selectMode: boolean;
  selected: boolean;
  busy: 'copying' | 'deleting' | null;
  onOpen: () => void;
  onToggleSelect: () => void;
  onWatch: () => void;
  onSettings: () => void;
  onCopy: () => void;
  onDelete: () => void;
  /** Project deletion is unavailable for now (D-4): Delete is shown disabled, with the reason. */
  deleteUnavailable?: boolean;
};

/* ───────────────────────────── Shared pieces ───────────────────────────── */

/**
 * The project's cover, in layers: artwork in its type's colours, then — for a finished
 * project — a still from its final video, then the thumbnail chosen in the studio
 * (`thumbnailRef`) on top when there is one. No extra reads: both come from the project.
 */
export function ProjectArtwork({
  project,
  category,
  sizes,
  variant = 'card',
  priority = false,
  onDuration,
}: {
  project: ProjectMetadata;
  category?: TypeCategory;
  sizes: string;
  /** `thumb`: list-row thumbnail. `card`: grid and row cards. `hero`: the billboard. */
  variant?: 'thumb' | 'card' | 'hero';
  priority?: boolean;
  /** Length of the final video, once its metadata has loaded. */
  onDuration?: (seconds: number) => void;
}) {
  const compact = variant === 'thumb';
  const [imageFailed, setImageFailed] = useState(false);
  const [videoFailed, setVideoFailed] = useState(false);
  const ui = category ? CATEGORY_UI[category] : undefined;
  const Icon = ui?.icon;
  const [a, b] = ui?.art ?? ['124 92 255', '67 56 202'];
  const hasImage = Boolean(project.thumbnailRef) && !imageFailed;
  const hasVideo = Boolean(project.finalVideoUrl) && !videoFailed;
  const zoom = 'transition-transform duration-700 ease-out-expo group-hover:scale-[1.04] motion-reduce:transition-none [html[data-scrolling]_&]:scale-100';

  const initial = Array.from(project.name.trim())[0]?.toUpperCase() ?? '';
  return (
    <>
      {!hasImage && (
    <div
      aria-hidden
      className="absolute inset-0 overflow-hidden bg-surface-raised"
      style={
        {
          backgroundImage: `radial-gradient(120% 95% at 12% 0%, rgb(${a} / 0.55), transparent 58%), radial-gradient(90% 90% at 100% 100%, rgb(${b} / 0.5), transparent 60%), linear-gradient(160deg, rgb(var(--m-surface-raised)), rgb(var(--m-canvas)))`,
        } as CSSProperties
      }
    >
      {/* Fine grid, like a storyboard sheet */}
      <div className="absolute inset-0 opacity-[0.07] [background-image:linear-gradient(rgb(255_255_255)_1px,transparent_1px),linear-gradient(90deg,rgb(255_255_255)_1px,transparent_1px)] [background-size:28px_28px] [mask-image:radial-gradient(ellipse_at_center,black,transparent_75%)]" />
      {!compact && (
        <span
          className={cn(
            'absolute select-none font-display font-medium leading-none text-white/[0.09] transition-transform duration-700 ease-out-expo',
            variant === 'hero' ? '-bottom-16 right-[6%] text-[clamp(14rem,32vw,30rem)]' : '-bottom-6 left-4 text-[7.5rem] group-hover:-translate-y-1',
          )}
        >
          {initial}
        </span>
      )}
      {Icon && (
        <span
          className={cn(
            'absolute flex items-center justify-center rounded-full border border-white/15 bg-white/[0.08] text-white/85 shadow-[0_8px_32px_-8px_rgb(0_0_0/0.6)] backdrop-blur-md',
            compact
              ? 'inset-0 m-auto size-7 [&_svg]:size-3.5'
              : variant === 'hero'
                ? 'right-[8%] top-[22%] size-20 [&_svg]:size-8'
                : 'right-4 top-1/2 size-12 -translate-y-1/2 [&_svg]:size-5',
          )}
        >
          <Icon />
        </span>
      )}
    </div>
      )}
      {hasVideo && (
        <VideoFrame src={project.finalVideoUrl!} onDuration={onDuration} onError={() => setVideoFailed(true)} className={cn(hasImage && 'invisible', zoom)} />
      )}
      {hasImage && (
        <Image
          src={project.thumbnailRef!}
          alt=""
          fill
          sizes={sizes}
          unoptimized
          priority={priority}
          onError={() => setImageFailed(true)}
          className={cn('object-cover', zoom)}
        />
      )}
    </>
  );
}

export function SelectCheckbox({ checked, onChange, label, className }: { checked: boolean; onChange: () => void; label: string; className?: string }) {
  return (
    <label
      className={cn(
        'relative z-10 flex size-6 shrink-0 cursor-pointer items-center justify-center rounded-lg border transition-[background-color,border-color,box-shadow] duration-200',
        'has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-brand-strong/70 has-[:focus-visible]:ring-offset-2 has-[:focus-visible]:ring-offset-canvas',
        checked
          ? 'border-transparent bg-brand-gradient text-white shadow-[0_4px_14px_-4px_rgb(var(--m-brand)/0.9)]'
          : 'border-white/35 bg-canvas/60 text-transparent backdrop-blur-md hover:border-white/70',
        className,
      )}
    >
      <input type="checkbox" checked={checked} onChange={onChange} aria-label={label} className="absolute inset-0 cursor-pointer opacity-0" />
      <Check className="size-3.5" strokeWidth={3} aria-hidden />
    </label>
  );
}

export function ProjectActionsMenu({
  t,
  name,
  completed,
  copying,
  deleting,
  onOpen,
  onWatch,
  onSettings,
  onCopy,
  onDelete,
  deleteUnavailable = false,
  className,
}: {
  t: Translate;
  name: string;
  completed: boolean;
  copying: boolean;
  deleting: boolean;
  onOpen: () => void;
  onWatch: () => void;
  onSettings: () => void;
  onCopy: () => void;
  onDelete: () => void;
  deleteUnavailable?: boolean;
  className?: string;
}) {
  return (
    <Menu modal={false}>
      <MenuTrigger
        aria-label={`${t('mithril_projects_actions')}: ${name}`}
        className={cn(
          'relative z-10 flex size-8 items-center justify-center rounded-full text-ink-muted outline-none transition-[color,background-color,box-shadow] duration-200',
          'hover:bg-white/[0.1] hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70',
          'data-[state=open]:bg-white/[0.12] data-[state=open]:text-ink',
          className,
        )}
      >
        <MoreHorizontal className="size-[18px]" aria-hidden />
      </MenuTrigger>
      <MenuContent className="w-60">
        <MenuItem icon={<ArrowUpRight />} onSelect={onOpen}>
          {t('mithril_projects_action_open')}
        </MenuItem>
        {completed && (
          <MenuItem icon={<Play />} onSelect={onWatch}>
            {t('mithril_projects_action_watch')}
          </MenuItem>
        )}
        <MenuItem icon={<Settings2 />} onSelect={onSettings}>
          {t('mithril_projects_action_settings')}
        </MenuItem>
        <MenuItem icon={<Copy />} disabled={copying} onSelect={onCopy}>
          {t('mithril_projects_action_copy')}
        </MenuItem>
        <MenuSeparator />
        {deleteUnavailable ? (
          <MenuItem icon={<Trash2 />} disabled title={t('mithril_projects_delete_unavailable')}>
            {t('mithril_projects_delete_unavailable_short')}
          </MenuItem>
        ) : (
          <MenuItem tone="danger" icon={<Trash2 />} disabled={deleting} onSelect={onDelete}>
            {t('mithril_projects_action_delete')}
          </MenuItem>
        )}
      </MenuContent>
    </Menu>
  );
}

function BusyVeil({ busy, t, rounded }: { busy: ProjectItemProps['busy']; t: Translate; rounded: string }) {
  if (!busy) return null;
  return (
    <div role="status" className={cn('absolute inset-0 z-20 flex items-center justify-center gap-2 bg-canvas/70 text-small font-medium text-ink backdrop-blur-sm', rounded)}>
      <Spinner className="size-4" />
      {t(busy === 'copying' ? 'mithril_projects_copying' : 'mithril_projects_deleting')}
    </div>
  );
}

function CategoryChip({ category, t, className }: { category?: TypeCategory; t: Translate; className?: string }) {
  if (!category) return null;
  const { icon: Icon, labelKey } = CATEGORY_UI[category];
  return (
    <span className={cn('inline-flex h-6 items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 text-[12px] font-medium', className)}>
      <Icon className="size-3.5" aria-hidden />
      {t(labelKey)}
    </span>
  );
}

/* ───────────────────────────── Poster card ───────────────────────────── */

/**
 * Landscape poster: the artwork fills the card, the name and state sit on a scrim at
 * the bottom. Used in the rows, the "All projects" grid and search results. The whole
 * card opens the project (or toggles it in select mode); the actions menu and Watch
 * sit above that hit area.
 */
export function ProjectCard(props: ProjectItemProps) {
  const { project, category, t, language, selectMode, selected, busy, onOpen, onToggleSelect } = props;
  const titleId = useId();
  const metaId = useId();
  const completed = isCompleted(project);
  const edited = toDate(project.updatedAt);
  const stage = stageLabel(project.projectType, project.currentStage, language);
  const [duration, setDuration] = useState<number>();
  const hover = useHoverPreview(props, duration);

  return (
    <article
      {...hover}
      className={cn(
        'group relative isolate aspect-video overflow-hidden rounded-xl border bg-surface shadow-card',
        'transition-[transform,box-shadow,border-color] duration-300 ease-out-expo motion-reduce:transition-none',
        'hover:z-10 hover:scale-[1.03] hover:shadow-[0_28px_56px_-20px_rgb(0_0_0/0.85),0_0_0_1px_rgb(255_255_255/0.14)] motion-reduce:hover:scale-100',
        // No hover look while the page or a row is scrolling (set by HoverPreviewProvider).
        '[html[data-scrolling]_&]:scale-100 [html[data-scrolling]_&]:shadow-card',
        'focus-within:z-10',
        selected ? 'border-brand-strong/80 shadow-[0_0_0_2px_rgb(var(--m-brand-strong)/0.55)]' : 'border-white/[0.06]',
      )}
    >
      <ProjectArtwork
        project={project}
        category={category}
        onDuration={setDuration}
        sizes="(min-width: 1536px) 18vw, (min-width: 1024px) 24vw, (min-width: 640px) 45vw, 80vw"
      />
      <div aria-hidden className="absolute inset-0 bg-[linear-gradient(180deg,rgb(var(--m-canvas)/0.35)_0%,transparent_26%,transparent_48%,rgb(var(--m-canvas)/0.72)_74%,rgb(var(--m-canvas)/0.96)_100%)]" />

      {/* A finished project reads as something to watch: a play mark on hover */}
      {completed && !selectMode && (
        <span
          aria-hidden
          className="pointer-events-none absolute left-1/2 top-[42%] z-[6] flex size-12 -translate-x-1/2 -translate-y-1/2 scale-90 items-center justify-center rounded-full border border-white/60 bg-canvas/35 text-white opacity-0 backdrop-blur-md transition-[opacity,transform] duration-300 ease-out-expo group-hover:scale-100 group-hover:opacity-100 [html[data-scrolling]_&]:opacity-0"
        >
          <Play className="ml-0.5 size-5" fill="currentColor" />
        </span>
      )}

      {/* Top: type or selection, actions */}
      <div className="pointer-events-none absolute inset-x-2.5 top-2.5 z-10 flex items-center justify-between gap-2">
        {selectMode ? (
          <span className="pointer-events-auto">
            <SelectCheckbox checked={selected} onChange={onToggleSelect} label={`${t('mithril_projects_select_item')}: ${project.name}`} />
          </span>
        ) : (
          <CategoryChip category={category} t={t} className="h-6 bg-canvas/60 px-2 text-[11px] text-ink backdrop-blur-md" />
        )}
        {!selectMode && (
          <span className="pointer-events-auto opacity-0 transition-opacity duration-200 group-hover:opacity-100 group-focus-within:opacity-100 [@media(hover:none)]:opacity-100 [html[data-scrolling]_&]:opacity-0">
            <ProjectActionsMenu
              t={t}
              name={project.name}
              completed={completed}
              copying={busy === 'copying'}
              deleting={busy === 'deleting'}
              onOpen={props.onOpen}
              onWatch={props.onWatch}
              onSettings={props.onSettings}
              onCopy={props.onCopy}
              onDelete={props.onDelete}
              deleteUnavailable={props.deleteUnavailable}
              className="border border-white/10 bg-canvas/60 backdrop-blur-md data-[state=open]:opacity-100"
            />
          </span>
        )}
      </div>

      {/* Bottom: name, then where it stands */}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 z-10 flex flex-col gap-1 p-3 sm:p-3.5">
        <h3 id={titleId} className="line-clamp-1 text-body font-semibold text-ink [text-shadow:0_1px_12px_rgb(0_0_0/0.6)]">
          {project.name}
        </h3>
        <div id={metaId} className="flex min-w-0 items-center gap-2 text-[12px]">
          {completed ? (
            <span className="inline-flex shrink-0 items-center gap-1 font-semibold text-status-completed">
              <CircleCheck className="size-3.5" aria-hidden />
              {t('mithril_projects_progress_completed')}
            </span>
          ) : (
            <span className="inline-flex min-w-0 items-center gap-1.5 font-medium text-ink-muted">
              <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-brand-strong shadow-[0_0_8px_rgb(var(--m-brand-strong))]" />
              <span className="truncate">{stage}</span>
            </span>
          )}
          {completed && duration ? (
            <span
              aria-label={interpolate(t('mithril_projects_duration'), { time: formatDuration(duration) })}
              className="ml-auto shrink-0 rounded-[5px] border border-white/30 bg-canvas/40 px-1.5 font-medium leading-5 tabular-nums text-ink backdrop-blur-sm"
            >
              {formatDuration(duration)}
            </span>
          ) : (
            <time dateTime={edited?.toISOString()} title={formatDateTime(edited, language)} className="ml-auto shrink-0 text-ink-subtle">
              {formatRelative(edited, language)}
            </time>
          )}
        </div>
      </div>

      {/* One full-card hit area. In select mode it toggles the selection (the checkbox is the accessible control). */}
      <button
        type="button"
        onClick={selectMode ? onToggleSelect : onOpen}
        aria-labelledby={selectMode ? undefined : titleId}
        aria-describedby={selectMode ? undefined : metaId}
        aria-hidden={selectMode || undefined}
        tabIndex={selectMode ? -1 : undefined}
        className="absolute inset-0 z-[5] rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand-strong/90"
      />
      <BusyVeil busy={busy} t={t} rounded="rounded-xl" />
    </article>
  );
}

/* ───────────────────────────── List row ───────────────────────────── */

const ROW_GRID = 'grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-4 sm:grid-cols-[auto_minmax(0,1fr)_9.5rem_auto] md:grid-cols-[auto_minmax(0,1fr)_9.5rem_9rem_auto] lg:grid-cols-[auto_minmax(0,1fr)_9.5rem_9rem_7.5rem_7.5rem_auto]';

export function ProjectListHeader({ t, selectMode }: { t: Translate; selectMode: boolean }) {
  const cell = 'font-label text-[10px] uppercase tracking-[0.18em] text-ink-subtle';
  return (
    <div aria-hidden className={cn(ROW_GRID, 'hidden px-3 pb-2 pt-1 sm:grid')}>
      <span className={cn(selectMode ? 'w-[5.5rem]' : 'w-16')} />
      <span className={cell}>{t('mithril_projects_col_name')}</span>
      <span className={cn(cell, 'hidden sm:block')}>{t('mithril_projects_col_type')}</span>
      <span className={cn(cell, 'hidden md:block')}>{t('mithril_projects_col_stage')}</span>
      <span className={cn(cell, 'hidden text-right lg:block')}>{t('mithril_projects_col_created')}</span>
      <span className={cn(cell, 'hidden text-right lg:block')}>{t('mithril_projects_col_updated')}</span>
      <span className="w-8" />
    </div>
  );
}

export function ProjectRow(props: ProjectItemProps) {
  const { project, category, t, language, selectMode, selected, busy, onOpen, onToggleSelect } = props;
  const titleId = useId();
  const completed = isCompleted(project);
  const created = toDate(project.createdAt);
  const edited = toDate(project.updatedAt);
  const stage = stageLabel(project.projectType, project.currentStage, language);

  return (
    <div
      className={cn(
        ROW_GRID,
        'group relative isolate rounded-xl px-3 py-2.5 transition-colors duration-200',
        selected ? 'bg-brand/[0.1]' : 'hover:bg-white/[0.035]',
      )}
    >
      <div className="flex items-center gap-3">
        {selectMode && <SelectCheckbox checked={selected} onChange={onToggleSelect} label={`${t('mithril_projects_select_item')}: ${project.name}`} />}
        <div className="relative h-10 w-16 shrink-0 overflow-hidden rounded-lg border border-line">
          <ProjectArtwork project={project} category={category} sizes="64px" variant="thumb" />
        </div>
      </div>

      <div className="min-w-0">
        <p id={titleId} className="truncate text-body font-medium text-ink">
          {project.name}
        </p>
        {/* Phones: the columns collapse into one line under the name */}
        <p className="truncate text-small text-ink-subtle md:hidden">
          {stage} · {formatRelative(edited, language)}
        </p>
      </div>

      <span className="hidden min-w-0 sm:block">
        <CategoryChip category={category} t={t} className="max-w-full bg-white/[0.05] px-2 text-ink-muted [&>svg]:text-brand-strong" />
      </span>

      <span className="hidden min-w-0 items-center gap-1.5 text-small text-ink-muted md:flex">
        <span aria-hidden className={cn('size-1.5 shrink-0 rounded-full', completed ? 'bg-status-completed' : 'bg-brand-strong')} />
        <span className="truncate">{completed ? t('mithril_projects_progress_completed') : stage}</span>
      </span>

      <time dateTime={created?.toISOString()} className="hidden text-right text-small tabular-nums text-ink-subtle lg:block">
        {formatDate(created, language)}
      </time>
      <time dateTime={edited?.toISOString()} title={formatDateTime(edited, language)} className="hidden text-right text-small tabular-nums text-ink-muted lg:block">
        {formatRelative(edited, language)}
      </time>

      <span className="flex justify-end">
        {selectMode ? (
          <span className="size-8" />
        ) : (
          <ProjectActionsMenu
            t={t}
            name={project.name}
            completed={completed}
            copying={busy === 'copying'}
            deleting={busy === 'deleting'}
            onOpen={props.onOpen}
            onWatch={props.onWatch}
            onSettings={props.onSettings}
            onCopy={props.onCopy}
            onDelete={props.onDelete}
            deleteUnavailable={props.deleteUnavailable}
          />
        )}
      </span>

      <button
        type="button"
        onClick={selectMode ? onToggleSelect : onOpen}
        aria-labelledby={selectMode ? undefined : titleId}
        aria-hidden={selectMode || undefined}
        tabIndex={selectMode ? -1 : undefined}
        className="absolute inset-0 z-[5] rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/80"
      />
      <BusyVeil busy={busy} t={t} rounded="rounded-xl" />
    </div>
  );
}

/* ───────────────────────────── Loading ───────────────────────────── */

export function ProjectGridSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-x-3 gap-y-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
      {Array.from({ length: 10 }, (_, i) => (
        <Skeleton key={i} className="aspect-video rounded-xl" />
      ))}
    </div>
  );
}

export function ProjectListSkeleton() {
  return (
    <div className="space-y-1 rounded-2xl border border-line bg-surface/60 p-1.5">
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="flex items-center gap-4 px-3 py-2.5">
          <Skeleton className="h-10 w-16 rounded-lg" />
          <Skeleton className="h-4 flex-1 rounded-md" />
          <Skeleton className="hidden h-4 w-28 rounded-md sm:block" />
          <Skeleton className="hidden h-4 w-24 rounded-md lg:block" />
        </div>
      ))}
    </div>
  );
}
