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

// Raised from 5000 -> 20000 (4x): each chunk was firing its own Gemini call
// regardless of episode boundaries, so a ~10-episode/130k-char manuscript was
// making ~26 conversion calls. Gemini's actual output budget (thinking is
// already disabled for this stage) has plenty of headroom for the larger
// per-chunk response — the earlier truncation issue this stage hit was from
// unbounded thinking eating the token budget, not from output length itself.
export const CHUNK_SIZE = 20000;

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
