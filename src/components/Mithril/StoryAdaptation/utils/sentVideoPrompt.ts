import type { ClipDocument, SceneDocument, VideoPromptSource } from "../../services/firestore/types";
import type { WebnovelTrailerClipDocument } from "../../services/firestore/webnovelTrailer";
import type { WebnovelTrailerFrame } from "../../WebnovelTrailer/types";
import { getEffectivePromptSource, type VariantKey } from "../../WebnovelTrailer/utils/effectivePrompt";
import { restoreFrameFromClip } from "../../WebnovelTrailer/utils/restoreFrame";
import { attachDirectionAnalysis, buildFramesFromStoryboardClips } from "../../WebnovelTrailer/utils/storyboardImport";

/** Which badge a variant's sent text gets on the Storyboard video tab (#989). */
export type SentSourceLabel = "direction_analysis" | "trailer_edit" | null;

export interface SentVideoVariant {
  text: string;
  source: VideoPromptSource;
}

export type SentVideoPrompts = Record<VariantKey, SentVideoVariant>;

const VARIANTS: VariantKey[] = ["A", "B", "C", "D"];

export function sentSourceLabel(kind: VideoPromptSource["kind"]): SentSourceLabel {
  if (kind === "direction_analysis") return "direction_analysis";
  if (kind === "manual" || kind === "csv" || kind === "override_unknown") return "trailer_edit";
  // provider_field, storyboard_fallback: no Direction Analysis yet, the text is the stored clip text.
  return null;
}

/**
 * Per storyboard clip (`${scene.sceneIndex}_${clip.clipIndex}`), per variant: the base prompt the
 * trailer would send, and where it came from. Builds the frames the trailer would hold for this
 * part, in the trailer's order, and reads them through the trailer's own resolver, so the tab
 * can't drift from what is sent.
 *
 * `trailerClips === null` means the trailer read failed: returns an empty map, so the tab shows
 * the stored text rather than storyboard-built frames that might contradict saved trailer edits.
 */
export function resolveSentVideoPrompts(
  scenes: SceneDocument[],
  clips: ClipDocument[][],
  trailerClips: WebnovelTrailerClipDocument[] | null,
  partIndex: number,
  provider: string,
): Map<string, SentVideoPrompts> {
  const result = new Map<string, SentVideoPrompts>();
  if (trailerClips === null) return result;

  let frames: WebnovelTrailerFrame[];
  if (trailerClips.length > 0) {
    frames = trailerClips.map((c, i) => restoreFrameFromClip(c, i, partIndex));
  } else {
    // Same as the trailer for a part with no saved clips: built from the storyboard.
    const clipsByScene = new Map<number, ClipDocument[]>();
    scenes.forEach((scene, i) => clipsByScene.set(scene.sceneIndex, clips[i] ?? []));
    frames = buildFramesFromStoryboardClips(scenes, clipsByScene, partIndex);
  }
  attachDirectionAnalysis(frames, scenes, clips);

  for (const frame of frames) {
    const key = `${frame.sceneIndex}_${frame.clipIndex}`;
    // Duplicate coordinates: the trailer renders every row, but the tab has one card; first wins.
    if (result.has(key)) continue;
    const frameProvider = frame.videoApi || provider;
    const entry = {} as SentVideoPrompts;
    for (const v of VARIANTS) entry[v] = getEffectivePromptSource(frame, frameProvider, v);
    result.set(key, entry);
  }
  return result;
}
