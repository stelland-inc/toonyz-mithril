import { describe, expect, it } from "vitest";
import { applyClipFieldEdit, applySourceKoEdit, buildSoraVideoPrompt, patchPartClip, planClipWrites } from "./clipPromptPatch";
import type { StoryboardGeneratorState } from "../MithrilContext";

const clip = (n: number) => ({ imagePrompt: `img${n}`, videoPrompt: `vid${n}` }) as never;

function state(activePartIndex: number): StoryboardGeneratorState {
  const part = (n: number) => ({
    scenes: [{ sceneTitle: `s${n}`, clips: [clip(n), clip(n + 10)] }],
    voicePrompts: [],
  });
  return {
    isGenerating: false,
    error: null,
    scenes: part(activePartIndex).scenes,
    voicePrompts: [],
    activePartIndex,
    parts: { 0: part(0), 2: part(2) },
  } as never;
}

describe("buildSoraVideoPrompt", () => {
  it("joins non-empty pieces in order and skips blanks", () => {
    expect(
      buildSoraVideoPrompt({ imagePrompt: "a", videoPrompt: " ", dialogueEn: "d", sfxEn: "", bgmEn: "b" } as never)
    ).toBe("a\nd\nb");
  });
});

describe("applyClipFieldEdit", () => {
  it("recomputes soraVideoPrompt after a prompt edit", () => {
    const next = applyClipFieldEdit({ imagePrompt: "a", videoPrompt: "v" } as never, "videoPrompt", "v2");
    expect(next.soraVideoPrompt).toBe("a\nv2");
  });

  it("keeps the value when soraVideoPrompt itself is edited", () => {
    const next = applyClipFieldEdit({ imagePrompt: "a", videoPrompt: "v" } as never, "soraVideoPrompt", "manual");
    expect(next.soraVideoPrompt).toBe("manual");
  });
});

describe("patchPartClip", () => {
  it("patches parts[partIndex] when activePartIndex points elsewhere", () => {
    const prev = state(0);
    const next = patchPartClip(prev, 2, { scene: 0, clip: 1 }, (c) => ({ ...c, videoPrompt: "edited" }));
    expect(next.parts[2].scenes[0].clips[1].videoPrompt).toBe("edited");
    expect(next.parts[0]).toBe(prev.parts[0]);
    expect(next.scenes).toBe(prev.scenes);
  });

  it("also patches the scenes accessor for the active part", () => {
    const prev = state(2);
    const next = patchPartClip(prev, 2, { scene: 0, clip: 0 }, (c) => ({ ...c, videoPrompt: "edited" }));
    expect(next.scenes[0].clips[0].videoPrompt).toBe("edited");
    expect(next.scenes).toBe(next.parts[2].scenes);
  });

  it("returns prev for a missing position", () => {
    const prev = state(0);
    expect(patchPartClip(prev, 5, { scene: 0, clip: 0 }, (c) => c)).toBe(prev);
    expect(patchPartClip(prev, 0, { scene: 3, clip: 0 }, (c) => c)).toBe(prev);
  });
});

describe("planClipWrites", () => {
  const edited = { imagePrompt: "a", videoPrompt: "v2", soraVideoPrompt: "a\nv2" } as never;

  it("writes the field and the recomputed sora prompt together", () => {
    expect(planClipWrites(2, "videoPrompt", edited).fields).toEqual({ videoPrompt: "v2", soraVideoPrompt: "a\nv2" });
  });

  it("writes only soraVideoPrompt when that is the edited field", () => {
    expect(planClipWrites(2, "soraVideoPrompt", edited).fields).toEqual({ soraVideoPrompt: "a\nv2" });
  });

  it("writes the flat legacy path for part 0 only (#935)", () => {
    expect(planClipWrites(0, "videoPrompt", edited).writeFlat).toBe(true);
    expect(planClipWrites(2, "videoPrompt", edited).writeFlat).toBe(false);
  });
});

describe("applySourceKoEdit", () => {
  it("sets an entry and keeps the others", () => {
    const next = applySourceKoEdit({ promptSourceKo: { videoPromptA: "ko-a" } } as never, "videoPromptB", "ko-b");
    expect(next.promptSourceKo).toEqual({ videoPromptA: "ko-a", videoPromptB: "ko-b" });
  });

  it("clears an entry on null", () => {
    const next = applySourceKoEdit({ promptSourceKo: { videoPromptA: "ko-a" } } as never, "videoPromptA", null);
    expect(next.promptSourceKo).toEqual({});
  });
});
