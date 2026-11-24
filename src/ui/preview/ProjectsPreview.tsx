'use client';

import { Trash2 } from 'lucide-react';
import { useSearchParams } from 'next/navigation';
import { useEffect, useState } from 'react';
import CopyProjectModal from '@/components/Mithril/CopyProjectModal';
import RenameProjectModal from '@/components/Mithril/RenameProjectModal';
import { MithrilAuthContext } from '@/components/Mithril/auth/MithrilAuthContext';
import { TYPE_CATEGORY_MAP, type TypeCategory } from '@/components/Mithril/ProjectListPage';
import type { ProjectType } from '@/components/Mithril/config/projectTypes';
import type { ProjectMetadata } from '@/components/Mithril/services/firestore';
import { useLanguage } from '@/contexts/LanguageContext';
import { ProjectsView, type ProgressFilter, type SortKey, type ViewMode } from '@/features/projects/ProjectsView';
import { CATEGORY_UI, isCompleted, toDate } from '@/features/projects/projectDisplay';
import { ConfirmDialog } from '@/ui';

/**
 * /design-system/projects — the /projects screen with fixture data, for checking
 * the layout without a session or Firestore. `?state=loading|error|empty` shows
 * the other states; `?admin=1` adds the admin destination; `?dialog=delete|copy|settings`
 * opens that dialog on load; `?view=list` starts in the list; `?search=1` (or `?q=`) opens
 * the search view; `?many=1` repeats the fixtures.
 */

const HOUR = 3600 * 1000;
const ago = (ms: number) => ({ toDate: () => new Date(Date.now() - ms) });

const fixture = (id: string, name: string, projectType: ProjectType, currentStage: number, editedAgo: number, extra: Partial<ProjectMetadata> = {}) =>
  ({ id, name, projectType, currentStage, ownerId: 'preview', createdAt: ago(editedAgo + 40 * 24 * HOUR), updatedAt: ago(editedAgo), ...extra }) as unknown as ProjectMetadata;

const FIXTURES: ProjectMetadata[] = [
  fixture('p1', '내 딸이 검술 천재 — 1화', 'text-to-video', 7, 0.2 * HOUR, { thumbnailRef: '/samples/thumbnails/내 딸이 검술 천재.webp' }),
  fixture('p2', '리더: 읽는 자 트레일러', 'webnovel-trailer', 8, 3 * HOUR, { thumbnailRef: '/samples/thumbnails/리더-읽는 자.webp', finalVideoUrl: '/images/intro/intro-trailer.mp4' }),
  fixture('p3', 'Level-Up Martial God', 'webtoon-to-video', 3, 26 * HOUR, { thumbnailRef: '/samples/thumbnails/레벨업하는 무신님.webp' }),
  fixture('p4', '마성의 신입사원', 'manga-to-video', 2, 3 * 24 * HOUR),
  fixture('p5', 'Delicious Scandal — Teaser', 'webnovel-trailer', 6, 5 * 24 * HOUR, { thumbnailRef: '/samples/thumbnails/맛있는 스캔들.jpg', finalVideoUrl: '/images/intro/intro-series.mp4' }),
  fixture('p6', 'Original IP: Night Market', 'ip-to-video', 2, 9 * 24 * HOUR),
  fixture('p7', 'A very long project name that keeps going to test truncation in cards and rows', 'text-to-video', 35, 14 * 24 * HOUR),
  fixture('p8', '손님', 'text-to-video-rc3', 41, 30 * 24 * HOUR, { thumbnailRef: '/samples/thumbnails/손님.jpg' }),
  fixture('p9', 'Webtoon pilot — Episode 2', 'webtoon-to-video', 6, 33 * 24 * HOUR, { thumbnailRef: '/samples/thumbnails/webtoon-sample.jpg' }),
  fixture('p10', 'Manga short: The Last Train', 'manga-to-video', 4, 35 * 24 * HOUR, { thumbnailRef: '/samples/thumbnails/manga-sample.jpg' }),
  // No thumbnail: its cover is a still from the final video.
  fixture('p11', 'Novel teaser — Chapter 12', 'webnovel-trailer', 8, 40 * 24 * HOUR, { finalVideoUrl: '/images/intro/intro-trailer.mp4' }),
  fixture('p12', 'IP sizzle reel', 'ip-to-video', 2, 44 * 24 * HOUR, { thumbnailRef: '/samples/thumbnails/ip-sample.jpg' }),
];

const TABS: TypeCategory[] = ['webnovel-trailer', 'novel-to-video', 'webtoon-to-video', 'manga-to-video', 'ip-to-video'];

export default function ProjectsPreview() {
  const params = useSearchParams();
  const state = params.get('state');
  const { t, language } = useLanguage();
  // `?many=1` (or `?many=n`): copies of the fixtures, for scrolling (the docked type
  // picker, long rows that load in batches). `1` means six copies.
  const copies = params.get('many') ? Math.max(Number(params.get('many')) || 1, 1) : 0;
  const projects =
    state === 'empty'
      ? []
      : copies
        ? Array.from({ length: copies === 1 ? 6 : copies }, (_, i) => FIXTURES.map((p) => ({ ...p, id: `${p.id}-${i}` }))).flat()
        : FIXTURES;

  const [category, setCategory] = useState<TypeCategory | null>(null);
  const [progress, setProgress] = useState<ProgressFilter>('all');
  const [sort, setSort] = useState<SortKey>('updated');
  const [query, setQuery] = useState(params.get('q') ?? '');
  const [searchOpen, setSearchOpen] = useState(Boolean(params.get('q') || params.get('search')));
  const [viewMode, setViewMode] = useState<ViewMode>(params.get('view') === 'list' ? 'list' : 'grid');
  const [selectMode, setSelectMode] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const resetSearch = () => {
    setProgress('all');
    setSort('updated');
    setSelectMode(false);
    setSelected(new Set());
  };
  const dialog = params.get('dialog');
  const [copyTarget, setCopyTarget] = useState<ProjectMetadata | null>(dialog === 'copy' ? FIXTURES[1] : null);
  const [renameTarget, setRenameTarget] = useState<ProjectMetadata | null>(dialog === 'settings' ? FIXTURES[1] : null);
  const [deleteTarget, setDeleteTarget] = useState<ProjectMetadata | null>(dialog === 'delete' ? FIXTURES[1] : null);

  const countByCategory = Object.fromEntries(TABS.map((c) => [c, 0])) as Record<TypeCategory, number>;
  projects.forEach((p) => {
    const c = TYPE_CATEGORY_MAP[p.projectType];
    if (c) countByCategory[c] = (countByCategory[c] ?? 0) + 1;
  });
  const categoryProjects = category ? projects.filter((p) => TYPE_CATEGORY_MAP[p.projectType] === category) : projects;
  const searchScope = query.trim() ? categoryProjects.filter((p) => p.name.toLowerCase().includes(query.trim().toLowerCase())) : categoryProjects;
  const completed = searchScope.filter(isCompleted).length;
  let visible = categoryProjects;
  if (progress !== 'all') visible = visible.filter((p) => isCompleted(p) === (progress === 'completed'));
  if (query.trim()) visible = visible.filter((p) => p.name.toLowerCase().includes(query.trim().toLowerCase()));
  if (sort === 'created') visible = [...visible].sort((a, b) => (toDate(b.createdAt)?.getTime() ?? 0) - (toDate(a.createdAt)?.getTime() ?? 0));
  if (sort === 'name') visible = [...visible].sort((a, b) => a.name.localeCompare(b.name));

  // Fixture dates are relative to "now", which differs between the server render and the
  // browser; render on the client only (the real page also loads its list after mount).
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  const auth = {
    user: { id: 'preview', email: 'creator@example.com', role: params.get('admin') ? 'admin' : 'user', displayName: 'Preview Creator' },
    isAuthenticated: true,
    isLoading: false,
    isAdmin: Boolean(params.get('admin')),
    login: async () => ({ success: false }),
    register: async () => ({ success: false }),
    logout: async () => {},
    refreshSession: async () => {},
  } as React.ContextType<typeof MithrilAuthContext>;

  if (!mounted) return <div className="min-h-screen bg-canvas" />;

  return (
    <MithrilAuthContext.Provider value={auth}>
      <ProjectsView
        model={{
          projects,
          categoryProjects,
          visibleProjects: visible,
          loading: state === 'loading',
          loadError: state === 'error',
          onRetry: () => {},
          featured: categoryProjects.find(isCompleted) ?? categoryProjects[0] ?? null,
          rows: category
            ? [
                { id: 'in-progress', title: t('mithril_projects_row_continue'), projects: categoryProjects.filter((p) => !isCompleted(p)) },
                { id: 'completed', title: t('mithril_projects_row_completed'), projects: categoryProjects.filter(isCompleted) },
              ].filter((row) => row.projects.length > 0)
            : TABS.map((c) => ({
                id: c,
                title: t(CATEGORY_UI[c].labelKey),
                icon: CATEGORY_UI[c].icon,
                projects: projects.filter((p) => TYPE_CATEGORY_MAP[p.projectType] === c),
              })).filter((row) => row.projects.length > 0),
          onNavSelect: (c) => {
            resetSearch();
            setSearchOpen(false);
            setQuery('');
            setCategory(c);
          },
          searchOpen,
          onSearchOpenChange: (open) => {
            resetSearch();
            setCategory(null);
            if (!open) setQuery('');
            setSearchOpen(open);
          },
          categoryOf: (p) => TYPE_CATEGORY_MAP[p.projectType],
          searchCounts: Object.fromEntries(
            TABS.map((c) => [c, projects.filter((p) => TYPE_CATEGORY_MAP[p.projectType] === c && p.name.toLowerCase().includes(query.trim().toLowerCase())).length]),
          ) as Record<TypeCategory, number>,
          tabCategories: TABS,
          countByCategory,
          selectedCategory: category,
          onCategorySelect: setCategory,
          progress,
          progressCounts: { all: searchScope.length, 'in-progress': searchScope.length - completed, completed },
          onProgressChange: setProgress,
          sort,
          onSortChange: setSort,
          query,
          onQueryChange: setQuery,
          onResetFilters: () => {
            setProgress('all');
            setCategory(null);
          },
          viewMode,
          onViewModeChange: setViewMode,
          selectMode,
          onToggleSelectMode: () => {
            setSelectMode((v) => !v);
            setSelected(new Set());
          },
          selectedCount: selected.size,
          allVisibleSelected: visible.length > 0 && visible.every((p) => selected.has(p.id)),
          onToggleSelectAll: () => setSelected((prev) => (visible.every((p) => prev.has(p.id)) ? new Set() : new Set(visible.map((p) => p.id)))),
          onClearSelection: () => setSelected(new Set()),
          onDeleteSelected: () => {},
          bulkDeleting: false,
          onNewProject: () => {},
          itemProps: (project) => ({
            project,
            category: TYPE_CATEGORY_MAP[project.projectType],
            t,
            language,
            selectMode,
            selected: selected.has(project.id),
            busy: project.id === 'p4' && params.get('busy') ? 'copying' : null,
            onOpen: () => {},
            onToggleSelect: () =>
              setSelected((prev) => {
                const next = new Set(prev);
                if (next.has(project.id)) next.delete(project.id);
                else next.add(project.id);
                return next;
              }),
            onWatch: () => {},
            onSettings: () => setRenameTarget(project),
            onCopy: () => setCopyTarget(project),
            onDelete: () => setDeleteTarget(project),
          }),
        }}
        dialogs={
          <>
            <RenameProjectModal open={!!renameTarget} onOpenChange={(o) => !o && setRenameTarget(null)} project={renameTarget} onProjectRenamed={() => setRenameTarget(null)} />
            <CopyProjectModal open={!!copyTarget} onOpenChange={(o) => !o && setCopyTarget(null)} project={copyTarget} loading={false} onConfirm={async () => setCopyTarget(null)} />
            <ConfirmDialog
              open={!!deleteTarget}
              onOpenChange={(o) => !o && setDeleteTarget(null)}
              icon={<Trash2 />}
              title={t('mithril_projects_delete_title')}
              description={t('mithril_projects_delete_body')}
              cancelLabel={t('mithril_projects_cancel')}
              confirmLabel={t('mithril_projects_delete_confirm')}
              onConfirm={() => setDeleteTarget(null)}
            />
          </>
        }
      />
    </MithrilAuthContext.Provider>
  );
}
