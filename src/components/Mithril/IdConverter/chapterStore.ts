/** A Single Chapter project's files (#1035): storing one, and changing the list from outside Story setup (#1209). */
import { nanoid } from "nanoid";
import { getIdConverterChapterKey } from "../services/s3/types";
import { getIdConverter, updateIdConverter } from "../services/firestore/idConverter";
import type { ChapterFile, UpdateIdConverterInput } from "../services/firestore/types";

export async function putChapterText(projectId: string, fileName: string, text: string): Promise<ChapterFile> {
  const id = nanoid();
  const res = await fetch("/api/mithril/s3/text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ projectId, text, textType: "id-converter-chapter", fileId: id }),
  });
  const data = await res.json();
  if (!res.ok || !data.success) throw new Error(data.error || "Failed to upload text to S3");
  return { id, fileName, key: getIdConverterChapterKey(projectId, id), url: data.url, charCount: text.length };
}

/** Puts `chapter` where `oldId` is, or at the end; null removes `oldId`. Reads the list again first and returns the new one. */
export async function setChapterInList(projectId: string, oldId: string | undefined, chapter: ChapterFile | null) {
  const doc = await getIdConverter(projectId);
  const list = doc?.chapters ?? [];
  const at = list.findIndex((c) => c.id === oldId);
  const added = chapter ? [chapter] : [];
  const chapters = at < 0 ? [...list, ...added] : [...list.slice(0, at), ...added, ...list.slice(at + 1)];
  const update: UpdateIdConverterInput = { chapters, uploadType: "chapter" };
  if (!doc) Object.assign(update, { fileName: "", glossary: [], chunks: [], currentStep: "upload" });
  await updateIdConverter(projectId, update);
  return chapters;
}
