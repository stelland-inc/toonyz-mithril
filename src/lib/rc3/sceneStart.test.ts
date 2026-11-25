import { describe, expect, it } from "vitest";
import { translate } from "@/lib/i18n";
import { SCENE_START, sceneStartMode, type SceneStartMode } from "./sceneStart";

const stamped = (release: unknown) =>
  ({ graph: { stamp: { stateModel: "v2", reader: { release } } } }) as unknown as Parameters<typeof sceneStartMode>[0];

const MODES: SceneStartMode[] = ["none", "positions", "all", "episode_none", "episode_positions"];

describe("RC4 U-E4-8: how a scene starts", () => {
  it("reads each of the five modes from the stamp", () => {
    for (const mode of MODES) expect(sceneStartMode(stamped(mode))).toBe(mode);
  });

  it("shows nothing for a v1 scene, a missing stamp, an unknown or malformed mode", () => {
    expect(sceneStartMode({ graph: null })).toBeNull();
    expect(sceneStartMode(undefined)).toBeNull();
    expect(sceneStartMode({ graph: {} } as unknown as Parameters<typeof sceneStartMode>[0])).toBeNull();
    expect(sceneStartMode(stamped("later"))).toBeNull();
    expect(sceneStartMode(stamped(7))).toBeNull();
    expect(sceneStartMode(stamped("toString"))).toBeNull(); // never an inherited property name
  });

  it("has a plain title and line in Korean and English for every mode", () => {
    for (const mode of MODES) {
      for (const key of [SCENE_START[mode].title, SCENE_START[mode].line]) {
        for (const lang of ["ko", "en"] as const) {
          const text = translate(key, lang);
          expect(text, `${key} ${lang}`).toBeTruthy();
          expect(text, `${key} ${lang}`).not.toBe(key);
          expect(text).not.toMatch(/release|positions|episode_/); // no engine words
        }
      }
    }
    expect(translate(SCENE_START.positions.title, "en")).not.toBe(translate(SCENE_START.none.title, "en"));
  });
});
