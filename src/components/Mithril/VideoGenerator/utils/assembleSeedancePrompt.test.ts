import { describe, it, expect } from "vitest";
import type { DirectionAnalysis } from "../../services/firestore/types";
import { assembleSeedancePrompt, assembleSeedanceVariantPrompt, hasBeats } from "./assembleSeedancePrompt";

const legacy: DirectionAnalysis = {
  archetypeCategory: "action",
  sceneArchetype: "duel",
  styleMood: "hard teal light",
  narrativeAction: "the swordsman strikes",
  dynamicDescriptionA: "MS handheld, moderate",
  dynamicDescriptionB: "MS handheld, moderate",
  dynamicDescriptionC: "MS handheld, moderate",
  dynamicDescriptionD: "MS handheld, moderate",
  staticDescription: "Moonlit castle courtyard",
  lightingNotes: "Warm lantern key from frame-left, cool blue spill behind.",
  negativeConstraints: "smooth motion",
};

const withBeats: DirectionAnalysis = {
  ...legacy,
  beats: [
    { t: 0, action: "The swordsman plants his back foot and raises the blade." },
    { t: 1, action: "He freezes, eyes on the opponent." },
    { t: 2, action: "He lunges and the blade strikes the guard." },
    { t: 4, action: "The opponent staggers back." },
    { t: 6, action: "Dust settles around the swordsman." },
  ],
  cameraMove: "fixed low angle, 35mm",
  avoid: ["cuts", "camera shake", "flickering light", "effects covering the face"],
};

describe("assembleSeedancePrompt", () => {
  it("leaves clips without beats on the legacy format", () => {
    const [en] = assembleSeedancePrompt(legacy);
    expect(en.prompt.startsWith("Action: the swordsman strikes Camera: ")).toBe(true);
    expect(en.prompt).not.toContain("one continuous shot");
  });

  it("treats an empty beats array as legacy (merged part docs clear stale beats this way)", () => {
    expect(hasBeats({ ...legacy, beats: [] })).toBe(false);
    expect(assembleSeedancePrompt({ ...legacy, beats: [] })[0].prompt).toBe(assembleSeedancePrompt(legacy)[0].prompt);
  });

  it("renders plain ordered beats while timestamps are off", () => {
    const [en, ko] = assembleSeedancePrompt(withBeats);
    expect(en.prompt).toBe(ko.prompt);
    const lines = en.prompt.split("\n");
    expect(lines[0]).toBe("Moonlit castle courtyard, one continuous shot.");
    expect(lines[1]).toBe("The swordsman plants his back foot and raises the blade.");
    expect(en.prompt).not.toMatch(/\[\d+(\.\d+)?s\]/);
    expect(lines.slice(6)).toEqual([
      "Camera: fixed low angle, 35mm",
      "Light: Warm lantern key from frame-left, cool blue spill behind.",
      "Style: hard teal light",
      "Avoid: cuts, camera shake, flickering light, effects covering the face",
    ]);
  });

  it("renders [Ns] stamps when the doc was generated with timestamps on", () => {
    const [en] = assembleSeedancePrompt({ ...withBeats, beatTimestamps: true });
    const stamps = en.prompt.split("\n").slice(1, 6).map((l) => l.split("]")[0]);
    expect(stamps).toEqual(["[0s", "[1s", "[2s", "[4s", "[6s"]);
  });

  it("formats half-second beats", () => {
    const [en] = assembleSeedancePrompt({
      ...withBeats,
      beatTimestamps: true,
      beats: [{ t: 0, action: "a" }, { t: 2.5, action: "b" }],
    });
    expect(en.prompt).toContain("[2.5s] b");
  });

  it("falls back to the always-avoid list (as the backend does) and drops empty Camera / Style lines", () => {
    const [en] = assembleSeedancePrompt({ ...withBeats, cameraMove: "", styleMood: "", avoid: undefined });
    expect(en.prompt).not.toContain("Camera:");
    expect(en.prompt).not.toContain("Style:");
    expect(en.prompt.endsWith("Avoid: cuts, camera shake, flickering light")).toBe(true);
  });

  it("keeps the dialogue Audio line before Avoid", () => {
    const [en] = assembleSeedancePrompt({ ...withBeats, archetypeCategory: "dialogue", audioNotes: "Seol: I told you no." });
    const lines = en.prompt.split("\n");
    expect(lines[lines.length - 2]).toBe("Audio: Seol: I told you no.");
    expect(lines[lines.length - 1].startsWith("Avoid:")).toBe(true);
  });

  it("gives every variant the same beat prompt", () => {
    const [en] = assembleSeedancePrompt(withBeats);
    for (const v of ["A", "B", "C", "D"] as const) {
      expect(assembleSeedanceVariantPrompt(withBeats, v)).toBe(en.prompt);
    }
  });

  it("keeps variant prompts distinct for legacy clips", () => {
    const da = { ...legacy, dynamicDescriptionA: "ECU fixed, micro", dynamicDescriptionB: "LS tracking, large" };
    expect(assembleSeedanceVariantPrompt(da, "A")).toContain("ECU fixed, micro");
    expect(assembleSeedanceVariantPrompt(da, "B")).toContain("LS tracking, large");
  });
});
