import { describe, it, expect, vi, beforeEach } from "vitest";

const getStorySplitsDocument = vi.fn();
const getChapter = vi.fn();
vi.mock("../services/firestore", () => ({
  getStorySplitsDocument: (...a: unknown[]) => getStorySplitsDocument(...a),
  getChapter: (...a: unknown[]) => getChapter(...a),
}));

import { loadStoryParts } from "./storyParts";

beforeEach(() => {
  getStorySplitsDocument.mockReset();
  getChapter.mockReset();
});

describe("loadStoryParts", () => {
  it("not skipped: returns the splitter parts and reads nothing", async () => {
    const out = await loadStoryParts("p", false, [{ text: "a" }, "b"]);
    expect(out).toEqual(["a", "b"]);
    expect(getStorySplitsDocument).not.toHaveBeenCalled();
    expect(getChapter).not.toHaveBeenCalled();
    expect(await loadStoryParts("p", false, undefined)).toEqual([]);
  });

  it("skipped: one part per stored chapter, in order", async () => {
    getStorySplitsDocument.mockResolvedValue({ parts: [{ text: "c1" }, { text: "c2" }, { text: "c3" }] });
    expect(await loadStoryParts("p", true, null)).toEqual(["c1", "c2", "c3"]);
    expect(getChapter).not.toHaveBeenCalled();
  });

  it("skipped, old project without parts: the chapter is one part", async () => {
    getStorySplitsDocument.mockResolvedValue(null);
    getChapter.mockResolvedValue({ content: "whole chapter" });
    expect(await loadStoryParts("p", true)).toEqual(["whole chapter"]);

    getStorySplitsDocument.mockResolvedValue({ parts: [] });
    expect(await loadStoryParts("p", true)).toEqual(["whole chapter"]);
  });

  it("skipped, nothing stored: no parts", async () => {
    getStorySplitsDocument.mockResolvedValue(null);
    getChapter.mockResolvedValue(null);
    expect(await loadStoryParts("p", true)).toEqual([]);
    expect(await loadStoryParts(null, true)).toEqual([]);
  });

  it("skipped, read fails: no parts, no throw", async () => {
    getStorySplitsDocument.mockRejectedValue(new Error("boom"));
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(await loadStoryParts("p", true)).toEqual([]);
    spy.mockRestore();
  });
});
