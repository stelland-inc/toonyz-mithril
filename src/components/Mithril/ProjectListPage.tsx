"use client";

import { useState, useEffect, useMemo } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import {
  BookText,
  Clapperboard,
  ImagePlay,
  ScrollText,
  Shell,
  Trash2,
  TvMinimalPlay,
  Wand2,
} from 'lucide-react';
import {
  listProjects,
  deleteProject,
  copyProject,
  finalizeProjectCopy,
  markProjectCopyFailed,
  ProjectCopyIncompleteError,
  ProjectMetadata,
} from './services/firestore';
import { clearAllProjectFiles, copyAllProjectFiles } from './services/s3';
import { PROJECT_DELETION_AVAILABLE } from '@/lib/projectDeletion';
import RenameProjectModal from './RenameProjectModal';
import CopyProjectModal from './CopyProjectModal';
import { useProject } from '@/contexts/ProjectContext';
import { useLanguage } from '@/contexts/LanguageContext';
import { useMithrilAuth } from './auth/MithrilAuthContext';
import { ProjectType } from './config/projectTypes';
import { useUiMode } from './hooks/useUiMode';
import { useToast } from '@/hooks/use-toast';
import { interpolate } from '@/lib/i18n';
import { ConfirmDialog } from '@/ui';
import type { ProjectItemProps } from '@/features/projects/ProjectItems';
import { ProjectsView, type ProgressFilter, type ProjectsRow, type SortKey, type ViewMode } from '@/features/projects/ProjectsView';
import { CATEGORY_UI, isCompleted, toDate } from '@/features/projects/projectDisplay';

export type TypeCategory = 'novel-to-video' | 'manga-to-video' | 'webtoon-to-video' | 'webnovel-trailer' | 'manga-to-webtoon' | 'video-to-video' | 'ip-to-video';
const VIEW_MODE_KEY = 'mithril_projects_view_mode';

export const TYPE_CATEGORY_MAP: Partial<Record<ProjectType, TypeCategory>> = {
  'text-to-video': 'novel-to-video',
  'text-to-video-nsfw': 'novel-to-video',
  'text-to-video-anime-bg': 'novel-to-video',
  'text-to-video-nsfw-anime-bg': 'novel-to-video',
  'text-to-video-rc3': 'novel-to-video',
  'webnovel-trailer-rc3': 'webnovel-trailer',
  'manga-to-video-rc3': 'manga-to-video',
  'webtoon-to-video-rc3': 'webtoon-to-video',
  'manga-to-video': 'manga-to-video',
  'manga-to-video-nsfw': 'manga-to-video',
  'image-to-video': 'manga-to-video',
  'webtoon-to-video': 'webtoon-to-video',
  'webtoon-to-video-nsfw': 'webtoon-to-video',
  'webnovel-trailer': 'webnovel-trailer',
  'webnovel-trailer-nsfw': 'webnovel-trailer',
  'manga-to-webtoon': 'manga-to-webtoon',
  'manga-to-webtoon-nsfw': 'manga-to-webtoon',
  'video-to-video': 'video-to-video',
  'video-to-video-nsfw': 'video-to-video',
  'ip-to-video': 'ip-to-video',
};

interface CategoryConfig {
  label: string;
  /** Shorter form for tabs/badges, where the full "(T2A)"-style suffix is noise. */
  shortLabel: string;
  icon: React.ReactNode;
  accent: string;
  iconBg: string;
}

export const CATEGORY_CONFIG: Record<TypeCategory, CategoryConfig> = {
  'novel-to-video': {
    label: 'Novel to Video (T2A)',
    shortLabel: '웹소설 → 비디오',
    icon: <BookText className="w-8 h-8" />,
    accent: 'text-blue-400',
    iconBg: 'bg-blue-500/10',
  },
  'manga-to-video': {
    label: 'Manga to Video (M2A)',
    shortLabel: '망가 → 비디오',
    icon: <ImagePlay className="w-8 h-8" />,
    accent: 'text-purple-400',
    iconBg: 'bg-purple-500/10',
  },
  'webtoon-to-video': {
    label: 'Webtoon to Video (W2A)',
    shortLabel: '웹툰 → 비디오',
    icon: <Shell className="w-8 h-8" />,
    accent: 'text-indigo-400',
    iconBg: 'bg-indigo-500/10',
  },
  'webnovel-trailer': {
    label: 'Trailer',
    shortLabel: '트레일러',
    icon: <TvMinimalPlay className="w-8 h-8" />,
    accent: 'text-teal-400',
    iconBg: 'bg-teal-500/10',
  },
  'manga-to-webtoon': {
    label: 'Manga to Webtoon (M2W)',
    shortLabel: '망가 → 웹툰',
    icon: <ScrollText className="w-8 h-8" />,
    accent: 'text-rose-400',
    iconBg: 'bg-rose-500/10',
  },
  'video-to-video': {
    label: 'Video to Video (V2V)',
    shortLabel: '비디오 → 비디오',
    icon: <Clapperboard className="w-8 h-8" />,
    accent: 'text-amber-400',
    iconBg: 'bg-amber-500/10',
  },
  'ip-to-video': {
    label: 'IP to Video',
    shortLabel: 'IP → 비디오',
    icon: <Wand2 className="w-8 h-8" />,
    accent: 'text-fuchsia-400',
    iconBg: 'bg-fuchsia-500/10',
  },
};

const CATEGORY_ORDER: TypeCategory[] = ['novel-to-video', 'manga-to-video', 'webtoon-to-video', 'webnovel-trailer', 'manga-to-webtoon', 'video-to-video', 'ip-to-video'];
// Tab bar order/visibility — manga-to-webtoon and video-to-video are hidden for now.
const TAB_CATEGORY_ORDER: TypeCategory[] = ['webnovel-trailer', 'novel-to-video', 'webtoon-to-video', 'manga-to-video', 'ip-to-video'];

export default function ProjectListPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { setCurrentProject } = useProject();
  const { user } = useMithrilAuth();
  const { uiMode } = useUiMode();
  const { toast } = useToast();
  const { t, language } = useLanguage();
  const parseCategory = (value: string | null): TypeCategory | null =>
    value && value in CATEGORY_CONFIG ? (value as TypeCategory) : null;
  const [projects, setProjects] = useState<ProjectMetadata[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [selectedCategory, setSelectedCategory] = useState<TypeCategory | null>(
    parseCategory(searchParams.get('category'))
  );
  // Display-only filters over the loaded list (no extra reads). `?q=` pre-fills the search.
  const [progress, setProgress] = useState<ProgressFilter>('all');
  const [sort, setSort] = useState<SortKey>('updated');
  const [query, setQuery] = useState(() => searchParams.get('q') ?? '');
  const [searchOpen, setSearchOpen] = useState(() => Boolean(searchParams.get('q')));

  useEffect(() => {
    setSelectedCategory(parseCategory(searchParams.get('category')));
  }, [searchParams]);

  function handleCategorySelect(cat: TypeCategory | null) {
    setSelectedCategory(cat);
    setSelectedIds(new Set());
    router.replace(cat ? `/projects?category=${cat}` : '/projects');
  }
  const [isRenameModalOpen, setIsRenameModalOpen] = useState(false);
  const [isCopyModalOpen, setIsCopyModalOpen] = useState(false);
  const [projectToRename, setProjectToRename] = useState<ProjectMetadata | null>(null);
  const [projectToCopy, setProjectToCopy] = useState<ProjectMetadata | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [copyingId, setCopyingId] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<ViewMode>('list');
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [isBulkDeleting, setIsBulkDeleting] = useState(false);
  const [isSelectMode, setIsSelectMode] = useState(false);
  // Delete confirmation dialog target — a single project, a bulk-selection
  // count, or null (closed).
  const [deleteTarget, setDeleteTarget] = useState<{ kind: 'single'; project: ProjectMetadata } | { kind: 'bulk'; count: number } | null>(null);

  function toggleSelectMode() {
    setIsSelectMode((v) => !v);
    setSelectedIds(new Set());
  }

  useEffect(() => {
    if (user) {
      loadProjects();
    }
  }, [user]);

  useEffect(() => {
    const saved = localStorage.getItem(VIEW_MODE_KEY);
    if (saved === 'grid' || saved === 'list') setViewMode(saved);
  }, []);

  function toggleViewMode(mode: ViewMode) {
    setViewMode(mode);
    localStorage.setItem(VIEW_MODE_KEY, mode);
  }

  async function loadProjects() {
    if (!user) return;
    try {
      setLoading(true);
      setLoadError(false);
      const data = await listProjects({ id: user.id, role: user.role });
      setProjects(data);
    } catch (error) {
      console.error('Failed to load projects:', error);
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  }

  const projectCountByCategory = useMemo(() => {
    const counts: Record<TypeCategory, number> = {
      'novel-to-video': 0,
      'manga-to-video': 0,
      'webtoon-to-video': 0,
      'webnovel-trailer': 0,
      'manga-to-webtoon': 0,
      'video-to-video': 0,
      'ip-to-video': 0,
    };
    projects.forEach((p) => {
      const cat = TYPE_CATEGORY_MAP[p.projectType];
      if (cat) counts[cat]++;
    });
    return counts;
  }, [projects]);

  const categoryProjects = useMemo(() => {
    if (!selectedCategory) return projects;
    return projects.filter((p) => TYPE_CATEGORY_MAP[p.projectType] === selectedCategory);
  }, [projects, selectedCategory]);

  // Counts for the progress chips: within the selected type and the current search.
  const progressCounts = useMemo(() => {
    const q = query.trim().toLocaleLowerCase();
    const scope = q ? categoryProjects.filter((p) => (p.name ?? '').toLocaleLowerCase().includes(q)) : categoryProjects;
    const completed = scope.filter(isCompleted).length;
    return { all: scope.length, 'in-progress': scope.length - completed, completed };
  }, [categoryProjects, query]);

  // What is on screen: type tab → progress chip → search → sort. "Last edited" keeps
  // the order listProjects returns (updatedAt desc, new copies first).
  const filteredProjects = useMemo(() => {
    let list = categoryProjects;
    if (progress !== 'all') list = list.filter((p) => isCompleted(p) === (progress === 'completed'));
    const q = query.trim().toLocaleLowerCase();
    if (q) list = list.filter((p) => (p.name ?? '').toLocaleLowerCase().includes(q));
    if (sort === 'created') {
      list = [...list].sort((a, b) => (toDate(b.createdAt)?.getTime() ?? 0) - (toDate(a.createdAt)?.getTime() ?? 0));
    } else if (sort === 'name') {
      const collator = new Intl.Collator(language === 'en' ? 'en' : 'ko', { numeric: true, sensitivity: 'base' });
      list = [...list].sort((a, b) => collator.compare(a.name ?? '', b.name ?? ''));
    }
    return list;
  }, [categoryProjects, progress, query, sort, language]);

  // Browse mode, derived from the loaded list (no extra reads). The billboard features the
  // most recently edited finished video (it plays); without one, the most recently edited
  // project. Then on Home one row per type, inside a type one row per progress. Each row
  // holds all of its projects (it mounts them in batches as it scrolls).
  const featured = categoryProjects.find(isCompleted) ?? categoryProjects[0] ?? null;
  const rows = useMemo(() => {
    const out: ProjectsRow[] = [];
    if (!selectedCategory) {
      for (const cat of TAB_CATEGORY_ORDER) {
        const list = projects.filter((p) => TYPE_CATEGORY_MAP[p.projectType] === cat);
        if (list.length > 0) {
          out.push({ id: cat, title: t(CATEGORY_UI[cat].labelKey), icon: CATEGORY_UI[cat].icon, projects: list });
        }
      }
      return out;
    }
    const inProgress = categoryProjects.filter((p) => !isCompleted(p));
    const finished = categoryProjects.filter(isCompleted);
    if (inProgress.length > 0) {
      out.push({ id: 'in-progress', title: t('mithril_projects_row_continue'), projects: inProgress });
    }
    if (finished.length > 0) {
      out.push({ id: 'completed', title: t('mithril_projects_row_completed'), projects: finished });
    }
    return out;
  }, [categoryProjects, projects, selectedCategory, t]);

  // Search matches per type, across all types (the type chips). Nothing typed = all.
  const searchCounts = useMemo(() => {
    const counts = Object.fromEntries(CATEGORY_ORDER.map((c) => [c, 0])) as Record<TypeCategory, number>;
    const q = query.trim().toLocaleLowerCase();
    projects.forEach((p) => {
      const cat = TYPE_CATEGORY_MAP[p.projectType];
      if (cat && (!q || (p.name ?? '').toLocaleLowerCase().includes(q))) counts[cat]++;
    });
    return counts;
  }, [projects, query]);

  // Search mode starts from "All" and leaves nothing behind: opening it and closing it
  // (✕, Escape, or a section in the top bar) clear the type, progress, sort and any
  // selection; closing also clears the text. Selecting only exists in search mode.
  function resetSearchFilters() {
    setProgress('all');
    setSort('updated');
    setIsSelectMode(false);
    setSelectedIds(new Set());
  }

  function handleSearchOpenChange(open: boolean) {
    resetSearchFilters();
    if (!open) setQuery('');
    if (selectedCategory) handleCategorySelect(null);
    setSearchOpen(open);
    if (typeof window !== 'undefined' && window.scrollY > 0) window.scrollTo({ top: 0 });
  }

  // A section in the top bar leaves search (cleared) and shows that type.
  function handleNavSelect(cat: TypeCategory | null) {
    if (searchOpen) {
      setQuery('');
      resetSearchFilters();
      setSearchOpen(false);
    }
    handleCategorySelect(cat);
  }

  // New Project opens the 4-way source picker (novel / webtoon / manga / IP) that
  // /mithril/video shows before anything else; the choice there decides where the
  // user lands (novel and IP stay in the quickstart, webtoon and manga continue to
  // /mithril/new-project?category=...). When a category is already selected (e.g.
  // arriving via /projects?category=...), skip the picker and go straight to that
  // category's variant picker.
  function handleNewProject() {
    if (selectedCategory) {
      router.push(`/mithril/new-project?category=${selectedCategory}`);
      return;
    }
    router.push('/mithril/video');
  }

  function handleProjectClick(project: ProjectMetadata) {
    setCurrentProject(project);
    const stage = project.currentStage || 1;
    // Simple mode runs the guided studio flow; expert mode runs the stepper.
    // (/mithril also redirects simple-mode users to /studio, but routing
    // directly avoids the extra hop/flicker.)
    if (uiMode === 'simple') {
      router.push(`/mithril/studio?project=${project.id}`);
    } else {
      router.push(`/mithril?project=${project.id}&stage=${stage}`);
    }
  }

  /** Completed projects: the existing export page plays and downloads the final video. */
  function handleWatch(project: ProjectMetadata) {
    router.push(`/mithril/export?projectId=${project.id}`);
  }

  /** Project deletion is unavailable for now (D-4, src/lib/projectDeletion.ts): say so and do nothing. */
  function notifyDeletionUnavailable() {
    toast({ title: t('mithril_projects_delete_unavailable_title'), description: t('mithril_projects_delete_unavailable') });
  }

  function handleDeleteClick(project: ProjectMetadata) {
    if (!PROJECT_DELETION_AVAILABLE) {
      notifyDeletionUnavailable();
      return;
    }
    setDeleteTarget({ kind: 'single', project });
  }

  async function confirmDeleteSingle(projectId: string) {
    // Guarded here too, before any file or document is touched, whatever path reached this handler.
    if (!PROJECT_DELETION_AVAILABLE) {
      notifyDeletionUnavailable();
      return;
    }
    if (!user) return;
    try {
      setDeletingId(projectId);
      try {
        await clearAllProjectFiles(projectId);
      } catch (s3Error) {
        console.error('Failed to delete S3 files:', s3Error);
      }
      await deleteProject(projectId, { id: user.id, role: user.role });
      setProjects((prev) => prev.filter((p) => p.id !== projectId));
      toast({ variant: 'success', title: t('mithril_projects_toast_deleted_title'), description: t('mithril_projects_toast_deleted_body') });
    } catch (error) {
      console.error('Failed to delete project:', error);
      toast({ variant: 'destructive', title: t('mithril_projects_toast_delete_failed_title'), description: t('mithril_projects_toast_delete_failed_body') });
    } finally {
      setDeletingId(null);
    }
  }

  function toggleSelect(projectId: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(projectId)) next.delete(projectId);
      else next.add(projectId);
      return next;
    });
  }

  function toggleSelectAll() {
    setSelectedIds((prev) => {
      const allSelected = filteredProjects.length > 0 && filteredProjects.every((p) => prev.has(p.id));
      return allSelected ? new Set() : new Set(filteredProjects.map((p) => p.id));
    });
  }

  function handleBulkDeleteClick() {
    if (!PROJECT_DELETION_AVAILABLE) {
      notifyDeletionUnavailable();
      return;
    }
    if (selectedIds.size === 0) return;
    setDeleteTarget({ kind: 'bulk', count: selectedIds.size });
  }

  async function confirmBulkDelete() {
    if (!PROJECT_DELETION_AVAILABLE) {
      notifyDeletionUnavailable();
      return;
    }
    if (!user || selectedIds.size === 0) return;
    setIsBulkDeleting(true);
    const idsToDelete = Array.from(selectedIds);
    const failedIds: string[] = [];
    for (const projectId of idsToDelete) {
      try {
        try {
          await clearAllProjectFiles(projectId);
        } catch (s3Error) {
          console.error('Failed to delete S3 files:', s3Error);
        }
        await deleteProject(projectId, { id: user.id, role: user.role });
      } catch (error) {
        console.error(`Failed to delete project ${projectId}:`, error);
        failedIds.push(projectId);
      }
    }
    const deletedIds = new Set(idsToDelete.filter((id) => !failedIds.includes(id)));
    setProjects((prev) => prev.filter((p) => !deletedIds.has(p.id)));
    setSelectedIds(new Set(failedIds));
    setIsBulkDeleting(false);
    if (failedIds.length > 0) {
      toast({
        variant: 'destructive',
        title: t('mithril_projects_toast_partial_title'),
        description: interpolate(t('mithril_projects_toast_partial_body'), { count: failedIds.length }),
      });
    } else {
      toast({ variant: 'success', title: t('mithril_projects_toast_deleted_title'), description: interpolate(t('mithril_projects_toast_deleted_many'), { count: idsToDelete.length }) });
    }
  }

  async function handleConfirmDelete() {
    if (!deleteTarget) return;
    const target = deleteTarget;
    setDeleteTarget(null);
    if (!PROJECT_DELETION_AVAILABLE) {
      notifyDeletionUnavailable();
      return;
    }
    if (target.kind === 'single') {
      await confirmDeleteSingle(target.project.id);
    } else {
      await confirmBulkDelete();
    }
  }

  function handleRenameClick(project: ProjectMetadata) {
    setProjectToRename(project);
    setIsRenameModalOpen(true);
  }

  function handleProjectRenamed(renamedProject: ProjectMetadata) {
    setProjects((prev) => prev.map((p) => (p.id === renamedProject.id ? renamedProject : p)));
    setIsRenameModalOpen(false);
    setProjectToRename(null);
  }

  function handleCopyClick(project: ProjectMetadata) {
    setProjectToCopy(project);
    setIsCopyModalOpen(true);
  }

  /**
   * Copy: the documents (`copyProject`, which leaves the copy unfinished and hidden), then the files, then
   * `finalizeProjectCopy`, which makes it a valid project. If anything fails after the copy exists, it is marked
   * failed and kept hidden for checking; nothing is deleted (project deletion is unavailable, D-4).
   */
  async function handleProjectCopied(newName: string) {
    if (!user || !projectToCopy) return;
    const source = projectToCopy;
    const sessionUser = { id: user.id, role: user.role };
    try {
      setCopyingId(source.id);
      const copiedProject = await copyProject(source.id, newName, sessionUser);
      let finishedCopy: ProjectMetadata;
      try {
        await copyAllProjectFiles(source.id, copiedProject.id);
        finishedCopy = await finalizeProjectCopy(copiedProject.id, source, sessionUser);
      } catch (finishError) {
        console.error('Failed to finish the project copy:', finishError);
        await markProjectCopyFailed(copiedProject.id, finishError).catch(() => {});
        throw new ProjectCopyIncompleteError(copiedProject.id, finishError);
      }
      setProjects((prev) => [finishedCopy, ...prev]);
      setIsCopyModalOpen(false);
      setProjectToCopy(null);
      toast({
        variant: 'success',
        title: t('mithril_projects_toast_copied_title'),
        description: interpolate(t('mithril_projects_toast_copied_body'), { name: finishedCopy.name }),
      });
    } catch (error) {
      console.error('Failed to copy project:', error);
      toast({
        variant: 'destructive',
        title: t('mithril_projects_toast_copy_failed_title'),
        // Only claim what is true: an incomplete copy is kept (hidden), never "rolled back".
        description:
          error instanceof ProjectCopyIncompleteError
            ? t('mithril_projects_toast_copy_incomplete_body')
            : t('mithril_projects_toast_copy_failed_body'),
      });
    } finally {
      setCopyingId(null);
    }
  }

  function resetFilters() {
    setProgress('all');
    if (selectedCategory) handleCategorySelect(null);
  }

  // ── Render ────────────────────────────────────────────────────────────────

  const itemProps = (project: ProjectMetadata): ProjectItemProps => ({
    project,
    category: TYPE_CATEGORY_MAP[project.projectType],
    t,
    language,
    selectMode: isSelectMode,
    selected: selectedIds.has(project.id),
    busy:
      copyingId === project.id
        ? 'copying'
        : deletingId === project.id || (isBulkDeleting && selectedIds.has(project.id))
          ? 'deleting'
          : null,
    onOpen: () => handleProjectClick(project),
    onToggleSelect: () => toggleSelect(project.id),
    onWatch: () => handleWatch(project),
    onSettings: () => handleRenameClick(project),
    onCopy: () => handleCopyClick(project),
    onDelete: () => handleDeleteClick(project),
    deleteUnavailable: !PROJECT_DELETION_AVAILABLE,
  });

  return (
    <ProjectsView
      model={{
        projects,
        categoryProjects,
        visibleProjects: filteredProjects,
        loading,
        loadError,
        onRetry: () => void loadProjects(),
        featured,
        rows,
        categoryOf: (project) => TYPE_CATEGORY_MAP[project.projectType],
        searchCounts,
        onNavSelect: handleNavSelect,
        searchOpen,
        onSearchOpenChange: handleSearchOpenChange,
        tabCategories: TAB_CATEGORY_ORDER,
        countByCategory: projectCountByCategory,
        selectedCategory,
        onCategorySelect: handleCategorySelect,
        progress,
        progressCounts,
        onProgressChange: setProgress,
        sort,
        onSortChange: setSort,
        query,
        onQueryChange: setQuery,
        onResetFilters: resetFilters,
        viewMode,
        onViewModeChange: toggleViewMode,
        selectMode: isSelectMode,
        onToggleSelectMode: toggleSelectMode,
        selectedCount: selectedIds.size,
        allVisibleSelected: filteredProjects.length > 0 && filteredProjects.every((p) => selectedIds.has(p.id)),
        onToggleSelectAll: toggleSelectAll,
        onClearSelection: () => setSelectedIds(new Set()),
        onDeleteSelected: handleBulkDeleteClick,
        bulkDeleting: isBulkDeleting,
        deleteUnavailable: !PROJECT_DELETION_AVAILABLE,
        onNewProject: handleNewProject,
        itemProps,
      }}
      dialogs={
        <>
          <RenameProjectModal
            open={isRenameModalOpen}
            onOpenChange={setIsRenameModalOpen}
            project={projectToRename}
            onProjectRenamed={handleProjectRenamed}
          />
          <CopyProjectModal
            open={isCopyModalOpen}
            onOpenChange={setIsCopyModalOpen}
            project={projectToCopy}
            loading={!!copyingId}
            onConfirm={handleProjectCopied}
          />
          {/* Delete confirmation for both the per-project delete and the bulk delete. */}
          <ConfirmDialog
            open={!!deleteTarget}
            onOpenChange={(open) => { if (!open) setDeleteTarget(null); }}
            icon={<Trash2 />}
            title={
              deleteTarget?.kind === 'bulk'
                ? interpolate(t('mithril_projects_delete_title_many'), { count: deleteTarget.count })
                : t('mithril_projects_delete_title')
            }
            description={t('mithril_projects_delete_body')}
            cancelLabel={t('mithril_projects_cancel')}
            confirmLabel={t('mithril_projects_delete_confirm')}
            onConfirm={() => void handleConfirmDelete()}
          />
        </>
      }
    />
  );
}
