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
import { AppShell } from '@/features/app/AppShell';
import { ProjectCard, ProjectGridSkeleton, ProjectListHeader, ProjectListSkeleton, ProjectRow, type ProjectItemProps } from './ProjectItems';
import { CATEGORY_UI } from './projectDisplay';

export type ProgressFilter = 'all' | 'in-progress' | 'completed';
export type SortKey = 'updated' | 'created' | 'name';
export type ViewMode = 'list' | 'grid';

/**
 * Everything /projects shows, already decided by the page (ProjectListPage owns
 * the state, the service calls and the routing). This component only lays it out.
 */
export type ProjectsViewModel = {
  /** All loaded projects (for the counts and the empty states). */
  projects: ProjectMetadata[];
  /** Projects of the selected type tab. */
  categoryProjects: ProjectMetadata[];
  /** What is on screen after the progress chip, search and sort. */
  visibleProjects: ProjectMetadata[];
  loading: boolean;
  loadError: boolean;
  onRetry: () => void;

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

  const typeTabs: FilterItem<TypeCategory | 'all'>[] = [
    { value: 'all', label: t('mithril_projects_filter_all'), count: m.projects.length },
    ...m.tabCategories.map((cat) => ({ value: cat, label: t(CATEGORY_UI[cat].labelKey), count: m.countByCategory[cat] })),
  ];
  const progressTabs: FilterItem<ProgressFilter>[] = [
    { value: 'all', label: t('mithril_projects_filter_all'), count: m.progressCounts.all },
    { value: 'in-progress', label: t('mithril_projects_progress_in_progress'), count: m.progressCounts['in-progress'] },
    { value: 'completed', label: t('mithril_projects_progress_completed'), count: m.progressCounts.completed },
  ];

  function renderContent() {
    if (m.loadError) {
      return (
        <ErrorState
          title={t('mithril_projects_error_title')}
          description={t('mithril_projects_error_body')}
          onRetry={m.onRetry}
          retryLabel={t('mithril_projects_retry')}
          className="bg-surface/40"
        />
      );
    }
    if (m.loading) return m.viewMode === 'grid' ? <ProjectGridSkeleton /> : <ProjectListSkeleton />;

    if (m.visibleProjects.length === 0) {
      if (m.categoryProjects.length > 0) {
        return (
          <EmptyState
            icon={<SearchX />}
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
      return (
        <EmptyState
          icon={<Sparkles />}
          title={t(m.projects.length === 0 ? 'mithril_projects_empty_title' : 'mithril_projects_empty_category')}
          description={m.projects.length === 0 ? t('mithril_projects_empty_body') : undefined}
          actions={<NewProjectButton onClick={m.onNewProject} />}
          className="bg-surface/40 py-20"
        />
      );
    }

    if (m.viewMode === 'grid') {
      return (
        <ul className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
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
    <AppShell onCreate={m.onNewProject} search={{ value: m.query, onChange: m.onQueryChange }}>
      <div className="mx-auto w-full max-w-[1600px]">
        {/* Page header */}
        <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-5">
          <div className="min-w-0">
            <p className="h-4 font-label text-[11px] uppercase tracking-[0.22em] text-brand-strong">
              {!m.loading && !m.loadError && interpolate(t('mithril_projects_count'), { count: m.projects.length })}
            </p>
            <h1 className="mt-2 font-display text-display-md font-medium leading-none text-ink sm:text-display-lg">{t('mithril_projects_title')}</h1>
            <p className="mt-3 max-w-xl text-body text-ink-muted">{t('mithril_projects_subtitle')}</p>
          </div>
          <NewProjectButton onClick={m.onNewProject} className="shadow-glow" />
        </header>

        {/* Project type */}
        <div className="no-scrollbar -mx-4 mt-8 overflow-x-auto px-4 py-1 sm:mx-0 sm:px-0">
          <FilterTabs
            items={typeTabs}
            value={m.selectedCategory ?? 'all'}
            onChange={(value) => m.onCategorySelect(value === 'all' ? null : value)}
            label={t('mithril_projects_filter_type')}
            className="w-max flex-nowrap [&>button]:shrink-0 [&>button]:whitespace-nowrap"
          />
        </div>

        {/* Progress, sort, select, view */}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-b border-line pb-5">
          <FilterTabs size="sm" items={progressTabs} value={m.progress} onChange={m.onProgressChange} label={t('mithril_projects_filter_progress')} />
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
              className="sticky top-[4.75rem] z-10 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-brand-strong/25 bg-surface-overlay/85 px-4 py-2.5 shadow-overlay backdrop-blur-xl"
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

        {/* Content */}
        <section aria-busy={m.loading} className="mt-6">
          {renderContent()}
        </section>
      </div>

      {dialogs}
    </AppShell>
  );
}
