import { describe, expect, it } from "vitest";
import { resolveIdentityAnchor } from "./PropListView";
import type { Prop } from "./types";

function makeProp(overrides: Partial<Prop> & { id: string; name: string }): Prop {
  return {
    category: "character",
    description: "",
    descriptionKo: "",
    appearingClips: [],
    contextPrompts: [],
    designSheetPrompt: "",
    isGenerating: false,
    ...overrides,
  } as Prop;
}

describe("resolveIdentityAnchor", () => {
  it("returns undefined for a base character (never anchors itself)", () => {
    const base = makeProp({ id: "b1", name: "C_ELISA", isVariant: false });
    expect(resolveIdentityAnchor(base, [base], "https://series/sheet.png")).toBeUndefined();
  });

  it("prefers the local base character sheet over the series fallback", () => {
    const base = makeProp({
      id: "b1",
      name: "C_ELISA",
      isVariant: false,
      designSheetImageUrl: "https://local/base.png",
    });
    const variant = makeProp({
      id: "v1",
      name: "C_ELISA_CRUEL_ADULT",
      isVariant: true,
      masterCharacterId: "master-c001",
    });

    const result = resolveIdentityAnchor(variant, [base, variant], "https://series/sheet.png");
    expect(result).toBe("https://local/base.png");
  });

  it("falls back to the series sheet when no local base is present", () => {
    const variant = makeProp({
      id: "v1",
      name: "C_ELISA_CRUEL_ADULT",
      isVariant: true,
      masterCharacterId: "master-c001",
    });

    const result = resolveIdentityAnchor(variant, [variant], "https://series/sheet.png");
    expect(result).toBe("https://series/sheet.png");
  });

  it("returns undefined when neither a local base nor a series sheet exists", () => {
    const variant = makeProp({
      id: "v1",
      name: "C_ELISA_CRUEL_ADULT",
      isVariant: true,
    });

    expect(resolveIdentityAnchor(variant, [variant], undefined)).toBeUndefined();
  });

  it("ignores a local base character that has no design sheet yet", () => {
    const base = makeProp({ id: "b1", name: "C_ELISA", isVariant: false });
    const variant = makeProp({
      id: "v1",
      name: "C_ELISA_CRUEL_ADULT",
      isVariant: true,
      masterCharacterId: "master-c001",
    });

    const result = resolveIdentityAnchor(variant, [base, variant], "https://series/sheet.png");
    expect(result).toBe("https://series/sheet.png");
  });
});
