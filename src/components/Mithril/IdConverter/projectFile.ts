/**
 * Story setup's project file (.json): what "Save project" downloads and a producer can load again (#1063).
 */
import type {
  ConvertedChapter,
  ChapterFile,
  IdConverterChunk,
  IdConverterEntity,
  IdConverterStep,
  UploadType,
} from "../services/firestore/types";

export interface ProjectState {
  fileName: string;
  originalFullText: string;
  fileUri?: string;
  glossary: IdConverterEntity[];
  chunks: IdConverterChunk[];
  /** Joined converted text fetched from S3 (#895); empty for legacy inline-chunk docs. */
  convertedText?: string;
  currentStep: IdConverterStep;
  uploadType?: UploadType;
  batchJobId?: string;
  batchRetryCount?: number;
  /** Single Chapter (#1035): the stored files in row order, and what the last analysis used. */
  chapters?: ChapterFile[];
  analyzedChapterIds?: string[];
  analyzedUploadType?: UploadType;
  convertedChapters?: ConvertedChapter[];
}

// Keyed by the type, so a new step cannot be forgotten here.
const STEPS: Record<IdConverterStep, true> = { upload: true, analysis: true, processing: true, completed: true };

/**
 * The project file's contents, or null when the text is not JSON or not a project file. A project file has a name
 * and a story text; the rest may be absent, but not of another kind.
 */
export function parseProjectFile(text: string): ProjectState | null {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  const file = value as Record<string, unknown>;
  const optional = (key: string, ok: (v: unknown) => boolean) => file[key] === undefined || file[key] === null || ok(file[key]);
  const isString = (v: unknown) => typeof v === "string";

  if (typeof file.fileName !== "string") return null;
  if (typeof file.originalFullText !== "string" || !file.originalFullText.trim()) return null;
  if (!optional("glossary", Array.isArray) || !optional("chunks", Array.isArray)) return null;
  if (!optional("fileUri", isString) || !optional("convertedText", isString)) return null;
  if (!optional("currentStep", (v) => typeof v === "string" && Object.hasOwn(STEPS, v))) return null;
  if (!optional("uploadType", (v) => v === "novel" || v === "chapter")) return null;

  return {
    fileName: file.fileName,
    originalFullText: file.originalFullText,
    fileUri: (file.fileUri as string | null) ?? undefined,
    glossary: (file.glossary as IdConverterEntity[] | null) ?? [],
    chunks: (file.chunks as IdConverterChunk[] | null) ?? [],
    convertedText: (file.convertedText as string | null) ?? undefined,
    currentStep: (file.currentStep as IdConverterStep | null) ?? "upload",
    uploadType: (file.uploadType as UploadType | null) ?? undefined,
  };
}
