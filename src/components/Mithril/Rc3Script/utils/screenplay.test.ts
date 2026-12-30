/* eslint-disable mithril/no-raw-hangul -- synthetic script data, not UI copy */
import { describe, expect, it } from "vitest";
import type { IdConverterEntity } from "../../services/firestore/types";
import { placeNames, sceneSlug, scenesOf } from "./screenplay";

const glossary = [{ name: "역", type: "LOCATION", variants: [{ id: "L_STATION" }] }] as unknown as IdConverterEntity[];

describe("screenplay helpers (#1070)", () => {
  it("reads scenes and lines, tolerating a script without them", () => {
    expect(scenesOf(null)).toEqual([]);
    expect(scenesOf({ scenes: "x" })).toEqual([]);
    const [scene] = scenesOf({ scenes: [null, { scene_id: "S01", estimated_duration_sec: 14.4, beats: [null, { beat_id: "B1", text: "a" }] }] });
    expect(scene.scene_id).toBe("S01");
    expect(scene.estimated_duration_sec).toBe(14.4);
    expect(scene.beats).toEqual([{ beat_id: "B1", kind: "", text: "a", actor_refs: [], source_refs: [], delivery: "" }]);
  });

  it("names a place from the glossary, with the time when there is one", () => {
    const places = placeNames(glossary);
    expect(sceneSlug({ location_ref: "L_STATION", time_context: "비 내리는 밤" }, places)).toBe("역 — 비 내리는 밤");
    expect(sceneSlug({ location_ref: "L_STATION", time_context: "" }, places)).toBe("역");
  });

  it("spells a place the glossary does not name from its ID", () => {
    expect(sceneSlug({ location_ref: "L_OLD_PLATFORM", time_context: "" }, placeNames(null))).toBe("Old Platform");
    expect(sceneSlug({ location_ref: "", time_context: "" }, placeNames(null))).toBe("");
  });
});
