/**
 * Writes the downstream artifacts of a Single Chapter conversion (#1035, D9).
 *
 * One story part per chapter, in the order of the stored `chapters` list, taken from the
 * per-chapter objects the batch job wrote (`convertedChapters`) — never cut out of the
 * joined text. `chapter/data.content` is those parts joined, so anything that reads the
 * whole chapter still gets a valid whole-text record.
 *
 * The same function serves a finished conversion and a reorder-only change (no job): both
 * are "make the parts match the current order". It is idempotent and writes nothing when the
 * stored artifacts already match.
 */
import type {
  ChapterDocument,
  ChapterFile,
  ConvertedChapter,
  SaveStorySplitsInput,
  StorySplitsDocument,
  UploadType,
} from "../services/firestore/types";

export interface ChapterOutputPlan {
  /** Part texts in chapter order. Empty when nothing usable was converted. */
  parts: string[];
  /** `parts` joined with a blank line: the value of `chapter/data.content`. */
  content: string;
  /** `chapter/data.filename`: the first chapter's file name. */
  filename: string;
  writeSplits: boolean;
  writeChapter: boolean;
}

const sameList = (a: string[], b: string[]) => a.length === b.length && a.every((v, i) => v === b[i]);

/**
 * Pure: what to write. `order` is the current chapter list; `texts` is keyed by converted
 * chapter id. A chapter with no converted text (added since the analysis, or empty) is left
 * out, so a stale list can never put another chapter's text in its place.
 */
export function planChapterOutputs(args: {
  order: ChapterFile[];
  texts: Record<string, string>;
  existingParts: string[];
  existingChapter: Pick<ChapterDocument, "content" | "uploadType"> | null;
}): ChapterOutputPlan {
  const { order, texts, existingParts, existingChapter } = args;
  const used = order.filter((c) => !!texts[c.id]);
  const parts = used.map((c) => texts[c.id]);
  const content = parts.join("\n\n");
  const filename = order[0]?.fileName ?? "";

  return {
    parts,
    content,
    filename,
    writeSplits: parts.length > 0 && !sameList(parts, existingParts),
    writeChapter:
      parts.length > 0 &&
      (existingChapter?.content !== content || (existingChapter?.uploadType ?? "novel") !== "chapter"),
  };
}

export interface ChapterSyncDeps {
  fetchText: (url: string) => Promise<string>;
  getChapter: (projectId: string) => Promise<Pick<ChapterDocument, "content" | "uploadType"> | null>;
  saveChapter: (
    projectId: string,
    input: { content: string; filename: string; uploadType: UploadType },
  ) => Promise<void>;
  getStorySplits: (projectId: string) => Promise<Pick<StorySplitsDocument, "parts"> | null>;
  saveStorySplits: (projectId: string, input: SaveStorySplitsInput) => Promise<void>;
  /** Comic projects only (#1209 D18). Called even when the parts are already right, so a failed write is made good. */
  savePartDigests?: (projectId: string, files: Array<{ id: string; text: string }>) => Promise<void>;
}

/**
 * Makes `chapter/data` and `storySplits` match the converted chapters in the current order.
 * Returns whether anything was written. Throws on a failed text fetch so the caller can
 * leave the artifacts as they were rather than write a partial set.
 */
export async function syncChapterOutputs(
  projectId: string,
  doc: { chapters?: ChapterFile[]; convertedChapters?: ConvertedChapter[] },
  deps: ChapterSyncDeps,
): Promise<boolean> {
  const converted = doc.convertedChapters ?? [];
  const order = doc.chapters ?? [];
  if (converted.length === 0 || order.length === 0) return false;

  const wanted = converted.filter((c) => order.some((o) => o.id === c.id));
  const fetched = await Promise.all(wanted.map((c) => deps.fetchText(c.url)));
  const texts: Record<string, string> = {};
  wanted.forEach((c, i) => {
    texts[c.id] = fetched[i];
  });

  const [existingChapter, existingSplits] = await Promise.all([
    deps.getChapter(projectId),
    deps.getStorySplits(projectId),
  ]);
  const plan = planChapterOutputs({
    order,
    texts,
    existingParts: (existingSplits?.parts ?? []).map((p) => p.text),
    existingChapter,
  });

  if (plan.writeChapter) {
    await deps.saveChapter(projectId, {
      content: plan.content,
      filename: plan.filename,
      uploadType: "chapter",
    });
  }
  if (plan.writeSplits) {
    await deps.saveStorySplits(projectId, {
      guidelines: "",
      parts: plan.parts.map((text) => ({ text, cliffhangers: [] })),
    });
  }
  // A failed digest only hides the panels of a later run, so it never fails the sync.
  await deps
    .savePartDigests?.(projectId, order.filter((c) => texts[c.id]).map((c) => ({ id: c.id, text: texts[c.id] })))
    .catch((error) => console.error("[chapterSync] could not save the part digests:", error));
  return plan.writeChapter || plan.writeSplits;
}
