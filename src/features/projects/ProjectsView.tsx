'use client';

import {
  ArrowUpDown,
  CheckCheck,
  ChevronDown,
  Layers,
  LayoutGrid,
  LayoutList,
  ListChecks,
  Plus,
  RotateCcw,
  RotateCw,
  SearchX,
  Sparkles,
  Trash2,
  TriangleAlert,
  X,
  type LucideIcon,
} from 'lucide-react';
import {
  AnimatePresence,
  LayoutGroup,
  motion,
  useMotionValueEvent,
  useReducedMotion,
  useScroll,
  useSpring,
  useTransform,
  type MotionValue,
} from 'motion/react';
import { useId, useRef, useState, type ReactNode } from 'react';
import type { TypeCategory } from '@/components/Mithril/ProjectListPage';
import type { ProjectMetadata } from '@/components/Mithril/services/firestore';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import {
  Button,
  DURATION,
  EASE_OUT_EXPO,
  Menu,
  MenuContent,
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuTrigger,
  SPRING_SNAPPY,
  SegmentedControl,
  Select,
  Skeleton,
  cn,
} from '@/ui';
import { AppShell, GUTTER } from '@/features/app/AppShell';
import { HoverPreviewProvider } from './HoverPreview';
import { BrowseSkeleton, EmptyBillboard, ProjectBillboard, ProjectCarousel } from './ProjectBrowse';
import { ProjectCard, ProjectGridSkeleton, ProjectListHeader, ProjectListSkeleton, ProjectRow, type ProjectItemProps } from './ProjectItems';
import { CATEGORY_UI } from './projectDisplay';

export type ProgressFilter = 'all' | 'in-progress' | 'completed';
export type SortKey = 'updated' | 'created' | 'name';
export type ViewMode = 'list' | 'grid';

export type ProjectsRow = {
  id: string;
  title: string;
  icon?: LucideIcon;
  projects: ProjectMetadata[];
};

/**
 * Everything /projects shows, already decided by the page (ProjectListPage owns
 * the state, the service calls and the routing). This component only lays it out.
 *
 * Two modes: **browse** (billboard + one row per type, or per progress inside a type)
 * and **search** (opened from the search icon: the full grid with type chips, progress,
 * sort, select / bulk delete and grid / list). Search always starts from "All", and
 * leaving it clears every filter.
 */
export type ProjectsViewModel = {
  /** All loaded projects (for the counts and the empty states). */
  projects: ProjectMetadata[];
  /** Projects of the selected type. */
  categoryProjects: ProjectMetadata[];
  /** What the search view shows after type, progress, search and sort. */
  visibleProjects: ProjectMetadata[];
  loading: boolean;
  loadError: boolean;
  onRetry: () => void;

  featured: ProjectMetadata | null;
  rows: ProjectsRow[];
  categoryOf: (project: ProjectMetadata) => TypeCategory | undefined;

  tabCategories: TypeCategory[];
  countByCategory: Record<TypeCategory, number>;
  selectedCategory: TypeCategory | null;
  /** Type chips inside the search view (stays in search). */
  onCategorySelect: (category: TypeCategory | null) => void;
  /** Sections in the top bar (leave search, then show that type). */
  onNavSelect: (category: TypeCategory | null) => void;

  searchOpen: boolean;
  onSearchOpenChange: (open: boolean) => void;
  query: string;
  onQueryChange: (value: string) => void;
  /** Per type, how many projects match the search (all of them when nothing is typed). */
  searchCounts: Record<TypeCategory, number>;

  progress: ProgressFilter;
  progressCounts: Record<ProgressFilter, number>;
  onProgressChange: (value: ProgressFilter) => void;
  sort: SortKey;
  onSortChange: (value: SortKey) => void;
  /** Back to all types and all progress (the search text stays). */
  onResetFilters: () => void;

  viewMode: ViewMode;
  onViewModeChange: (mode: ViewMode) => void;

  selectMode: boolean;
  onToggleSelectMode: () => void;
  selectedCount: number;
  allVisibleSelected: boolean;
  onToggleSelectAll: () => void;
  onClearSelection: () => void;
  onDeleteSelected: () => void;
  bulkDeleting: boolean;
  /** Project deletion is unavailable for now (D-4): the bulk Delete is shown disabled, with the reason. */
  deleteUnavailable?: boolean;

  onNewProject: () => void;
  itemProps: (project: ProjectMetadata) => ProjectItemProps;
};

/**
 * Primary "New Project" action. The label stays English ("New Project")
 * regardless of UI language, by request.
 */
export function NewProjectButton({ onClick, className }: { onClick: () => void; className?: string }) {
  return (
    <Button onClick={onClick} className={cn('group', className)}>
      <Plus className="transition-transform duration-300 ease-out-expo group-hover:rotate-90" />
      New Project
    </Button>
  );
}

export function ProjectsView({ model: m, dialogs }: { model: ProjectsViewModel; dialogs?: ReactNode }) {
  const { t, language } = useLanguage();

  const nav = {
    label: t('mithril_projects_filter_type'),
    items: [
      { value: 'all', label: t('mithril_projects_nav_home') },
      ...m.tabCategories.map((cat) => ({ value: cat, label: t(CATEGORY_UI[cat].labelKey) })),
    ],
    // In search mode no section is current: the type lives in the chips there.
    value: m.searchOpen ? '' : m.selectedCategory ?? 'all',
    onChange: (value: string) => m.onNavSelect(value === 'all' ? null : (value as TypeCategory)),
  };

  function renderBrowse() {
    if (m.loading) return <BrowseSkeleton />;
    const featured = m.featured;
    return (
      <>
        {featured ? (
          <ProjectBillboard
            project={featured}
            category={m.categoryOf(featured)}
            t={t}
            language={language}
            onOpen={m.itemProps(featured).onOpen}
            onSettings={m.itemProps(featured).onSettings}
            onWatch={m.itemProps(featured).onWatch}
          />
        ) : (
          <EmptyBillboard
            t={t}
            title={m.projects.length === 0 ? t('mithril_app_promo_title') : t('mithril_projects_empty_category')}
            onCreate={m.onNewProject}
          />
        )}

        {m.rows.length > 0 && (
          <div className="mt-8 space-y-5 sm:mt-12 sm:space-y-8">
            {m.rows.map((row) => (
              <ProjectCarousel key={row.id} title={row.title} icon={row.icon} projects={row.projects} itemProps={m.itemProps} t={t} />
            ))}
          </div>
        )}
      </>
    );
  }

  return (
    <AppShell
      onCreate={m.onNewProject}
      search={{ value: m.query, onChange: m.onQueryChange, open: m.searchOpen, onOpenChange: m.onSearchOpenChange }}
      nav={nav}
    >
      <h1 className="sr-only">{t('mithril_projects_title')}</h1>
      <HoverPreviewProvider>
      <div className="pt-2 sm:pt-4">
        {m.loadError ? (
          <div className={cn('pt-4', GUTTER)}>
            <StatePanel
              tone="failed"
              icon={<TriangleAlert />}
              title={t('mithril_projects_error_title')}
              body={t('mithril_projects_error_body')}
              actions={
                <Button onClick={m.onRetry} className="shadow-glow">
                  <RotateCw />
                  {t('mithril_projects_retry')}
                </Button>
              }
            />
          </div>
        ) : m.searchOpen ? (
          <SearchView model={m} />
        ) : (
          renderBrowse()
        )}
      </div>
      </HoverPreviewProvider>
      {dialogs}
    </AppShell>
  );
}

/* ───────────────────────────── Search mode ───────────────────────────── */

function SearchView({ model: m }: { model: ProjectsViewModel }) {
  const { t } = useLanguage();
  const reduceMotion = useReducedMotion();
  const query = m.query.trim();
  const title = query ? interpolate(t('mithril_projects_results_for'), { query }) : t('mithril_projects_all');
  const noProjects = !m.loading && m.projects.length === 0;
  const filtered = m.selectedCategory !== null || m.progress !== 'all';

  const itemMotion = reduceMotion
    ? {}
    : {
        layout: 'position' as const,
        initial: { opacity: 0, y: 12 },
        animate: { opacity: 1, y: 0 },
        exit: { opacity: 0, scale: 0.97 },
        transition: { duration: DURATION.base, ease: EASE_OUT_EXPO },
      };

  const chips = m.tabCategories.filter((cat) => m.searchCounts[cat] > 0 || m.selectedCategory === cat);
  const allCount = m.tabCategories.reduce((sum, cat) => sum + m.searchCounts[cat], 0);

  // Scroll-linked and render-free (motion values only, so the grid never re-renders while
  // scrolling): as the type chips slide under the top bar they fade and lift, the toolbar
  // turns to glass, and the type picker grows in beside the progress tabs. A spring
  // smooths wheel steps so nothing jumps.
  const chipsRef = useRef<HTMLDivElement>(null);
  const { scrollYProgress } = useScroll({ target: chipsRef, offset: ['end 240px', 'end 72px'] });
  const passed = useSpring(scrollYProgress, { stiffness: 220, damping: 32, mass: 0.6, restDelta: 0.001 });
  const chipsOpacity = useTransform(passed, [0, 0.7], [1, 0]);
  const chipsY = useTransform(passed, [0, 1], [0, -16]);
  const chipsScale = useTransform(passed, [0, 1], [1, 0.97]);
  const dock = useTransform(passed, [0.5, 1], [0, 1]);
  const glass = useTransform(passed, [0.55, 1], [0, 1]);

  function renderContent() {
    if (m.loading) return m.viewMode === 'grid' ? <ProjectGridSkeleton /> : <ProjectListSkeleton />;
    if (noProjects) {
      return (
        <StatePanel
          icon={<Sparkles />}
          title={t('mithril_app_promo_title')}
          body={t('mithril_app_promo_body')}
          actions={<NewProjectButton onClick={m.onNewProject} className="shadow-glow" />}
        />
      );
    }
    if (m.visibleProjects.length === 0) {
      return (
        <StatePanel
          icon={<SearchX />}
          title={query ? interpolate(t('mithril_projects_no_results'), { query }) : t('mithril_projects_empty_filtered')}
          body={t('mithril_projects_no_results_body')}
          actions={
            <>
              {query && (
                <Button variant="secondary" onClick={() => m.onQueryChange('')}>
                  <X />
                  {t('mithril_app_search_clear')}
                </Button>
              )}
              {filtered && (
                <Button variant="secondary" onClick={m.onResetFilters}>
                  <RotateCcw />
                  {t('mithril_projects_clear_filters')}
                </Button>
              )}
            </>
          }
        />
      );
    }
    if (m.viewMode === 'grid') {
      return (
        <ul className="grid grid-cols-1 gap-x-3 gap-y-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
          <AnimatePresence initial={false} mode="popLayout">
            {m.visibleProjects.map((project) => (
              <motion.li key={project.id} {...itemMotion}>
                <ProjectCard {...m.itemProps(project)} />
              </motion.li>
            ))}
          </AnimatePresence>
        </ul>
      );
    }
    return (
      <div className="rounded-2xl border border-line bg-surface/60 p-1.5 shadow-card backdrop-blur-sm">
        <ProjectListHeader t={t} selectMode={m.selectMode} />
        <ul className="space-y-0.5">
          <AnimatePresence initial={false} mode="popLayout">
            {m.visibleProjects.map((project) => (
              <motion.li key={project.id} {...itemMotion}>
                <ProjectRow {...m.itemProps(project)} />
              </motion.li>
            ))}
          </AnimatePresence>
        </ul>
      </div>
    );
  }

  return (
    <section aria-label={title} className={cn('pt-4 sm:pt-8', GUTTER)}>
      {/* Heading */}
      <motion.div
        key={query ? 'results' : 'all'}
        initial={reduceMotion ? false : { opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: DURATION.base, ease: EASE_OUT_EXPO }}
        className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2"
      >
        <div className="min-w-0">
          <h2 className="break-words font-display text-[clamp(1.875rem,4vw,3rem)] font-medium leading-[1.05] tracking-[-0.01em] text-ink">{title}</h2>
          {!query && <p className="mt-2 max-w-xl text-body text-ink-muted">{t('mithril_projects_manage_hint')}</p>}
        </div>
        {!m.loading && !noProjects && (
          <p className="shrink-0 rounded-full border border-line-strong bg-white/[0.03] px-3 py-1 text-small font-medium tabular-nums text-ink-muted" aria-live="polite">
            {m.visibleProjects.length}
          </p>
        )}
      </motion.div>

      {/* More to explore: type chips */}
      {m.loading ? (
        <div aria-hidden className="mt-7 flex gap-2.5 overflow-hidden">
          {Array.from({ length: 5 }, (_, i) => (
            <Skeleton key={i} className="h-11 w-32 shrink-0 rounded-xl" />
          ))}
        </div>
      ) : (
        !noProjects && (
          <motion.div
            ref={chipsRef}
            style={reduceMotion ? { opacity: chipsOpacity } : { opacity: chipsOpacity, y: chipsY, scale: chipsScale }}
            className="mt-7 origin-top-left will-change-transform"
          >
            <p className="text-small text-ink-muted">{t('mithril_projects_more_to_explore')}</p>
            <div role="group" aria-label={t('mithril_projects_filter_type')} className="no-scrollbar -mx-1 mt-3 flex gap-2.5 overflow-x-auto px-1 py-1 [mask-image:linear-gradient(90deg,black_92%,transparent)]">
              <TypeChip active={m.selectedCategory === null} count={allCount} label={t('mithril_projects_all_types')} onClick={() => m.onCategorySelect(null)} />
              {chips.map((cat) => (
                <TypeChip
                  key={cat}
                  active={m.selectedCategory === cat}
                  count={m.searchCounts[cat]}
                  label={t(CATEGORY_UI[cat].labelKey)}
                  icon={CATEGORY_UI[cat].icon}
                  onClick={() => m.onCategorySelect(m.selectedCategory === cat ? null : cat)}
                />
              ))}
            </div>
          </motion.div>
        )
      )}

      {/* Tools — sticky under the top bar; in select mode they become the selection actions */}
      {!noProjects && (
        <div className="sticky top-16 z-20 -mx-4 mt-6 border-b border-line px-4 py-3 sm:-mx-8 sm:px-8 lg:-mx-12 lg:px-12">
          {/* Glass behind the tools, fading in as the chips scroll away, with a soft edge
              below so the cards slip under it instead of being cut. */}
          <motion.div aria-hidden style={{ opacity: glass }} className="pointer-events-none absolute inset-0 bg-canvas/85 backdrop-blur-md">
            <span className="absolute inset-x-0 top-full h-8 bg-gradient-to-b from-canvas/60 to-transparent" />
          </motion.div>
          <div className="relative">
          <AnimatePresence mode="wait" initial={false}>
            {m.selectMode ? (
              <motion.div
                key="selection"
                initial={{ opacity: 0, y: -6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 6 }}
                transition={{ duration: DURATION.fast, ease: EASE_OUT_EXPO }}
                className="flex flex-wrap items-center justify-between gap-3"
              >
                <p className="flex items-center gap-2 text-small font-semibold text-ink" aria-live="polite">
                  <span className="flex size-6 items-center justify-center rounded-full bg-brand-gradient text-[12px] tabular-nums text-white">{m.selectedCount}</span>
                  {interpolate(t('mithril_projects_selected_count'), { count: m.selectedCount })}
                </p>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Button variant="ghost" size="sm" onClick={m.onToggleSelectAll} aria-pressed={m.allVisibleSelected}>
                    <CheckCheck />
                    {t('mithril_projects_select_all')}
                  </Button>
                  {m.selectedCount > 0 && (
                    <Button variant="ghost" size="sm" onClick={m.onClearSelection}>
                      {t('mithril_projects_clear_selection')}
                    </Button>
                  )}
                  {m.deleteUnavailable ? (
                    <Button variant="danger" size="sm" disabled title={t('mithril_projects_delete_unavailable')}>
                      <Trash2 />
                      {t('mithril_projects_delete_unavailable_short')}
                    </Button>
                  ) : (
                    <Button variant="danger" size="sm" onClick={m.onDeleteSelected} disabled={m.selectedCount === 0 || m.bulkDeleting}>
                      <Trash2 />
                      {m.bulkDeleting ? t('mithril_projects_deleting') : t('mithril_projects_delete_selected')}
                    </Button>
                  )}
                  <Button variant="secondary" size="sm" onClick={m.onToggleSelectMode}>
                    {t('mithril_projects_select_done')}
                  </Button>
                </div>
              </motion.div>
            ) : (
              <motion.div
                key="tools"
                initial={{ opacity: 0, y: -6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 6 }}
                transition={{ duration: DURATION.fast, ease: EASE_OUT_EXPO }}
                className="flex flex-wrap items-center justify-between gap-3"
              >
                <div className="flex min-w-0 items-center">
                  {/* Once the type chips scroll away, the type rides along here, beside progress */}
                  <TypeDock progress={dock} model={m} allCount={allCount} />
                  <div className="min-w-0">
                    <ProgressTabs value={m.progress} counts={m.progressCounts} onChange={m.onProgressChange} />
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Select
                    value={m.sort}
                    onValueChange={(value) => m.onSortChange(value as SortKey)}
                    label={t('mithril_projects_sort')}
                    leading={<ArrowUpDown className="size-4 shrink-0 text-ink-subtle" aria-hidden />}
                    groups={[
                      {
                        options: [
                          { value: 'updated', label: t('mithril_projects_sort_updated') },
                          { value: 'created', label: t('mithril_projects_sort_created') },
                          { value: 'name', label: t('mithril_projects_sort_name') },
                        ],
                      },
                    ]}
                    className="h-9 w-[8.75rem] gap-2 rounded-full px-3 text-small sm:w-[10.5rem]"
                  />
                  <Button variant="secondary" size="sm" className="h-9" onClick={m.onToggleSelectMode} disabled={m.loading || m.visibleProjects.length === 0}>
                    <ListChecks />
                    {t('mithril_projects_select')}
                  </Button>
                  <SegmentedControl
                    size="sm"
                    label={t('mithril_projects_view')}
                    value={m.viewMode}
                    onChange={m.onViewModeChange}
                    options={[
                      {
                        value: 'grid',
                        title: t('mithril_projects_view_grid'),
                        label: (
                          <>
                            <LayoutGrid className="size-4" aria-hidden />
                            <span className="sr-only">{t('mithril_projects_view_grid')}</span>
                          </>
                        ),
                      },
                      {
                        value: 'list',
                        title: t('mithril_projects_view_list'),
                        label: (
                          <>
                            <LayoutList className="size-4" aria-hidden />
                            <span className="sr-only">{t('mithril_projects_view_list')}</span>
                          </>
                        ),
                      },
                    ]}
                  />
                </div>
              </motion.div>
            )}
          </AnimatePresence>
          </div>
        </div>
      )}

      <div aria-busy={m.loading} className="mt-6">
        {renderContent()}
      </div>
    </section>
  );
}

function TypeChip({ active, label, count, icon: Icon, onClick }: { active: boolean; label: string; count: number; icon?: LucideIcon; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        'relative inline-flex h-11 shrink-0 items-center gap-2 whitespace-nowrap rounded-xl px-4 text-body font-medium outline-none transition-[background-color,color,box-shadow] duration-200',
        'focus-visible:ring-2 focus-visible:ring-brand-strong/70',
        active
          ? 'bg-brand-gradient text-white shadow-[0_8px_24px_-8px_rgb(var(--m-brand)/0.9)]'
          : 'bg-white/[0.06] text-ink hover:bg-white/[0.11]',
      )}
    >
      {Icon && <Icon className={cn('size-4', active ? 'text-white' : 'text-brand-strong')} aria-hidden />}
      {label}
      <span className={cn('rounded-full px-1.5 text-[12px] tabular-nums', active ? 'bg-white/20 text-white' : 'bg-white/[0.06] text-ink-subtle')}>{count}</span>
    </button>
  );
}

/**
 * Empty, no-result and error states: a small stack of ghost cards behind the message,
 * in brand violet, or in the failure colour (announced as an alert) for errors.
 */
function StatePanel({
  icon,
  title,
  body,
  actions,
  tone = 'brand',
}: {
  icon: ReactNode;
  title: string;
  body: string;
  actions?: ReactNode;
  tone?: 'brand' | 'failed';
}) {
  const failed = tone === 'failed';
  return (
    <div
      role={failed ? 'alert' : 'status'}
      className="relative flex flex-col items-center overflow-hidden rounded-3xl border border-line bg-surface/40 px-6 py-16 text-center sm:py-20"
    >
      <div
        aria-hidden
        className={cn(
          'pointer-events-none absolute inset-0',
          failed
            ? 'bg-[radial-gradient(50%_60%_at_50%_0%,rgb(var(--m-status-failed)/0.12),transparent)]'
            : 'bg-[radial-gradient(50%_60%_at_50%_0%,rgb(var(--m-brand)/0.14),transparent)]',
        )}
      />
      <div aria-hidden className="relative mb-8 h-24 w-48">
        <span className="absolute left-2 top-3 h-20 w-32 -rotate-[8deg] rounded-xl border border-white/[0.08] bg-white/[0.03]" />
        <span className="absolute right-2 top-3 h-20 w-32 rotate-[8deg] rounded-xl border border-white/[0.08] bg-white/[0.03]" />
        <span
          className={cn(
            'absolute inset-x-6 top-0 flex h-24 items-center justify-center rounded-xl border bg-surface-raised [&_svg]:size-8',
            failed
              ? 'border-status-failed/35 text-status-failed shadow-[0_20px_40px_-20px_rgb(var(--m-status-failed)/0.7)]'
              : 'border-brand-strong/30 text-brand-strong shadow-[0_20px_40px_-20px_rgb(var(--m-brand)/0.8)]',
          )}
        >
          {icon}
        </span>
      </div>
      <p className="relative max-w-xl text-balance font-display text-[1.75rem] font-medium leading-tight text-ink">{title}</p>
      <p className="relative mt-3 max-w-md text-body text-ink-muted">{body}</p>
      {actions && <div className="relative mt-7 flex flex-wrap items-center justify-center gap-3">{actions}</div>}
    </div>
  );
}

/**
 * All / In progress / Completed as one segmented control. The sliding thumb takes the
 * status colour: neutral glass for All, violet for In progress, green for Completed.
 */
function ProgressTabs({
  value,
  counts,
  onChange,
}: {
  value: ProgressFilter;
  counts: Record<ProgressFilter, number>;
  onChange: (value: ProgressFilter) => void;
}) {
  const { t } = useLanguage();
  const id = useId();
  const items: { value: ProgressFilter; label: string; dot?: string; thumb: string }[] = [
    {
      value: 'all',
      label: t('mithril_projects_filter_all'),
      thumb: 'bg-white/[0.1] ring-1 ring-inset ring-white/15',
    },
    {
      value: 'in-progress',
      label: t('mithril_projects_progress_in_progress'),
      dot: 'bg-brand-strong',
      thumb: 'bg-brand/25 ring-1 ring-inset ring-brand-strong/45 shadow-[0_6px_20px_-8px_rgb(var(--m-brand)/0.8)]',
    },
    {
      value: 'completed',
      label: t('mithril_projects_progress_completed'),
      dot: 'bg-status-completed',
      thumb: 'bg-status-completed/15 ring-1 ring-inset ring-status-completed/40 shadow-[0_6px_20px_-8px_rgb(var(--m-status-completed)/0.6)]',
    },
  ];
  return (
    <LayoutGroup id={id}>
      <div
        role="group"
        aria-label={t('mithril_projects_filter_progress')}
        className="no-scrollbar flex min-w-0 items-center gap-0.5 overflow-x-auto rounded-full border border-white/[0.08] bg-white/[0.035] p-1 shadow-[inset_0_1px_0_rgb(255_255_255/0.04)]"
      >
        {items.map((item) => {
          const active = item.value === value;
          return (
            <button
              key={item.value}
              type="button"
              aria-pressed={active}
              onClick={() => onChange(item.value)}
              className={cn(
                'relative inline-flex h-8 shrink-0 items-center gap-2 whitespace-nowrap rounded-full px-3.5 text-small font-medium outline-none transition-colors duration-200',
                'focus-visible:ring-2 focus-visible:ring-brand-strong/70',
                active ? 'text-ink' : 'text-ink-muted hover:text-ink',
              )}
            >
              {active && (
                <motion.span
                  layoutId="progress-thumb"
                  transition={SPRING_SNAPPY}
                  aria-hidden
                  className={cn('absolute inset-0 rounded-full', item.thumb)}
                />
              )}
              {item.dot && <span aria-hidden className={cn('relative size-1.5 rounded-full', item.dot)} />}
              <span className="relative">{item.label}</span>
              <span className={cn('relative text-[12px] tabular-nums', active ? 'text-ink-muted' : 'text-ink-subtle')}>{counts[item.value]}</span>
            </button>
          );
        })}
      </div>
    </LayoutGroup>
  );
}

/**
 * The docked type picker grows in with the scroll (width, offset and opacity follow the
 * `progress` motion value); it only becomes focusable once it is mostly shown.
 */
function TypeDock({ progress, model, allCount }: { progress: MotionValue<number>; model: ProjectsViewModel; allCount: number }) {
  const [shown, setShown] = useState(false);
  useMotionValueEvent(progress, 'change', (value) => setShown(value > 0.6));
  const maxWidth = useTransform(progress, [0, 1], [0, 280]);
  const marginRight = useTransform(progress, [0, 1], [0, 8]);
  const x = useTransform(progress, [0, 1], [-12, 0]);
  return (
    <motion.div
      aria-hidden={!shown}
      style={{ maxWidth, marginRight, opacity: progress, x }}
      className={cn('-my-2 shrink-0 overflow-hidden py-2', !shown && 'pointer-events-none')}
    >
      <TypeMenu model={model} allCount={allCount} focusable={shown} />
    </motion.div>
  );
}

/** The type picker docked in the sticky toolbar: the current type, a menu of all of them. */
function TypeMenu({ model: m, allCount, focusable = true }: { model: ProjectsViewModel; allCount: number; focusable?: boolean }) {
  const { t } = useLanguage();
  const current = m.selectedCategory ? CATEGORY_UI[m.selectedCategory] : null;
  const Icon = current?.icon ?? Layers;
  const count = m.selectedCategory ? m.searchCounts[m.selectedCategory] : allCount;
  return (
    <Menu modal={false}>
      <MenuTrigger
        tabIndex={focusable ? undefined : -1}
        aria-label={`${t('mithril_projects_filter_type')}: ${current ? t(current.labelKey) : t('mithril_projects_all_types')}`}
        className={cn(
          'group inline-flex h-10 items-center gap-2 whitespace-nowrap rounded-full bg-brand-gradient pl-3 pr-2.5 text-small font-semibold text-white outline-none',
          'shadow-[0_8px_24px_-10px_rgb(var(--m-brand)/0.9)] transition-[filter] hover:brightness-110 focus-visible:ring-2 focus-visible:ring-brand-strong/80',
        )}
      >
        <Icon className="size-4" aria-hidden />
        <span className="max-w-[9rem] truncate">{current ? t(current.labelKey) : t('mithril_projects_all_types')}</span>
        <span className="rounded-full bg-white/20 px-1.5 text-[12px] tabular-nums">{count}</span>
        <ChevronDown className="size-4 opacity-80 transition-transform duration-200 group-data-[state=open]:rotate-180" aria-hidden />
      </MenuTrigger>
      <MenuContent align="start" className="w-64">
        <MenuLabel>{t('mithril_projects_filter_type')}</MenuLabel>
        <MenuRadioGroup value={m.selectedCategory ?? 'all'} onValueChange={(value) => m.onCategorySelect(value === 'all' ? null : (value as TypeCategory))}>
          <MenuRadioItem value="all" icon={<Layers />}>
            <span className="flex items-center justify-between gap-3">
              {t('mithril_projects_all_types')}
              <span className="text-[12px] tabular-nums text-ink-subtle">{allCount}</span>
            </span>
          </MenuRadioItem>
          {m.tabCategories
            .filter((cat) => m.searchCounts[cat] > 0 || m.selectedCategory === cat)
            .map((cat) => {
              const CatIcon = CATEGORY_UI[cat].icon;
              return (
                <MenuRadioItem key={cat} value={cat} icon={<CatIcon />}>
                  <span className="flex items-center justify-between gap-3">
                    {t(CATEGORY_UI[cat].labelKey)}
                    <span className="text-[12px] tabular-nums text-ink-subtle">{m.searchCounts[cat]}</span>
                  </span>
                </MenuRadioItem>
              );
            })}
        </MenuRadioGroup>
      </MenuContent>
    </Menu>
  );
}
