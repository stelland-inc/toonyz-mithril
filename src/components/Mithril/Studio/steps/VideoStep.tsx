"use client";

import { useEffect, useState } from "react";
import {
  Loader2,
  Sparkles,
  AlertTriangle,
  RefreshCw,
  Film,
  ImageIcon,
} from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useGuidedVideo, type GuidedVideoItem } from "../hooks/useGuidedVideo";
import { useGuidedFrames, type GuidedFrameItem } from "../hooks/useGuidedFrames";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { getProvider } from "../../VideoGenerator/providers";
import { DEFAULT_GUIDED_ASPECT } from "../guidedConfig";
import type { GuidedAspectRatio } from "../guidedConfig";

/**
 * Guided video step. Drives useGuidedVideo to generate one video per cut of
 * the approved PART 0 storyboard (prompt-only — no frame images). Renders a
 * progress/review grid with per-cut regeneration.
 *
 * Does NOT call onNext() — the shell's Next button is the approve gate, same as
 * the other guided steps. The provider follows the expert VideoGenerator rule
 * (saved videoMeta.providerId, else the default); aspect is fixed; no pickers,
 * no key input, no prompt editing (all out of scope).
 */

/** Tailwind aspect class for a preview tile, keyed off the chosen output aspect. */
function aspectTileClass(aspect: GuidedAspectRatio): string {
  return aspect === "9:16" ? "aspect-[9/16]" : "aspect-video";
}

function statusTone(status: GuidedVideoItem["status"]): string {
  switch (status) {
    case "completed":
      return "border-[#619CD1]/40";
    case "failed":
      return "border-red-500/40";
    case "generating":
      return "border-amber-400/40";
    default:
      return "border-gray-200 dark:border-gray-800";
  }
}

function GuidedFrameCard({
  item,
  onRegenerate,
  canRegenerate,
  aspectClass,
}: {
  item: GuidedFrameItem;
  onRegenerate: (item: GuidedFrameItem) => void;
  canRegenerate: boolean;
  aspectClass: string;
}) {
  return (
    <div
      className={`flex flex-col gap-2 rounded-xl border bg-gray-50 p-3 dark:bg-gray-950 ${
        item.status === "completed"
          ? "border-[#619CD1]/40"
          : item.status === "failed"
          ? "border-red-500/40"
          : item.status === "generating"
          ? "border-amber-400/40"
          : "border-gray-200 dark:border-gray-800"
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-xs font-medium text-gray-700 dark:text-gray-300">
          {item.frameLabel}
        </span>
      </div>

      <div className={`relative ${aspectClass} w-full overflow-hidden rounded-lg bg-gray-200 dark:bg-gray-800`}>
        {item.status === "completed" && item.imageUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={item.imageUrl}
            alt={item.frameLabel}
            className="h-full w-full object-cover"
          />
        ) : item.status === "generating" ? (
          <div className="flex h-full w-full flex-col items-center justify-center gap-2 text-gray-400">
            <Loader2 className="animate-spin text-[#619CD1]" size={22} />
            <span className="text-[11px]">Generating…</span>
          </div>
        ) : item.status === "failed" ? (
          <div className="flex h-full w-full flex-col items-center justify-center gap-1 px-2 text-center text-red-400">
            <AlertTriangle size={20} />
            <span className="line-clamp-2 text-[11px]">
              {item.error || "Generation failed"}
            </span>
          </div>
        ) : (
          <div className="flex h-full w-full items-center justify-center text-gray-400">
            <ImageIcon size={22} />
          </div>
        )}
      </div>

      {canRegenerate && (
        <button
          type="button"
          onClick={() => onRegenerate(item)}
          disabled={item.status === "generating"}
          className="flex items-center justify-center gap-1.5 rounded-md border border-gray-300 px-2 py-1.5 text-xs font-medium text-gray-600 transition-colors hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
        >
          <RefreshCw size={13} /> Regenerate
        </button>
      )}
    </div>
  );
}

function GuidedVideoCard({
  item,
  onRegenerate,
  canRegenerate,
  aspectClass,
}: {
  item: GuidedVideoItem;
  onRegenerate: (item: GuidedVideoItem) => void;
  canRegenerate: boolean;
  aspectClass: string;
}) {
  return (
    <div
      className={`flex flex-col gap-2 rounded-xl border bg-gray-50 p-3 dark:bg-gray-950 ${statusTone(
        item.status,
      )}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-xs font-medium text-gray-700 dark:text-gray-300">
          {item.sceneTitle} · Cut {item.clipIndex + 1}
        </span>
        <span className="shrink-0 text-[10px] uppercase tracking-wide text-gray-400">
          {item.length}
        </span>
      </div>

      <div className={`relative ${aspectClass} w-full overflow-hidden rounded-lg bg-gray-200 dark:bg-gray-800`}>
        {item.status === "completed" && item.videoUrl ? (
          <video
            controls
            src={item.videoUrl}
            className="h-full w-full object-cover"
          />
        ) : item.status === "generating" ? (
          <div className="flex h-full w-full flex-col items-center justify-center gap-2 text-gray-400">
            <Loader2 className="animate-spin text-[#619CD1]" size={22} />
            <span className="text-[11px]">Generating…</span>
          </div>
        ) : item.status === "failed" ? (
          <div className="flex h-full w-full flex-col items-center justify-center gap-1 px-2 text-center text-red-400">
            <AlertTriangle size={20} />
            <span className="line-clamp-2 text-[11px]">
              {item.error || "Generation failed"}
            </span>
          </div>
        ) : (
          <div className="flex h-full w-full items-center justify-center text-gray-400">
            <Film size={22} />
          </div>
        )}
      </div>

      {canRegenerate && (
        <button
          type="button"
          onClick={() => onRegenerate(item)}
          disabled={item.status === "generating"}
          className="flex items-center justify-center gap-1.5 rounded-md border border-gray-300 px-2 py-1.5 text-xs font-medium text-gray-600 transition-colors hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
        >
          <RefreshCw size={13} /> Regenerate
        </button>
      )}
    </div>
  );
}

export default function VideoStep(props: GuidedStepProps) {
  void props; // shell drives Next; this step never calls onNext

  const { phase, error, items, hydrating, providerId, generateAll, regenerateItem } =
    useGuidedVideo();
  const frames = useGuidedFrames();
  const { storyboardGenerator } = useMithril();
  const { currentProject } = useProject();

  const aspectRatio: GuidedAspectRatio =
    currentProject?.guidedSettings?.aspectRatio ?? DEFAULT_GUIDED_ASPECT;
  const aspectClass = aspectTileClass(aspectRatio);

  const [subPhase, setSubPhase] = useState<"frames" | "intro" | "grid">("frames");

  // Resume into the correct sub-phase once both hooks have hydrated.
  // Only fires when hydration flags settle — not on every state change — so
  // manual navigation (e.g. "← Frames") and per-item regeneration don't redirect.
  useEffect(() => {
    if (hydrating || frames.hydrating) return;
    // If video items already exist → skip straight to the grid.
    if (items.some((it) => it.status === "completed" || it.status === "generating")) {
      setSubPhase("grid");
      return;
    }
    // If all frames are done (or there are none) → proceed to intro.
    if (
      frames.phase === "done" ||
      frames.items.length === 0 ||
      frames.items.every((it) => it.status === "completed" || it.status === "failed")
    ) {
      setSubPhase("intro");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrating, frames.hydrating]);

  // True when all frames are at a terminal status (user can proceed to video).
  const canProceedToVideo =
    frames.items.length === 0 ||
    frames.items.every((it) => it.status === "completed" || it.status === "failed");

  const providerLabel = getProvider(providerId)?.name ?? providerId;

  const hasStoryboard = (storyboardGenerator.scenes?.length ?? 0) > 0;
  const cutCount = (storyboardGenerator.scenes ?? []).reduce(
    (sum, scene) => sum + (scene.clips?.length ?? 0),
    0,
  );

  const completedCount = items.filter((it) => it.status === "completed").length;
  const totalCount = items.length;
  const hasCompleted = completedCount > 0;

  const isRunning = phase === "running";

  const showIntro =
    !hydrating && !frames.hydrating && subPhase === "intro";
  const showGrid =
    !hydrating && !frames.hydrating && subPhase === "grid" &&
    (phase === "done" || isRunning || hasCompleted);

  const chipLine = `${providerLabel} · ${aspectRatio} · ${cutCount} cut${
    cutCount === 1 ? "" : "s"
  }`;

  const isHydrating = hydrating || frames.hydrating;

  const framesCompletedCount = frames.items.filter((it) => it.status === "completed").length;
  const framesTotalCount = frames.items.length;
  const framesGenerating = frames.phase === "generating";
  const framesPending = frames.items.some((it) => it.status === "pending");

  return (
    <div className="flex flex-col gap-4 p-6">
      {/* ── Hydrating ── */}
      {isHydrating && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center">
          <Loader2 className="animate-spin text-[#619CD1]" size={28} />
          <p className="text-sm text-gray-500 dark:text-gray-400">Loading…</p>
        </div>
      )}

      {/* ── Frames sub-phase ── */}
      {!isHydrating && subPhase === "frames" && (
        <div className="flex flex-col gap-4">
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 p-5">
            <div className="flex items-center justify-between gap-3">
              <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
                Prepare start frames
              </h3>
              {framesTotalCount > 0 && (
                <span className="inline-flex items-center rounded-full bg-[#619CD1]/10 px-2.5 py-0.5 text-xs font-medium text-[#619CD1]">
                  {framesCompletedCount}/{framesTotalCount} ready
                </span>
              )}
            </div>
            <p className="mt-1.5 text-sm text-gray-500 dark:text-gray-400">
              Generate a start-frame image for each cut. These will be used as
              reference images for the video generation step.
            </p>
          </div>

          {frames.error && (
            <div className="flex items-center gap-2 rounded-lg border border-red-900/50 bg-red-900/10 p-3 text-sm text-red-400">
              <AlertTriangle size={16} className="shrink-0" />
              <span>{frames.error}</span>
            </div>
          )}

          {framesTotalCount > 0 && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {frames.items.map((item) => (
                <GuidedFrameCard
                  key={item.frameId}
                  item={item}
                  onRegenerate={(it) => void frames.regenerateItem(it)}
                  canRegenerate={!framesGenerating}
                  aspectClass={aspectClass}
                />
              ))}
            </div>
          )}

          <div className="flex items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => void frames.generateFrames()}
              disabled={framesGenerating || !framesPending || !hasStoryboard}
              className="flex items-center gap-2 rounded-md border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
            >
              {framesGenerating ? (
                <>
                  <Loader2 size={16} className="animate-spin" /> Generating…
                </>
              ) : (
                <>
                  <Sparkles size={16} /> Generate pending
                </>
              )}
            </button>

            <button
              type="button"
              onClick={() => setSubPhase("intro")}
              disabled={!canProceedToVideo}
              className={`flex items-center gap-2 rounded-md px-5 py-2 text-sm font-medium transition-all duration-200 ${
                !canProceedToVideo
                  ? "cursor-not-allowed bg-gray-200 text-gray-400 dark:bg-gray-700 dark:text-gray-500"
                  : "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
              }`}
            >
              Proceed to video →
            </button>
          </div>
        </div>
      )}

      {/* ── Intro / generate ── */}
      {showIntro && (
        <div className="flex flex-col gap-4">
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 p-5">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
              Generate your video
            </h3>
            <p className="mt-1.5 text-sm text-gray-500 dark:text-gray-400">
              We&apos;ll generate a video for each cut of your approved
              storyboard using {providerLabel}.
            </p>
            <div className="mt-3 inline-flex items-center rounded-full bg-[#619CD1]/10 px-3 py-1 text-xs font-medium text-[#619CD1]">
              {chipLine}
            </div>
          </div>

          {!hasStoryboard && (
            <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
              <AlertTriangle size={16} className="shrink-0" />
              <span>Complete the Storyboard step first.</span>
            </div>
          )}

          <div className="flex justify-between gap-3">
            <button
              type="button"
              onClick={() => setSubPhase("frames")}
              className="flex items-center gap-2 rounded-md border border-gray-300 px-4 py-2 text-sm font-medium text-gray-600 transition-colors hover:bg-gray-100 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
            >
              ← Back to frames
            </button>
            <button
              type="button"
              onClick={() => {
                const framesMap = new Map(
                  frames.items
                    .filter((it) => it.imageUrl !== null)
                    .map((it) => [it.frameId, it.imageUrl!]),
                );
                void generateAll(framesMap);
                setSubPhase("grid");
              }}
              disabled={!hasStoryboard}
              className={`flex items-center gap-2 rounded-md px-6 py-2 font-medium transition-all duration-200 ${
                !hasStoryboard
                  ? "cursor-not-allowed bg-gray-200 text-gray-400 dark:bg-gray-700 dark:text-gray-500"
                  : "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
              }`}
            >
              <Sparkles size={18} /> Generate videos
            </button>
          </div>
        </div>
      )}

      {/* ── Error banner ── */}
      {phase === "error" && error && subPhase !== "frames" && (
        <div className="flex items-center justify-between gap-3 rounded-lg border border-red-900/50 bg-red-900/10 p-4 text-red-400">
          <div className="flex items-center gap-2">
            <AlertTriangle size={18} />
            <span className="text-sm">{error}</span>
          </div>
          <button
            type="button"
            onClick={() => {
              const framesMap = new Map(
                frames.items
                  .filter((it) => it.imageUrl !== null)
                  .map((it) => [it.frameId, it.imageUrl!]),
              );
              void generateAll(framesMap);
            }}
            disabled={!hasStoryboard}
            className="flex items-center gap-2 rounded bg-red-900/30 px-3 py-1 text-xs hover:bg-red-900/50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {/* ── Progress / review grid ── */}
      {showGrid && totalCount > 0 && (
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <span className="text-sm font-medium text-gray-700 dark:text-gray-300">
                {phase === "done" || (!isRunning && hasCompleted)
                  ? "Your videos"
                  : "Generating videos…"}
              </span>
              <span className="text-xs text-gray-500 dark:text-gray-400">
                {completedCount}/{totalCount} complete
              </span>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setSubPhase("frames")}
                disabled={isRunning}
                className="flex items-center gap-2 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-medium text-gray-600 transition-colors hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
              >
                ← Frames
              </button>
              {!isRunning && (
                <button
                  type="button"
                  onClick={() => {
                    const framesMap = new Map(
                      frames.items
                        .filter((it) => it.imageUrl !== null)
                        .map((it) => [it.frameId, it.imageUrl!]),
                    );
                    void generateAll(framesMap);
                  }}
                  className="flex items-center gap-2 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-medium text-gray-600 transition-colors hover:bg-gray-100 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
                >
                  <RefreshCw size={14} /> Regenerate all
                </button>
              )}
            </div>
          </div>

          {/* Progress bar while running */}
          {isRunning && (
            <div className="h-2 w-full rounded-full bg-gray-200 dark:bg-gray-700">
              <div
                className="h-2 rounded-full bg-[#619CD1] transition-all duration-300"
                style={{
                  width: `${
                    totalCount > 0 ? (completedCount / totalCount) * 100 : 0
                  }%`,
                }}
              />
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {items.map((item) => (
              <GuidedVideoCard
                key={`${item.sceneIndex}-${item.clipIndex}`}
                item={item}
                onRegenerate={(it) => void regenerateItem(it)}
                canRegenerate={!isRunning}
                aspectClass={aspectClass}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
