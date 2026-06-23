import { describe, it, expect } from "vitest";
import { assemble, translateForGemini } from "../translate";
import { validate } from "../validate";
import { resolveStyle } from "../resolver";
import { WKW_PRESET } from "../preset";
import { ITMFL_CARD } from "../cards";

describe("directing-style module", () => {
  describe("assemble()", () => {
    it("is deterministic — calling twice returns the identical string", () => {
      const first = assemble(WKW_PRESET, ITMFL_CARD);
      const second = assemble(WKW_PRESET, ITMFL_CARD);
      expect(first).toBe(second);
    });
  });

  describe("translateForGemini()", () => {
    it("converts neg→pos: 'avoid flat unmotivated lighting' becomes positive", () => {
      const result = translateForGemini("avoid flat unmotivated lighting");
      expect(result).toContain("richly motivated practical lighting only");
    });
  });

  describe("validate()", () => {
    it("catches broken preset — at least 3 warnings on a plain prompt", () => {
      const { warnings } = validate("a completely plain image with grey palette");
      expect(warnings.length).toBeGreaterThanOrEqual(3);
    });
  });

  describe("resolveStyle()", () => {
    it("unknown styleId fallback returns warning containing 'Unknown styleId'", () => {
      const result = resolveStyle("nonexistent-id", { projectFormat: "landscape" });
      const hasUnknownWarning = result.warnings.some((w) => w.includes("Unknown styleId"));
      expect(hasUnknownWarning).toBe(true);
    });

    it("wkw-itmfl returns non-empty stylePrompt with length > 100", () => {
      const result = resolveStyle("wkw-itmfl", { projectFormat: "landscape" });
      expect(result.stylePrompt.length).toBeGreaterThan(100);
    });

    it("wkw-itmfl returns exactly 6 movementTokens (M1–M6)", () => {
      const result = resolveStyle("wkw-itmfl", { projectFormat: "landscape" });
      expect(result.movementTokens).toHaveLength(6);
    });

    it("passing a scene object includes 'Subject:' in stylePrompt", () => {
      const result = resolveStyle("wkw-itmfl", {
        projectFormat: "landscape",
        scene: {
          subject: "a woman in a red dress",
          location: "a narrow Hong Kong corridor",
          action: "walking slowly past a doorway",
        },
      });
      expect(result.stylePrompt).toContain("Subject:");
    });
  });
});
