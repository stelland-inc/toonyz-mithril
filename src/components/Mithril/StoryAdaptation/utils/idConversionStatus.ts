import type { IdConverterDocument } from "../../services/firestore/types";

/** Condensed ID-conversion state shown on the Story Adaptation chip (simple mode). */
export interface IdConversionStatus {
  /** none = never run; running = glossary/batch in flight; done = converted text saved. */
  state: "none" | "running" | "done";
  /** 0-100 batch progress, only when running and chunk counts are known. */
  percent: number | null;
  characters: number;
  locations: number;
  items: number;
}

type IdConversionDoc = Pick<IdConverterDocument, "currentStep" | "glossary" | "chunks">;

/**
 * Derive the chip status from the id-converter document.
 *  - no doc / step "upload"        -> none (uploaded but conversion never started)
 *  - step "analysis" | "processing" -> running (percent from completed chunks)
 *  - step "completed"              -> done
 */
export function deriveIdConversionStatus(doc: IdConversionDoc | null | undefined): IdConversionStatus {
  const glossary = doc?.glossary ?? [];
  const counts = {
    characters: glossary.filter((e) => e.type === "CHARACTER").length,
    locations: glossary.filter((e) => e.type === "LOCATION").length,
    items: glossary.filter((e) => e.type === "ITEM").length,
  };
  if (!doc) return { state: "none", percent: null, ...counts };

  if (doc.currentStep === "completed") return { state: "done", percent: null, ...counts };

  if (doc.currentStep === "analysis" || doc.currentStep === "processing") {
    const chunks = doc.chunks ?? [];
    const percent =
      chunks.length > 0
        ? Math.round((chunks.filter((c) => c.status === "completed").length / chunks.length) * 100)
        : null;
    return { state: "running", percent, ...counts };
  }

  return { state: "none", percent: null, ...counts };
}
