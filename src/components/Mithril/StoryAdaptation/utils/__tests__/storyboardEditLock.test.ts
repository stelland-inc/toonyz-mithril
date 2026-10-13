import { describe, expect, it } from "vitest";
import { editLockKey, isVideoField } from "../storyboardEditLock";

describe("isVideoField", () => {
  it("covers every field direction analysis rewrites, plus sora/veo", () => {
    for (const f of ["videoPrompt", "videoPromptA", "videoPromptB", "videoPromptC", "videoPromptD", "soraVideoPrompt", "veoVideoPrompt"] as const) {
      expect(isVideoField(f)).toBe(true);
    }
  });

  it("excludes image and background fields", () => {
    for (const f of ["imagePromptA", "imagePromptD", "backgroundId", "backgroundPrompt"] as const) {
      expect(isVideoField(f)).toBe(false);
    }
  });
});

describe("editLockKey", () => {
  it("is null when nothing is running", () => {
    expect(editLockKey("videoPromptA", false, false)).toBeNull();
  });

  it("locks every field while the storyboard generates", () => {
    expect(editLockKey("imagePromptA", true, false)).toBe("sbv_edit_locked_generating");
    expect(editLockKey("videoPromptA", true, true)).toBe("sbv_edit_locked_generating");
  });

  it("locks only video fields while direction analysis runs", () => {
    expect(editLockKey("videoPromptA", false, true)).toBe("sbv_edit_locked_da");
    expect(editLockKey("imagePromptA", false, true)).toBeNull();
    expect(editLockKey("backgroundPrompt", false, true)).toBeNull();
  });
});
