import { describe, expect, it } from "vitest";
import { GUIDED_STYLES, getProjectStylePrompt, normalizeStylePrompt, pickStageStyle } from "./styleConfig";

describe("normalizeStylePrompt", () => {
  it("strips a leading STYLE: prefix", () => {
    expect(normalizeStylePrompt("STYLE: Korean webtoon")).toBe("Korean webtoon");
    expect(normalizeStylePrompt("  style :  x ")).toBe("x");
  });
  it("leaves other text and handles empty", () => {
    expect(normalizeStylePrompt("2D Anime")).toBe("2D Anime");
    expect(normalizeStylePrompt(undefined)).toBe("");
  });
});

describe("getProjectStylePrompt", () => {
  it("prefers a pack id on project.styleId", () => {
    const p = { styleId: "pack-webtoon-flat-color", guidedSettings: { stylePrompt: "2D Anime, High Quality, Cinematic Lighting" } };
    const out = getProjectStylePrompt(p);
    expect(out).toBe(GUIDED_STYLES["pack-webtoon-flat-color"].stylePrompt.replace(/^STYLE:\s*/i, ""));
    expect(out.startsWith("STYLE")).toBe(false);
  });
  it("falls back to guidedSettings.stylePrompt for non-pack ids", () => {
    expect(getProjectStylePrompt({ styleId: "not-a-guided-id", guidedSettings: { stylePrompt: "X" } })).toBe("X");
    expect(getProjectStylePrompt({ guidedSettings: { stylePrompt: "Y" } })).toBe("Y");
  });
  it("returns empty when unselected", () => {
    expect(getProjectStylePrompt(null)).toBe("");
    expect(getProjectStylePrompt({})).toBe("");
    expect(getProjectStylePrompt({ styleId: "unknown" })).toBe("");
  });
});

describe("pickStageStyle", () => {
  const D = "default style";
  it("keeps a user-saved value", () => {
    expect(pickStageStyle("mine", "pack", D)).toBe("mine");
  });
  it("uses the project style when saved is empty or the old default", () => {
    expect(pickStageStyle("", "pack", D)).toBe("pack");
    expect(pickStageStyle(undefined, "pack", D)).toBe("pack");
    expect(pickStageStyle(D, "pack", D)).toBe("pack");
  });
  it("falls back to saved/default when no project style", () => {
    expect(pickStageStyle(D, "", D)).toBe(D);
    expect(pickStageStyle("", "", D)).toBe(D);
  });
});
