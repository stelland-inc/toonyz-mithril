import type { AdaptedClip, AdaptedScene } from "../../services/firestore/types";

export type ClipCallback = NonNullable<AdaptedClip["callback"]>;

/** Current 1-based scene/clip position of a clip, as the director sees it. */
export interface ClipPosition {
  scene: number;
  clip: number;
}

export type ResolvedCallback =
  | { state: "resolved"; kind: string; change?: string; target: ClipPosition }
  | { state: "missing"; kind: string; change?: string };

/** uid → current position, built once per render. Positions are never stored (they go stale
 *  on reorder), so this is the only place a callback target gets a number (#929). */
export function buildClipPositionMap(scenes: AdaptedScene[]): Map<string, ClipPosition> {
  const map = new Map<string, ClipPosition>();
  scenes.forEach((scene, sceneIndex) => {
    (scene.clips ?? []).forEach((clip, clipIndex) => {
      if (clip.clipUid) map.set(clip.clipUid, { scene: sceneIndex + 1, clip: clipIndex + 1 });
    });
  });
  return map;
}

/** `null` when the clip has no callback. A callback whose target uid is gone is `missing` —
 *  shown as a warning, never dropped or rewritten client-side. */
export function resolveCallback(
  clip: Pick<AdaptedClip, "callback">,
  positions: Map<string, ClipPosition>
): ResolvedCallback | null {
  const cb = clip.callback;
  if (!cb) return null;
  const change = cb.change?.trim() || undefined;
  const target = positions.get(cb.targetClipUid);
  return target
    ? { state: "resolved", kind: cb.kind, change, target }
    : { state: "missing", kind: cb.kind, change };
}
