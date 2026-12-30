/**
 * Audit N2: the chapter text and a one-chapter story's part, rebuilt from the prepared story wherever the producer is.
 * Every service is mocked: nothing reaches Firestore or S3.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const svc = vi.hoisted(() => ({
  getIdConverter: vi.fn(),
  getChapter: vi.fn(),
  saveChapter: vi.fn(),
  getStorySplits: vi.fn(),
  saveStorySplits: vi.fn(),
  deleteStorySplits: vi.fn(),
}));
vi.mock("../services/firestore", () => svc);

import { rebuildConversionOutputs, syncConversionOutputs } from "./conversionOutputs";

const PREPARED = "prepared story text";
const prepared = (overrides: Record<string, unknown> = {}) => ({
  fileName: "ep1",
  glossary: [],
  chunks: [],
  convertedTextUrl: "https://cdn/mithril/p1/id-converter/job-1/converted.txt",
  currentStep: "completed",
  uploadType: "chapter",
  sourceRevision: "rev-2",
  ...overrides,
});
const textResponse = (text: string) => vi.fn().mockResolvedValue(new Response(text, { status: 200 }));

beforeEach(() => {
  Object.values(svc).forEach((fn) => fn.mockReset());
  svc.getIdConverter.mockResolvedValue(prepared());
  svc.getChapter.mockResolvedValue(null);
  svc.getStorySplits.mockResolvedValue(null);
  svc.saveChapter.mockResolvedValue(undefined);
  svc.saveStorySplits.mockResolvedValue(undefined);
  svc.deleteStorySplits.mockResolvedValue(undefined);
});

describe("rebuildConversionOutputs: the story was just prepared", () => {
  it("one chapter: writes the chapter text and its single part from the prepared text", async () => {
    const fetchImpl = textResponse(PREPARED);
    expect(await rebuildConversionOutputs("p1", "completed", { fetchImpl })).toBe(true);
    expect(fetchImpl.mock.calls[0][0]).toContain(encodeURIComponent(prepared().convertedTextUrl));
    expect(svc.saveChapter).toHaveBeenCalledWith("p1", { content: PREPARED, filename: "ep1", uploadType: "chapter" });
    expect(svc.saveStorySplits).toHaveBeenCalledWith("p1", { guidelines: "", parts: [{ text: PREPARED, cliffhangers: [] }] });
  });

  const chaptered = (overrides: Record<string, unknown> = {}) =>
    prepared({
      chapters: [{ id: "a", fileName: "1.txt" }, { id: "b", fileName: "2.txt" }],
      analyzedChapterIds: ["a", "b"],
      convertedChapters: [{ id: "a", key: "a", url: "https://cdn/a" }, { id: "b", key: "b", url: "https://cdn/b" }],
      ...overrides,
    });
  const byUrl = () => vi.fn(async (url: string) => new Response(url.endsWith("a") ? "A" : "B")) as unknown as typeof fetch;

  it("several chapter files: one part per file, with the part digests (#1209)", async () => {
    svc.getIdConverter.mockResolvedValue(chaptered());
    const savePartDigests = vi.fn().mockResolvedValue(undefined);
    expect(await rebuildConversionOutputs("p1", "completed", { fetchImpl: byUrl(), savePartDigests })).toBe(true);
    expect(svc.saveStorySplits).toHaveBeenCalledWith("p1", {
      guidelines: "",
      parts: [{ text: "A", cliffhangers: [] }, { text: "B", cliffhangers: [] }],
    });
    expect(savePartDigests).toHaveBeenCalledWith("p1", [{ id: "a", text: "A" }, { id: "b", text: "B" }]);
  });

  it("several chapter files changed since the analysis: writes nothing", async () => {
    svc.getIdConverter.mockResolvedValue(chaptered({ analyzedChapterIds: ["a"] }));
    expect(await rebuildConversionOutputs("p1", "completed", { fetchImpl: byUrl() })).toBe(false);
    expect(svc.saveStorySplits).not.toHaveBeenCalled();
    expect(svc.saveChapter).not.toHaveBeenCalled();
  });

  it("a novel: writes the chapter text and no part (episodes are made in Story setup)", async () => {
    svc.getIdConverter.mockResolvedValue(prepared({ uploadType: "novel" }));
    expect(await rebuildConversionOutputs("p1", "completed", { fetchImpl: textResponse(PREPARED) })).toBe(true);
    expect(svc.saveChapter).toHaveBeenCalledWith("p1", { content: PREPARED, filename: "ep1", uploadType: "novel" });
    expect(svc.saveStorySplits).not.toHaveBeenCalled();
  });

  it("a novel whose episodes were cut from this same text keeps them", async () => {
    svc.getIdConverter.mockResolvedValue(prepared({ uploadType: "novel" }));
    svc.getChapter.mockResolvedValue({ content: PREPARED, uploadType: "novel" });
    svc.getStorySplits.mockResolvedValue({ parts: [{ text: "A" }, { text: "B" }] });
    await rebuildConversionOutputs("p1", "completed", { fetchImpl: textResponse(PREPARED) });
    expect(svc.saveChapter).not.toHaveBeenCalled();
    expect(svc.deleteStorySplits).not.toHaveBeenCalled();
  });

  it("an old doc with inline chunks only still rebuilds (no address to read)", async () => {
    svc.getIdConverter.mockResolvedValue(
      prepared({ convertedTextUrl: null, chunks: [{ originalIndex: 0, originalText: "x", translatedText: PREPARED, status: "completed" }] })
    );
    const fetchImpl = vi.fn();
    expect(await rebuildConversionOutputs("p1", "completed", { fetchImpl })).toBe(true);
    expect(fetchImpl).not.toHaveBeenCalled();
    expect(svc.saveChapter).toHaveBeenCalledWith("p1", expect.objectContaining({ content: PREPARED }));
  });
});

describe("rebuildConversionOutputs: never writes or removes without the prepared text", () => {
  it.each([
    ["no prepared text stored (a project file loaded before N6)", prepared({ convertedTextUrl: null, chunks: [] }), textResponse(PREPARED)],
    ["the stored text cannot be read", prepared(), vi.fn().mockResolvedValue(new Response("gone", { status: 404 }))],
    ["the read fails", prepared(), vi.fn().mockRejectedValue(new Error("offline"))],
    ["the stored text is empty", prepared(), textResponse("")],
  ])("%s", async (_name, doc, fetchImpl) => {
    svc.getIdConverter.mockResolvedValue(doc);
    svc.getChapter.mockResolvedValue({ content: "the chapter a file load wrote", uploadType: "chapter" });
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(await rebuildConversionOutputs("p1", "completed", { fetchImpl })).toBe(false);
    spy.mockRestore();
    expect(svc.saveChapter).not.toHaveBeenCalled();
    expect(svc.saveStorySplits).not.toHaveBeenCalled();
    expect(svc.deleteStorySplits).not.toHaveBeenCalled();
  });

  it("does nothing while the story is not prepared, or when there is none", async () => {
    svc.getIdConverter.mockResolvedValue(prepared({ currentStep: "processing" }));
    expect(await rebuildConversionOutputs("p1", "completed", { fetchImpl: textResponse(PREPARED) })).toBe(false);
    svc.getIdConverter.mockResolvedValue(null);
    expect(await rebuildConversionOutputs("p1", "completed", { fetchImpl: textResponse(PREPARED) })).toBe(false);
    expect(svc.saveChapter).not.toHaveBeenCalled();
  });

  it("writes nothing when another story was applied while the text was being read", async () => {
    svc.getIdConverter
      .mockResolvedValueOnce(prepared())
      .mockResolvedValueOnce(prepared({ currentStep: "upload", convertedTextUrl: null, sourceRevision: "rev-3" }));
    expect(await rebuildConversionOutputs("p1", "completed", { fetchImpl: textResponse(PREPARED) })).toBe(false);
    expect(svc.saveChapter).not.toHaveBeenCalled();
  });

  it("writes nothing once the studio has moved on (isCurrent false)", async () => {
    expect(
      await rebuildConversionOutputs("p1", "completed", { fetchImpl: textResponse(PREPARED), isCurrent: () => false })
    ).toBe(false);
    expect(svc.saveChapter).not.toHaveBeenCalled();
  });
});

describe("rebuildConversionOutputs: the project opened with the story prepared", () => {
  it("rebuilds only a missing copy, and never deletes", async () => {
    const fetchImpl = textResponse(PREPARED);
    svc.getIdConverter.mockResolvedValue(prepared({ uploadType: "novel" }));
    expect(await rebuildConversionOutputs("p1", "opened", { fetchImpl })).toBe(true);
    expect(svc.saveChapter).toHaveBeenCalledTimes(1);
    expect(svc.deleteStorySplits).not.toHaveBeenCalled();
  });

  it("reads nothing more when the chapter (and a one-chapter story's part) are there", async () => {
    const fetchImpl = textResponse(PREPARED);
    svc.getChapter.mockResolvedValue({ content: "any", uploadType: "chapter" });
    svc.getStorySplits.mockResolvedValue({ parts: [{ text: "any" }] });
    expect(await rebuildConversionOutputs("p1", "opened", { fetchImpl })).toBe(false);
    expect(fetchImpl).not.toHaveBeenCalled();
    expect(svc.saveChapter).not.toHaveBeenCalled();
  });

  it("a one-chapter story with its chapter but no part gets the part", async () => {
    svc.getChapter.mockResolvedValue({ content: PREPARED, uploadType: "chapter" });
    expect(await rebuildConversionOutputs("p1", "opened", { fetchImpl: textResponse(PREPARED) })).toBe(true);
    expect(svc.saveChapter).not.toHaveBeenCalled();
    expect(svc.saveStorySplits).toHaveBeenCalledWith("p1", { guidelines: "", parts: [{ text: PREPARED, cliffhangers: [] }] });
  });
});

describe("syncConversionOutputs (moved from Story setup unchanged)", () => {
  it("a re-conversion with a changed text removes a novel's old episodes", async () => {
    svc.getChapter.mockResolvedValue({ content: "older text", uploadType: "novel" });
    svc.getStorySplits.mockResolvedValue({ parts: [{ text: "older" }] });
    await syncConversionOutputs("p1", { convertedText: PREPARED, fileName: "ep1", uploadType: "novel", destructive: true });
    expect(svc.deleteStorySplits).toHaveBeenCalledWith("p1");
  });

  it("without `destructive` it never removes them", async () => {
    svc.getChapter.mockResolvedValue({ content: "older text", uploadType: "novel" });
    svc.getStorySplits.mockResolvedValue({ parts: [{ text: "older" }] });
    await syncConversionOutputs("p1", { convertedText: PREPARED, fileName: "ep1", uploadType: "novel", destructive: false });
    expect(svc.deleteStorySplits).not.toHaveBeenCalled();
    expect(svc.saveChapter).toHaveBeenCalled();
  });

  it("does nothing with no text", async () => {
    await syncConversionOutputs("p1", { convertedText: "", fileName: "", uploadType: "chapter", destructive: true });
    expect(svc.getChapter).not.toHaveBeenCalled();
  });
});
