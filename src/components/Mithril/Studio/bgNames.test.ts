import { describe, expect, it } from "vitest";
import { dedupeBgNames, shortenFallbackName } from "./bgNames";

describe("dedupeBgNames", () => {
  it("keeps unique names unchanged", () => {
    expect(dedupeBgNames(["옥상", "복도", "교실"])).toEqual(["옥상", "복도", "교실"]);
  });

  it("numbers later duplicates and keeps the first as is", () => {
    expect(dedupeBgNames(["복도", "복도", "교실", "복도"])).toEqual(["복도", "복도 2", "교실", "복도 3"]);
  });

  it("treats names case-insensitively", () => {
    expect(dedupeBgNames(["Rooftop", "rooftop"])).toEqual(["Rooftop", "rooftop 2"]);
  });
});

describe("shortenFallbackName", () => {
  it("leaves short names alone", () => {
    expect(shortenFallbackName("옥상 야경")).toBe("옥상 야경");
  });

  it("truncates long names with an ellipsis", () => {
    const out = shortenFallbackName("Wide establishing shot of a quiet school corridor at dusk");
    expect(out.length).toBeLessThanOrEqual(13);
    expect(out.endsWith("…")).toBe(true);
  });
});
