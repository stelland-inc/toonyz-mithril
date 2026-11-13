'use client';

import { ArrowUpDown, CheckCheck, LayoutGrid, LayoutList, ListChecks, Plus, SearchX, Sparkles, Trash2 } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import type { ReactNode } from 'react';
import type { TypeCategory } from '@/components/Mithril/ProjectListPage';
import type { ProjectMetadata } from '@/components/Mithril/services/firestore';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import {
  Button,
  DURATION,
  EASE_OUT_EXPO,
  EmptyState,
  ErrorState,
  FilterTabs,
  SegmentedControl,
  Select,
  cn,
  type FilterItem,
} from '@/ui';
import { AppShell, GUTTER } from '@/features/app/AppShell';
import { BrowseSkeleton, EmptyBillboard, ProjectBillboard, ProjectCarousel } from './ProjectBrowse';
import { ProjectCard, ProjectGridSkeleton, ProjectListHeader, ProjectListSkeleton, ProjectRow, type ProjectItemProps } from './ProjectItems';
import { CATEGORY_UI } from './projectDisplay';

export type ProgressFilter = 'all' | 'in-progress' | 'completed';
export type SortKey = 'updated' | 'created' | 'name';
export type ViewMode = 'list' | 'grid';

export type ProjectsRow = { id: string; title: string; projects: ProjectMetadata[] };

/**
 * Everything /projects shows, already decided by the page (ProjectListPage owns
 * the state, the service calls and the routing). This component only lays it out.
 */
export type ProjectsViewModel = {
  /** All loaded projects (for the counts and the empty states). */
  projects: ProjectMetadata[];
  /** Projects of the selected type. */
  categoryProjects: ProjectMetadata[];
  /** What "All projects" / the search results show after the progress chip, search and sort. */
  visibleProjects: ProjectMetadata[];
  loading: boolean;
  loadError: boolean;
  onRetry: () => void;

  /** Shown large at the top: the most recently edited project of the selected type. */
  featured: ProjectMetadata | null;
  /** Horizontal rows under it (continue editing, finished videos, one per type on Home). */
  rows: ProjectsRow[];
  categoryOf: (project: ProjectMetadata) => TypeCategory | undefined;

  tabCategories: TypeCategory[];
  countByCategory: Record<TypeCategory, number>;
  selectedCategory: TypeCategory | null;
  onCategorySelect: (category: TypeCategory | null) => void;

  progress: ProgressFilter;
  progressCounts: Record<ProgressFilter, number>;
  onProgressChange: (value: ProgressFilter) => void;
  sort: SortKey;
  onSortChange: (value: SortKey) => void;
  query: string;
  onQueryChange: (value: string) => void;
  /** Per type, how many projects match the search (for the "More to explore" chips). */
  searchCounts: Record<TypeCategory, number>;
  onClearFilters: () => void;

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
  const searching = m.query.trim().length > 0;

  const nav = {
    label: t('mithril_projects_filter_type'),
    items: [
      { value: 'all', label: t('mithril_projects_nav_home') },
      ...m.tabCategories.map((cat) => ({ value: cat, label: t(CATEGORY_UI[cat].labelKey) })),
    ],
    value: m.selectedCategory ?? 'all',
    onChange: (value: string) => m.onCategorySelect(value === 'all' ? null : (value as TypeCategory)),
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
          <div className="mt-8 space-y-4 sm:mt-10 sm:space-y-6">
            {m.rows.map((row) => (
              <ProjectCarousel key={row.id} title={row.title} projects={row.projects} itemProps={m.itemProps} t={t} />
            ))}
          </div>
        )}

        {m.categoryProjects.length > 0 && <Library model={m} title={t('mithril_projects_all')} className="mt-10 sm:mt-14" />}
      </>
    );
  }

  function renderSearch() {
    const chips = m.tabCategories.filter((cat) => m.searchCounts[cat] > 0);
    return (
      <>
        {chips.length > 0 && (
          <div className={cn('pt-6 sm:pt-10', GUTTER)}>
            <p className="text-body text-ink-muted">{t('mithril_projects_more_to_explore')}</p>
            <div className="no-scrollbar -mx-1 mt-3 flex gap-2.5 overflow-x-auto px-1 py-1">
              {chips.map((cat) => {
                const active = m.selectedCategory === cat;
                const Icon = CATEGORY_UI[cat].icon;
                return (
                  <button
                    key={cat}
                    type="button"
                    aria-pressed={active}
                    onClick={() => m.onCategorySelect(active ? null : cat)}
                    className={cn(
                      'inline-flex h-11 shrink-0 items-center gap-2 whitespace-nowrap rounded-xl px-4 text-body font-medium outline-none transition-colors duration-200',
                      'focus-visible:ring-2 focus-visible:ring-brand-strong/70',
                      active ? 'bg-brand text-white shadow-glow' : 'bg-white/[0.07] text-ink hover:bg-white/[0.12]',
                    )}
                  >
                    <Icon className="size-4 opacity-80" aria-hidden />
                    {t(CATEGORY_UI[cat].labelKey)}
                    <span className={cn('text-small tabular-nums', active ? 'text-white/75' : 'text-ink-subtle')}>{m.searchCounts[cat]}</span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
        <Library model={m} title={interpolate(t('mithril_projects_results_for'), { query: m.query.trim() })} className="mt-8" />
      </>
    );
  }

  return (
    <AppShell onCreate={m.onNewProject} search={{ value: m.query, onChange: m.onQueryChange }} nav={nav}>
      <h1 className="sr-only">{t('mithril_projects_title')}</h1>
      <div className="pt-2 sm:pt-4">
        {m.loadError ? (
          <div className={cn('pt-4', GUTTER)}>
            <ErrorState
              title={t('mithril_projects_error_title')}
              description={t('mithril_projects_error_body')}
              onRetry={m.onRetry}
              retryLabel={t('mithril_projects_retry')}
              className="bg-surface/40 py-20"
            />
          </div>
        ) : searching ? (
          renderSearch()
        ) : (
          renderBrowse()
        )}
      </div>
      {dialogs}
    </AppShell>
  );
}

/* ───────────────────────────── All projects / results ───────────────────────────── */

/** The full list with the tools to manage it: progress, sort, select and delete, grid or list. */
function Library({ model: m, title, className }: { model: ProjectsViewModel; title: string; className?: string }) {
  const { t } = useLanguage();
  const reduceMotion = useReducedMotion();
  const itemMotion = reduceMotion
    ? {}
    : {
        layout: 'position' as const,
        initial: { opacity: 0, y: 12 },
        animate: { opacity: 1, y: 0 },
        exit: { opacity: 0, scale: 0.97 },
        transition: { duration: DURATION.base, ease: EASE_OUT_EXPO },
      };

  const progressTabs: FilterItem<ProgressFilter>[] = [
    { value: 'all', label: t('mithril_projects_filter_all'), count: m.progressCounts.all },
    { value: 'in-progress', label: t('mithril_projects_progress_in_progress'), count: m.progressCounts['in-progress'] },
    { value: 'completed', label: t('mithril_projects_progress_completed'), count: m.progressCounts.completed },
  ];

  function renderContent() {
    if (m.loading) return m.viewMode === 'grid' ? <ProjectGridSkeleton /> : <ProjectListSkeleton />;
    if (m.visibleProjects.length === 0) {
      return (
        <EmptyState
          icon={m.categoryProjects.length > 0 || m.query ? <SearchX /> : <Sparkles />}
          title={t('mithril_projects_empty_filtered')}
          description={t('mithril_projects_empty_filtered_body')}
          actions={
            <Button variant="secondary" size="sm" onClick={m.onClearFilters}>
              {t('mithril_projects_clear_filters')}
            </Button>
          }
          className="bg-surface/40"
        />
      );
    }
    if (m.viewMode === 'grid') {
      return (
        <ul className="grid grid-cols-1 gap-x-3 gap-y-4 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5">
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
    <section aria-label={title} className={cn(GUTTER, className)}>
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4 border-b border-line pb-5">
        <h2 className="flex items-baseline gap-2.5 font-display text-[1.75rem] font-medium leading-none text-ink sm:text-[2rem]">
          {title}
          <span className="font-ui text-small font-medium text-ink-subtle">{m.loading ? '' : m.visibleProjects.length}</span>
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          <FilterTabs size="sm" items={progressTabs} value={m.progress} onChange={m.onProgressChange} label={t('mithril_projects_filter_progress')} />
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
          {!m.selectMode && (
            <Button variant="secondary" size="sm" className="h-9" onClick={m.onToggleSelectMode} disabled={m.loading || m.visibleProjects.length === 0}>
              <ListChecks />
              {t('mithril_projects_select')}
            </Button>
          )}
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
      </div>

      {/* Selection bar */}
      <AnimatePresence initial={false}>
        {m.selectMode && (
          <motion.div
            key="selection"
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: DURATION.base, ease: EASE_OUT_EXPO }}
            className="sticky top-[4.75rem] z-20 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-brand-strong/25 bg-surface-overlay/85 px-4 py-2.5 shadow-overlay backdrop-blur-xl"
          >
            <p className="text-small font-medium text-ink" aria-live="polite">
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
              <Button variant="danger" size="sm" onClick={m.onDeleteSelected} disabled={m.selectedCount === 0 || m.bulkDeleting}>
                <Trash2 />
                {m.bulkDeleting ? t('mithril_projects_deleting') : t('mithril_projects_delete_selected')}
              </Button>
              <Button variant="secondary" size="sm" onClick={m.onToggleSelectMode}>
                {t('mithril_projects_select_done')}
              </Button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      <div aria-busy={m.loading} className="mt-6">
        {renderContent()}
      </div>
    </section>
  );
}
