import { describe, it, expect, vi } from "vitest";
import { planChapterOutputs, syncChapterOutputs, type ChapterSyncDeps } from "./chapterSync";
import type { ChapterFile, ConvertedChapter } from "../services/firestore/types";

const file = (id: string, fileName = `${id}.txt`): ChapterFile => ({
  id,
  fileName,
  key: `k/${id}`,
  url: `u/${id}`,
  charCount: 10,
});
const conv = (id: string): ConvertedChapter => ({ id, key: `ck/${id}`, url: `cu/${id}` });
const TEXTS: Record<string, string> = { a: "A text", b: "B text", c: "C text" };

function deps(over: Partial<ChapterSyncDeps> = {}) {
  const d = {
    fetchText: vi.fn(async (url: string) => TEXTS[url.replace("cu/", "")]),
    getChapter: vi.fn(async () => null),
    saveChapter: vi.fn(async () => {}),
    getStorySplits: vi.fn(async () => null),
    saveStorySplits: vi.fn(async () => {}),
    ...over,
  };
  return d;
}

describe("planChapterOutputs", () => {
  const order = [file("a"), file("b"), file("c")];

  it("one part per chapter in row order; chapter content is the parts joined", () => {
    const plan = planChapterOutputs({ order, texts: TEXTS, existingParts: [], existingChapter: null });
    expect(plan.parts).toEqual(["A text", "B text", "C text"]);
    expect(plan.content).toBe("A text\n\nB text\n\nC text");
    expect(plan.filename).toBe("a.txt");
    expect(plan.writeSplits).toBe(true);
    expect(plan.writeChapter).toBe(true);
  });

  it("follows the current row order, not the order the chapters were converted in", () => {
    const plan = planChapterOutputs({
      order: [file("c"), file("a"), file("b")],
      texts: TEXTS,
      existingParts: ["A text", "B text", "C text"],
      existingChapter: { content: "A text\n\nB text\n\nC text", uploadType: "chapter" },
    });
    expect(plan.parts).toEqual(["C text", "A text", "B text"]);
    expect(plan.writeSplits).toBe(true);
    expect(plan.writeChapter).toBe(true);
  });

  it("writes nothing when the stored artifacts already match", () => {
    const plan = planChapterOutputs({
      order,
      texts: TEXTS,
      existingParts: ["A text", "B text", "C text"],
      existingChapter: { content: "A text\n\nB text\n\nC text", uploadType: "chapter" },
    });
    expect(plan.writeSplits).toBe(false);
    expect(plan.writeChapter).toBe(false);
  });

  it("rewrites a chapter doc left over from the other upload type", () => {
    const plan = planChapterOutputs({
      order,
      texts: TEXTS,
      existingParts: ["A text", "B text", "C text"],
      existingChapter: { content: "A text\n\nB text\n\nC text", uploadType: "novel" },
    });
    expect(plan.writeChapter).toBe(true);
    expect(plan.writeSplits).toBe(false);
  });

  it("leaves out a chapter that has no converted text instead of shifting the others", () => {
    const plan = planChapterOutputs({
      order,
      texts: { a: "A text", c: "C text" },
      existingParts: [],
      existingChapter: null,
    });
    expect(plan.parts).toEqual(["A text", "C text"]);
  });

  it("plans no write when nothing was converted", () => {
    const plan = planChapterOutputs({ order, texts: {}, existingParts: ["old"], existingChapter: null });
    expect(plan).toMatchObject({ parts: [], writeSplits: false, writeChapter: false });
  });
});

describe("syncChapterOutputs", () => {
  it("writes the parts in chapters order from convertedChapters", async () => {
    const d = deps();
    const wrote = await syncChapterOutputs(
      "p",
      { chapters: [file("b"), file("a"), file("c")], convertedChapters: [conv("a"), conv("b"), conv("c")] },
      d,
    );
    expect(wrote).toBe(true);
    expect(d.saveStorySplits).toHaveBeenCalledWith("p", {
      guidelines: "",
      parts: [
        { text: "B text", cliffhangers: [] },
        { text: "A text", cliffhangers: [] },
        { text: "C text", cliffhangers: [] },
      ],
    });
    expect(d.saveChapter).toHaveBeenCalledWith("p", {
      content: "B text\n\nA text\n\nC text",
      filename: "b.txt",
      uploadType: "chapter",
    });
  });

  it("reorder-only: rewrites the parts from the same converted objects, no job involved", async () => {
    const d = deps({
      getStorySplits: vi.fn(async () => ({
        parts: [
          { text: "A text", cliffhangers: [] },
          { text: "B text", cliffhangers: [] },
        ],
      })) as unknown as ChapterSyncDeps["getStorySplits"],
      getChapter: vi.fn(async () => ({ content: "A text\n\nB text", uploadType: "chapter" as const })),
    });
    await syncChapterOutputs(
      "p",
      { chapters: [file("b"), file("a")], convertedChapters: [conv("a"), conv("b")] },
      d,
    );
    const parts = vi.mocked(d.saveStorySplits).mock.calls[0][1].parts.map((p: { text: string }) => p.text);
    expect(parts).toEqual(["B text", "A text"]);
  });

  it("does not fetch or write for a chapter removed since the analysis", async () => {
    const d = deps();
    await syncChapterOutputs("p", { chapters: [file("a")], convertedChapters: [conv("a"), conv("b")] }, d);
    expect(d.fetchText).toHaveBeenCalledTimes(1);
    expect(vi.mocked(d.saveStorySplits).mock.calls[0][1].parts).toHaveLength(1);
  });

  it("does nothing without converted chapters or chapters (old projects, novel runs)", async () => {
    const d = deps();
    expect(await syncChapterOutputs("p", { chapters: [file("a")] }, d)).toBe(false);
    expect(await syncChapterOutputs("p", { convertedChapters: [conv("a")] }, d)).toBe(false);
    expect(d.fetchText).not.toHaveBeenCalled();
    expect(d.saveStorySplits).not.toHaveBeenCalled();
  });

  it("writes nothing when a fetch fails", async () => {
    const d = deps({ fetchText: vi.fn().mockRejectedValue(new Error("403")) });
    await expect(
      syncChapterOutputs("p", { chapters: [file("a")], convertedChapters: [conv("a")] }, d),
    ).rejects.toThrow("403");
    expect(d.saveChapter).not.toHaveBeenCalled();
    expect(d.saveStorySplits).not.toHaveBeenCalled();
  });
});

describe("part digests of a comic (#1209 D18)", () => {
  const doc = { chapters: [file("b"), file("a")], convertedChapters: [conv("a"), conv("b")] };

  it("are saved also when the parts are already right", async () => {
    const savePartDigests = vi.fn(async () => {});
    const d = deps({
      savePartDigests,
      getChapter: async () => ({ content: "B text\n\nA text", uploadType: "chapter" }),
      getStorySplits: async () => ({ parts: [{ text: "B text", cliffhangers: [] }, { text: "A text", cliffhangers: [] }] }),
    });
    expect(await syncChapterOutputs("p", doc, d)).toBe(false);
    expect(savePartDigests).toHaveBeenCalledWith("p", [{ id: "b", text: "B text" }, { id: "a", text: "A text" }]);
  });

  it("never fail the sync", async () => {
    const d = deps({ savePartDigests: async () => { throw new Error("offline"); } });
    expect(await syncChapterOutputs("p", doc, d)).toBe(true);
  });
});
