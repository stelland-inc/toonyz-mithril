import { describe, it, expect } from "vitest";
import {
  LEGACY_CHAPTER_ID,
  MAX_CHAPTER_CHARS,
  addFiles,
  addRow,
  canAnalyze,
  chapterAnalysisState,
  fillRow,
  filledChapters,
  legacyChapter,
  removeRow,
  reorderRows,
  rowsFromDoc,
  totalChars,
  type ChapterRow,
} from "./chapterRows";
import type { ChapterFile } from "../services/firestore/types";

const file = (id: string, fileName = `${id}.txt`, charCount = 100): ChapterFile => ({
  id,
  fileName,
  key: `k/${id}`,
  url: `u/${id}`,
  charCount,
});
const row = (rowId: string, f: ChapterFile | null = null): ChapterRow => ({ rowId, file: f });
const counter = () => {
  let n = 0;
  return () => `new${++n}`;
};
const names = (rows: ChapterRow[]) => rows.map((r) => r.file?.fileName ?? null);

describe("rows: add, remove, fill", () => {
  it("adds an empty row at the end", () => {
    expect(addRow([row("a")], "b")).toEqual([row("a"), row("b")]);
  });

  it("removes a row, and never leaves the list empty", () => {
    expect(removeRow([row("a"), row("b")], "a", "n")).toEqual([row("b")]);
    expect(removeRow([row("a", file("f1"))], "a", "n")).toEqual([row("n")]);
    const rows = [row("a")];
    expect(removeRow(rows, "missing", "n")).toBe(rows);
  });

  it("fills one row and replaces its file", () => {
    const rows = fillRow([row("a"), row("b", file("old"))], "b", file("new"));
    expect(rows[1].file?.id).toBe("new");
    expect(rows[0].file).toBeNull();
  });
});

describe("multi-drop (R2)", () => {
  it("orders by natural filename so 2 comes before 10", () => {
    const out = addFiles([row("a")], [file("x", "10.txt"), file("y", "2.txt"), file("z", "1.txt")], counter());
    expect(names(out)).toEqual(["1.txt", "2.txt", "10.txt"]);
  });

  it("fills empty rows first, keeps filled rows in place, then appends", () => {
    const rows = [row("a", file("keep", "keep.txt")), row("b"), row("c")];
    const out = addFiles(rows, [file("p", "b.txt"), file("q", "a.txt"), file("r", "c.txt")], counter());
    expect(names(out)).toEqual(["keep.txt", "a.txt", "b.txt", "c.txt"]);
    expect(out.map((r) => r.rowId)).toEqual(["a", "b", "c", "new1"]);
  });

  it("does not mutate the input rows", () => {
    const rows = [row("a")];
    addFiles(rows, [file("p")], counter());
    expect(rows[0].file).toBeNull();
  });
});

describe("reorder (R3)", () => {
  const rows = [row("a", file("1")), row("b", file("2")), row("c", file("3"))];

  it("applies a permutation", () => {
    const out = reorderRows(rows, [rows[2], rows[0], rows[1]]);
    expect(out.map((r) => r.rowId)).toEqual(["c", "a", "b"]);
  });

  it("ignores a result that is not a permutation of the same rows", () => {
    expect(reorderRows(rows, [rows[0], rows[1]])).toBe(rows);
    expect(reorderRows(rows, [rows[0], rows[1], row("zzz")])).toBe(rows);
    expect(reorderRows(rows, [rows[0], rows[0], rows[1]])).toBe(rows);
  });
});

describe("canAnalyze (R4)", () => {
  it("needs a filled row", () => {
    expect(canAnalyze([row("a")], false)).toMatchObject({ enabled: false, block: "no_files" });
  });

  it("is enabled with one filled row and an empty row beside it", () => {
    expect(canAnalyze([row("a", file("1")), row("b")], false).enabled).toBe(true);
  });

  it("is blocked while a job runs", () => {
    expect(canAnalyze([row("a", file("1"))], true)).toMatchObject({ enabled: false, block: "running" });
  });

  it("allows exactly the cap and blocks one character over", () => {
    const at = [row("a", file("1", "1.txt", MAX_CHAPTER_CHARS))];
    expect(canAnalyze(at, false).enabled).toBe(true);
    const over = [row("a", file("1", "1.txt", MAX_CHAPTER_CHARS)), row("b", file("2", "2.txt", 1))];
    expect(canAnalyze(over, false)).toMatchObject({ enabled: false, block: "too_large", total: MAX_CHAPTER_CHARS + 1 });
  });

  it("sums only filled rows, in row order", () => {
    const rows = [row("a", file("1", "1.txt", 10)), row("b"), row("c", file("3", "3.txt", 5))];
    expect(totalChars(rows)).toBe(15);
    expect(filledChapters(rows).map((f) => f.id)).toEqual(["1", "3"]);
  });
});

describe("legacy row (R9, D11)", () => {
  it("shows an old single-chapter project's file as one row", () => {
    const rows = rowsFromDoc({ fileName: "ch1.txt", textFileUrl: "https://s3/x" }, counter());
    expect(rows).toHaveLength(1);
    expect(rows[0].file).toMatchObject({ id: LEGACY_CHAPTER_ID, fileName: "ch1.txt", url: "https://s3/x" });
  });

  it("prefers stored chapters, in order", () => {
    const chapters = [file("b"), file("a")];
    const rows = rowsFromDoc({ chapters, fileName: "x", textFileUrl: "y" }, counter());
    expect(rows.map((r) => r.file?.id)).toEqual(["b", "a"]);
  });

  it("gives one empty row for no doc or a doc without a file", () => {
    expect(rowsFromDoc(null, counter())).toEqual([row("new1")]);
    expect(rowsFromDoc({ fileName: "", textFileUrl: undefined }, counter())).toEqual([row("new1")]);
    expect(legacyChapter({ fileName: "a", textFileUrl: undefined })).toBeNull();
  });
});

describe("chapterAnalysisState (D7, D12)", () => {
  const base = { mode: "chapter" as const, hasResult: true };

  it("is none without a result", () => {
    expect(chapterAnalysisState({ ...base, hasResult: false, currentIds: ["a"], doc: null })).toBe("none");
  });

  it("is fresh when the ids and order match", () => {
    const doc = { chapters: [file("a"), file("b")], analyzedChapterIds: ["a", "b"], analyzedUploadType: "chapter" as const };
    expect(chapterAnalysisState({ ...base, currentIds: ["a", "b"], doc })).toBe("fresh");
  });

  it("is reorder-only when the same ids come in a new order", () => {
    const doc = { chapters: [file("b"), file("a")], analyzedChapterIds: ["a", "b"] };
    expect(chapterAnalysisState({ ...base, currentIds: ["b", "a"], doc })).toBe("reorder-only");
  });

  it("is stale when a file is added or removed", () => {
    const doc = { analyzedChapterIds: ["a", "b"] };
    expect(chapterAnalysisState({ ...base, currentIds: ["a", "b", "c"], doc })).toBe("stale");
    expect(chapterAnalysisState({ ...base, currentIds: ["a"], doc })).toBe("stale");
  });

  it("is stale when a file is swapped for another with the same count", () => {
    expect(chapterAnalysisState({ ...base, currentIds: ["a", "x"], doc: { analyzedChapterIds: ["a", "b"] } })).toBe("stale");
  });

  it("is stale when analyzed in the other mode, either way", () => {
    const chapterDoc = { analyzedChapterIds: ["a"], analyzedUploadType: "chapter" as const };
    expect(chapterAnalysisState({ mode: "novel", hasResult: true, currentIds: [], doc: chapterDoc })).toBe("stale");
    const novelDoc = { analyzedUploadType: "novel" as const };
    expect(chapterAnalysisState({ ...base, currentIds: ["a"], doc: novelDoc })).toBe("stale");
  });

  it("treats a missing analyzedUploadType as the current mode", () => {
    expect(chapterAnalysisState({ mode: "novel", hasResult: true, currentIds: [], doc: {} })).toBe("fresh");
  });

  it("counts an old chapter project as having analyzed its one legacy file", () => {
    const doc = {}; // no chapters, no analyzedChapterIds
    expect(chapterAnalysisState({ ...base, currentIds: [LEGACY_CHAPTER_ID], doc })).toBe("fresh");
    expect(chapterAnalysisState({ ...base, currentIds: [LEGACY_CHAPTER_ID, "new"], doc })).toBe("stale");
  });

  it("does not credit the legacy file once chapters exist without an analysis", () => {
    const doc = { chapters: [file("a")] };
    expect(chapterAnalysisState({ ...base, currentIds: ["a"], doc })).toBe("stale");
  });
});
