"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { Sparkles, X, ChevronRight, Loader2, Download } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useProject } from "@/contexts/ProjectContext";
import { useToast } from "@/hooks/use-toast";
import { useDirectionAnalysisOrchestrator } from "./hooks/useDirectionAnalysisOrchestrator";
import { DirectionAnalysisTable } from "./components/DirectionAnalysisTable";
import type { DirectionAnalysisJobUpdate } from "./hooks/useDirectionAnalysisOrchestrator";

export default function DirectionAnalysis() {
  const {
    storyboardGenerator,
    customApiKey,
    goToNextStage,
    reloadFromFirestore,
  } = useMithril();

  const { currentProjectId } = useProject();
  const { toast } = useToast();
  const { t } = useLanguage();

  const [isGenerating, setIsGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isCompleted, setIsCompleted] = useState(false);
  const [progress, setProgress] = useState<{ completed: number; total: number } | null>(null);

  const activeJobIdRef = useRef<string | null>(null);

  const handleJobUpdate = useCallback((update: DirectionAnalysisJobUpdate) => {
    if (update.status === "completed") {
      setIsGenerating(false);
      setIsCompleted(true);
      setError(null);
      if (update.clipsCount) {
        setProgress({ completed: update.clipsCount, total: update.clipsCount });
      }
      void reloadFromFirestore();
    } else if (update.status === "failed") {
      setIsGenerating(false);
      setError(update.error || t("direction_analysis_failed"));
    } else if (update.status === "generating" || update.status === "pending" || update.status === "retrying") {
      setIsGenerating(true);
      if (update.clipsCount) {
        setProgress({ completed: update.completedCount ?? 0, total: update.clipsCount });
      }
    }
  }, [reloadFromFirestore, t]);

  const { submitJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } =
    useDirectionAnalysisOrchestrator({
      projectId: currentProjectId,
      customApiKey,
      onJobUpdate: handleJobUpdate,
      enabled: true,
    });

  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach((update) => handleJobUpdate(update));
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  const handleGenerate = useCallback(async () => {
    if (!currentProjectId) return;
    if (storyboardGenerator.scenes.length === 0) {
      toast({ title: t("direction_analysis_storyboard_missing_title"), description: t("direction_analysis_storyboard_missing_desc"), variant: "destructive" });
      return;
    }

    setIsGenerating(true);
    setError(null);

    const response = await submitJob({ partIndex: storyboardGenerator.activePartIndex });

    if (!response.success) {
      setIsGenerating(false);
      setError(response.error || t("direction_analysis_submit_failed"));
      toast({ title: t("direction_analysis_submit_failed_title"), description: response.error, variant: "destructive" });
      return;
    }

    activeJobIdRef.current = response.jobId ?? null;
  }, [currentProjectId, storyboardGenerator.scenes, storyboardGenerator.activePartIndex, submitJob, toast, t]);

  const handleCancel = useCallback(async () => {
    if (!activeJobIdRef.current) return;
    await cancelJob(activeJobIdRef.current);
    activeJobIdRef.current = null;
    setIsGenerating(false);
  }, [cancelJob]);

  const handleDownloadCSV = useCallback(() => {
    const { scenes } = storyboardGenerator;
    if (scenes.length === 0) return;

    const q = (s: string) => `"${s.replace(/"/g, '""')}"`;

    // Export column names, not UI copy — kept English so downstream tooling reading
    // the CSV sees stable headers regardless of the UI language.
    const headers = [
      "Scene", "Clip", "Length", "Accumulated Time",
      "Background ID", "Bg ID (A)", "Bg ID (B)", "Bg ID (C)", "Bg ID (D)",
      "Background Prompt", "Story",
      "Attention Device", "Attention Action", "Attention Expression", "Attention Mood",
      "Image Prompt (Start)", "Image Prompt (End)",
      "Image Prompt A", "Image Prompt B", "Image Prompt C", "Image Prompt D",
      "Video Prompt", "Video Prompt A", "Video Prompt B", "Video Prompt C", "Video Prompt D",
      "Dialogue (Ko)", "Dialogue (En)", "Narration (Ko)", "Narration (En)",
      "SFX (Ko)", "SFX (En)", "BGM (Ko)", "BGM (En)",
      // Direction analysis columns
      "Archetype Category", "Scene Archetype", "Style / Mood",
      "Dynamic Description A", "Dynamic Description B", "Dynamic Description C", "Dynamic Description D",
      "Static Description", "Audio Notes",
    ];

    const rows = scenes.flatMap((scene, si) =>
      scene.clips.map((clip, ci) => {
        const da = clip.directionAnalysis;
        return [
          q(`Scene ${si + 1}: ${scene.sceneTitle}`),
          `"${si + 1}-${ci + 1}"`,
          clip.length,
          clip.accumulatedTime,
          clip.backgroundId,
          clip.backgroundIdA || "",
          clip.backgroundIdB || "",
          clip.backgroundIdC || "",
          clip.backgroundIdD || "",
          q(clip.backgroundPrompt),
          q(clip.story),
          q(clip.attentionDevice || ""),
          q(clip.attentionAction || ""),
          q(clip.attentionExpression || ""),
          q(clip.attentionMood || ""),
          q(clip.imagePrompt),
          q(clip.imagePromptEnd || ""),
          q(clip.imagePromptA || ""),
          q(clip.imagePromptB || ""),
          q(clip.imagePromptC || ""),
          q(clip.imagePromptD || ""),
          q(clip.videoPrompt),
          q(clip.videoPromptA || ""),
          q(clip.videoPromptB || ""),
          q(clip.videoPromptC || ""),
          q(clip.videoPromptD || ""),
          q(clip.dialogue),
          q(clip.dialogueEn),
          q(clip.narration || ""),
          q(clip.narrationEn || ""),
          q(clip.sfx),
          q(clip.sfxEn),
          q(clip.bgm),
          q(clip.bgmEn),
          // Direction analysis
          da ? q(da.archetypeCategory) : "",
          da ? q(da.sceneArchetype) : "",
          da ? q(da.styleMood) : "",
          da ? q(da.dynamicDescriptionA || da.dynamicDescription || "") : "",
          da ? q(da.dynamicDescriptionB || "") : "",
          da ? q(da.dynamicDescriptionC || "") : "",
          da ? q(da.dynamicDescriptionD || "") : "",
          da ? q(da.staticDescription) : "",
          da ? q(da.audioNotes || "") : "",
        ].join(",");
      })
    );

    const csvContent = [headers.join(","), ...rows].join("\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `direction_analysis_part${(storyboardGenerator.activePartIndex ?? 0) + 1}.csv`;
    link.click();
  }, [storyboardGenerator]);

  const allClipsCount = storyboardGenerator.scenes.reduce((sum, scene) => sum + scene.clips.length, 0);
  const analyzedCount = storyboardGenerator.scenes
    .flatMap((scene) => scene.clips)
    .filter((clip) => clip.directionAnalysis).length;

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6 p-4">
      <section className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-gray-800 dark:bg-gray-900">
        <div className="flex flex-col gap-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">{t("direction_analysis_title")}</h3>
            <div className="flex items-center gap-3 text-sm text-gray-600 dark:text-gray-400">
              <span>{t("direction_analysis_subtitle")}</span>
              {allClipsCount > 0 && (
                <>
                  <span>·</span>
                  <span>
                    {t("direction_analysis_completed_label")}<strong className="text-gray-900 dark:text-gray-100">{analyzedCount}/{allClipsCount}</strong>
                  </span>
                </>
              )}
            </div>
          </div>
        </div>
      </section>

      <div className="flex flex-wrap items-center gap-3">
        <button
          className="inline-flex items-center gap-2 rounded-md bg-[#619CD1] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-[#4A84BA] disabled:cursor-not-allowed disabled:opacity-50"
          onClick={handleGenerate}
          disabled={isGenerating || storyboardGenerator.scenes.length === 0}
        >
          {isGenerating ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Sparkles className="h-4 w-4" />
          )}
          {t("direction_analysis_run")}
        </button>

        {isGenerating && (
          <button
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 transition-colors hover:bg-gray-100 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200 dark:hover:bg-gray-800"
            onClick={handleCancel}
          >
            <X className="h-4 w-4" />
            {t("direction_analysis_cancel")}
          </button>
        )}

        {analyzedCount > 0 && !isGenerating && (
          <button
            className="inline-flex items-center gap-1.5 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 transition-colors hover:bg-gray-100 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200 dark:hover:bg-gray-800"
            onClick={handleDownloadCSV}
          >
            <Download className="h-3.5 w-3.5" />
            {t("direction_analysis_download_csv")}
          </button>
        )}
      </div>

      {isGenerating && progress && (
        <div className="flex items-center gap-3 text-sm">
          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-[#619CD1]" />
          <span className="text-gray-700 dark:text-gray-300">
            {t("direction_analysis_analyzing_clips")} {progress.completed}/{progress.total}
          </span>
          <div className="h-2 w-full max-w-xs overflow-hidden rounded-full bg-gray-200 dark:bg-gray-800">
            <div
              className="h-full bg-[#619CD1] transition-all"
              style={{ width: `${Math.min(100, (progress.completed / Math.max(1, progress.total)) * 100)}%` }}
            />
          </div>
        </div>
      )}

      {isGenerating && !progress && (
        <div className="flex items-center gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-sm text-sky-800 dark:border-sky-900 dark:bg-sky-950 dark:text-sky-200">
          <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
          <span>{t("direction_analysis_running_all")}</span>
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
          <span>{error}</span>
        </div>
      )}

      {storyboardGenerator.scenes.length > 0 && (
        <section className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-gray-800 dark:bg-gray-900">
          <div className="flex flex-col gap-4 p-4">
            <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">{t("direction_analysis_clip_analysis")}</h3>
            <DirectionAnalysisTable
              scenes={storyboardGenerator.scenes}
              isCompleted={isCompleted}
              projectId={currentProjectId}
            />
          </div>
        </section>
      )}

      {storyboardGenerator.scenes.length === 0 && (
        <div className="rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-sm text-gray-700 dark:border-gray-800 dark:bg-gray-900/60 dark:text-gray-300">
          <span>{t("direction_analysis_storyboard_required")}</span>
        </div>
      )}
    </div>
  );
}
