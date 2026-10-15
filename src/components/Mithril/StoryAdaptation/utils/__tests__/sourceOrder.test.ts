import { describe, expect, it } from "vitest";
import type { AdaptationOrderLint, AdaptedScene } from "../../../services/firestore/types";
import { findDisplacedSceneUids, hasTimeMarker } from "../sourceOrder";

const scene = (sceneUid: string) => ({ sceneUid }) as AdaptedScene;
const lint = (ratios: Record<string, number | null>): AdaptationOrderLint => ({
  scenes: Object.entries(ratios).map(([sceneUid, sourceStartRatio]) => ({ sceneUid, sourceStartRatio })),
  displacedSceneUids: [],
  inversions: 0,
  backwardJumps: [],
});

describe("findDisplacedSceneUids", () => {
  const ratios = { hook: 0.95, a: 0.1, b: 0.3, c: 0.5, d: 0.7 };

  it("flags nothing for a hook followed by source order", () => {
    const scenes = ["hook", "a", "b", "c", "d"].map(scene);
    expect(findDisplacedSceneUids(lint(ratios), scenes).size).toBe(0);
  });

  it("flags the scene that is out of place, never the hook", () => {
    const scenes = ["hook", "a", "d", "b", "c"].map(scene);
    expect([...findDisplacedSceneUids(lint(ratios), scenes)]).toEqual(["d"]);
  });

  it("clears the flag once the scene is moved back (manual reorder)", () => {
    const moved = ["hook", "a", "b", "c", "d"].map(scene);
    expect(findDisplacedSceneUids(lint(ratios), moved).size).toBe(0);
  });

  it("skips unlocated and unknown scenes and needs two located scenes", () => {
    expect(findDisplacedSceneUids(lint({ ...ratios, b: null }), ["hook", "a", "b", "c", "x"].map(scene)).size).toBe(0);
    expect(findDisplacedSceneUids(lint(ratios), ["hook", "d"].map(scene)).size).toBe(0);
  });

  it("returns nothing without a lint", () => {
    expect(findDisplacedSceneUids(null, ["hook", "a"].map(scene)).size).toBe(0);
    expect(findDisplacedSceneUids(undefined, [])).toEqual(new Set());
  });
});

describe("time-marked scenes (#947)", () => {
  const ratios = { hook: 0.95, a: 0.1, flash: 0.8, b: 0.3, c: 0.5 };
  const mark = (uid: string, extra: Partial<AdaptedScene> = { timeFrame: "flashback" }) =>
    ({ sceneUid: uid, ...extra }) as AdaptedScene;

  it("does not flag a marked flashback placed early", () => {
    const scenes = [scene("hook"), scene("a"), mark("flash"), scene("b"), scene("c")];
    expect(findDisplacedSceneUids(lint(ratios), scenes).size).toBe(0);
  });

  it("flags the same scene when unmarked", () => {
    const scenes = ["hook", "a", "flash", "b", "c"].map(scene);
    expect([...findDisplacedSceneUids(lint(ratios), scenes)]).toEqual(["flash"]);
  });

  it("counts a timeLabel as a marker but not timeFrame present", () => {
    expect(hasTimeMarker({ timeFrame: "present", timeLabel: "5 months ago" })).toBe(true);
    expect(hasTimeMarker({ timeFrame: "present" })).toBe(false);
    expect(hasTimeMarker({ timeLabel: "  " })).toBe(false);
  });

  it("marked scenes do not count toward the two-located minimum", () => {
    const scenes = [scene("hook"), scene("a"), mark("flash"), scene("b")];
    expect(findDisplacedSceneUids(lint({ ...ratios, b: 0.05 }), scenes).size).toBe(1);
    expect(findDisplacedSceneUids(lint(ratios), [scene("hook"), scene("a"), mark("flash")]).size).toBe(0);
  });
});
