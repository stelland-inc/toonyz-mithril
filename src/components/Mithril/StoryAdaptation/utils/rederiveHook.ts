import type { AdaptedClip, AdaptedScene } from "../../services/firestore/types";

/**
 * #945: after a `hookType` edit, `sceneTier` and the clip lengths must follow the label.
 * The rules live in the backend (`_derive_scene_tier` + `apply_clip_durations`), so this
 * asks it rather than keeping a second copy here.
 */

export interface RederiveResult {
  sceneTiers: Array<NonNullable<AdaptedScene["sceneTier"]>>;
  clipDurations: Array<Array<number | null>>;
  /** Part totals after the edit; saved so the over-budget banner doesn't keep the old ones. */
  budget?: { totalDurationSeconds: number; budgetOvershoot: number };
}

export async function fetchRederivedHook(
  scenes: AdaptedScene[],
  targetDurationSeconds: number | null | undefined,
  changedSceneIndexes: number[],
): Promise<RederiveResult> {
  const response = await fetch("/api/story-adaptation/rederive-hook", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scenes: scenes.map((s) => ({
        hookType: s.hookType,
        scenePurpose: s.scenePurpose,
        sceneTier: s.sceneTier,
        clips: s.clips ?? [],
      })),
      targetDurationSeconds: targetDurationSeconds ?? null,
      // Only these scenes are re-derived; every other scene keeps its stored lengths.
      changedSceneIndexes,
    }),
  });
  if (!response.ok) throw new Error(`rederive-hook failed (${response.status})`);
  return (await response.json()) as RederiveResult;
}

/** Merge the derived tiers and durations into the scenes; every other field is untouched. */
export function applyRederived(scenes: AdaptedScene[], derived: RederiveResult): AdaptedScene[] {
  return scenes.map((scene, si) => {
    const tier = derived.sceneTiers[si];
    const durations = derived.clipDurations[si] ?? [];
    const clips: AdaptedClip[] = (scene.clips ?? []).map((clip, ci) => {
      const seconds = durations[ci];
      return typeof seconds === "number" ? { ...clip, estimatedDurationSeconds: seconds } : clip;
    });
    return { ...scene, ...(tier ? { sceneTier: tier } : {}), clips };
  });
}
