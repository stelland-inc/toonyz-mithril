"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { Sparkles, X, ChevronRight, Trash2, Loader2 } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { getChapter } from "../services/firestore";
import { useToast } from "@/hooks/use-toast";
import { useStoryAdaptationOrchestrator } from "./hooks/useStoryAdaptationOrchestrator";
import { AdaptedStoryTable } from "./components/AdaptedStoryTable";
import type { AdaptedScene } from "../services/firestore/types";
import type { StoryAdaptationJobUpdate } from "./hooks/useStoryAdaptationOrchestrator";

export default function StoryAdaptation() {
  const {
    storySplitter,
    storyAdaptation,
    saveStoryAdaptationResult,
    clearStoryAdaptation,
    setStoryAdaptationGenerating,
    goToNextStage,
    isStageSkipped,
    customApiKey,
  } = useMithril();

  const { currentProjectId } = useProject();
  const { toast } = useToast();

  // Source text — loaded from StorySplitter parts or chapter
  const [splitParts, setSplitParts] = useState<string[]>([]);
  const [selectedPartIndex, setSelectedPartIndex] = useState(0);

  // Config state
  const [targetDuration, setTargetDuration] = useState("5분");
  const [genreHint, setGenreHint] = useState("");
  const [customInstruction, setCustomInstruction] = useState("");

  // Active job for cancel
  const activeJobIdRef = useRef<string | null>(null);

  const { isGenerating, error, result } = storyAdaptation;

  // Load source text from context/Firestore
  useEffect(() => {
    const loadParts = async () => {
      if (isStageSkipped(2)) {
        if (!currentProjectId) return;
        try {
          const chapter = await getChapter(currentProjectId);
          if (chapter?.content) setSplitParts([chapter.content]);
        } catch (err) {
          console.error("Failed to load chapter:", err);
        }
      } else {
        const parts = storySplitter.result?.parts;
        if (parts && parts.length > 0) {
          setSplitParts(parts.map((p) => p.text));
        }
      }
    };
    loadParts();
  }, [storySplitter.result, isStageSkipped, currentProjectId]);

  const handleJobUpdate = useCallback((update: StoryAdaptationJobUpdate) => {
    if (update.status === 'completed' && update.result) {
      saveStoryAdaptationResult({
        adaptedScenes: update.result.adaptedScenes as AdaptedScene[],
        genre: update.result.genre,
        adaptationNotes: update.result.adaptationNotes,
        estimatedTotalDuration: update.result.estimatedTotalDuration,
        characterSummary: update.result.characterSummary,
        jobId: update.jobId,
      });
    } else if (update.status === 'failed') {
      setStoryAdaptationGenerating(false, update.error || '생성에 실패했습니다.');
    } else if (update.status === 'generating' || update.status === 'pending' || update.status === 'retrying') {
      setStoryAdaptationGenerating(true);
    }
  }, [saveStoryAdaptationResult, setStoryAdaptationGenerating]);

  const { submitJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } =
    useStoryAdaptationOrchestrator({
      projectId: currentProjectId,
      customApiKey,
      onJobUpdate: handleJobUpdate,
      enabled: true,
    });

  // Apply any pending completed updates (initial snapshot race fix)
  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach((update) => handleJobUpdate(update));
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  const handleGenerate = useCallback(async () => {
    const sourceText = splitParts[selectedPartIndex];
    if (!sourceText?.trim()) {
      toast({ title: "소스 텍스트가 없습니다", description: "먼저 소설 텍스트를 업로드하거나 스토리를 분할해주세요.", variant: "destructive" });
      return;
    }
    if (!currentProjectId) return;

    setStoryAdaptationGenerating(true);

    const response = await submitJob({
      text: sourceText,
      partIndex: selectedPartIndex,
      targetDuration,
      genreHint: genreHint.trim() || undefined,
      customInstruction: customInstruction.trim() || undefined,
    });

    if (!response.success) {
      setStoryAdaptationGenerating(false, response.error || '제출에 실패했습니다.');
      toast({ title: "제출 실패", description: response.error, variant: "destructive" });
      return;
    }

    activeJobIdRef.current = response.jobId ?? null;
  }, [splitParts, selectedPartIndex, currentProjectId, targetDuration, genreHint, customInstruction, setStoryAdaptationGenerating, submitJob, toast]);

  const handleCancel = useCallback(async () => {
    if (!activeJobIdRef.current) return;
    await cancelJob(activeJobIdRef.current);
    activeJobIdRef.current = null;
    setStoryAdaptationGenerating(false);
  }, [cancelJob, setStoryAdaptationGenerating]);

  const handleClear = useCallback(async () => {
    await clearStoryAdaptation();
    activeJobIdRef.current = null;
  }, [clearStoryAdaptation]);

  const handleUpdateScene = useCallback(async (index: number, field: keyof AdaptedScene, value: string) => {
    if (!result) return;
    const updatedScenes = result.adaptedScenes.map((scene, i) =>
      i === index ? { ...scene, [field]: value } : scene
    );
    await saveStoryAdaptationResult({
      adaptedScenes: updatedScenes,
      genre: result.genre,
      adaptationNotes: result.adaptationNotes,
      estimatedTotalDuration: result.estimatedTotalDuration,
      characterSummary: result.characterSummary,
      jobId: result.jobId,
    });
  }, [result, saveStoryAdaptationResult]);

  const totalClips = result?.adaptedScenes.reduce((sum, s) => sum + s.estimatedClipCount, 0) ?? 0;

  return (
    <div className="flex flex-col gap-6 p-4 max-w-5xl mx-auto">

      {/* Source text */}
      <section className="card bg-base-200 shadow-sm">
        <div className="card-body gap-3">
          <h3 className="card-title text-base font-semibold">소스 텍스트</h3>

          {splitParts.length > 0 ? (
            <>
              {splitParts.length > 1 && (
                <div className="flex flex-wrap gap-2">
                  {splitParts.map((_, i) => (
                    <button
                      key={i}
                      className={`btn btn-sm ${selectedPartIndex === i ? 'btn-primary' : 'btn-ghost'}`}
                      onClick={() => setSelectedPartIndex(i)}
                    >
                      Part {i + 1}
                    </button>
                  ))}
                </div>
              )}
              <div className="text-sm text-base-content/60 bg-base-300 rounded-lg p-3 line-clamp-3">
                {splitParts[selectedPartIndex]?.slice(0, 320)}
                {(splitParts[selectedPartIndex]?.length ?? 0) > 320 && '…'}
              </div>
            </>
          ) : (
            <p className="text-sm text-base-content/40 italic">
              Stage 2 (스토리 분할기)를 먼저 완료하거나 소설 파일을 업로드하세요.
            </p>
          )}
        </div>
      </section>

      {/* Configuration */}
      <section className="card bg-base-200 shadow-sm">
        <div className="card-body gap-4">
          <h3 className="card-title text-base font-semibold">설정</h3>

          <div className="grid grid-cols-2 gap-4">
            <div className="form-control gap-1">
              <label className="label label-text text-xs">목표 영상 길이</label>
              <input
                type="text"
                className="input input-sm input-bordered"
                placeholder="예: 3분, 5분, 90초"
                value={targetDuration}
                onChange={(e) => setTargetDuration(e.target.value)}
                disabled={isGenerating}
              />
            </div>

            <div className="form-control gap-1">
              <label className="label label-text text-xs">장르 힌트 (선택)</label>
              <input
                type="text"
                className="input input-sm input-bordered"
                placeholder="예: 판타지, 로맨스, 액션"
                value={genreHint}
                onChange={(e) => setGenreHint(e.target.value)}
                disabled={isGenerating}
              />
            </div>
          </div>

          <div className="form-control gap-1">
            <label className="label label-text text-xs">커스텀 지시사항 (선택)</label>
            <textarea
              className="textarea textarea-sm textarea-bordered min-h-[72px] resize-none"
              placeholder="AI에게 추가 지시사항을 입력하세요..."
              value={customInstruction}
              onChange={(e) => setCustomInstruction(e.target.value)}
              disabled={isGenerating}
            />
          </div>
        </div>
      </section>

      {/* Action buttons */}
      <div className="flex items-center gap-3">
        <button
          className="btn btn-primary gap-2"
          onClick={handleGenerate}
          disabled={isGenerating || splitParts.length === 0}
        >
          {isGenerating ? (
            <Loader2 className="w-4 h-4 animate-spin" />
          ) : (
            <Sparkles className="w-4 h-4" />
          )}
          스토리 각색 생성
        </button>

        {isGenerating && (
          <button className="btn btn-ghost btn-sm gap-1" onClick={handleCancel}>
            <X className="w-4 h-4" />
            취소
          </button>
        )}

        {result && !isGenerating && (
          <button className="btn btn-ghost btn-sm gap-1 text-error" onClick={handleClear}>
            <Trash2 className="w-4 h-4" />
            초기화
          </button>
        )}
      </div>

      {/* Error */}
      {error && (
        <div className="alert alert-error text-sm">
          <span>{error}</span>
        </div>
      )}

      {/* Generating indicator */}
      {isGenerating && (
        <div className="alert alert-info text-sm gap-2">
          <Loader2 className="w-4 h-4 animate-spin shrink-0" />
          <span>스토리를 숏폼 구조로 각색하는 중입니다...</span>
        </div>
      )}

      {/* Results */}
      {result && (
        <section className="card bg-base-200 shadow-sm">
          <div className="card-body gap-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <h3 className="card-title text-base font-semibold">각색 결과</h3>
              <div className="flex items-center gap-3 text-sm text-base-content/60">
                <span>장르: <strong className="text-base-content">{result.genre}</strong></span>
                <span>·</span>
                <span>총 길이: <strong className="text-base-content">{result.estimatedTotalDuration}</strong></span>
                <span>·</span>
                <span>씬: <strong className="text-base-content">{result.adaptedScenes.length}개</strong></span>
                <span>·</span>
                <span>예상 클립: <strong className="text-base-content">{totalClips}개</strong></span>
              </div>
            </div>

            {result.adaptationNotes && (
              <p className="text-sm text-base-content/60 bg-base-300 rounded-lg px-3 py-2">
                {result.adaptationNotes}
              </p>
            )}

            <AdaptedStoryTable
              scenes={result.adaptedScenes}
              onUpdateScene={handleUpdateScene}
            />

            <div className="card-actions justify-end pt-2">
              <button
                className="btn btn-primary gap-2"
                onClick={goToNextStage}
              >
                스토리보드 생성으로 진행
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
