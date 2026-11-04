"use client";

import { useState, useEffect, useMemo } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { Button } from '@/components/shadcnUI/Button';
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogAction,
  AlertDialogCancel,
} from '@/components/shadcnUI/AlertDialog';
import { NoiseBackground } from '@/components/aceternity/noise-background';
import { Plus, Folder, Trash2, Pencil, Palette, Copy, BookText, LayoutGrid, LayoutList, Hash, Scissors, User, Users, Film, Box, Image, Video, SplitSquareHorizontal, PanelLeft, ScrollText, Layers, Wand2, Clapperboard, TvMinimalPlay, ImagePlay, Shell } from 'lucide-react';
import MithrilHeader from './MithrilHeader';
import { listProjects, deleteProject, copyProject, ProjectMetadata } from './services/firestore';
import { clearAllProjectFiles, copyAllProjectFiles } from './services/s3';
import RenameProjectModal from './RenameProjectModal';
import CopyProjectModal from './CopyProjectModal';
import { useProject } from '@/contexts/ProjectContext';
import { useMithrilAuth } from './auth/MithrilAuthContext';
import { ProjectType, getStageConfig } from './config/projectTypes';
import { useUiMode } from './hooks/useUiMode';
import { useToast } from '@/hooks/use-toast';

export type TypeCategory = 'novel-to-video' | 'manga-to-video' | 'webtoon-to-video' | 'webnovel-trailer' | 'manga-to-webtoon' | 'video-to-video' | 'ip-to-video';
type ViewMode = 'list' | 'grid';
const VIEW_MODE_KEY = 'mithril_projects_view_mode';

export const TYPE_CATEGORY_MAP: Partial<Record<ProjectType, TypeCategory>> = {
  'text-to-video': 'novel-to-video',
  'text-to-video-nsfw': 'novel-to-video',
  'text-to-video-anime-bg': 'novel-to-video',
  'text-to-video-nsfw-anime-bg': 'novel-to-video',
  'text-to-video-rc3': 'novel-to-video',
  'webnovel-trailer-rc3': 'webnovel-trailer',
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

const STAGE_ICON_MAP: Record<string, React.ReactNode> = {
  'mithril_stage_id_converter': <Hash className="w-6 h-6" />,
  'mithril_stage2':             <Scissors className="w-6 h-6" />,
  'mithril_stage3':             <User className="w-6 h-6" />,
  'mithril_stage4':             <Film className="w-6 h-6" />,
  'mithril_stage5_prop':        <Box className="w-6 h-6" />,
  'mithril_stage5':             <Image className="w-6 h-6" />,
  'mithril_stage5_3d_bg':       <Layers className="w-6 h-6" />,
  'mithril_stage6':             <Wand2 className="w-6 h-6" />,
  'mithril_stage7':             <Video className="w-6 h-6" />,
  'mithril_i2v_stage1':                   <SplitSquareHorizontal className="w-6 h-6" />,
  'mithril_i2v_stage2':                   <PanelLeft className="w-6 h-6" />,
  'mithril_i2v_stage2_colorizer':         <Palette className="w-6 h-6" />,
  'mithril_i2v_stage_character_designer': <Users className="w-6 h-6" />,
  'mithril_i2v_stage3':                   <ScrollText className="w-6 h-6" />,
  'mithril_i2v_stage4':                   <Clapperboard className="w-6 h-6" />,
  'mithril_i2v_stage_style_converter':    <Wand2 className="w-6 h-6" />,
  'mithril_i2v_stage5':                   <Video className="w-6 h-6" />,
  'mithril_i2v_stage_webtoon_reframe':    <ScrollText className="w-6 h-6" />,
  'mithril_i2v_stage_webtoon_composer':   <Layers className="w-6 h-6" />,
  'mithril_v2v_stage1':                   <Film className="w-6 h-6" />,
  'mithril_v2v_stage2':                   <Video className="w-6 h-6" />,
};

/**
 * Primary "New Project" CTA — the homepage's animated-gradient pill treatment
 * (see page.tsx's "시작하기" button) reused here instead of a flat shadcn
 * Button, so the app's single most-clicked action doesn't look like a
 * leftover default control. Label is hardcoded to English ("New Project")
 * regardless of UI language, by request.
 */
function NewProjectCTA({ onClick, className }: { onClick: () => void; className?: string }) {
  return (
    <NoiseBackground
      containerClassName={`group w-fit rounded-full p-1 transition-transform duration-200 hover:-translate-y-0.5 ${className ?? ''}`}
      gradientColors={['rgb(97, 156, 209)', 'rgb(157, 203, 245)', 'rgb(74, 133, 186)']}
      noiseIntensity={0.12}
      speed={0.12}
    >
      <button
        onClick={onClick}
        className="flex items-center gap-2 rounded-full bg-[#619CD1] group-hover:bg-[#4A85BA] px-5 py-2.5 text-white text-sm font-semibold whitespace-nowrap shadow-[0px_2px_0px_0px_rgba(255,255,255,0.18)_inset,0px_1px_2px_0px_rgba(0,0,0,0.35)] transition-colors duration-150"
      >
        <Plus className="w-4 h-4 transition-transform duration-200 group-hover:rotate-90" />
        New Project
      </button>
    </NoiseBackground>
  );
}

export default function ProjectListPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { setCurrentProject } = useProject();
  const { user } = useMithrilAuth();
  const { uiMode } = useUiMode();
  const { toast } = useToast();
  const parseCategory = (value: string | null): TypeCategory | null =>
    value && value in CATEGORY_CONFIG ? (value as TypeCategory) : null;
  const [projects, setProjects] = useState<ProjectMetadata[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedCategory, setSelectedCategory] = useState<TypeCategory | null>(
    parseCategory(searchParams.get('category'))
  );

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
  // count, or null (closed). Replaces the native confirm()/alert() popups
  // with the shadcnUI AlertDialog below.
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
      const data = await listProjects({ id: user.id, role: user.role });
      setProjects(data);
    } catch (error) {
      console.error('Failed to load projects:', error);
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

  const filteredProjects = useMemo(() => {
    if (!selectedCategory) return projects;
    return projects.filter((p) => TYPE_CATEGORY_MAP[p.projectType] === selectedCategory);
  }, [projects, selectedCategory]);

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

  function handleDeleteClick(e: React.MouseEvent, project: ProjectMetadata) {
    e.stopPropagation();
    setDeleteTarget({ kind: 'single', project });
  }

  async function confirmDeleteSingle(projectId: string) {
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
      toast({ variant: 'success', title: '삭제 완료', description: '프로젝트가 삭제되었습니다.' });
    } catch (error) {
      console.error('Failed to delete project:', error);
      toast({ variant: 'destructive', title: '삭제 실패', description: '프로젝트 삭제에 실패했습니다. 다시 시도해주세요.' });
    } finally {
      setDeletingId(null);
    }
  }

  function toggleSelect(e: React.MouseEvent, projectId: string) {
    e.stopPropagation();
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
    if (selectedIds.size === 0) return;
    setDeleteTarget({ kind: 'bulk', count: selectedIds.size });
  }

  async function confirmBulkDelete() {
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
        title: '일부 삭제 실패',
        description: `${failedIds.length}개 프로젝트를 삭제하지 못했습니다. 다시 시도해주세요.`,
      });
    } else {
      toast({ variant: 'success', title: '삭제 완료', description: `${idsToDelete.length}개 프로젝트가 삭제되었습니다.` });
    }
  }

  async function handleConfirmDelete() {
    if (!deleteTarget) return;
    const target = deleteTarget;
    setDeleteTarget(null);
    if (target.kind === 'single') {
      await confirmDeleteSingle(target.project.id);
    } else {
      await confirmBulkDelete();
    }
  }

  function handleProjectCreated(newProject: ProjectMetadata) {
    setProjects((prev) => [newProject, ...prev]);
    const cat = TYPE_CATEGORY_MAP[newProject.projectType];
    if (cat) handleCategorySelect(cat);
  }

  function handleRenameClick(e: React.MouseEvent, project: ProjectMetadata) {
    e.stopPropagation();
    setProjectToRename(project);
    setIsRenameModalOpen(true);
  }

  function handleProjectRenamed(renamedProject: ProjectMetadata) {
    setProjects((prev) => prev.map((p) => (p.id === renamedProject.id ? renamedProject : p)));
    setIsRenameModalOpen(false);
    setProjectToRename(null);
  }

  function handleCopyClick(e: React.MouseEvent, project: ProjectMetadata) {
    e.stopPropagation();
    setProjectToCopy(project);
    setIsCopyModalOpen(true);
  }

  async function handleProjectCopied(newName: string) {
    if (!user || !projectToCopy) return;
    const sourceProjectId = projectToCopy.id;
    try {
      setCopyingId(sourceProjectId);
      const copiedProject = await copyProject(sourceProjectId, newName, { id: user.id, role: user.role });
      try {
        await copyAllProjectFiles(sourceProjectId, copiedProject.id);
      } catch (s3Error) {
        console.error('Failed to copy S3 files:', s3Error);
        await clearAllProjectFiles(copiedProject.id).catch(() => {});
        await deleteProject(copiedProject.id, { id: user.id, role: user.role }).catch(() => {});
        throw new Error('Failed to copy project files. Copy was rolled back.');
      }
      setProjects((prev) => [copiedProject, ...prev]);
      setIsCopyModalOpen(false);
      setProjectToCopy(null);
      toast({ variant: 'success', title: '프로젝트가 복사되었습니다', description: `"${copiedProject.name}" 프로젝트가 준비되었습니다.` });
    } catch (error) {
      console.error('Failed to copy project:', error);
      toast({
        variant: 'destructive',
        title: '복사 실패',
        description: error instanceof Error ? error.message : '프로젝트 복사에 실패했습니다. 다시 시도해주세요.',
      });
    } finally {
      setCopyingId(null);
    }
  }

  function formatDate(timestamp: any) {
    if (!timestamp) return '';
    const date = timestamp.toDate ? timestamp.toDate() : new Date(timestamp);
    return date.toLocaleDateString('ko-KR', { year: 'numeric', month: 'short', day: 'numeric' });
  }

  function getStageLabel(projectType: ProjectType, stageId: number): string {
    const stageConfig = getStageConfig(projectType, stageId);
    if (!stageConfig) return `${stageId}단계`;
    const labelMap: Record<string, string> = {
      'mithril_stage1': '업로드',
      'mithril_stage_id_converter': 'ID 변환',
      'mithril_stage2': '스토리 분할',
      'mithril_stage3': '캐릭터',
      'mithril_stage4': '스토리보드',
      'mithril_stage5_prop': '에셋',
      'mithril_stage5': '배경',
      'mithril_stage5_3d_bg': '3D 배경 스튜디오',
      'mithril_stage6': '이미지 클립',
      'mithril_stage7': '비디오',
      'mithril_i2v_stage1': '패널 분할',
      'mithril_i2v_stage2': '패널 편집기',
      'mithril_i2v_stage2_colorizer': '패널 채색',
      'mithril_i2v_stage_character_designer': '캐릭터 디자이너',
      'mithril_i2v_stage3': '대본 작성',
      'mithril_i2v_stage4': '스토리보드 편집기',
      'mithril_i2v_stage_style_converter': '스타일 변환기',
      'mithril_i2v_stage5': '비디오 생성',
      'mithril_i2v_stage_webtoon_reframe': '웹툰 리프레임',
      'mithril_i2v_stage_webtoon_composer': '웹툰 편집기',
      'mithril_v2v_stage1': '클립 업로드',
      'mithril_v2v_stage2': '리스타일 검토',
    };
    return labelMap[stageConfig.labelKey] || `${stageId}단계`;
  }

  function getStageIcon(projectType: ProjectType, stageId: number): React.ReactNode {
    const stageConfig = getStageConfig(projectType, stageId);
    if (!stageConfig) return <Folder className="w-6 h-6" />;
    return STAGE_ICON_MAP[stageConfig.labelKey] ?? <Folder className="w-6 h-6" />;
  }

  // ── Project List Rows ─────────────────────────────────────────────────────

  function renderProjectList() {
    if (loading) {
      return (
        <div className="bg-[#211F21] border border-[#272727] rounded-xl overflow-hidden">
          {[1, 2, 3].map((i) => (
            <div key={i} className="flex items-center gap-3 px-6 py-4 border-b border-[#272727] last:border-0 animate-pulse">
              <div className="w-4 h-4 bg-[#272727] rounded" />
              <div className="h-4 bg-[#272727] rounded flex-1" />
              <div className="h-4 bg-[#272727] rounded w-28" />
            </div>
          ))}
        </div>
      );
    }

    if (filteredProjects.length === 0) {
      return (
        <div className="flex flex-col items-center gap-4 py-20 bg-[#211F21] border border-[#272727] rounded-xl">
          <Folder className="w-12 h-12 text-gray-600" />
          <p className="text-gray-500 text-sm">{selectedCategory ? '이 카테고리에 프로젝트가 없습니다' : '아직 프로젝트가 없습니다'}</p>
          <NewProjectCTA onClick={handleNewProject} className="mt-2" />
        </div>
      );
    }

    return (
      <div className="bg-[#211F21] border border-[#272727] rounded-xl overflow-hidden">
        {/* Table header */}
        <div className="flex items-center gap-3 px-6 py-3 border-b border-[#272727] bg-[#1A1A1C]">
          {isSelectMode ? (
            <div className="flex items-center gap-3 flex-shrink-0">
              <Button
                variant="ghost"
                onClick={toggleSelectAll}
                className="h-auto p-0 text-xs font-medium text-gray-500 hover:text-[#619CD1] hover:bg-transparent uppercase tracking-widest transition-colors"
              >
                모두선택
              </Button>
              <Button
                variant="ghost"
                onClick={toggleSelectMode}
                className="h-auto p-0 text-xs font-medium text-gray-500 hover:text-[#E8E8E8] hover:bg-transparent transition-colors"
              >
                취소
              </Button>
            </div>
          ) : (
            <Button
              variant="ghost"
              onClick={toggleSelectMode}
              className="h-auto w-10 flex-shrink-0 justify-start p-0 text-left text-xs font-medium text-gray-500 hover:text-[#619CD1] hover:bg-transparent uppercase tracking-widest transition-colors"
            >
              선택
            </Button>
          )}
          <span className="w-32 flex-shrink-0 text-xs font-medium text-gray-500 uppercase tracking-widest hidden sm:block">유형</span>
          <span className="flex-1 text-xs font-medium text-gray-500 uppercase tracking-widest">이름</span>
          <span className="text-xs font-medium text-gray-500 uppercase tracking-widest flex-shrink-0 mr-4 hidden sm:block">단계</span>
          <span className="text-xs font-medium text-gray-500 uppercase tracking-widest flex-shrink-0 w-28 text-right hidden lg:block">생성일</span>
          <span className="text-xs font-medium text-gray-500 uppercase tracking-widest flex-shrink-0 w-28 text-right hidden md:block">수정일</span>
          <div className="w-[82px] flex-shrink-0" />
        </div>
        {filteredProjects.map((project, idx) => {
          const cat = TYPE_CATEGORY_MAP[project.projectType];
          const config = cat ? CATEGORY_CONFIG[cat] : null;
          return (
          <div
            key={project.id}
            onClick={() => handleProjectClick(project)}
            className={`flex items-center gap-3 px-6 py-4 cursor-pointer hover:bg-[#1A1A1C] transition-colors group ${idx < filteredProjects.length - 1 ? 'border-b border-[#272727]' : ''} ${selectedIds.has(project.id) ? 'bg-[#619CD1]/[0.06]' : ''}`}
          >
            <div className="w-10 flex-shrink-0 flex items-center">
              {isSelectMode && (
                <input
                  type="checkbox"
                  checked={selectedIds.has(project.id)}
                  onClick={(e) => toggleSelect(e, project.id)}
                  onChange={() => {}}
                  className="w-4 h-4 accent-[#619CD1] cursor-pointer"
                  aria-label={`${project.name} 선택`}
                />
              )}
            </div>
            <Folder className="w-4 h-4 text-gray-500 flex-shrink-0" />
            <span className="w-32 flex-shrink-0 hidden sm:block">
              {config && (
                <span className={`inline-block px-2 py-0.5 rounded text-[11px] font-medium truncate max-w-full ${config.iconBg} ${config.accent}`}>
                  {config.shortLabel}
                </span>
              )}
            </span>
            <span className="flex-1 text-[14px] text-[#E8E8E8] truncate">{project.name}</span>
            <span className="text-xs text-gray-500 flex-shrink-0 mr-4 hidden sm:block">
              {getStageLabel(project.projectType, project.currentStage)}
            </span>
            <span className="text-xs text-gray-500 flex-shrink-0 w-28 text-right hidden lg:block">
              {formatDate(project.createdAt)}
            </span>
            <span className="text-xs text-gray-500 flex-shrink-0 w-28 text-right hidden md:block">
              {formatDate(project.updatedAt)}
            </span>
            {/* Hover actions — hidden while selecting, since bulk actions take over */}
            {!isSelectMode && (
            <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity ml-2">
              <Button
                variant="ghost"
                onClick={(e) => handleRenameClick(e, project)}
                className="h-auto w-auto p-1.5 rounded text-gray-500 hover:text-[#E8E8E8] hover:bg-[#272727] transition-colors"
              >
                <Pencil className="w-3.5 h-3.5" />
              </Button>
              <Button
                variant="ghost"
                onClick={(e) => handleCopyClick(e, project)}
                disabled={copyingId === project.id}
                className="h-auto w-auto p-1.5 rounded text-gray-500 hover:text-[#E8E8E8] hover:bg-[#272727] transition-colors disabled:opacity-40"
              >
                <Copy className="w-3.5 h-3.5" />
              </Button>
              <Button
                variant="ghost"
                onClick={(e) => handleDeleteClick(e, project)}
                disabled={deletingId === project.id}
                className="h-auto w-auto p-1.5 rounded text-gray-500 hover:text-red-400 hover:bg-red-500/10 transition-colors disabled:opacity-40"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </Button>
            </div>
            )}
          </div>
          );
        })}
      </div>
    );
  }

  // ── Project Grid Cards (view alternate) ──────────────────────────────────

  function renderProjectGrid() {
    if (loading) {
      return (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <div key={i} className="h-44 bg-[#211F21] border border-[#272727] rounded-xl animate-pulse" />
          ))}
        </div>
      );
    }

    if (filteredProjects.length === 0) {
      return (
        <div className="flex flex-col items-center gap-4 py-20 bg-[#211F21] border border-[#272727] rounded-xl">
          <Folder className="w-12 h-12 text-gray-600" />
          <p className="text-gray-500 text-sm">{selectedCategory ? '이 카테고리에 프로젝트가 없습니다' : '아직 프로젝트가 없습니다'}</p>
          <NewProjectCTA onClick={handleNewProject} className="mt-2" />
        </div>
      );
    }

    return (
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {filteredProjects.map((project) => {
          const cat = TYPE_CATEGORY_MAP[project.projectType];
          const config = cat ? CATEGORY_CONFIG[cat] : null;
          return (
            <div
              key={project.id}
              onClick={() => handleProjectClick(project)}
              className={`relative flex flex-col gap-3 p-5 bg-[#211F21] border rounded-xl cursor-pointer transition-colors group ${
                selectedIds.has(project.id) ? 'border-[#619CD1]' : 'border-[#272727] hover:border-[#619CD1]'
              }`}
            >
              {isSelectMode && (
                <input
                  type="checkbox"
                  checked={selectedIds.has(project.id)}
                  onClick={(e) => toggleSelect(e, project.id)}
                  onChange={() => {}}
                  className="absolute top-3 left-3 w-4 h-4 accent-[#619CD1] cursor-pointer"
                  aria-label={`${project.name} 선택`}
                />
              )}
              <div className={`p-2 rounded-lg w-fit ${config?.iconBg ?? 'bg-gray-500/10'} ${config?.accent ?? 'text-gray-400'}`}>
                {getStageIcon(project.projectType, project.currentStage)}
              </div>
              <p className="text-[14px] font-semibold text-[#E8E8E8] truncate">{project.name}</p>
              <p className="text-xs text-gray-500">생성일 {formatDate(project.createdAt)}</p>
              <p className="text-xs text-gray-500">수정일 {formatDate(project.updatedAt)}</p>
              <div className="mt-auto pt-3 border-t border-[#272727] flex flex-col gap-0.5">
                <span className="text-[11px] text-gray-600">단계: {getStageLabel(project.projectType, project.currentStage)}</span>
              </div>
              {!isSelectMode && (
              <div className="absolute top-3 right-3 flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                <Button
                  variant="ghost"
                  onClick={(e) => handleRenameClick(e, project)}
                  className="h-auto w-auto p-1.5 rounded text-gray-500 hover:text-[#E8E8E8] hover:bg-[#272727] transition-colors"
                >
                  <Pencil className="w-3.5 h-3.5" />
                </Button>
                <Button
                  variant="ghost"
                  onClick={(e) => handleCopyClick(e, project)}
                  disabled={copyingId === project.id}
                  className="h-auto w-auto p-1.5 rounded text-gray-500 hover:text-[#E8E8E8] hover:bg-[#272727] transition-colors disabled:opacity-40"
                >
                  <Copy className="w-3.5 h-3.5" />
                </Button>
                <Button
                  variant="ghost"
                  onClick={(e) => handleDeleteClick(e, project)}
                  disabled={deletingId === project.id}
                  className="h-auto w-auto p-1.5 rounded text-gray-500 hover:text-red-400 hover:bg-red-500/10 transition-colors disabled:opacity-40"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </Button>
              </div>
              )}
            </div>
          );
        })}
      </div>
    );
  }

  // ── Render ────────────────────────────────────────────────────────────────

  return (
    <div className="min-h-screen bg-[#0F0F0F] text-[#E8E8E8]">
      <MithrilHeader />
      <div className="w-full px-4 sm:px-8 lg:px-12 py-6 pt-20">

        {/* Header */}
        <div className="flex flex-wrap justify-between items-center gap-4 mb-6">
          <div>
            <h1 className="text-3xl font-bold tracking-tight">내 프로젝트</h1>
            <p className="text-gray-500 text-sm mt-1">
              스토리를 영상으로 만드는 프로젝트를 생성하고 관리하세요
            </p>
          </div>
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-1 bg-[#211F21] border border-[#272727] rounded-lg p-1">
              <Button
                variant="ghost"
                onClick={() => toggleViewMode('list')}
                className={`h-auto w-auto p-1.5 rounded transition-colors ${viewMode === 'list' ? 'bg-[#272727] text-[#E8E8E8] hover:bg-[#272727]' : 'text-gray-500 hover:text-[#E8E8E8]'}`}
              >
                <LayoutList className="w-4 h-4" />
              </Button>
              <Button
                variant="ghost"
                onClick={() => toggleViewMode('grid')}
                className={`h-auto w-auto p-1.5 rounded transition-colors ${viewMode === 'grid' ? 'bg-[#272727] text-[#E8E8E8] hover:bg-[#272727]' : 'text-gray-500 hover:text-[#E8E8E8]'}`}
              >
                <LayoutGrid className="w-4 h-4" />
              </Button>
            </div>
            <NewProjectCTA onClick={handleNewProject} />
          </div>
        </div>

        {/* Category filter tabs */}
        <div className="flex items-center gap-6 border-b border-[#272727] mb-6 overflow-x-auto no-scrollbar">
          <Button
            variant="ghost"
            onClick={() => handleCategorySelect(null)}
            className={`h-auto shrink-0 rounded-none pb-3 text-[14px] font-medium border-b-2 hover:bg-transparent transition-colors ${
              !selectedCategory
                ? 'text-white border-white'
                : 'text-gray-500 border-transparent hover:text-gray-300'
            }`}
          >
            전체 ({projects.length})
          </Button>
          {TAB_CATEGORY_ORDER.map((cat) => {
            const config = CATEGORY_CONFIG[cat];
            return (
              <Button
                key={cat}
                variant="ghost"
                onClick={() => handleCategorySelect(cat)}
                className={`h-auto shrink-0 rounded-none pb-3 text-[14px] font-medium border-b-2 hover:bg-transparent transition-colors ${
                  selectedCategory === cat
                    ? 'text-white border-white'
                    : 'text-gray-500 border-transparent hover:text-gray-300'
                }`}
              >
                {config.shortLabel} ({projectCountByCategory[cat]})
              </Button>
            );
          })}
        </div>

        {/* Bulk selection bar — appears once at least one project is checked */}
        {selectedIds.size > 0 && (
          <div className="flex items-center justify-between gap-3 mb-4 px-4 py-3 rounded-xl bg-white/[0.03] border border-white/[0.08]">
            <div className="flex items-center gap-1.5">
              <span className="text-sm text-[#619CD1] font-semibold tabular-nums">{selectedIds.size}</span>
              <span className="text-sm text-[#E8E8E8]/85 font-medium">개 선택됨</span>
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setSelectedIds(new Set())}
                className="h-auto px-3 py-1.5 text-xs font-medium text-gray-400 hover:text-[#E8E8E8] hover:bg-white/[0.06]"
              >
                선택 해제
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={handleBulkDeleteClick}
                disabled={isBulkDeleting}
                className="h-auto px-3 py-1.5 bg-red-500/10 hover:bg-red-500/20 disabled:opacity-40 text-red-400 border border-red-500/20 hover:border-red-500/30 gap-1.5"
              >
                <Trash2 className="w-3.5 h-3.5" />
                {isBulkDeleting ? '삭제하는 중...' : '선택 삭제'}
              </Button>
            </div>
          </div>
        )}

        {/* Content */}
        {viewMode === 'grid' ? renderProjectGrid() : renderProjectList()}

      </div>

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

      {/* Delete confirmation — replaces the native confirm() popup for both the
          per-row delete and the bulk-select delete action. */}
      <AlertDialog open={!!deleteTarget} onOpenChange={(open) => { if (!open) setDeleteTarget(null); }}>
        <AlertDialogContent className="bg-[#151517] border-[#272727] text-[#E8E8E8] sm:max-w-md">
          <AlertDialogHeader>
            <div className="mx-auto sm:mx-0 flex h-11 w-11 items-center justify-center rounded-full bg-red-500/10 mb-1">
              <Trash2 className="w-5 h-5 text-red-400" />
            </div>
            <AlertDialogTitle className="text-[#E8E8E8]">
              {deleteTarget?.kind === 'bulk'
                ? `선택한 ${deleteTarget.count}개 프로젝트를 삭제하시겠습니까?`
                : '이 프로젝트를 삭제하시겠습니까?'}
            </AlertDialogTitle>
            <AlertDialogDescription className="text-gray-500">
              이미지와 영상을 포함한 모든 데이터가 영구적으로 삭제됩니다. 이 작업은 되돌릴 수 없습니다.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="bg-transparent border-[#272727] text-gray-400 hover:bg-[#211F21] hover:text-[#E8E8E8]">
              취소
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={handleConfirmDelete}
              className="bg-red-600 hover:bg-red-700 text-white"
            >
              삭제
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
