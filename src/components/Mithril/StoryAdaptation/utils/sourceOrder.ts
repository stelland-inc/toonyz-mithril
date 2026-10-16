import type { AdaptationHookCheck, AdaptationOrderLint, AdaptedScene } from "../../services/firestore/types";

/** A step back smaller than this share of the source is matcher noise, not a reorder.
 *  Same value as the backend's `adaptation_order.DEFAULT_TOLERANCE`. */
const TOLERANCE = 0.02;

/** A scene the viewer is told is not "now" (#942 badge): `timeFrame` other than present, or a
 *  `timeLabel`. Same definition as the backend's `adaptation_order.has_time_marker` (#947). */
export function hasTimeMarker(scene: Pick<AdaptedScene, "timeFrame" | "timeLabel">): boolean {
  return Boolean((scene.timeFrame && scene.timeFrame !== "present") || scene.timeLabel?.trim());
}

/** Callback scenes for the badge (#949): some clip's `callback` points at a strictly earlier scene.
 *  Maps the callback scene's uid to the first earlier scene it returns to, the opening hook
 *  included. Forward and self-pointing callbacks do not count. Read from the live scene order, so
 *  a move re-reads it. The order check uses the narrower `callbackSceneUids`. */
export function callbackTargets(scenes: AdaptedScene[]): Map<string, string> {
  return collectCallbacks(scenes, 0);
}

/** Callback scenes the order check treats as marked (#949): a callback to an earlier scene other
 *  than scene 1. A bookend back to the opening hook lands where the story reaches the hook again,
 *  so it needs no exemption and stays checked. Same definition as the backend's
 *  `adaptation_order.callback_scene_indexes`. */
export function callbackSceneUids(scenes: AdaptedScene[]): Set<string> {
  return new Set(collectCallbacks(scenes, 1).keys());
}

function collectCallbacks(scenes: AdaptedScene[], minTargetIndex: number): Map<string, string> {
  const indexByUid = new Map<string, number>();
  scenes.forEach((scene, index) => {
    if (scene.sceneUid) indexByUid.set(scene.sceneUid, index);
  });
  const targets = new Map<string, string>();
  scenes.forEach((scene, index) => {
    if (!scene.sceneUid) return;
    for (const clip of scene.clips ?? []) {
      const target = clip.callback?.targetSceneUid;
      const targetIndex = target ? indexByUid.get(target) : undefined;
      if (target && targetIndex !== undefined && targetIndex >= minTargetIndex && targetIndex < index) {
        targets.set(scene.sceneUid, target);
        break;
      }
    }
  });
  return targets;
}

/** Longest subsequence (as indexes) that is non-decreasing up to `tol`. O(n^2), n = scenes. */
function longestOrderedRun(positions: number[], tol: number): Set<number> {
  const n = positions.length;
  if (n === 0) return new Set();
  const best = new Array<number>(n).fill(1);
  const parent = new Array<number>(n).fill(-1);
  for (let j = 0; j < n; j++) {
    for (let i = 0; i < j; i++) {
      if (positions[i] <= positions[j] + tol && best[i] + 1 > best[j]) {
        best[j] = best[i] + 1;
        parent[j] = i;
      }
    }
  }
  let end = 0;
  for (let k = 1; k < n; k++) if (best[k] > best[end]) end = k;
  const run = new Set<number>();
  for (let j = end; j >= 0; j = parent[j]) run.add(j);
  return run;
}

/** Scene uids that play out of source order in the CURRENT scene order (#944).
 *
 *  Positions come from the backend's `orderLint.scenes`, keyed by `sceneUid`, so this re-reads
 *  the flag after a manual move (#945) without a backend call. Scene 1 is the allowed opening
 *  hook and never flagged. Time-marked (#947) and callback (#949, not back to the hook) scenes may jump back: they are
 *  read from the live scene, so removing a marker re-flags the scene without a backend call, and
 *  they stay out of the run. Scenes with no recorded position (unlocated, or added after the
 *  draft) are skipped, never counted. Fewer than two located scenes after the hook is not
 *  enough to read an order from, so nothing is flagged. */
export function findDisplacedSceneUids(
  orderLint: AdaptationOrderLint | null | undefined,
  scenes: AdaptedScene[],
): Set<string> {
  if (!orderLint || !Array.isArray(orderLint.scenes)) return new Set();
  const ratioByUid = new Map<string, number>();
  for (const entry of orderLint.scenes) {
    if (entry.sceneUid && typeof entry.sourceStartRatio === "number") {
      ratioByUid.set(entry.sceneUid, entry.sourceStartRatio);
    }
  }
  const callbacks = callbackSceneUids(scenes);
  const located: { uid: string; ratio: number }[] = [];
  scenes.forEach((scene, index) => {
    const ratio = scene.sceneUid ? ratioByUid.get(scene.sceneUid) : undefined;
    if (index > 0 && scene.sceneUid && ratio !== undefined && !hasTimeMarker(scene) && !callbacks.has(scene.sceneUid)) located.push({ uid: scene.sceneUid, ratio });
  });
  if (located.length < 2) return new Set();
  const run = longestOrderedRun(located.map((s) => s.ratio), TOLERANCE);
  return new Set(located.filter((_, k) => !run.has(k)).map((s) => s.uid));
}

/** Uid of the opening-hook scene when it came back without new meaning (#950), else null.
 *
 *  Client rule: a hook scene can appear again later, but only as a callback that adds new
 *  information or meaning. Measured only when the hook moved (scene 1 sits later in the source
 *  than the first located scene after it, from `orderLint`), as the backend `hookCheck.hookCallback`
 *  does. Flagged when no clip after scene 1 holds a callback to scene 1 with a non-empty `change`.
 *  Read from the live scenes, so a PD who fills a `change` or moves the hook sees it update.
 *
 *  Shown only on drafts whose backend `hookCheck` carries `hookCallback`, i.e. prompt v16 and
 *  later: older prompts never asked for this callback, so every moved hook there would be flagged
 *  with nothing the PD could do about it (the callback line is read-only, #929). */
export function findHookWithoutNewMeaning(
  orderLint: AdaptationOrderLint | null | undefined,
  scenes: AdaptedScene[],
  hookCheck: AdaptationHookCheck | null | undefined,
): string | null {
  const hookUid = scenes[0]?.sceneUid;
  if (!hookCheck || hookCheck.hookCallback === undefined) return null;
  if (!hookUid || !orderLint || !Array.isArray(orderLint.scenes)) return null;
  const ratioByUid = new Map<string, number>();
  for (const entry of orderLint.scenes) {
    if (entry.sceneUid && typeof entry.sourceStartRatio === "number") ratioByUid.set(entry.sceneUid, entry.sourceStartRatio);
  }
  const hookRatio = ratioByUid.get(hookUid);
  const firstRest = scenes.slice(1).map((s) => (s.sceneUid ? ratioByUid.get(s.sceneUid) : undefined)).find((r) => r !== undefined);
  if (hookRatio === undefined || firstRest === undefined || hookRatio <= firstRest + TOLERANCE) return null;
  const returns = scenes
    .slice(1)
    .some((scene) => (scene.clips ?? []).some((clip) => clip.callback?.targetSceneUid === hookUid && Boolean(clip.callback.change?.trim())));
  return returns ? null : hookUid;
}

/** Scenes whose quoted excerpt is not in this part but in another one (#951, client rule [2].2:
 *  no events from the next episode / a later part). Maps the scene uid to the 0-based index of the
 *  part it was found in. Read from the backend's `orderLint.scenes`, keyed by `sceneUid`, so a
 *  manual move keeps the flag; a scene added after the draft has no entry and is never flagged. */
export function findOutOfPartScenes(
  orderLint: AdaptationOrderLint | null | undefined,
  scenes: AdaptedScene[],
): Map<string, number> {
  const flagged = new Map<string, number>();
  if (!orderLint || !Array.isArray(orderLint.scenes)) return flagged;
  const live = new Set(scenes.map((s) => s.sceneUid).filter(Boolean));
  for (const entry of orderLint.scenes) {
    if (entry.sceneUid && entry.outOfPart && live.has(entry.sceneUid)) flagged.set(entry.sceneUid, entry.outOfPart.partIndex);
  }
  return flagged;
}
