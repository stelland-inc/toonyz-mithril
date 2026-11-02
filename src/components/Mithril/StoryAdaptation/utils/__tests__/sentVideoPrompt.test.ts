import { describe, it, expect } from "vitest";
import type { ClipDocument, DirectionAnalysis, SceneDocument, VideoPromptSource } from "../../../services/firestore/types";
import type { WebnovelTrailerClipDocument } from "../../../services/firestore/webnovelTrailer";
import { resolveSentVideoPrompts, sentSourceLabel } from "../sentVideoPrompt";

const da = (tag: string): DirectionAnalysis => ({
  videoPrompts: { format: "beat", A: `${tag} A`, B: `${tag} B`, C: `${tag} C`, D: `${tag} D` },
  archetypeCategory: "general",
  sceneArchetype: "atmosphere",
  styleMood: "moody",
  dynamicDescriptionA: "",
  dynamicDescriptionB: "",
  dynamicDescriptionC: "",
  dynamicDescriptionD: "",
  staticDescription: "",
  lightingNotes: "",
  negativeConstraints: "",
});

const scene = (sceneIndex: number) => ({ sceneIndex }) as SceneDocument;
const clip = (clipIndex: number, over: Partial<ClipDocument> = {}) =>
  ({ clipIndex, videoPromptA: `stored ${clipIndex} A`, videoPromptB: `stored ${clipIndex} B`, ...over }) as ClipDocument;
const saved = (over: Partial<WebnovelTrailerClipDocument>) =>
  ({ sceneIndex: 0, clipIndex: 0, videoPrompt: "base", ...over }) as WebnovelTrailerClipDocument;

// Storyboard part: scene 0 has clips 0-1, scene 2 has clips 0-1 (scene indices need not be contiguous).
const scenes = [scene(0), scene(2)];
const clips = [
  [clip(0, { directionAnalysis: da("s0c0") }), clip(1, { directionAnalysis: da("s0c1") })],
  [clip(0, { directionAnalysis: da("s2c0") }), clip(1)],
];

describe("sentSourceLabel", () => {
  it.each<[VideoPromptSource["kind"], ReturnType<typeof sentSourceLabel>]>([
    ["direction_analysis", "direction_analysis"],
    ["manual", "trailer_edit"],
    ["csv", "trailer_edit"],
    ["override_unknown", "trailer_edit"],
    ["provider_field", null],
    ["storyboard_fallback", null],
  ])("%s -> %s", (kind, label) => {
    expect(sentSourceLabel(kind)).toBe(label);
  });
});

describe("resolveSentVideoPrompts (#989)", () => {
  it("no trailer clips: Direction Analysis text with the DA source", () => {
    const map = resolveSentVideoPrompts(scenes, clips, [], 0, "seedance");
    const entry = map.get("0_1")!;
    expect(entry.A).toMatchObject({ text: "s0c1 A", source: { kind: "direction_analysis" } });
    expect(entry.D.text).toBe("s0c1 D");
    expect(sentSourceLabel(entry.A.source.kind)).toBe("direction_analysis");
  });

  it("no Direction Analysis: the stored storyboard text, no badge", () => {
    const map = resolveSentVideoPrompts(scenes, clips, [], 0, "seedance");
    const entry = map.get("2_1")!;
    expect(entry.A.text).toBe("stored 1 A");
    expect(entry.A.source.kind).toBe("storyboard_fallback");
    expect(sentSourceLabel(entry.A.source.kind)).toBeNull();
  });

  it("a trailer edit wins over Direction Analysis and gets the trailer badge", () => {
    const trailer = [saved({ sceneTitle: "Clip 1-1", videoPromptB: "edited on trailer", videoPromptOriginB: "manual" })];
    const entry = resolveSentVideoPrompts(scenes, clips, trailer, 0, "seedance").get("0_0")!;
    expect(entry.B).toMatchObject({ text: "edited on trailer", source: { kind: "manual" } });
    expect(sentSourceLabel(entry.B.source.kind)).toBe("trailer_edit");
    // Untouched variants of the same clip still show Direction Analysis.
    expect(entry.A).toMatchObject({ text: "s0c0 A", source: { kind: "direction_analysis" } });
  });

  it("a CSV import shows the trailer badge", () => {
    const trailer = [saved({ sceneTitle: "Clip 1-1", videoPromptA: "from csv", videoPromptOriginA: "csv" })];
    const entry = resolveSentVideoPrompts(scenes, clips, trailer, 0, "seedance").get("0_0")!;
    expect(entry.A.source.kind).toBe("csv");
    expect(sentSourceLabel(entry.A.source.kind)).toBe("trailer_edit");
  });

  it("joins saved clips by sceneTitle, not the flat stored clipIndex", () => {
    // Row 3 of the part is storyboard scene 2 ("3-") clip 1 ("-2"); stored sceneIndex is the pre-#598 0.
    const trailer = [
      saved({ clipIndex: 0, sceneTitle: "Clip 1-1" }),
      saved({ clipIndex: 3, sceneIndex: 0, sceneTitle: "Clip 3-2", videoPromptA: "row 3 edit", videoPromptOriginA: "manual" }),
    ];
    const map = resolveSentVideoPrompts([...scenes, scene(1)], [...clips, [clip(0), clip(1), clip(2), clip(3)]], trailer, 0, "seedance");
    expect(map.get("2_1")!.A.text).toBe("row 3 edit");
    // The flat index must not land the edit on scene 0 clip 3.
    expect(map.get("0_3")).toBeUndefined();
  });

  it("a clip absent from the saved trailer clips gets no entry", () => {
    const trailer = [saved({ sceneTitle: "Clip 1-1" })];
    const map = resolveSentVideoPrompts(scenes, clips, trailer, 0, "seedance");
    expect(map.has("0_0")).toBe(true);
    expect(map.has("0_1")).toBe(false);
    expect(map.has("2_0")).toBe(false);
  });

  it("a failed trailer read gives an empty map", () => {
    expect(resolveSentVideoPrompts(scenes, clips, null, 0, "seedance").size).toBe(0);
  });

  it("a saved clip with no DA and a provider field uses that field for its provider", () => {
    const trailer = [saved({ sceneTitle: "Clip 3-2", soraPrompt: "sora text" })];
    const viaMeta = resolveSentVideoPrompts(scenes, clips, trailer, 0, "sora").get("2_1")!;
    expect(viaMeta.A).toMatchObject({ text: "sora text", source: { kind: "provider_field" } });
    // The frame's own videoApi outranks the trailer-wide provider.
    const viaFrame = resolveSentVideoPrompts(scenes, clips, [{ ...trailer[0], videoApi: "seedance" }], 0, "sora").get("2_1")!;
    expect(viaFrame.A).toMatchObject({ text: "base", source: { kind: "storyboard_fallback" } });
  });
});
