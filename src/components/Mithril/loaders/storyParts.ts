/**
 * The story parts the stages after IdConverter work on (#1035, D10).
 *
 * One rule in one place. With the Story Splitter in play the parts are its result, held in
 * context. With it skipped (Single Chapter) they are the `storySplits` parts the IdConverter
 * wrote, one per chapter; an old project that never wrote them falls back to the whole
 * chapter as one part.
 *
 * No React; only Firestore reads. Never throws: a failed read is logged and gives no parts,
 * the same as the four copies of this code it replaces.
 */

import { getChapter, getStorySplitsDocument } from "../services/firestore";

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
    const splits = await getStorySplitsDocument(projectId);
    const parts = (splits?.parts ?? []).map((p) => p?.text).filter((t): t is string => !!t);
    if (parts.length > 0) return parts;

    const chapter = await getChapter(projectId);
    return chapter?.content ? [chapter.content] : [];
  } catch (err) {
    console.error("Failed to load story parts:", err);
    return [];
  }
}
