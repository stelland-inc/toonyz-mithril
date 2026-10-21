import type { AdaptedScene, FinalShot } from '../../services/firestore/types';

export interface StoryboardTotals {
  sceneCount: number;
  clipCount: number;
  totalSeconds: number;
}

/** Sum of a scene's clip durations in seconds (missing / non-finite values count as 0). */
export function sceneSeconds(scene: AdaptedScene): number {
  return (scene.clips ?? []).reduce((sum, clip) => {
    const seconds = Number(clip.estimatedDurationSeconds);
    return sum + (Number.isFinite(seconds) && seconds > 0 ? seconds : 0);
  }, 0);
}

export function computeStoryboardTotals(scenes: AdaptedScene[]): StoryboardTotals {
  return {
    sceneCount: scenes.length,
    clipCount: scenes.reduce((sum, scene) => sum + (scene.clips?.length ?? 0), 0),
    totalSeconds: scenes.reduce((sum, scene) => sum + sceneSeconds(scene), 0),
  };
}

/** 75 -> "1:15", 8 -> "0:08". Rounds to whole seconds. */
export function formatSeconds(seconds: number): string {
  const total = Math.max(0, Math.round(Number.isFinite(seconds) ? seconds : 0));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

/** Case-insensitive match over the human-facing text of a scene and its clips. */
export function sceneMatchesQuery(scene: AdaptedScene, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  const haystack = [
    scene.sceneTitle,
    scene.narrativeBeat,
    ...(scene.clips ?? []).flatMap((clip) => [clip.action, clip.dialogue, clip.internalThought]),
  ];
  return haystack.some((text) => (text ?? '').toLowerCase().includes(q));
}

/** Indices (into `original`) of scenes whose content differs from the draft. */
export function changedSceneIndices(original: AdaptedScene[], draft: AdaptedScene[]): number[] {
  const changed: number[] = [];
  draft.forEach((scene, index) => {
    if (JSON.stringify(scene) !== JSON.stringify(original[index])) changed.push(index);
  });
  return changed;
}

/** The slice of a storyboard clip the final-shot lookup reads. */
interface StoryboardClipShot {
  clipUid?: string;
  directionAnalysis?: { finalShot?: FinalShot | null };
}

/**
 * Final shots (#969) of the storyboard clips that have one, by the `clipUid` they share with the
 * adapted clip. A clip with no uid, or no final shot (not analysed yet, gate off, or its prompts
 * were edited), is absent: the join never falls back to position, which goes stale on reorder.
 */
export function finalShotsByClipUid(
  storyboardScenes: ReadonlyArray<{ clips: ReadonlyArray<StoryboardClipShot> }> | undefined
): Record<string, FinalShot> {
  const out: Record<string, FinalShot> = {};
  for (const scene of storyboardScenes ?? []) {
    for (const clip of scene.clips ?? []) {
      const finalShot = clip.directionAnalysis?.finalShot;
      if (clip.clipUid && finalShot) out[clip.clipUid] = finalShot;
    }
  }
  return out;
}
