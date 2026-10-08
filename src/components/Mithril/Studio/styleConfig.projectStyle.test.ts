import { describe, expect, it } from "vitest";
import { GUIDED_STYLES, applyProjectStyle, getProjectStylePrompt, isAutoStyleText, normalizeStylePrompt, pickStageStyle, withProjectStyleLine } from "./styleConfig";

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

describe("an app-written style never outranks the project style", () => {
  const PACK = "Visual style: Original cinematic 2D animation";
  it("treats saved defaults and preset prompts as auto text", () => {
    expect(isAutoStyleText("2D Anime, High Quality, Cinematic Lighting")).toBe(true);
    expect(isAutoStyleText("2020 Japanese Anime Style, Pastel Color")).toBe(true);
    expect(isAutoStyleText(GUIDED_STYLES["pack-original-cinematic-2d"].stylePrompt)).toBe(true);
    expect(isAutoStyleText("my own watercolor look")).toBe(false);
  });
  it("lets the project style beat a stale saved default", () => {
    expect(pickStageStyle("2D Anime, High Quality, Cinematic Lighting", PACK, "2020 Japanese Anime Style, Pastel Color")).toBe(PACK);
  });
  it("still keeps what the director typed", () => {
    expect(pickStageStyle("my own watercolor look", PACK, "2020 Japanese Anime Style, Pastel Color")).toBe("my own watercolor look");
  });
  it("without a project style the saved value stays", () => {
    expect(pickStageStyle("2D Anime, High Quality, Cinematic Lighting", "", "x")).toBe("2D Anime, High Quality, Cinematic Lighting");
  });
});

describe("applyProjectStyle", () => {
  const PACK = "Visual style: Original cinematic 2D animation";
  it("swaps the old style text in a stored prompt", () => {
    expect(applyProjectStyle("Object: a sword., 2D Anime, High Quality, Cinematic Lighting", PACK)).toBe(`Object: a sword., ${PACK}`);
    expect(applyProjectStyle("Name: X | Style: 2020 Japanese Anime Style, Pastel Color", PACK)).toBe(`Name: X | Style: ${PACK}`);
  });
  it("leaves prompts without known style text, and an empty project style, alone", () => {
    expect(applyProjectStyle("a sword on a table", PACK)).toBe("a sword on a table");
    expect(applyProjectStyle("x, 2D Anime, High Quality, Cinematic Lighting", "")).toBe("x, 2D Anime, High Quality, Cinematic Lighting");
  });
});

describe("withProjectStyleLine", () => {
  it("appends the style once", () => {
    expect(withProjectStyleLine("Action: He runs.", "Visual style: X")).toBe("Action: He runs. Visual style: X");
    expect(withProjectStyleLine("Action: He runs. Visual style: X", "Visual style: X")).toBe("Action: He runs. Visual style: X");
    expect(withProjectStyleLine("Action: He runs.", "")).toBe("Action: He runs.");
  });
});
