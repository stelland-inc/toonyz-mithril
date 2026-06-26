"use client";

import { useState } from "react";
import { Loader2, Sparkles, AlertTriangle, RefreshCw } from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useGuidedAdaptation } from "../hooks/useGuidedAdaptation";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { AdaptedStoryTable } from "../../StoryAdaptation/components/AdaptedStoryTable";
import {
  GUIDED_OUTPUT_TYPES,
  formatDurationSeconds,
} from "../guidedConfig";
import type { AdaptedClip, AdaptedScene } from "../../services/firestore/types";

/**
 * Guided step 3. Drives useGuidedAdaptation (which composes the existing
 * useStoryAdaptationOrchestrator) to adapt PART 0 of the segmented story into a
 * short-form scene/clip structure, then renders a clean review-and-inline-edit
 * view. Genre / duration / format come from the PR4 guidedSettings.
 *
 * Does NOT call onNext() — the shell's Next button is the approve gate, same as
 * InputStep / TypeGenreStep. No config panel, part selector, comparison, RAG, or
 * import/export controls are rendered in guided mode.
 */
export default function AdaptationStep(props: GuidedStepProps) {
  void props; // shell drives Next; inline review only
  // Set when the user explicitly discards a resumed/done result to re-adapt.
  const [startOver, setStartOver] = useState(false);
  const { phase, error, result, run, updateClip, updateScene, reset } = useGuidedAdaptation();
  const { storyAdaptation, storySplitter, isLoading: projectLoading } =
    useMithril();
  const { currentProject } = useProject();

  const settings = currentProject?.guidedSettings;
  const hasSourceParts = (storySplitter.result?.parts?.length ?? 0) > 0;

  // A previously-generated adaptation already lives in Firestore (the context
  // rehydrates it into storyAdaptation.result on load). Resume into it instead
  // of forcing the user to re-run the slow/paid pipeline.
  const hasSavedResult =
    !!storyAdaptation.result &&
    (storyAdaptation.result.adaptedScenes?.length ?? 0) > 0;

  // While project Firestore data is still loading, hold off on deciding
  // intro-vs-resume so we don't flash the intro before a saved result lands.
  const showLoading = phase === "idle" && projectLoading && !startOver;
  const showResume =
    phase === "idle" && !projectLoading && hasSavedResult && !startOver;
  const showResult = phase === "done" || showResume;
  const showIntro =
    phase === "idle" && !projectLoading && (!hasSavedResult || startOver);

  // Summary line for the intro panel (e.g. "Trailer · 30 sec · dark fantasy").
  const summaryBits: string[] = [];
  if (settings) {
    summaryBits.push(GUIDED_OUTPUT_TYPES[settings.outputType].label);
    summaryBits.push(formatDurationSeconds(settings.durationSeconds).human);
    if (settings.genre?.trim()) summaryBits.push(settings.genre.trim());
  }
  const summaryLine = summaryBits.join(" · ");

  const handleGenerate = () => {
    if (!hasSourceParts || phase === "running") return;
    setStartOver(false);
    void run();
  };

  const handleRetry = () => {
    reset();
    void run();
  };

  const handleStartOver = () => {
    reset();
    setStartOver(true);
  };

  return (
    <div className="flex flex-col gap-4 p-6">
      {/* ── Loading saved project data ── */}
      {showLoading && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center">
          <Loader2 className="animate-spin text-[#619CD1]" size={28} />
          <p className="text-sm text-gray-500 dark:text-gray-400">Loading…</p>
        </div>
      )}

      {/* ── Intro / generate ── */}
      {showIntro && (
        <div className="flex flex-col gap-4">
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 p-5">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
              Adapt your story
            </h3>
            <p className="mt-1.5 text-sm text-gray-500 dark:text-gray-400">
              We&apos;ll restructure your story into a short-form scene and clip
              breakdown ready for the storyboard.
            </p>
            {summaryLine && (
              <div className="mt-3 inline-flex items-center rounded-full bg-[#619CD1]/10 px-3 py-1 text-xs font-medium text-[#619CD1]">
                {summaryLine}
              </div>
            )}
          </div>

          {!hasSourceParts && (
            <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
              <AlertTriangle size={16} className="shrink-0" />
              <span>Complete the Input step first to segment your story.</span>
            </div>
          )}

          <div className="flex justify-end">
            <button
              type="button"
              onClick={handleGenerate}
              disabled={!hasSourceParts}
              className={`flex items-center gap-2 rounded-md px-6 py-2 font-medium transition-all duration-200 ${
                !hasSourceParts
                  ? "cursor-not-allowed bg-gray-200 text-gray-400 dark:bg-gray-700 dark:text-gray-500"
                  : "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
              }`}
            >
              <Sparkles size={18} /> Generate adaptation
            </button>
          </div>
        </div>
      )}

      {/* ── Working ── */}
      {phase === "running" && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center">
          <Loader2 className="animate-spin text-[#619CD1]" size={32} />
          <p className="text-sm font-medium text-gray-700 dark:text-gray-300">
            Adapting story into short-form structure…
          </p>
        </div>
      )}

      {/* ── Error banner ── */}
      {phase === "error" && error && (
        <div className="flex items-center justify-between gap-3 rounded-lg border border-red-900/50 bg-red-900/10 p-4 text-red-400">
          <div className="flex items-center gap-2">
            <AlertTriangle size={18} />
            <span className="text-sm">{error}</span>
          </div>
          <button
            type="button"
            onClick={handleRetry}
            disabled={!hasSourceParts}
            className="flex items-center gap-2 rounded bg-red-900/30 px-3 py-1 text-xs hover:bg-red-900/50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {/* ── Review / resume ── */}
      {showResult && result && (
        <AdaptationReview
          resumed={showResume}
          onStartOver={handleStartOver}
          onUpdateClip={updateClip}
          onUpdateScene={updateScene}
        />
      )}
    </div>
  );
}

/** Inline review of the adapted story — reuses AdaptedStoryTable for inline
 *  clip editing. RAG provenance references are intentionally not passed, so
 *  the table's conformance badges stay hidden in guided mode. */
function AdaptationReview({
  resumed,
  onStartOver,
  onUpdateClip,
  onUpdateScene,
}: {
  resumed: boolean;
  onStartOver: () => void;
  onUpdateClip: (
    sceneIndex: number,
    clipIndex: number,
    patch: Partial<AdaptedClip>,
  ) => void;
  onUpdateScene: (sceneIndex: number, patch: Partial<AdaptedScene>) => void;
}) {
  const { storyAdaptation } = useMithril();
  const [expandedScenes, setExpandedScenes] = useState<Set<number>>(new Set());

  const result = storyAdaptation.result;
  if (!result) return null;

  const scenes = result.adaptedScenes ?? [];
  const totalClips = scenes.reduce(
    (sum, scene) => sum + (scene.clips?.length ?? 0),
    0,
  );

  const handleToggleScene = (index: number) => {
    setExpandedScenes((prev) => {
      const next = new Set(prev);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
  };

  const handleSetAllScenes = (next: Set<number>) => {
    setExpandedScenes(next);
  };

  return (
    <div className="flex flex-col gap-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            Adapted story
          </h3>
          {resumed && (
            <span className="rounded-full bg-[#619CD1]/10 px-2 py-0.5 text-[11px] font-medium text-[#619CD1]">
              Saved
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={onStartOver}
          className="flex items-center gap-1.5 rounded-md border border-gray-300 dark:border-gray-700 px-3 py-1 text-xs text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800"
        >
          <RefreshCw size={13} /> Start over
        </button>
      </div>

      {/* Summary */}
      <div className="flex flex-wrap items-center gap-3 text-sm text-gray-600 dark:text-gray-400">
        <span>
          Genre:{" "}
          <strong className="text-gray-900 dark:text-gray-100">
            {result.genre}
          </strong>
        </span>
        <span>·</span>
        <span>
          Total Duration:{" "}
          <strong className="text-gray-900 dark:text-gray-100">
            {result.estimatedTotalDuration}
          </strong>
        </span>
        <span>·</span>
        <span>
          Scenes:{" "}
          <strong className="text-gray-900 dark:text-gray-100">
            {scenes.length}
          </strong>
        </span>
        <span>·</span>
        <span>
          Clips:{" "}
          <strong className="text-gray-900 dark:text-gray-100">
            {totalClips}
          </strong>
        </span>
      </div>

      {result.adaptationNotes && (
        <p className="rounded-lg bg-gray-100 px-3 py-2 text-sm text-gray-700 dark:bg-gray-800 dark:text-gray-300">
          {result.adaptationNotes}
        </p>
      )}

      <AdaptedStoryTable
        scenes={scenes}
        expandedScenes={expandedScenes}
        onToggleScene={handleToggleScene}
        onSetAllScenes={handleSetAllScenes}
        onUpdateClip={onUpdateClip}
        onUpdateScene={onUpdateScene}
      />
    </div>
  );
}
