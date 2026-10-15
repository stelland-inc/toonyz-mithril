import { describe, expect, it } from "vitest";
import type { AdaptationHookCheck, AdaptationOrderLint, AdaptedScene } from "../../../services/firestore/types";
import { findDisplacedSceneUids, findHookWithoutNewMeaning, findOutOfPartScenes, hasTimeMarker } from "../sourceOrder";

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

describe("findHookWithoutNewMeaning (#950)", () => {
  const ratios = { hook: 0.95, a: 0.1, b: 0.5, c: 0.95 };
  const withCallback = (uid: string, change?: string, target = "hook") =>
    ({
      sceneUid: uid,
      clips: [{ callback: { kind: "echo", change, targetClipUid: "x", targetSceneUid: target } }],
    }) as unknown as AdaptedScene;
  const build = (payoff: AdaptedScene) => [scene("hook"), scene("a"), scene("b"), payoff];
  const v16: AdaptationHookCheck = { hookMoved: true, hookClipCount: 1, hookRatio: 0.95, hookPayoff: true, hookCallback: false };

  it("is clean when a later clip calls back to the hook with a change", () => {
    expect(findHookWithoutNewMeaning(lint(ratios), build(withCallback("c", "The box is empty")), v16)).toBeNull();
  });

  it("flags the hook when the callback has no change", () => {
    expect(findHookWithoutNewMeaning(lint(ratios), build(withCallback("c", "  ")), v16)).toBe("hook");
    expect(findHookWithoutNewMeaning(lint(ratios), build(withCallback("c")), v16)).toBe("hook");
  });

  it("flags the hook when nothing calls back to it, or the callback points elsewhere", () => {
    expect(findHookWithoutNewMeaning(lint(ratios), build(scene("c")), v16)).toBe("hook");
    expect(findHookWithoutNewMeaning(lint(ratios), build(withCallback("c", "x", "a")), v16)).toBe("hook");
  });

  it("is not measured without a moved hook or a lint", () => {
    const unmoved = { hook: 0.05, a: 0.1, b: 0.5, c: 0.9 };
    expect(findHookWithoutNewMeaning(lint(unmoved), build(scene("c")), v16)).toBeNull();
    expect(findHookWithoutNewMeaning(null, build(scene("c")), v16)).toBeNull();
  });

  it("is not shown on drafts from before v16 (no hookCallback in the stored check)", () => {
    const { hookCallback: _omit, ...v15 } = v16;
    expect(findHookWithoutNewMeaning(lint(ratios), build(scene("c")), v15)).toBeNull();
    expect(findHookWithoutNewMeaning(lint(ratios), build(scene("c")), null)).toBeNull();
    expect(findHookWithoutNewMeaning(lint(ratios), build(scene("c")), undefined)).toBeNull();
  });
});

describe("findOutOfPartScenes (#951)", () => {
  const scenes = [{ sceneUid: "a" }, { sceneUid: "b" }] as AdaptedScene[];
  const partLint = (extra: object): AdaptationOrderLint =>
    ({ scenes: [{ sceneUid: "a", sourceStartRatio: 0.1 }, { sceneUid: "b", sourceStartRatio: null, ...extra }], displacedSceneUids: [], inversions: 0, backwardJumps: [] });

  it("maps a scene found in another part to that part's index", () => {
    expect(findOutOfPartScenes(partLint({ outOfPart: { partIndex: 2, sourceStartRatio: 0.4 } }), scenes).get("b")).toBe(2);
  });
  it("flags nothing for an in-part, unlocated or missing lint", () => {
    expect(findOutOfPartScenes(partLint({}), scenes).size).toBe(0);
    expect(findOutOfPartScenes(null, scenes).size).toBe(0);
  });
  it("ignores a scene that is no longer in the list", () => {
    expect(findOutOfPartScenes(partLint({ outOfPart: { partIndex: 1, sourceStartRatio: 0.4 } }), [scenes[0]]).size).toBe(0);
  });
});
