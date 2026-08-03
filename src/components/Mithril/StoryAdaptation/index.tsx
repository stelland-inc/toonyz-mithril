"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { Sparkles, X, ChevronRight, ChevronDown, Trash2, Loader2, Upload, Download, GitCompare, FileText } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useEvalScores } from "../shared/useEvalScores";
import { EvalBadge } from "../shared/EvalBadge";
import { useProject } from "@/contexts/ProjectContext";
import { getChapter } from "../services/firestore";
import { useToast } from "@/hooks/use-toast";
import { useStoryAdaptationOrchestrator } from "./hooks/useStoryAdaptationOrchestrator";
import { useAdaptationComparison } from "./hooks/useAdaptationComparison";
import { AdaptedStoryTable } from "./components/AdaptedStoryTable";
import { RagProvenancePanel } from "./components/RagProvenancePanel";
import { AdaptationComparisonView } from "./components/AdaptationComparisonView";
import { useLanguage } from "../../../contexts/LanguageContext";
import type { AdaptedScene, AdaptedClip } from "../services/firestore/types";
import { getStageIdByKey } from "../config/projectTypes";
import type { DirectionGoal } from "../config/directionGrammar";
import type { StoryAdaptationJobUpdate, StoryAdaptationJobStatus } from "./hooks/useStoryAdaptationOrchestrator";

export default function StoryAdaptation() {
  const {
    storySplitter,
    storyAdaptation,
    saveStoryAdaptationResult,
    clearStoryAdaptation,
    setStoryAdaptationGenerating,
    setStoryAdaptationActivePartIndex,
    getStoryPartIndices,
    goToNextStage,
    isStageSkipped,
    customApiKey,
    projectType,
    pipelineSettings,
    setCurrentStage,
  } = useMithril();

  // #709: the Video Script reader is a `visibility: 'tool'` stage, so it is absent
  // from the stepper and only reachable from here — the stage that produces the
  // document it renders. Undefined on project types without a story-adaptation stage.
  const videoScriptStageId = getStageIdByKey(projectType, 'video-script');

  const adaptationMode: "animation" | "trailer" =
    projectType === "webnovel-trailer" || projectType === "webnovel-trailer-nsfw"
      ? "trailer"
      : "animation";

  const { currentProjectId } = useProject();
  const { toast } = useToast();
  const { language } = useLanguage();

  const [splitParts, setSplitParts] = useState<string[]>([]);
  const [selectedPartIndex, setSelectedPartIndex] = useState(storyAdaptation.activePartIndex);
  const [expandedScenes, setExpandedScenes] = useState<Set<number>>(new Set());

  const durationOptions = ["30s", "90s", "180s"];
  const genreOptions = [
    "Fantasy",
    "Romance",
    "Action",
    "Thriller",
    "Horror",
    "Comedy",
    "Drama",
    "Sci-Fi",
    "Mystery",
    "Slice of Life",
  ];
  const [targetDuration, setTargetDuration] = useState(durationOptions[1]);
  const [genreHint, setGenreHint] = useState("");
  const [customInstruction, setCustomInstruction] = useState("");
  const [skipRag, setSkipRag] = useState(false);
  const [showAdvancedSettings, setShowAdvancedSettings] = useState(false);

  // Prefill from Stage 1 (IdConverter) pipeline-wide settings once, on load.
  // Later user edits here stay local-only and don't get overwritten.
  const pipelineSettingsAppliedRef = useRef(false);
  useEffect(() => {
    if (pipelineSettingsAppliedRef.current) return;
    if (!pipelineSettings || Object.keys(pipelineSettings).length === 0) return;
    pipelineSettingsAppliedRef.current = true;
    if (pipelineSettings.targetDuration) setTargetDuration(pipelineSettings.targetDuration);
    if (pipelineSettings.genreHint) setGenreHint(pipelineSettings.genreHint);
    if (pipelineSettings.customInstruction) setCustomInstruction(pipelineSettings.customInstruction);
  }, [pipelineSettings]);

  const activeJobIdRef = useRef<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const { isGenerating, error, result } = storyAdaptation;

  const latestJobId = storyAdaptation.parts[selectedPartIndex]?.jobId ?? null;
  const { schemaScore } = useEvalScores(latestJobId);

  useEffect(() => {
    setSelectedPartIndex(storyAdaptation.activePartIndex);
  }, [storyAdaptation.activePartIndex]);

  const storyPartIndices = getStoryPartIndices();

  useEffect(() => {
    const loadParts = async () => {
      if (isStageSkipped(2)) {
        if (!currentProjectId) {
          setSplitParts([]);
          return;
        }
        try {
          const chapter = await getChapter(currentProjectId);
          setSplitParts(chapter?.content ? [chapter.content] : []);
        } catch (err) {
          console.error("Failed to load chapter:", err);
          setSplitParts([]);
        }
      } else {
        const parts = storySplitter.result?.parts;
        if (parts && parts.length > 0) {
          setSplitParts(parts.map((part) => part.text));
        } else {
          setSplitParts([]);
        }
      }
    };

    loadParts();
  }, [storySplitter.result, isStageSkipped, currentProjectId]);

  const handleJobUpdate = useCallback((update: StoryAdaptationJobUpdate) => {
    if (update.status === "completed" && update.result) {
      saveStoryAdaptationResult({
        partIndex: update.partIndex ?? selectedPartIndex,
        adaptedScenes: update.result.adaptedScenes as AdaptedScene[],
        genre: update.result.genre,
        adaptationNotes: update.result.adaptationNotes,
        estimatedTotalDuration: update.result.estimatedTotalDuration,
        characterSummary: update.result.characterSummary,
        ragReferences: update.result.ragReferences,
        ragSkipped: update.result.ragSkipped,
        directionValidation: update.result.directionValidation,
        targetDurationSeconds: update.result.targetDurationSeconds,
        totalDurationSeconds: update.result.totalDurationSeconds,
        budgetOvershoot: update.result.budgetOvershoot,
        jobId: update.jobId,
      });
    } else if (update.status === "failed") {
      setStoryAdaptationGenerating(false, update.error || "Story adaptation failed.");
    } else if (update.status === "generating" || update.status === "pending" || update.status === "retrying") {
      setStoryAdaptationGenerating(true);
    }
  }, [saveStoryAdaptationResult, selectedPartIndex, setStoryAdaptationGenerating]);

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

  // Comparison (with vs without context)
  const {
    startComparison,
    cancelComparison,
    comparisonRun,
    withUpdate,
    skipUpdate,
    pendingUpdates: comparisonPendingUpdates,
    clearPendingUpdates: clearComparisonPendingUpdates,
  } = useAdaptationComparison({
    projectId: currentProjectId,
    customApiKey,
    enabled: true,
  });

  // Tracks the with-context job id we've already saved canonically, so the
  // save runs exactly once per comparison run (not on every snapshot).
  const savedComparisonWithIdRef = useRef<string | null>(null);

  // Initial-snapshot terminal jobs are surfaced both as pendingUpdates (for
  // one-time side-effect awareness) and into withUpdate/skipUpdate (consumed
  // directly below). The canonical save watches withUpdate, so here we only
  // drain the pending queue once it's been observed.
  useEffect(() => {
    if (comparisonPendingUpdates.length === 0) return;
    clearComparisonPendingUpdates();
  }, [comparisonPendingUpdates, clearComparisonPendingUpdates]);

  // Canonical save for the WITH-context side only — once per completion.
  useEffect(() => {
    if (!comparisonRun) return;
    if (!withUpdate || withUpdate.status !== "completed" || !withUpdate.result) return;
    if (savedComparisonWithIdRef.current === comparisonRun.withId) return;

    savedComparisonWithIdRef.current = comparisonRun.withId;
    saveStoryAdaptationResult({
      partIndex: comparisonRun.partIndex,
      adaptedScenes: withUpdate.result.adaptedScenes as AdaptedScene[],
      genre: withUpdate.result.genre,
      adaptationNotes: withUpdate.result.adaptationNotes,
      estimatedTotalDuration: withUpdate.result.estimatedTotalDuration,
      characterSummary: withUpdate.result.characterSummary,
      ragReferences: withUpdate.result.ragReferences,
      ragSkipped: withUpdate.result.ragSkipped,
      directionValidation: withUpdate.result.directionValidation,
      targetDurationSeconds: withUpdate.result.targetDurationSeconds,
      totalDurationSeconds: withUpdate.result.totalDurationSeconds,
      budgetOvershoot: withUpdate.result.budgetOvershoot,
      jobId: comparisonRun.withId,
    });
  }, [comparisonRun, withUpdate, saveStoryAdaptationResult]);

  // Reset the save guard whenever a new comparison run begins.
  useEffect(() => {
    if (!comparisonRun) {
      savedComparisonWithIdRef.current = null;
      return;
    }
    if (savedComparisonWithIdRef.current !== comparisonRun.withId) {
      savedComparisonWithIdRef.current = null;
    }
  }, [comparisonRun]);

  const handleCompare = useCallback(async () => {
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

    const response = await startComparison({
      text: sourceText,
      partIndex: selectedPartIndex,
      targetDuration,
      genreHint: genreHint.trim() || undefined,
      customInstruction: customInstruction.trim() || undefined,
      adaptationMode,
    });

    if (!response.success) {
      setStoryAdaptationGenerating(false, response.error || "Comparison submission failed.");
      toast({ title: "Comparison failed", description: response.error, variant: "destructive" });
    }
  }, [
    splitParts,
    selectedPartIndex,
    currentProjectId,
    targetDuration,
    genreHint,
    customInstruction,
    adaptationMode,
    startComparison,
    setStoryAdaptationGenerating,
    toast,
  ]);

  const comparisonActive = comparisonRun !== null;
  const withStatus = withUpdate?.status ?? "pending";
  const skipStatus = skipUpdate?.status ?? "pending";
  const isTerminalStatus = (s: StoryAdaptationJobStatus) =>
    s === "completed" || s === "failed" || s === "cancelled";
  // The comparison view stays open after the jobs finish, but the button should
  // only show loading / stay disabled while at least one side is still running.
  const comparisonInFlight =
    comparisonActive && !(isTerminalStatus(withStatus) && isTerminalStatus(skipStatus));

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
      adaptationMode,
      skipRag,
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
    adaptationMode,
    skipRag,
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
    await clearStoryAdaptation(selectedPartIndex);
    activeJobIdRef.current = null;
  }, [clearStoryAdaptation, selectedPartIndex]);

  const handleExportJSON = useCallback(() => {
    if (!result) return;
    const exportData = {
      adaptedScenes: result.adaptedScenes,
      genre: result.genre,
      adaptationNotes: result.adaptationNotes,
      estimatedTotalDuration: result.estimatedTotalDuration,
      characterSummary: result.characterSummary,
      metadata: {
        exportedAt: new Date().toISOString(),
        partIndex: result.partIndex ?? selectedPartIndex,
      },
    };
    const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: "application/json;charset=utf-8;" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `story_adaptation_part${(result.partIndex ?? selectedPartIndex) + 1}.json`;
    link.click();
  }, [result, selectedPartIndex]);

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

  const handleToggleScene = useCallback((index: number) => {
    setExpandedScenes((prev) => {
      const next = new Set(prev);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
  }, []);

  const handleSetAllScenes = useCallback((next: Set<number>) => {
    setExpandedScenes(next);
  }, []);

  const handleUpdateClip = useCallback(async (sceneIndex: number, clipIndex: number, patch: Partial<AdaptedClip>) => {
    if (!result) return;
    const updatedScenes = result.adaptedScenes.map((scene, si) =>
      si !== sceneIndex ? scene : {
        ...scene,
        clips: (scene.clips ?? []).map((clip, ci) =>
          ci !== clipIndex ? clip : { ...clip, ...patch }
        ),
      }
    );
    await saveStoryAdaptationResult({
      partIndex: result.partIndex ?? selectedPartIndex,
      adaptedScenes: updatedScenes,
      genre: result.genre,
      adaptationNotes: result.adaptationNotes,
      estimatedTotalDuration: result.estimatedTotalDuration,
      characterSummary: result.characterSummary,
      directionValidation: result.directionValidation,
      jobId: result.jobId,
    });
  }, [result, selectedPartIndex, saveStoryAdaptationResult]);

  const handleUpdateScene = useCallback(async (sceneIndex: number, patch: Partial<AdaptedScene>) => {
    if (!result) return;
    const updatedScenes = result.adaptedScenes.map((scene, si) =>
      si !== sceneIndex ? scene : { ...scene, ...patch }
    );
    await saveStoryAdaptationResult({
      partIndex: result.partIndex ?? selectedPartIndex,
      adaptedScenes: updatedScenes,
      genre: result.genre,
      adaptationNotes: result.adaptationNotes,
      estimatedTotalDuration: result.estimatedTotalDuration,
      characterSummary: result.characterSummary,
      directionValidation: result.directionValidation,
      jobId: result.jobId,
    });
  }, [result, selectedPartIndex, saveStoryAdaptationResult]);

  const handleReorderScene = useCallback(async (fromIndex: number, toIndex: number) => {
    if (!result) return;
    const scenes = result.adaptedScenes;
    if (
      fromIndex === toIndex ||
      fromIndex < 0 ||
      toIndex < 0 ||
      fromIndex >= scenes.length ||
      toIndex >= scenes.length
    ) {
      return;
    }

    // Reorder the scenes array.
    const reordered = [...scenes];
    const [moved] = reordered.splice(fromIndex, 1);
    reordered.splice(toIndex, 0, moved);

    // Apply the same move to an index array to get a deterministic
    // old-index → new-index map for index-based side data.
    const indexOrder = scenes.map((_, i) => i);
    const [movedIdx] = indexOrder.splice(fromIndex, 1);
    indexOrder.splice(toIndex, 0, movedIdx);
    const oldToNew = new Array<number>(scenes.length);
    indexOrder.forEach((oldIdx, newIdx) => {
      oldToNew[oldIdx] = newIdx;
    });

    // directionValidation messages reference scenes by array index — remap them.
    const remappedValidation = result.directionValidation?.map((msg) => ({
      ...msg,
      sceneIndex: oldToNew[msg.sceneIndex] ?? msg.sceneIndex,
    }));

    // Keep the same scenes visually expanded after the move.
    setExpandedScenes((prev) => {
      const next = new Set<number>();
      prev.forEach((idx) => {
        const mapped = oldToNew[idx];
        if (mapped !== undefined) next.add(mapped);
      });
      return next;
    });

    await saveStoryAdaptationResult({
      partIndex: result.partIndex ?? selectedPartIndex,
      adaptedScenes: reordered,
      genre: result.genre,
      adaptationNotes: result.adaptationNotes,
      estimatedTotalDuration: result.estimatedTotalDuration,
      characterSummary: result.characterSummary,
      ragReferences: result.ragReferences,
      ragSkipped: result.ragSkipped,
      directionValidation: remappedValidation,
      jobId: result.jobId,
    });
  }, [result, selectedPartIndex, saveStoryAdaptationResult]);

  const totalClips = result?.adaptedScenes.reduce((sum, scene) => sum + (scene.clips?.length ?? 0), 0) ?? 0;
  const estimatedTotalDurationSeconds = result?.adaptedScenes.reduce(
    (sum, scene) => sum + (scene.clips?.reduce((s, clip) => s + (clip.estimatedDurationSeconds ?? 0), 0) ?? 0), 0
  ) ?? 0;
  const formatDuration = (seconds: number): string => {
    if (seconds < 60) return `~${seconds}s`;
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return s > 0 ? `~${m}m ${s}s` : `~${m}m`;
  };
  const savedPartIndices = Object.keys(storyAdaptation.parts)
    .map(Number)
    .sort((a, b) => a - b);
  const availablePartIndices =
    storyPartIndices.length > 0
      ? storyPartIndices
      : savedPartIndices.length > 0
        ? savedPartIndices
        : splitParts.map((_, index) => index);
  const hasSourceText = Boolean(splitParts[selectedPartIndex]?.trim());

  useEffect(() => {
    if (availablePartIndices.length === 0) return;
    if (!availablePartIndices.includes(selectedPartIndex)) {
      const nextPartIndex = availablePartIndices[0] ?? 0;
      setSelectedPartIndex(nextPartIndex);
      setStoryAdaptationActivePartIndex(nextPartIndex);
    }
  }, [availablePartIndices, selectedPartIndex, setStoryAdaptationActivePartIndex]);

  return (
    <div className="space-y-6">
      {/* Shortcut tip — always visible */}
      <div className="flex items-start gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2.5 text-sm text-sky-800 dark:border-sky-800 dark:bg-sky-950/40 dark:text-sky-300">
        <ChevronRight className="mt-0.5 h-4 w-4 shrink-0" />
        <span>
          <strong>You can start here directly.</strong> No need to run earlier stages first — just import your story as a .txt file below, then run the adaptation. The result will automatically be applied when you generate the storyboard.
        </span>
      </div>

      {/* Source Text */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">Source Text</label>
          <button
            className="inline-flex items-center gap-1.5 rounded-md border border-sky-400 bg-sky-50 px-3 py-1.5 text-xs font-medium text-sky-700 transition-colors hover:bg-sky-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-sky-700 dark:bg-sky-950 dark:text-sky-300 dark:hover:bg-sky-900"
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

        {availablePartIndices.length > 0 ? (
          <>
            <div className="flex flex-wrap gap-2">
              {availablePartIndices.map((index) => (
                <button
                  key={index}
                  className={`px-4 py-2 rounded-lg text-sm font-medium transition-all ${
                    selectedPartIndex === index
                      ? "bg-[#619CD1] text-white"
                      : "bg-gray-100 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-200 dark:hover:bg-gray-600"
                  }`}
                  onClick={() => {
                    setSelectedPartIndex(index);
                    setStoryAdaptationActivePartIndex(index);
                  }}
                >
                  Part {index + 1}
                </button>
              ))}
            </div>

            {hasSourceText ? (
              <div className="p-4 bg-gray-100 dark:bg-gray-700 rounded-lg">
                <div className="flex justify-between items-center mb-2">
                  <span className="text-sm font-medium text-gray-700 dark:text-gray-300">
                    Part {selectedPartIndex + 1} Preview
                  </span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">
                    {(splitParts[selectedPartIndex]?.length ?? 0).toLocaleString()} chars
                  </span>
                </div>
                <div className="max-h-24 overflow-y-auto scrollbar-hide">
                  <pre className="text-xs text-gray-600 dark:text-gray-300 whitespace-pre-wrap break-words">
                    {splitParts[selectedPartIndex]?.slice(0, 300)}
                    {(splitParts[selectedPartIndex]?.length ?? 0) > 300 && "..."}
                  </pre>
                </div>
              </div>
            ) : (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
                Source text for this saved part is not loaded right now. You can still switch parts and review the saved adaptation below, or import a .txt file to regenerate it.
              </div>
            )}
          </>
        ) : (
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Import a .txt file above to get started — or complete Stage 2 (Story Splitter) first if you prefer the full pipeline flow.
          </p>
        )}
      </div>

      {/* Configuration */}
      <div className="border border-gray-200 dark:border-gray-700 rounded-lg p-4 bg-white dark:bg-gray-800 space-y-4">
        <h3 className="font-semibold text-gray-800 dark:text-gray-200">Configuration</h3>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">Target Duration (approximate)</label>
            <div className="flex flex-wrap gap-2">
              {durationOptions.map((option) => (
                <button
                  key={option}
                  type="button"
                  className={`px-4 py-2 rounded-full text-sm font-medium transition-all disabled:cursor-not-allowed disabled:opacity-50 ${
                    targetDuration === option
                      ? "bg-[#619CD1] text-white"
                      : "bg-gray-100 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-200 dark:hover:bg-gray-600"
                  }`}
                  onClick={() => setTargetDuration(option)}
                  disabled={isGenerating}
                >
                  {option}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">Genre Hint (optional)</label>
            <select
              className="block w-full p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none"
              value={genreHint}
              onChange={(e) => setGenreHint(e.target.value)}
              disabled={isGenerating}
            >
              <option value="">Auto-detect</option>
              {genreOptions.map((option) => (
                <option key={option} value={option}>{option}</option>
              ))}
            </select>
          </div>
        </div>

        <div className="border-t border-dashed border-gray-200 dark:border-gray-700 pt-3">
          <button
            type="button"
            className="flex w-full items-center justify-between text-left"
            onClick={() => setShowAdvancedSettings((prev) => !prev)}
          >
            <span className="text-sm font-medium text-gray-700 dark:text-gray-300">
              Advanced Settings
              {(customInstruction.trim() || skipRag) && (
                <span className="ml-2 text-xs font-normal text-sky-600 dark:text-sky-400">active</span>
              )}
            </span>
            {showAdvancedSettings ? (
              <ChevronDown className="h-4 w-4 shrink-0 text-gray-500 dark:text-gray-400" />
            ) : (
              <ChevronRight className="h-4 w-4 shrink-0 text-gray-500 dark:text-gray-400" />
            )}
          </button>
          {showAdvancedSettings && (
            <div className="mt-3 space-y-4">
              <div>
                <label className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">
                  Custom Instructions (optional)
                </label>
                <textarea
                  rows={3}
                  className="block w-full p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none resize-none"
                  placeholder="Add extra guidance for the adaptation model..."
                  value={customInstruction}
                  onChange={(e) => setCustomInstruction(e.target.value)}
                  disabled={isGenerating}
                />
              </div>

              <div>
                <label className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">
                  Evaluation
                </label>
                <label className="flex items-center gap-2.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={skipRag}
                    onChange={(e) => setSkipRag(e.target.checked)}
                    disabled={isGenerating}
                    className="h-4 w-4 rounded border-gray-300 text-[#619CD1] focus:ring-[#619CD1]"
                  />
                  <span className="text-sm text-gray-600 dark:text-gray-400">
                    No dataset context <span className="text-xs text-gray-400 dark:text-gray-500">(A/B evaluation — disables example injection)</span>
                  </span>
                </label>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Actions */}
      <div className="flex items-center gap-3">
        <button
          className="inline-flex items-center gap-2 rounded-md bg-[#619CD1] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-[#4A84BA] disabled:cursor-not-allowed disabled:opacity-50"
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

        {false && (
          <button
            className="inline-flex items-center gap-2 rounded-md border border-[#619CD1] bg-white px-4 py-2 text-sm font-medium text-[#619CD1] transition-colors hover:bg-sky-50 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-gray-900 dark:hover:bg-gray-800"
            onClick={handleCompare}
            disabled={isGenerating || comparisonInFlight || !hasSourceText}
            title="Run the adaptation twice — with and without dataset context — to compare the difference."
          >
            {comparisonInFlight ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <GitCompare className="h-4 w-4" />
            )}
            Compare with/without context
          </button>
        )}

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
          <>
            <button
              className="inline-flex items-center gap-1 rounded-md border border-sky-300 bg-sky-50 px-3 py-1.5 text-xs font-medium text-sky-700 transition-colors hover:bg-sky-100 dark:border-sky-700 dark:bg-sky-950 dark:text-sky-300 dark:hover:bg-sky-900/70"
              onClick={handleExportJSON}
            >
              <Download className="h-4 w-4" />
              Export JSON
            </button>
            <button
              className="inline-flex items-center gap-1 rounded-md border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-medium text-red-700 transition-colors hover:bg-red-100 dark:border-red-900 dark:bg-red-950 dark:text-red-300 dark:hover:bg-red-900/70"
              onClick={handleClear}
            >
              <Trash2 className="h-4 w-4" />
              Clear
            </button>
          </>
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

      {/* Comparison view */}
      {comparisonActive && (
        <AdaptationComparisonView
          withResult={withUpdate?.result}
          skipResult={skipUpdate?.result}
          withStatus={withStatus}
          skipStatus={skipStatus}
          withError={withUpdate?.error}
          skipError={skipUpdate?.error}
          onClose={cancelComparison}
        />
      )}

      {/* Result */}
      {result && (result.partIndex ?? 0) === selectedPartIndex && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h3 className="font-semibold text-gray-800 dark:text-gray-200">Adaptation Result</h3>
              <EvalBadge schemaScore={schemaScore} />
              {videoScriptStageId !== undefined && (
                <button
                  onClick={() => setCurrentStage(videoScriptStageId)}
                  className="px-3 py-1.5 bg-gray-100 hover:bg-gray-200 text-gray-700 border border-gray-300 rounded text-sm font-bold transition-colors flex items-center gap-2 dark:bg-gray-700 dark:hover:bg-gray-600 dark:text-gray-300 dark:border-gray-600"
                  title="Read this episode's Video Script — directing intent, action script and dialogue per scene"
                >
                  <FileText className="w-4 h-4" />
                  Video Script
                </button>
              )}
            </div>
            <div className="flex items-center gap-3 text-sm text-gray-600 dark:text-gray-400">
              <span>Genre: <strong className="text-gray-900 dark:text-gray-100">{result.genre}</strong></span>
              <span>·</span>
              <span>Total Duration: <strong className="text-gray-900 dark:text-gray-100">{result.estimatedTotalDuration}</strong></span>
              <span>·</span>
              <span>Scenes: <strong className="text-gray-900 dark:text-gray-100">{result.adaptedScenes.length}</strong></span>
              <span>·</span>
              <span>Clips: <strong className="text-gray-900 dark:text-gray-100">{totalClips}</strong></span>
              <span>·</span>
              <span>Est. Clip Duration: <strong className="text-gray-900 dark:text-gray-100">{formatDuration(estimatedTotalDurationSeconds)}</strong></span>
            </div>
          </div>

          {!!result.budgetOvershoot && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-300">
              Over target by {formatDuration(result.budgetOvershoot ?? 0)} — {formatDuration(result.totalDurationSeconds ?? 0)} actual vs.
              {" "}{formatDuration(result.targetDurationSeconds ?? 0)} target. Split clips are pinned at the grid floor and can&apos;t be
              shortened further to close the gap.
            </p>
          )}

          {result.adaptationNotes && (
            <p className="rounded-lg bg-gray-100 px-3 py-2 text-sm text-gray-700 dark:bg-gray-800 dark:text-gray-300">
              {result.adaptationNotes}
            </p>
          )}

          {result.directionValidation && result.directionValidation.length > 0 && (() => {
            const counts = { HARD: 0, WARNING: 0, INFO: 0 };
            for (const m of result.directionValidation!) counts[m.severity]++;
            return (
              <div className="flex flex-wrap gap-2 items-center text-xs">
                <span className="text-gray-500 dark:text-gray-400">{language === 'ko' ? '연출 문법 검증:' : 'Direction validation:'}</span>
                {counts.HARD > 0 && <span className="rounded-full bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300 px-2 py-0.5 font-semibold">{counts.HARD} HARD</span>}
                {counts.WARNING > 0 && <span className="rounded-full bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300 px-2 py-0.5 font-semibold">{counts.WARNING} {language === 'ko' ? '주의' : 'WARN'}</span>}
                {counts.INFO > 0 && <span className="rounded-full bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-400 px-2 py-0.5">{counts.INFO} INFO</span>}
              </div>
            );
          })()}

          <RagProvenancePanel references={result.ragReferences} skipped={result.ragSkipped} />

          <AdaptedStoryTable
            scenes={result.adaptedScenes}
            expandedScenes={expandedScenes}
            onToggleScene={handleToggleScene}
            onSetAllScenes={handleSetAllScenes}
            onUpdateClip={handleUpdateClip}
            onUpdateScene={handleUpdateScene}
            onReorderScene={handleReorderScene}
            references={result.ragReferences}
            directionValidation={result.directionValidation}
          />
          
        </div>
      )}
    </div>
  );
}
