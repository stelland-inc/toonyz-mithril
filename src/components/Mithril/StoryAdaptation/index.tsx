"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { Sparkles, X, ChevronRight, Trash2, Loader2, Upload } from "lucide-react";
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

  const [splitParts, setSplitParts] = useState<string[]>([]);
  const [selectedPartIndex, setSelectedPartIndex] = useState(0);

  const [targetDuration, setTargetDuration] = useState("5 min");
  const [genreHint, setGenreHint] = useState("");
  const [customInstruction, setCustomInstruction] = useState("");

  const activeJobIdRef = useRef<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const { isGenerating, error, result } = storyAdaptation;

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
          setSplitParts(parts.map((part) => part.text));
        }
      }
    };

    loadParts();
  }, [storySplitter.result, isStageSkipped, currentProjectId]);

  const handleJobUpdate = useCallback((update: StoryAdaptationJobUpdate) => {
    if (update.status === "completed" && update.result) {
      saveStoryAdaptationResult({
        adaptedScenes: update.result.adaptedScenes as AdaptedScene[],
        genre: update.result.genre,
        adaptationNotes: update.result.adaptationNotes,
        estimatedTotalDuration: update.result.estimatedTotalDuration,
        characterSummary: update.result.characterSummary,
        jobId: update.jobId,
      });
    } else if (update.status === "failed") {
      setStoryAdaptationGenerating(false, update.error || "Story adaptation failed.");
    } else if (update.status === "generating" || update.status === "pending" || update.status === "retrying") {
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

  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach((update) => handleJobUpdate(update));
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  const handleGenerate = useCallback(async () => {
    const sourceText = splitParts[selectedPartIndex];

    if (!sourceText?.trim()) {
      toast({
        title: "No source text",
        description: "Upload story text first or complete Stage 2 splitting.",
        variant: "destructive",
      });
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
      setStoryAdaptationGenerating(false, response.error || "Job submission failed.");
      toast({ title: "Submission failed", description: response.error, variant: "destructive" });
      return;
    }

    activeJobIdRef.current = response.jobId ?? null;
  }, [
    splitParts,
    selectedPartIndex,
    currentProjectId,
    targetDuration,
    genreHint,
    customInstruction,
    setStoryAdaptationGenerating,
    submitJob,
    toast,
  ]);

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

  const handleFileChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      const text = ev.target?.result as string;
      if (!text) return;
      setSplitParts((prev) =>
        prev.length === 0
          ? [text]
          : prev.map((p, i) => (i === selectedPartIndex ? text : p))
      );
    };
    reader.readAsText(file);
    e.target.value = "";
  }, [selectedPartIndex]);

  const handleUpdateScene = useCallback(async (index: number, field: keyof AdaptedScene, value: string) => {
    if (!result) return;

    const updatedScenes = result.adaptedScenes.map((scene, sceneIndex) =>
      sceneIndex === index ? { ...scene, [field]: value } : scene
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

  const totalClips = result?.adaptedScenes.reduce((sum, scene) => sum + scene.estimatedClipCount, 0) ?? 0;

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6 p-4">
      <section className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-gray-800 dark:bg-gray-900">
        <div className="flex flex-col gap-3 p-4">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">Source Text</h3>
            <button
              className="inline-flex items-center gap-1.5 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 transition-colors hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200 dark:hover:bg-gray-800"
              onClick={() => fileInputRef.current?.click()}
              disabled={isGenerating}
            >
              <Upload className="h-3.5 w-3.5" />
              Import .txt
            </button>
            <input
              type="file"
              accept=".txt,text/plain"
              ref={fileInputRef}
              className="hidden"
              onChange={handleFileChange}
            />
          </div>

          {splitParts.length > 0 ? (
            <>
              {splitParts.length > 1 && (
                <div className="flex flex-wrap gap-2">
                  {splitParts.map((_, index) => (
                    <button
                      key={index}
                      className={`inline-flex h-8 items-center rounded-md border px-3 text-xs font-medium transition-colors ${
                        selectedPartIndex === index
                          ? "border-[#DB2777] bg-[#DB2777] text-white"
                          : "border-gray-300 bg-white text-gray-700 hover:bg-gray-100 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200 dark:hover:bg-gray-800"
                      }`}
                      onClick={() => setSelectedPartIndex(index)}
                    >
                      Part {index + 1}
                    </button>
                  ))}
                </div>
              )}

              <div className="line-clamp-3 rounded-lg bg-gray-100 p-3 text-sm text-gray-700 dark:bg-gray-800 dark:text-gray-300">
                {splitParts[selectedPartIndex]?.slice(0, 320)}
                {(splitParts[selectedPartIndex]?.length ?? 0) > 320 && "..."}
              </div>
            </>
          ) : (
            <p className="text-sm italic text-gray-500 dark:text-gray-400">
              Complete Stage 2 story splitting first, or import a .txt file above.
            </p>
          )}
        </div>
      </section>

      <section className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-gray-800 dark:bg-gray-900">
        <div className="flex flex-col gap-4 p-4">
          <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">Configuration</h3>

          <div className="grid grid-cols-2 gap-4">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-gray-600 dark:text-gray-400">Target Duration</label>
              <input
                type="text"
                className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 outline-none transition focus:border-[#DB2777] focus:ring-2 focus:ring-[#DB2777]/20 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200"
                placeholder="e.g. 3 min, 5 min, 90 sec"
                value={targetDuration}
                onChange={(e) => setTargetDuration(e.target.value)}
                disabled={isGenerating}
              />
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-gray-600 dark:text-gray-400">Genre Hint (optional)</label>
              <input
                type="text"
                className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 outline-none transition focus:border-[#DB2777] focus:ring-2 focus:ring-[#DB2777]/20 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200"
                placeholder="e.g. fantasy, romance, action"
                value={genreHint}
                onChange={(e) => setGenreHint(e.target.value)}
                disabled={isGenerating}
              />
            </div>
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-gray-600 dark:text-gray-400">Custom Instructions (optional)</label>
            <textarea
              className="min-h-[72px] w-full resize-none rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 outline-none transition focus:border-[#DB2777] focus:ring-2 focus:ring-[#DB2777]/20 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200"
              placeholder="Add extra guidance for the adaptation model..."
              value={customInstruction}
              onChange={(e) => setCustomInstruction(e.target.value)}
              disabled={isGenerating}
            />
          </div>
        </div>
      </section>

      <div className="flex items-center gap-3">
        <button
          className="inline-flex items-center gap-2 rounded-md bg-[#DB2777] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-[#BE185D] disabled:cursor-not-allowed disabled:opacity-50"
          onClick={handleGenerate}
          disabled={isGenerating || splitParts.length === 0}
        >
          {isGenerating ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Sparkles className="h-4 w-4" />
          )}
          Generate Story Adaptation
        </button>

        {isGenerating && (
          <button
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 transition-colors hover:bg-gray-100 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200 dark:hover:bg-gray-800"
            onClick={handleCancel}
          >
            <X className="h-4 w-4" />
            Cancel
          </button>
        )}

        {result && !isGenerating && (
          <button
            className="inline-flex items-center gap-1 rounded-md border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-medium text-red-700 transition-colors hover:bg-red-100 dark:border-red-900 dark:bg-red-950 dark:text-red-300 dark:hover:bg-red-900/70"
            onClick={handleClear}
          >
            <Trash2 className="h-4 w-4" />
            Clear
          </button>
        )}
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
          <span>{error}</span>
        </div>
      )}

      {isGenerating && (
        <div className="flex items-center gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-sm text-sky-800 dark:border-sky-900 dark:bg-sky-950 dark:text-sky-200">
          <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
          <span>Adapting story into short-form structure...</span>
        </div>
      )}

      {result && (
        <section className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-gray-800 dark:bg-gray-900">
          <div className="flex flex-col gap-4 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">Adaptation Result</h3>
              <div className="flex items-center gap-3 text-sm text-gray-600 dark:text-gray-400">
                <span>Genre: <strong className="text-gray-900 dark:text-gray-100">{result.genre}</strong></span>
                <span>·</span>
                <span>Total Duration: <strong className="text-gray-900 dark:text-gray-100">{result.estimatedTotalDuration}</strong></span>
                <span>·</span>
                <span>Scenes: <strong className="text-gray-900 dark:text-gray-100">{result.adaptedScenes.length}</strong></span>
                <span>·</span>
                <span>Estimated Clips: <strong className="text-gray-900 dark:text-gray-100">{totalClips}</strong></span>
              </div>
            </div>

            {result.adaptationNotes && (
              <p className="rounded-lg bg-gray-100 px-3 py-2 text-sm text-gray-700 dark:bg-gray-800 dark:text-gray-300">
                {result.adaptationNotes}
              </p>
            )}

            <AdaptedStoryTable
              scenes={result.adaptedScenes}
              onUpdateScene={handleUpdateScene}
            />

            <div className="flex justify-end pt-2">
              <button
                className="inline-flex items-center gap-2 rounded-md bg-[#DB2777] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-[#BE185D]"
                onClick={goToNextStage}
              >
                Continue to Storyboard Generation
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
