/**
 * The story parts the stages after IdConverter work on (#1035, D10).
 *
 * One rule in one place. With the Story Splitter in play the parts are its result, held in
 * context. With it skipped (Single Chapter) they are the `storySplits` parts the IdConverter
 * wrote, one per chapter, but only for a project with Single Chapter files (`chapters` /
 * `convertedChapters` on its IdConverter doc). Every other project reads the whole chapter as
 * one part, as before the merge; so does a Single Chapter project that never wrote the parts.
 *
 * No React; only Firestore reads. Never throws: a failed read is logged and gives no parts,
 * the same as the four copies of this code it replaces.
 */

import { getChapter, getStorySplitsDocument } from "../services/firestore";
import { getIdConverter } from "../services/firestore/idConverter";

type SplitterPart = { text: string } | string;

const textOf = (part: SplitterPart): string => (typeof part === "string" ? part : part.text);

export async function loadStoryParts(
  projectId: string | null | undefined,
  stage2Skipped: boolean,
  storySplitterParts?: SplitterPart[] | null,
): Promise<string[]> {
  if (!stage2Skipped) {
    return Array.isArray(storySplitterParts) ? storySplitterParts.map(textOf) : [];
  }
  if (!projectId) return [];

  try {
    // Merge with #1035: the parts are read only for a project made with Single Chapter files. A failed read of the
    // story doc keeps the chapter read below.
    const idDoc = await getIdConverter(projectId).catch((err) => {
      console.error("Failed to read the story setup doc:", err);
      return null;
    });
    if ((idDoc?.chapters?.length ?? 0) > 0 || (idDoc?.convertedChapters?.length ?? 0) > 0) {
      const splits = await getStorySplitsDocument(projectId);
      const parts = (splits?.parts ?? []).map((p) => p?.text).filter((t): t is string => !!t);
      if (parts.length > 0) return parts;
    }

    const chapter = await getChapter(projectId);
    return chapter?.content ? [chapter.content] : [];
  } catch (err) {
    console.error("Failed to load story parts:", err);
    return [];
  }
}
