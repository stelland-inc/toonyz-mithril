"use client";

import { useEffect, useState } from "react";
import { Pencil, Loader2, RefreshCw, ImageIcon } from "lucide-react";
import type { Scene, Continuity } from "../../StoryboardGenerator/types";
import type { UseSceneRevisionReturn } from "../hooks/useSceneRevision";
import { useMithril } from "../../MithrilContext";
import { getImageGenFrames } from "../../services/firestore/imageGen";

/**
 * Slim review of the generated guided storyboard with optional per-scene NL
 * revision (issue #254). When `revision` prop is omitted the component is
 * fully read-only (backward-compatible with any callers that don't pass it).
 */
export interface StoryboardReviewProps {
  scenes: Scene[];
  resumed: boolean;
  genre?: string;
  onStartOver: () => void;
  revision?: UseSceneRevisionReturn;
  onRevisionSuccess?: (sceneIndex: number, revisedScene: Scene) => void;
}

export default function StoryboardReview({
  scenes,
  resumed,
  genre,
  onStartOver,
  revision,
  onRevisionSuccess,
}: StoryboardReviewProps) {
  const totalClips = scenes.reduce(
    (sum, scene) => sum + (scene.clips?.length ?? 0),
    0,
  );

  // Surface curated start frames (single source of truth: the imageGen frames
  // collection, keyed by `frame_${scene}_${clip}`) so revisiting this step after
  // generating frames shows the real thumbnails. clip.imageRef is never written
  // in guided mode, so without this every card shows the placeholder forever.
  const { currentProjectId } = useMithril();
  const [frameImages, setFrameImages] = useState<Map<string, string>>(
    () => new Map(),
  );

  useEffect(() => {
    const projectId = currentProjectId;
    if (!projectId) return;
    let cancelled = false;
    void (async () => {
      try {
        const frames = await getImageGenFrames(projectId);
        if (cancelled) return;
        const map = new Map<string, string>();
        frames.forEach((f) => {
          if (f.id && f.imageRef) map.set(f.id, f.imageRef);
        });
        setFrameImages(map);
      } catch {
        // Non-fatal — cards fall back to the placeholder.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [currentProjectId]);

  return (
    <div className="flex flex-col gap-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            Storyboard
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
        {genre && (
          <>
            <span>
              Genre:{" "}
              <strong className="text-gray-900 dark:text-gray-100">
                {genre}
              </strong>
            </span>
            <span>·</span>
          </>
        )}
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

      {/* Scenes */}
      <div className="flex flex-col gap-5">
        {scenes.map((scene, si) => (
          <div
            key={si}
            className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950"
          >
            <div className="flex items-center justify-between gap-3 border-b border-gray-200 dark:border-gray-800 px-4 py-3">
              <h4 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
                <span className="text-[#619CD1]">Scene {si + 1}</span>
                {scene.sceneTitle ? ` · ${scene.sceneTitle}` : ""}
              </h4>
              <div className="flex items-center gap-2">
                <span className="text-xs text-gray-500 dark:text-gray-400">
                  {scene.clips?.length ?? 0} clip
                  {(scene.clips?.length ?? 0) === 1 ? "" : "s"}
                </span>
                {revision && (
                  <button
                    type="button"
                    onClick={() => revision.startRevise(si)}
                    disabled={revision.revisingSceneIndex !== null}
                    className="flex items-center gap-1.5 rounded-md border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Pencil size={12} /> Revise
                  </button>
                )}
              </div>
            </div>

            {/* Revision panel — shown when this scene is being revised */}
            {revision?.revisingSceneIndex === si && (
              <SceneRevisionPanel
                revision={revision}
                scene={scene}
                sceneIndex={si}
                onSuccess={onRevisionSuccess ?? (() => {})}
              />
            )}

            <div
              className={`flex flex-col gap-3 p-4 ${
                revision?.revisingSceneIndex === si && revision.isSubmitting
                  ? "opacity-50 pointer-events-none"
                  : ""
              }`}
            >
              {(scene.clips ?? []).map((clip, ci) => (
                <ClipCard
                  key={ci}
                  clip={clip}
                  index={ci}
                  imageUrl={
                    frameImages.get(`frame_${si}_${ci}`) ??
                    clip.imageRef ??
                    null
                  }
                />
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Inline NL-revision panel rendered below the scene header. */
function SceneRevisionPanel({
  revision,
  scene,
  sceneIndex,
  onSuccess,
}: {
  revision: UseSceneRevisionReturn;
  scene: Scene;
  sceneIndex: number;
  onSuccess: (sceneIndex: number, revisedScene: Scene) => void;
}) {
  return (
    <div className="border-t border-gray-200 dark:border-gray-800 px-4 py-3 flex flex-col gap-2 bg-gray-50 dark:bg-gray-900/60">
      <textarea
        className="w-full rounded-md border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-3 py-2 text-sm text-gray-900 dark:text-gray-100 placeholder:text-gray-400 dark:placeholder:text-gray-600 focus:outline-none focus:ring-2 focus:ring-[#619CD1] resize-none"
        rows={2}
        placeholder='Describe your revision (e.g. "make it night", "remove the sword", "more dramatic angle")'
        value={revision.instruction}
        onChange={(e) => revision.setInstruction(e.target.value)}
        disabled={revision.isSubmitting}
      />
      {revision.error && (
        <p className="text-xs text-red-400">{revision.error}</p>
      )}
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => revision.submitRevise(sceneIndex, scene, onSuccess)}
          disabled={revision.isSubmitting || !revision.instruction.trim()}
          className="flex items-center gap-1.5 rounded-md bg-[#619CD1] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#4A84BA] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {revision.isSubmitting ? (
            <>
              <Loader2 size={12} className="animate-spin" /> Revising…
            </>
          ) : (
            "Apply revision"
          )}
        </button>
        <button
          type="button"
          onClick={revision.cancelRevise}
          disabled={revision.isSubmitting}
          className="rounded-md border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-50"
        >
          Cancel
        </button>
      </div>
    </div>
  );
}

/** One read-only clip card: image (or placeholder), prompts, dialogue, SFX. */
function ClipCard({
  clip,
  index,
  imageUrl,
}: {
  clip: Continuity;
  index: number;
  imageUrl: string | null;
}) {
  const imagePrompt = clip.imagePrompt || clip.imagePromptA || "";
  const dialoguePrimary = clip.dialogueEn?.trim() || clip.narrationEn?.trim() || "";
  const dialogueSecondary = clip.dialogue?.trim() || clip.narration?.trim() || "";
  const sfxPrimary = clip.sfxEn?.trim() || "";
  const sfxSecondary = clip.sfx?.trim() || "";
  const hasSfx = !!sfxPrimary || !!sfxSecondary;

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-900 p-3 sm:flex-row">
      {/* Image / placeholder */}
      <div className="shrink-0">
        {imageUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={imageUrl}
            alt={`Clip ${index + 1}`}
            className="h-32 w-full rounded-md object-cover sm:w-44"
          />
        ) : (
          <div className="flex h-32 w-full flex-col items-center justify-center gap-1.5 rounded-md border border-dashed border-gray-300 dark:border-gray-700 bg-gray-50 dark:bg-gray-950 text-center sm:w-44">
            <ImageIcon size={20} className="text-gray-400 dark:text-gray-600" />
            <span className="px-2 text-[11px] text-gray-400 dark:text-gray-500">
              Image generates in the next step
            </span>
          </div>
        )}
      </div>

      {/* Text fields */}
      <div className="flex min-w-0 flex-1 flex-col gap-2 text-sm">
        <div className="flex items-center gap-2">
          <span className="rounded bg-[#619CD1]/10 px-2 py-0.5 text-[11px] font-medium text-[#619CD1]">
            Clip {index + 1}
          </span>
        </div>

        {clip.story?.trim() && (
          <Field label="Scene purpose" value={clip.story} muted />
        )}

        {imagePrompt.trim() && (
          <Field label="Image prompt" value={imagePrompt} />
        )}

        {clip.videoPrompt?.trim() && (
          <Field label="Video prompt" value={clip.videoPrompt} />
        )}

        {(dialoguePrimary || dialogueSecondary) && (
          <div className="flex flex-col gap-0.5">
            <span className="text-[11px] font-medium uppercase tracking-wide text-gray-400 dark:text-gray-500">
              Dialogue
            </span>
            {dialoguePrimary && (
              <p className="whitespace-pre-wrap break-words text-gray-800 dark:text-gray-200">
                {dialoguePrimary}
              </p>
            )}
            {dialogueSecondary && (
              <p className="whitespace-pre-wrap break-words text-gray-500 dark:text-gray-400">
                {dialogueSecondary}
              </p>
            )}
          </div>
        )}

        {hasSfx && (
          <div className="flex flex-col gap-0.5">
            <span className="text-[11px] font-medium uppercase tracking-wide text-gray-400 dark:text-gray-500">
              SFX
            </span>
            {sfxPrimary && (
              <p className="whitespace-pre-wrap break-words text-gray-800 dark:text-gray-200">
                {sfxPrimary}
              </p>
            )}
            {sfxSecondary && (
              <p className="whitespace-pre-wrap break-words text-gray-500 dark:text-gray-400">
                {sfxSecondary}
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function Field({
  label,
  value,
  muted,
}: {
  label: string;
  value: string;
  muted?: boolean;
}) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-[11px] font-medium uppercase tracking-wide text-gray-400 dark:text-gray-500">
        {label}
      </span>
      <p
        className={`whitespace-pre-wrap break-words ${
          muted
            ? "text-gray-500 dark:text-gray-400"
            : "text-gray-800 dark:text-gray-200"
        }`}
      >
        {value}
      </p>
    </div>
  );
}
