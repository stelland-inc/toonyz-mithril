import { describe, expect, it } from "vitest";
import { parseProjectFile } from "./projectFile";

const saved = {
  fileName: "ep1",
  originalFullText: "story",
  glossary: [],
  chunks: [],
  currentStep: "completed",
  uploadType: "novel",
};
const parse = (value: unknown) => parseProjectFile(JSON.stringify(value));

describe("parseProjectFile", () => {
  it("reads a saved project", () => {
    expect(parse(saved)).toMatchObject(saved);
  });

  it("fills what an older file may not have", () => {
    expect(parse({ fileName: "ep1", originalFullText: "story" })).toMatchObject({
      glossary: [],
      chunks: [],
      currentStep: "upload",
    });
  });

  it("leaves out job and chapter fields, which are not loaded", () => {
    const state = parse({ ...saved, batchJobId: "b1", chapters: [{ id: "c1" }] });
    expect(state).not.toHaveProperty("batchJobId");
    expect(state).not.toHaveProperty("chapters");
  });

  it.each([
    ["text that is not JSON", "{ not json"],
    ["a bare value", "null"],
    ["a list", "[]"],
  ])("rejects %s", (_what, text) => {
    expect(parseProjectFile(text)).toBeNull();
  });

  it.each([
    ["no file name", { fileName: undefined }],
    ["no story text", { originalFullText: undefined }],
    ["an empty story text", { originalFullText: "  " }],
    ["a glossary that is not a list", { glossary: {} }],
    ["chunks that are not a list", { chunks: "x" }],
    ["an unknown step", { currentStep: "toString" }],
    ["an unknown upload type", { uploadType: "comic" }],
    ["a prepared text that is not text", { convertedText: 3 }],
  ])("rejects a file with %s", (_what, change) => {
    expect(parse({ ...saved, ...change })).toBeNull();
  });
});
