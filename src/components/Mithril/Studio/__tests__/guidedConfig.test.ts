import { describe, expect, it } from "vitest";
import { resolveGuidedDurationSeconds } from "../guidedConfig";
import type { GuidedSettings } from "../../services/firestore/types";

const guided = (durationSeconds: number): GuidedSettings =>
  ({ outputType: "trailer", durationSeconds }) as GuidedSettings;

describe("resolveGuidedDurationSeconds", () => {
  it("reads the quickstart pick when guidedSettings is not written yet", () => {
    expect(resolveGuidedDurationSeconds("30s", undefined)).toBe(30);
    expect(resolveGuidedDurationSeconds("90s", undefined)).toBe(90);
  });

  it("prefers the quickstart pick over useGuidedDesign's invented 15s default", () => {
    expect(resolveGuidedDurationSeconds("90s", guided(15))).toBe(90);
  });

  it("falls back to guidedSettings when no pipeline target is stored", () => {
    expect(resolveGuidedDurationSeconds(undefined, guided(45))).toBe(45);
    expect(resolveGuidedDurationSeconds("garbage", guided(45))).toBe(45);
  });

  it("returns undefined when neither source has a usable value", () => {
    expect(resolveGuidedDurationSeconds(undefined, undefined)).toBeUndefined();
    expect(resolveGuidedDurationSeconds("0s", guided(0))).toBeUndefined();
  });
});
