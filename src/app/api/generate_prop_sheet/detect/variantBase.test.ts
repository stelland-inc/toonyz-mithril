import { describe, expect, it } from "vitest";
import { ensureFamilyHasBase, VariantFlaggedCharacter } from "./variantBase";

function char(name: string, isVariant: boolean): VariantFlaggedCharacter {
  return { name, isVariant };
}

describe("ensureFamilyHasBase", () => {
  it("picks the _PRESENT-suffixed member as base when a family is all-variant", () => {
    const result = ensureFamilyHasBase([
      char("C_ELISA_PRESENT", true),
      char("C_ELISA_PAST_ADULT", true),
    ]);

    expect(result.find((c) => c.name === "C_ELISA_PRESENT")?.isVariant).toBe(false);
    expect(result.find((c) => c.name === "C_ELISA_PAST_ADULT")?.isVariant).toBe(true);
  });

  it("falls back to the shortest ID when no suffix candidate exists", () => {
    const result = ensureFamilyHasBase([
      char("C_ELISA_PAST_ADULT", true),
      char("C_ELISA_FUTURE_QUEEN", true),
    ]);

    expect(result.find((c) => c.name === "C_ELISA_PAST_ADULT")?.isVariant).toBe(false);
    expect(result.find((c) => c.name === "C_ELISA_FUTURE_QUEEN")?.isVariant).toBe(true);
  });

  it("leaves a family untouched if it already has a base", () => {
    const result = ensureFamilyHasBase([
      char("C_ELISA", false),
      char("C_ELISA_PAST_ADULT", true),
    ]);

    expect(result.find((c) => c.name === "C_ELISA")?.isVariant).toBe(false);
    expect(result.find((c) => c.name === "C_ELISA_PAST_ADULT")?.isVariant).toBe(true);
  });

  it("leaves single-character families untouched, including a genuinely lone variant", () => {
    const result = ensureFamilyHasBase([
      char("C_ELISA", false),
      char("C_MARCUS", true),
    ]);

    expect(result.find((c) => c.name === "C_ELISA")?.isVariant).toBe(false);
    expect(result.find((c) => c.name === "C_MARCUS")?.isVariant).toBe(true);
  });

  it("does not merge unrelated characters sharing only a single leading segment", () => {
    const result = ensureFamilyHasBase([
      char("C_ELISA", true),
      char("C_MARCUS", true),
    ]);

    expect(result.find((c) => c.name === "C_ELISA")?.isVariant).toBe(true);
    expect(result.find((c) => c.name === "C_MARCUS")?.isVariant).toBe(true);
  });

  // 57 of 92 projects with character props predate the IdConverter's "C_" rule
  // and carry bare names. Grouping has to hold under both conventions.
  it("groups an unprefixed family the same as a prefixed one", () => {
    const result = ensureFamilyHasBase([
      char("ELISA_PRESENT", true),
      char("ELISA_PAST_ADULT", true),
    ]);

    expect(result.find((c) => c.name === "ELISA_PRESENT")?.isVariant).toBe(false);
    expect(result.find((c) => c.name === "ELISA_PAST_ADULT")?.isVariant).toBe(true);
  });

  it("leaves an unprefixed family alone when its bare-name base is present", () => {
    const result = ensureFamilyHasBase([
      char("ELISA", false),
      char("ELISA_LOST_MANA", true),
      char("ELISA_REGRESSOR", true),
    ]);

    expect(result.filter((c) => !c.isVariant).map((c) => c.name)).toEqual(["ELISA"]);
  });

  it("treats a prefixed and an unprefixed member as one family", () => {
    const result = ensureFamilyHasBase([
      char("C_ELISA_PRESENT", true),
      char("ELISA_PAST_ADULT", true),
    ]);

    expect(result.find((c) => c.name === "C_ELISA_PRESENT")?.isVariant).toBe(false);
    expect(result.find((c) => c.name === "ELISA_PAST_ADULT")?.isVariant).toBe(true);
  });

  it("does not merge unrelated unprefixed characters", () => {
    const result = ensureFamilyHasBase([
      char("ELISA", true),
      char("MARCUS", true),
    ]);

    expect(result.every((c) => c.isVariant)).toBe(true);
  });

  it("handles a three-member all-variant family", () => {
    const result = ensureFamilyHasBase([
      char("C_ELISA_PAST_CHILD", true),
      char("C_ELISA_PRESENT", true),
      char("C_ELISA_FUTURE_QUEEN", true),
    ]);

    const bases = result.filter((c) => !c.isVariant);
    expect(bases).toHaveLength(1);
    expect(bases[0].name).toBe("C_ELISA_PRESENT");
  });
});
