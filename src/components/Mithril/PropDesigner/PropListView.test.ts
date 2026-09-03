import { describe, expect, it } from "vitest";
import { resolveIdentityAnchor, resolveOwnVariantSheet } from "./PropListView";
import type { Prop } from "./types";
import type { MasterCharacterDocument } from "../services/firestore/types";

function makeMaster(
  overrides: Partial<MasterCharacterDocument> & { id: string }
): MasterCharacterDocument {
  return { name: "엘리사", ...overrides } as MasterCharacterDocument;
}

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

  // #842 — a forced regeneration of a variant that has its own promoted sheet
  // anchors on that sheet, not on the base character's face.
  it("prefers the variant's own promoted sheet over both the local base and the series sheet", () => {
    const base = makeProp({
      id: "b1",
      name: "C_ELISA",
      isVariant: false,
      designSheetImageUrl: "https://local/base.png",
    });
    const variant = makeProp({
      id: "v1",
      name: "C_ELISA_YOUNG",
      isVariant: true,
      masterCharacterId: "C001",
    });

    const result = resolveIdentityAnchor(
      variant,
      [base, variant],
      "https://series/base-sheet.png",
      "https://series/young.png"
    );
    expect(result).toBe("https://series/young.png");
  });

  it("still returns undefined for a base character even when a variant sheet is passed", () => {
    const base = makeProp({ id: "b1", name: "C_ELISA", isVariant: false });
    expect(
      resolveIdentityAnchor(base, [base], "https://series/base-sheet.png", "https://series/young.png")
    ).toBeUndefined();
  });
});

describe("resolveOwnVariantSheet", () => {
  const master = makeMaster({
    id: "C001",
    identitySheetRef: "https://series/base-sheet.png",
    variantIdentitySheets: {
      C_ELISA_YOUNG: { ref: "https://series/young.png" },
    },
  });

  it("resolves the variant's own promoted sheet by exact canonical token", () => {
    const variant = makeProp({
      id: "v1",
      name: "C_ELISA_YOUNG",
      isVariant: true,
      masterCharacterId: "C001",
    });
    expect(resolveOwnVariantSheet(variant, [master])).toBe("https://series/young.png");
  });

  it("reads the token from a labelled name, ignoring the description after the colon", () => {
    const variant = makeProp({
      id: "v1",
      name: "C_ELISA_YOUNG: 마탑에서 자란 시절의 엘리사",
      isVariant: true,
      masterCharacterId: "C001",
    });
    expect(resolveOwnVariantSheet(variant, [master])).toBe("https://series/young.png");
  });

  // The load-bearing guard: a near-miss must fall through to the base-sheet
  // anchor rather than borrow another variant's face.
  it("returns undefined for a token that is not an exact key (no fuzzy match)", () => {
    const variant = makeProp({
      id: "v1",
      name: "C_ELISA_TEEN",
      isVariant: true,
      masterCharacterId: "C001",
    });
    expect(resolveOwnVariantSheet(variant, [master])).toBeUndefined();
  });

  it("returns undefined for a prefix of a promoted token", () => {
    const variant = makeProp({
      id: "v1",
      name: "C_ELISA",
      isVariant: true,
      masterCharacterId: "C001",
    });
    expect(resolveOwnVariantSheet(variant, [master])).toBeUndefined();
  });

  it("returns undefined when the name yields no derivable canonical token", () => {
    const variant = makeProp({
      id: "v1",
      name: "young elisa",
      isVariant: true,
      masterCharacterId: "C001",
    });
    expect(resolveOwnVariantSheet(variant, [master])).toBeUndefined();
  });

  it("returns undefined for a base character, which never reads the variant map", () => {
    const base = makeProp({
      id: "b1",
      name: "C_ELISA_YOUNG",
      isVariant: false,
      masterCharacterId: "C001",
    });
    expect(resolveOwnVariantSheet(base, [master])).toBeUndefined();
  });

  it("returns undefined when the prop has no master link", () => {
    const variant = makeProp({ id: "v1", name: "C_ELISA_YOUNG", isVariant: true });
    expect(resolveOwnVariantSheet(variant, [master])).toBeUndefined();
  });

  it("returns undefined when the master has no variant sheet map at all", () => {
    const variant = makeProp({
      id: "v1",
      name: "C_ELISA_YOUNG",
      isVariant: true,
      masterCharacterId: "C001",
    });
    const bare = makeMaster({ id: "C001", identitySheetRef: "https://series/base-sheet.png" });
    expect(resolveOwnVariantSheet(variant, [bare])).toBeUndefined();
  });
});
