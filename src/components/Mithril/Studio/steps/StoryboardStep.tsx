"use client";

import { useEffect, useState, useCallback } from "react";
import { Loader2, Sparkles, AlertTriangle, RefreshCw, Layers, Image as ImageIcon, Check } from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useGuidedStoryboard } from "../hooks/useGuidedStoryboard";
import { useGuidedPropBgDesign, type GuidedPropBgItem } from "../hooks/useGuidedPropBgDesign";
import { useMithril } from "../../MithrilContext";
import type { EditableClipField } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import StoryboardReview from "./StoryboardReview";
import { formatDurationSeconds } from "../guidedConfig";
import { GUIDED_STYLES, type GuidedStyleId } from "../styleConfig";
import { useSceneRevision } from "../hooks/useSceneRevision";
import type { Scene } from "../../StoryboardGenerator/types";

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
  const { storyboardGenerator, storyAdaptation, isLoading: projectLoading, updateClipPrompt, customApiKey } =
    useMithril();
  const { currentProject, currentProjectId } = useProject();

  const {
    phase: pbPhase,
    error: pbError,
    propItems,
    bgItems,
    hydrating: pbHydrating,
    run: runPropBg,
    regenerateProp,
    regenerateBg,
  } = useGuidedPropBgDesign();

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

  const revision = useSceneRevision({
    projectId: currentProjectId,
    apiKey: customApiKey || undefined,
  });

  const handleRevisionSuccess = useCallback(
    (sceneIndex: number, revisedScene: Scene) => {
      const fields: EditableClipField[] = [
        "story", "imagePrompt", "videoPrompt", "dialogue", "dialogueEn",
        "narration", "narrationEn", "sfx", "sfxEn", "backgroundPrompt",
      ];
      revisedScene.clips.forEach((clip, clipIndex) => {
        fields.forEach((field) => {
          const value = (clip as unknown as Record<string, unknown>)[field];
          if (typeof value === "string") {
            updateClipPrompt(sceneIndex, clipIndex, field, value);
          }
        });
      });
    },
    [updateClipPrompt]
  );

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

  // Auto-trigger prop+bg design once storyboard result is settled.
  useEffect(() => {
    if (!showResult) return;
    if (pbPhase !== "idle") return;
    if (pbHydrating) return;
    void runPropBg();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showResult, pbPhase, pbHydrating]);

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
          revision={revision}
          onRevisionSuccess={handleRevisionSuccess}
        />
      )}

      {/* ── Props & Backgrounds (auto-generated after storyboard) ── */}
      {showResult && (
        <section className="flex flex-col gap-6 border-t border-gray-200 dark:border-gray-800 pt-6 mt-2">
          <h2 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            Props &amp; Backgrounds
          </h2>

          {/* Hydrating */}
          {pbHydrating && (
            <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-gray-400">
              <Loader2 className="animate-spin text-[#619CD1]" size={16} />
              Loading design assets…
            </div>
          )}

          {/* Detecting / generating spinner */}
          {!pbHydrating && (pbPhase === "detecting" || pbPhase === "generating") && (
            <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-gray-400">
              <Loader2 className="animate-spin text-[#619CD1]" size={16} />
              {pbPhase === "detecting"
                ? "Detecting props and backgrounds…"
                : "Generating design sheets…"}
            </div>
          )}

          {/* Error banner */}
          {pbPhase === "error" && pbError && (
            <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
              <AlertTriangle size={16} className="shrink-0" />
              <span>{pbError}</span>
            </div>
          )}

          {/* Prop sheets grid */}
          {!pbHydrating && propItems.length > 0 && (
            <div className="flex flex-col gap-3">
              <div className="flex items-center justify-between gap-3">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-gray-900 dark:text-gray-100">
                  <Layers size={15} />
                  Prop sheets
                </h3>
                <span className="text-xs text-gray-500 dark:text-gray-400">
                  {propItems.filter((it) => it.status === "completed").length}/
                  {propItems.length} ready
                </span>
              </div>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
                {propItems.map((item) => (
                  <DesignTilePB
                    key={item.id}
                    item={item}
                    onRegenerate={() => regenerateProp(item)}
                    canRegenerate={pbPhase === "done"}
                  />
                ))}
              </div>
            </div>
          )}

          {/* No objects detected — only shown after detection completes */}
          {!pbHydrating &&
            pbPhase !== "idle" &&
            pbPhase !== "detecting" &&
            propItems.length === 0 && (
              <p className="text-xs text-gray-500 dark:text-gray-400">
                No objects detected in your story.
              </p>
            )}

          {/* Background sheets grid */}
          {!pbHydrating && bgItems.length > 0 && (
            <div className="flex flex-col gap-3">
              <div className="flex items-center justify-between gap-3">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-gray-900 dark:text-gray-100">
                  <ImageIcon size={15} />
                  Background sheets
                </h3>
                <span className="text-xs text-gray-500 dark:text-gray-400">
                  {bgItems.filter((it) => it.status === "completed").length}/
                  {bgItems.length} ready
                </span>
              </div>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
                {bgItems.map((item) => (
                  <DesignTilePB
                    key={item.id}
                    item={item}
                    onRegenerate={() => regenerateBg(item)}
                    canRegenerate={pbPhase === "done"}
                  />
                ))}
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}

function DesignTilePB({
  item,
  onRegenerate,
  canRegenerate,
}: {
  item: GuidedPropBgItem;
  onRegenerate: () => void;
  canRegenerate: boolean;
}) {
  const busy = item.status === "pending" || item.status === "generating";
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-2">
      <div className="relative flex aspect-video items-center justify-center overflow-hidden rounded-lg bg-gray-100 dark:bg-gray-900">
        {item.imageUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={item.imageUrl}
            alt={item.name}
            className="h-full w-full object-cover"
          />
        ) : busy ? (
          <Loader2 className="animate-spin text-[#619CD1]" size={24} />
        ) : item.status === "failed" ? (
          <AlertTriangle className="text-red-400" size={24} />
        ) : (
          <ImageIcon className="text-gray-400" size={24} />
        )}
        {item.status === "completed" && (
          <span className="absolute right-1.5 top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-[#619CD1] text-white">
            <Check size={12} />
          </span>
        )}
      </div>
      <div className="flex items-center justify-between gap-1 px-1">
        <span className="truncate text-xs font-medium text-gray-800 dark:text-gray-200">
          {item.name}
        </span>
        {canRegenerate && (
          <button
            type="button"
            onClick={onRegenerate}
            title="Re-generate"
            className="flex shrink-0 items-center gap-1 rounded border border-gray-300 dark:border-gray-700 px-1.5 py-0.5 text-[11px] text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800"
          >
            <RefreshCw size={11} />
          </button>
        )}
      </div>
      {item.status === "failed" && item.error && (
        <p className="px-1 text-[11px] text-red-400">{item.error}</p>
      )}
    </div>
  );
}
