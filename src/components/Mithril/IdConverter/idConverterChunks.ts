import type {
  IdConverterEntity,
  IdConverterChunk,
} from "../services/firestore/types";

/**
 * Shared ID-converter chunk/glossary utilities.
 *
 * Extracted from IdConverter.tsx / ProcessingView.tsx so the expert path and the
 * guided ingest path use identical logic. Behavior must remain byte-for-byte
 * identical to the original inline implementations.
 */

export const CHUNK_SIZE = 5000;

/**
 * Split raw text into ~CHUNK_SIZE chunks, breaking on the nearest preceding
 * newline when possible. (Originally ProcessingView.tsx:36-60.)
 */
export const createChunks = (text: string): IdConverterChunk[] => {
  const chunks: IdConverterChunk[] = [];
  let currentIndex = 0;

  while (currentIndex < text.length) {
    let end = Math.min(currentIndex + CHUNK_SIZE, text.length);

    // Try to find the nearest newline to break cleanly
    if (end < text.length) {
      const lastNewLine = text.lastIndexOf("\n", end);
      if (lastNewLine > currentIndex) {
        end = lastNewLine + 1;
      }
    }

    chunks.push({
      originalIndex: chunks.length,
      originalText: text.substring(currentIndex, end),
      translatedText: "",
      status: "pending",
    });
    currentIndex = end;
  }
  return chunks;
};

/**
 * Shape the glossary for the batch-job submission payload.
 * (Originally ProcessingView.tsx:236-244.)
 */
export const glossaryForSubmission = (glossary: IdConverterEntity[]) =>
  glossary.map((entity) => ({
    name: entity.name,
    type: entity.type,
    variants: entity.variants.map((v) => ({
      id: v.id,
      description: v.description,
      tags: v.tags,
    })),
  }));

/**
 * Shape chunks for the batch-job submission payload.
 * (Originally ProcessingView.tsx:247-250.)
 */
export const chunksForSubmission = (chunks: IdConverterChunk[]) =>
  chunks.map((chunk) => ({
    originalIndex: chunk.originalIndex,
    originalText: chunk.originalText,
  }));

/**
 * Join completed chunk translations into the full converted text.
 * (Originally IdConverter.tsx:639-642.)
 */
export const joinConvertedText = (chunks: IdConverterChunk[]): string =>
  chunks
    .filter((chunk) => chunk.status === "completed" && chunk.translatedText)
    .map((chunk) => chunk.translatedText)
    .join("\n\n");

/**
 * Load the full converted text for an idConverter doc (#895).
 *
 * New conversions store the joined text in S3 (`convertedTextUrl`, read through
 * the same-origin proxy). Projects converted before that have inline `chunks`
 * and no URL, so fall back to joining those.
 */
export const loadConvertedText = async (
  doc:
    | {
        convertedTextUrl?: string | null;
        chunks?: IdConverterChunk[] | null;
      }
    | null
    | undefined,
  fetchImpl: typeof fetch = fetch,
): Promise<string> => {
  if (!doc) return "";
  if (doc.convertedTextUrl) {
    const res = await fetchImpl(
      `/api/mithril/s3/proxy?url=${encodeURIComponent(doc.convertedTextUrl)}`,
    );
    if (!res.ok) {
      throw new Error(`Failed to load converted text (${res.status})`);
    }
    return res.text();
  }
  return joinConvertedText(doc.chunks ?? []);
};
