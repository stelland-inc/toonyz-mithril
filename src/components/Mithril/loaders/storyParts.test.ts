import { describe, it, expect, vi, beforeEach } from "vitest";

const getStorySplitsDocument = vi.fn();
const getChapter = vi.fn();
const getIdConverter = vi.fn();
vi.mock("../services/firestore", () => ({
  getStorySplitsDocument: (...a: unknown[]) => getStorySplitsDocument(...a),
  getChapter: (...a: unknown[]) => getChapter(...a),
}));
vi.mock("../services/firestore/idConverter", () => ({
  getIdConverter: (...a: unknown[]) => getIdConverter(...a),
}));

const chapterFile = (id: string) => ({ id, fileName: `${id}.txt`, key: `k/${id}`, url: `u/${id}`, charCount: 1 });

import { loadStoryParts } from "./storyParts";

beforeEach(() => {
  getStorySplitsDocument.mockReset();
  getChapter.mockReset();
  // A Single Chapter project (#1035): its story doc lists the chapter files.
  getIdConverter.mockReset().mockResolvedValue({ chapters: [chapterFile("c1"), chapterFile("c2"), chapterFile("c3")] });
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

  it("skipped, a project without Single Chapter files: the chapter is one part, the split is not read", async () => {
    getStorySplitsDocument.mockResolvedValue({ parts: [{ text: "old one-part split" }] });
    getChapter.mockResolvedValue({ content: "whole chapter" });
    for (const doc of [null, { uploadType: "chapter" }, { chapters: [], convertedChapters: null }]) {
      getIdConverter.mockResolvedValue(doc);
      expect(await loadStoryParts("p", true)).toEqual(["whole chapter"]);
    }
    expect(getStorySplitsDocument).not.toHaveBeenCalled();
  });

  it("skipped, a project with chapter outputs only: reads the parts", async () => {
    getIdConverter.mockResolvedValue({ convertedChapters: [{ id: "c1", key: "k", url: "u" }] });
    getStorySplitsDocument.mockResolvedValue({ parts: [{ text: "c1" }] });
    expect(await loadStoryParts("p", true)).toEqual(["c1"]);
  });

  it("skipped, the story doc can't be read: the chapter is one part", async () => {
    getIdConverter.mockRejectedValue(new Error("offline"));
    getChapter.mockResolvedValue({ content: "whole chapter" });
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(await loadStoryParts("p", true)).toEqual(["whole chapter"]);
    expect(getStorySplitsDocument).not.toHaveBeenCalled();
    spy.mockRestore();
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
