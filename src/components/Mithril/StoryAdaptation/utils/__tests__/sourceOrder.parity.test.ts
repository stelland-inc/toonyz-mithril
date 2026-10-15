import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import type { AdaptationOrderLint, AdaptedScene } from "../../../services/firestore/types";
import { callbackSceneUids, findDisplacedSceneUids, hasTimeMarker } from "../sourceOrder";

type FixtureScene = { uid: string; at: number | null; timeFrame?: AdaptedScene["timeFrame"]; timeLabel?: string; callbackTo?: string };
type FixtureCase = { name: string; scenes: FixtureScene[]; displaced: string[]; marked: string[] };

// Same fixture as the backend `test_order_parity_fixture` (#947): both sides must agree.
const { cases } = JSON.parse(
  readFileSync(path.join(process.cwd(), "mithril-backend/tests/fixtures/adaptation_order_parity.json"), "utf-8"),
) as { cases: FixtureCase[] };

describe("order check parity with the backend (#947)", () => {
  it.each(cases.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    const scenes = c.scenes.map(
      (s) =>
        ({
          sceneUid: s.uid,
          timeFrame: s.timeFrame,
          timeLabel: s.timeLabel,
          clips: [{ callback: s.callbackTo ? { targetSceneUid: s.callbackTo } : undefined }],
        }) as AdaptedScene,
    );
    const lint: AdaptationOrderLint = {
      scenes: c.scenes.map((s) => ({ sceneUid: s.uid, sourceStartRatio: s.at === null ? null : s.at / 10 })),
      displacedSceneUids: [],
      inversions: 0,
      backwardJumps: [],
    };
    expect([...findDisplacedSceneUids(lint, scenes)]).toEqual(c.displaced);
    const callbacks = callbackSceneUids(scenes);
    expect(scenes.slice(1).filter((s) => hasTimeMarker(s) || callbacks.has(s.sceneUid!)).map((s) => s.sceneUid)).toEqual(c.marked);
  });
});
