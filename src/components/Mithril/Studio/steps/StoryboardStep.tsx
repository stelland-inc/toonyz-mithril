"use client";

import { useState } from "react";
import { Loader2, Sparkles, AlertTriangle, RefreshCw } from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useGuidedStoryboard } from "../hooks/useGuidedStoryboard";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import StoryboardReview from "./StoryboardReview";
import { formatDurationSeconds } from "../guidedConfig";
import { GUIDED_STYLES, type GuidedStyleId } from "../styleConfig";

/**
 * Guided storyboard step. Drives useGuidedStoryboard (which submits through
 * MithrilContext.startStoryboardGeneration; the storyboard subscription is
 * context-owned) to turn the adapted PART 0 into a scene/clip storyboard, then
 * renders a read-only review. The chosen guided style is injected — frontend
 * only — as the existing free-text imageGuide param so every image prompt
 * reflects it.
 *
 * Does NOT call onNext() — the shell's Next button is the approve gate, same as
 * the other guided steps. No config, conditions, import/export, or part
 * selector is rendered in guided mode.
 */
export default function StoryboardStep(props: GuidedStepProps) {
  void props; // shell drives Next; read-only review only
  // Set when the user explicitly discards a resumed/done result to re-generate.
  const [startOver, setStartOver] = useState(false);
  const { phase, error, scenes, run, reset } = useGuidedStoryboard();
  const { storyboardGenerator, storyAdaptation, isLoading: projectLoading } =
    useMithril();
  const { currentProject } = useProject();

  const settings = currentProject?.guidedSettings;

  // Storyboard requires a completed adaptation (Stage 4a output).
  const hasAdaptation =
    (storyAdaptation.result?.adaptedScenes?.length ?? 0) > 0;

  // A previously-generated storyboard already lives in Firestore (the context
  // rehydrates it into storyboardGenerator.scenes on load). Resume into it.
  const hasSavedResult = (storyboardGenerator.scenes?.length ?? 0) > 0;

  // While project Firestore data is still loading, hold off on deciding
  // intro-vs-resume so we don't flash the intro before a saved result lands.
  const showLoading = phase === "idle" && projectLoading && !startOver;
  const showResume =
    phase === "idle" && !projectLoading && hasSavedResult && !startOver;
  const showResult = phase === "done" || showResume;
  const showIntro =
    phase === "idle" && !projectLoading && (!hasSavedResult || startOver);

  // Style + format chips for the intro so the worker can see the style will be
  // applied to every image prompt.
  const styleLabel = settings?.styleId
    ? GUIDED_STYLES[settings.styleId as GuidedStyleId]?.label
    : undefined;
  const chipBits: string[] = [];
  if (styleLabel) chipBits.push(styleLabel);
  if (settings?.genre?.trim()) chipBits.push(settings.genre.trim());
  if (settings) chipBits.push(formatDurationSeconds(settings.durationSeconds).human);
  const chipLine = chipBits.join(" · ");

  const handleGenerate = () => {
    if (!hasAdaptation || phase === "running") return;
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
              Generate your storyboard
            </h3>
            <p className="mt-1.5 text-sm text-gray-500 dark:text-gray-400">
              We&apos;ll turn your adapted story into a scene-by-scene storyboard
              with image, video, and dialogue prompts. Your chosen style is
              applied to every image prompt.
            </p>
            {chipLine && (
              <div className="mt-3 inline-flex items-center rounded-full bg-[#619CD1]/10 px-3 py-1 text-xs font-medium text-[#619CD1]">
                {chipLine}
              </div>
            )}
          </div>

          {!hasAdaptation && (
            <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
              <AlertTriangle size={16} className="shrink-0" />
              <span>Complete the Adaptation step first.</span>
            </div>
          )}

          <div className="flex justify-end">
            <button
              type="button"
              onClick={handleGenerate}
              disabled={!hasAdaptation}
              className={`flex items-center gap-2 rounded-md px-6 py-2 font-medium transition-all duration-200 ${
                !hasAdaptation
                  ? "cursor-not-allowed bg-gray-200 text-gray-400 dark:bg-gray-700 dark:text-gray-500"
                  : "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
              }`}
            >
              <Sparkles size={18} /> Generate storyboard
            </button>
          </div>
        </div>
      )}

      {/* ── Working ── */}
      {phase === "running" && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center">
          <Loader2 className="animate-spin text-[#619CD1]" size={32} />
          <p className="text-sm font-medium text-gray-700 dark:text-gray-300">
            Generating storyboard…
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
            disabled={!hasAdaptation}
            className="flex items-center gap-2 rounded bg-red-900/30 px-3 py-1 text-xs hover:bg-red-900/50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {/* ── Review / resume ── */}
      {showResult && scenes.length > 0 && (
        <StoryboardReview
          scenes={scenes}
          resumed={showResume}
          genre={storyboardGenerator.genre}
          onStartOver={handleStartOver}
        />
      )}
    </div>
  );
}
