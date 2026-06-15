"use client";

import {
  Loader2,
  Sparkles,
  AlertTriangle,
  RefreshCw,
  ImageIcon,
} from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useGuidedFrames, type GuidedFrameItem } from "../hooks/useGuidedFrames";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { DEFAULT_GUIDED_ASPECT } from "../guidedConfig";
import type { GuidedAspectRatio } from "../guidedConfig";

/**
 * Guided frame step. Drives useGuidedFrames to generate one start-frame image
 * per cut of the approved PART 0 storyboard. These frames are the reference
 * images the following VideoStep animates from.
 *
 * Like the other guided steps it does NOT call onNext() — the shell's Next
 * button is the approve gate. Frames are persisted to the imageGen frames
 * collection, so VideoStep picks them up via its own Firestore hydration; there
 * is no cross-step prop handoff.
 */

/** Tailwind aspect class for a preview tile, keyed off the chosen output aspect. */
function aspectTileClass(aspect: GuidedAspectRatio): string {
  return aspect === "9:16" ? "aspect-[9/16]" : "aspect-video";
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

export default function FrameStep(props: GuidedStepProps) {
  void props; // shell drives Next; this step never calls onNext

  const {
    error,
    items,
    phase,
    hydrating,
    generateFrames,
    regenerateItem,
  } = useGuidedFrames();
  const { storyboardGenerator } = useMithril();
  const { currentProject } = useProject();

  const aspectRatio: GuidedAspectRatio =
    currentProject?.guidedSettings?.aspectRatio ?? DEFAULT_GUIDED_ASPECT;
  const aspectClass = aspectTileClass(aspectRatio);

  const hasStoryboard = (storyboardGenerator.scenes?.length ?? 0) > 0;

  const completedCount = items.filter((it) => it.status === "completed").length;
  const totalCount = items.length;
  const generating = phase === "generating";
  const hasPending = items.some((it) => it.status === "pending");

  return (
    <div className="flex flex-col gap-4 p-6">
      {/* ── Hydrating ── */}
      {hydrating && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center">
          <Loader2 className="animate-spin text-[#619CD1]" size={28} />
          <p className="text-sm text-gray-500 dark:text-gray-400">Loading…</p>
        </div>
      )}

      {!hydrating && (
        <div className="flex flex-col gap-4">
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 p-5">
            <div className="flex items-center justify-between gap-3">
              <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
                Prepare start frames
              </h3>
              {totalCount > 0 && (
                <span className="inline-flex items-center rounded-full bg-[#619CD1]/10 px-2.5 py-0.5 text-xs font-medium text-[#619CD1]">
                  {completedCount}/{totalCount} ready
                </span>
              )}
            </div>
            <p className="mt-1.5 text-sm text-gray-500 dark:text-gray-400">
              Generate a start-frame image for each cut. These are used as
              reference images for the video generation step.
            </p>
          </div>

          {!hasStoryboard && (
            <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
              <AlertTriangle size={16} className="shrink-0" />
              <span>Complete the Storyboard step first.</span>
            </div>
          )}

          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-red-900/50 bg-red-900/10 p-3 text-sm text-red-400">
              <AlertTriangle size={16} className="shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {totalCount > 0 && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {items.map((item) => (
                <GuidedFrameCard
                  key={item.frameId}
                  item={item}
                  onRegenerate={(it) => void regenerateItem(it)}
                  canRegenerate={!generating}
                  aspectClass={aspectClass}
                />
              ))}
            </div>
          )}

          <div className="flex items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => void generateFrames()}
              disabled={generating || !hasPending || !hasStoryboard}
              className="flex items-center gap-2 rounded-md border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
            >
              {generating ? (
                <>
                  <Loader2 size={16} className="animate-spin" /> Generating…
                </>
              ) : (
                <>
                  <Sparkles size={16} /> Generate pending
                </>
              )}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
