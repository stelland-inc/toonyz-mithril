import {
  deleteStorySplits,
  getChapter,
  getIdConverter,
  getStorySplits,
  saveChapter,
  saveStorySplits,
} from "../services/firestore";
import { chapterAnalysisState } from "../IdConverter/chapterRows";
import { syncChapterOutputs, type ChapterSyncDeps } from "../IdConverter/chapterSync";
import { loadConvertedText } from "../IdConverter/idConverterChunks";

export type ConversionUploadType = "novel" | "chapter";

export interface SyncConversionOutputsInput {
  /** The prepared (converted) story text. Nothing is written when it is empty. */
  convertedText: string;
  fileName: string;
  uploadType: ConversionUploadType;
  destructive: boolean;
  /** Audit RC3-03: a split novel switched to one chapter, confirmed by the user. */
  replaceSplit?: boolean;
}

/**
 * Write the downstream artifacts the converted text feeds: the chapter doc
 * (IdConverter is Stage 1, so it stands in for the old UploadManager) and, for
 * single-chapter uploads, the one-part storySplits that let Stage 2 be skipped.
 *
 * `destructive` separates the two callers:
 * - true  — a live conversion just finished, so splits left over from a
 *           *previous* conversion are cleared for novel uploads.
 * - false — reconcile on load. Never deletes: the user may have run Stage 2 for
 *           real since, and wiping that would lose work. Writes only what is
 *           missing or stale.
 *
 * `destructive` on its own is not licence to delete. This runs on every
 * completion, not only on a re-conversion, so it must also see that the text
 * actually moved — otherwise it destroys splits the user made after the last
 * conversion.
 *
 * Audit N2: shared by Story setup and the studio-wide rebuild (`useConversionOutputsRebuild`). Errors propagate; each
 * caller decides how to report them.
 */
export async function syncConversionOutputs(projectId: string, input: SyncConversionOutputsInput): Promise<void> {
  const { convertedText, uploadType } = input;
  if (!convertedText) return;

  const chapter = await getChapter(projectId);
  const chapterStale =
    !chapter || chapter.content !== convertedText || (chapter.uploadType || "novel") !== uploadType;

  if (chapterStale) {
    await saveChapter(projectId, {
      content: convertedText,
      filename: input.fileName,
      uploadType,
    });
  }

  // Existing splits were cut from the previous chapter content, so
  // `chapterStale` — already computed above — is exactly the signal for
  // whether they still describe the current text.
  const splitsStale = input.destructive && chapterStale;
  const existingSplits = await getStorySplits(projectId);
  const hasSplits = (existingSplits?.parts?.length ?? 0) > 0;

  if (uploadType === "chapter") {
    // Auto-create single-part storySplits so Stage 2 can be skipped. Writing
    // unconditionally would flatten real multi-part splits down to one part.
    // Audit RC3-03: `replaceSplit` (the user switched a split novel to one chapter, and confirmed): the one
    // part must be exactly the chapter text the script reads, or every new script looks outdated at birth.
    const onePartOfThisText = existingSplits?.parts?.length === 1 && existingSplits.parts[0]?.text === convertedText;
    if (!hasSplits || splitsStale || (input.replaceSplit && !onePartOfThisText)) {
      await saveStorySplits(projectId, {
        guidelines: "",
        parts: [{ text: convertedText, cliffhangers: [] }],
      });
    }
  } else if (splitsStale) {
    // Clear splits left over from a previous conversion (novel type)
    await deleteStorySplits(projectId);
  }
}

/**
 * Audit N2: which rebuild the studio runs.
 * - `completed`: the story was just prepared (the step turned `completed` while the studio was open). Same as Story
 *   setup's own completion: the chapter is written when missing or changed, and a novel's split cut from a different
 *   chapter text is removed.
 * - `opened`: the project opened with a prepared story. Same as Story setup's on-load check, but only when a copy is
 *   missing (no chapter, or a one-chapter story without its part). Never deletes.
 */
export type ConversionRebuildMode = "completed" | "opened";

/**
 * Audit N2: rebuild the chapter text (and a one-chapter story's single part) from the prepared story stored on the
 * project, wherever the producer is. Returns whether it wrote. Writes nothing, and removes nothing, when the story is
 * not prepared, when its prepared text cannot be read (no address, a failed read), or when the story changed while
 * the text was being read (`isCurrent` false, or another story applied meanwhile).
 */
export async function rebuildConversionOutputs(
  projectId: string,
  mode: ConversionRebuildMode,
  {
    fetchImpl = fetch,
    isCurrent = () => true,
    savePartDigests,
  }: { fetchImpl?: typeof fetch; isCurrent?: () => boolean; savePartDigests?: ChapterSyncDeps["savePartDigests"] } = {}
): Promise<boolean> {
  const doc = await getIdConverter(projectId);
  if (!doc || doc.currentStep !== "completed") return false;
  const uploadType: ConversionUploadType = doc.uploadType === "chapter" ? "chapter" : "novel";

  if (mode === "opened") {
    const chapter = await getChapter(projectId);
    const partMissing =
      uploadType === "chapter" && ((await getStorySplits(projectId))?.parts?.length ?? 0) === 0;
    if (chapter && !partMissing) return false;
  }

  // One part per chapter file (#1035 D9), as Story setup does. Read here, so the check below covers these texts too.
  const converted = uploadType === "chapter" && doc.chapters?.length ? (doc.convertedChapters ?? []) : [];
  const chapterTexts = new Map<string, string>();
  let convertedText = "";
  try {
    convertedText = await loadConvertedText(doc, fetchImpl);
    await Promise.all(
      converted.map(async ({ url }) => chapterTexts.set(url, await loadConvertedText({ convertedTextUrl: url }, fetchImpl)))
    );
  } catch (err) {
    console.error("[Story setup] Could not read the prepared story text:", err);
    return false;
  }
  if (!convertedText || !isCurrent()) return false;

  // "Apply changes" in the meantime removes the chapter for the new story: never write the previous story's text back.
  const now = await getIdConverter(projectId);
  if (
    !now ||
    now.currentStep !== "completed" ||
    (now.convertedTextUrl ?? null) !== (doc.convertedTextUrl ?? null) ||
    (now.sourceRevision ?? null) !== (doc.sourceRevision ?? null) ||
    !isCurrent()
  ) {
    return false;
  }

  if (converted.length > 0) {
    const chapters = now.chapters ?? [];
    const analysis = chapterAnalysisState({
      mode: "chapter",
      hasResult: true,
      currentIds: chapters.map((c) => c.id),
      doc: now,
    });
    // The files changed since the analysis: the parts would not match them.
    if (analysis === "stale") return false;
    return syncChapterOutputs(
      projectId,
      { chapters, convertedChapters: converted },
      {
        fetchText: async (url) => chapterTexts.get(url) ?? "",
        getChapter,
        saveChapter,
        getStorySplits,
        saveStorySplits,
        savePartDigests,
      }
    );
  }

  await syncConversionOutputs(projectId, {
    convertedText,
    fileName: doc.fileName ?? "",
    uploadType,
    destructive: mode === "completed",
  });
  return true;
}
