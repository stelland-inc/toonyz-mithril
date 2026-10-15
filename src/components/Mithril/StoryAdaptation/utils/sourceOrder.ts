import type { AdaptationOrderLint, AdaptedScene } from "../../services/firestore/types";

/** A step back smaller than this share of the source is matcher noise, not a reorder.
 *  Same value as the backend's `adaptation_order.DEFAULT_TOLERANCE`. */
const TOLERANCE = 0.02;

/** A scene the viewer is told is not "now" (#942 badge): `timeFrame` other than present, or a
 *  `timeLabel`. Same definition as the backend's `adaptation_order.has_time_marker` (#947). */
export function hasTimeMarker(scene: Pick<AdaptedScene, "timeFrame" | "timeLabel">): boolean {
  return Boolean((scene.timeFrame && scene.timeFrame !== "present") || scene.timeLabel?.trim());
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
 *  hook and never flagged. Time-marked scenes (#947) may jump back: they are read from the live
 *  scene, so removing a marker re-flags the scene without a backend call, and they stay out of the
 *  run. Scenes with no recorded position (unlocated, or added after the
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
  const located: { uid: string; ratio: number }[] = [];
  scenes.forEach((scene, index) => {
    const ratio = scene.sceneUid ? ratioByUid.get(scene.sceneUid) : undefined;
    if (index > 0 && scene.sceneUid && ratio !== undefined && !hasTimeMarker(scene)) located.push({ uid: scene.sceneUid, ratio });
  });
  if (located.length < 2) return new Set();
  const run = longestOrderedRun(located.map((s) => s.ratio), TOLERANCE);
  return new Set(located.filter((_, k) => !run.has(k)).map((s) => s.uid));
}
