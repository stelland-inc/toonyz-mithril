import { doc, getDoc, setDoc, deleteDoc, onSnapshot, Timestamp, type Unsubscribe } from "firebase/firestore";
import { db } from "@/lib/firestore";
import type { ChapterFile, IdConverterStep, UploadType } from "./types";
import { chapterAnalysisState, LEGACY_CHAPTER_ID } from "../../IdConverter/chapterRows";
import { canonicalJson } from "../../Rc3Script/utils/sourceVersion";

/**
 * A story the user chose but has not applied yet (Story setup → "Apply changes").
 *
 * The applied story keeps its own S3 file (`id-converter/source.txt`) and IdConverter doc; the
 * pending one lives in `id-converter/pending.txt` and this doc, so choosing a new file never
 * changes what the script and later stages are built from until the user applies it.
 * Kept under `settings/`, beside `settings/pipeline`, which the browser already writes.
 */
export interface PendingStoryDocument {
  fileName: string;
  textFileUrl: string;
  charCount: number;
  /** SHA-256 of the text, so applying the same story twice is a no-op. */
  textDigest: string;
  source: "file" | "paste";
  createdAt: Timestamp;
}

const pendingRef = (projectId: string) => doc(db, "projects", projectId, "settings", "storyDraft");

export async function getPendingStory(projectId: string): Promise<PendingStoryDocument | null> {
  const snap = await getDoc(pendingRef(projectId));
  if (!snap.exists()) return null;
  const data = snap.data() as Partial<PendingStoryDocument>;
  return data.textFileUrl && data.fileName ? (data as PendingStoryDocument) : null;
}

export async function savePendingStory(
  projectId: string,
  input: Omit<PendingStoryDocument, "createdAt">,
): Promise<void> {
  await setDoc(pendingRef(projectId), { ...input, createdAt: Timestamp.now() });
}

export async function deletePendingStory(projectId: string): Promise<void> {
  await deleteDoc(pendingRef(projectId));
}

/** What the studio shell needs from `idConverter/data` to decide whether Story setup is done. */
export interface StorySetupStatus {
  hasStory: boolean;
  fileName: string;
  step: IdConverterStep;
  uploadType?: UploadType;
  sourceRevision?: string;
  /**
   * Step 3 M1 H-1: the conversion the applied story's prepared text came from (`idConverter/data.batchJobId`). The Script
   * page sends it with a run as a reference only: the server checks it and takes nothing else from the page.
   */
  batchJobId?: string;
  /** When the current story was applied (ms); absent on docs written before ed789d9d. */
  sourceAppliedAt?: number;
  /** Audit F5: the glossary as canonical JSON (`[]` when there is none), hashed into `storySourceState`. */
  glossaryJson: string;
  /** #1035 D7/D12: a prepared Single Chapter story whose files (or mode) changed since 작품분석 ran. */
  chaptersStale: boolean;
}

/**
 * Live status of the applied story. `onChange(null)` means there is no IdConverter doc.
 * One listener for the whole studio (MithrilContext), so the rail and Next always see the same thing.
 */
export function subscribeStorySetupStatus(
  projectId: string,
  onChange: (status: StorySetupStatus | null) => void,
  onError?: (error: Error) => void,
): Unsubscribe {
  return onSnapshot(
    doc(db, "projects", projectId, "idConverter", "data"),
    (snap) => {
      if (!snap.exists()) {
        onChange(null);
        return;
      }
      const data = snap.data() as {
        fileName?: string;
        textFileUrl?: string | null;
        originalFullText?: string;
        currentStep?: IdConverterStep;
        uploadType?: UploadType | null;
        sourceRevision?: string;
        batchJobId?: unknown;
        sourceAppliedAt?: Timestamp | null;
        convertedTextUrl?: string | null;
        chapters?: ChapterFile[];
        analyzedChapterIds?: string[];
        analyzedUploadType?: UploadType;
        glossary?: unknown;
      };
      const step = data.currentStep ?? "upload";
      onChange({
        // A story exists when there is source text, a prepared text, chapters (the multi-chapter
        // doc shape some projects use), or a preparation already past the upload step.
        hasStory: !!(
          data.textFileUrl ||
          data.originalFullText ||
          data.fileName ||
          data.convertedTextUrl ||
          (Array.isArray(data.chapters) && data.chapters.length > 0) ||
          step !== "upload"
        ),
        fileName: data.fileName ?? "",
        step,
        uploadType: data.uploadType ?? undefined,
        sourceRevision: data.sourceRevision,
        batchJobId: typeof data.batchJobId === "string" && data.batchJobId ? data.batchJobId : undefined,
        sourceAppliedAt: typeof data.sourceAppliedAt?.toMillis === "function" ? data.sourceAppliedAt.toMillis() : undefined,
        glossaryJson: canonicalJson(data.glossary ?? []),
        chaptersStale:
          step === "completed" &&
          chapterAnalysisState({
            mode: data.uploadType === "chapter" ? "chapter" : "novel",
            hasResult: true,
            currentIds:
              data.uploadType !== "chapter"
                ? []
                : data.chapters
                  ? data.chapters.map((c) => c.id)
                  : data.fileName
                    ? [LEGACY_CHAPTER_ID]
                    : [],
            doc: {
              chapters: data.chapters,
              analyzedChapterIds: data.analyzedChapterIds,
              analyzedUploadType: data.analyzedUploadType,
            },
          }) === "stale",
      });
    },
    (error) => onError?.(error),
  );
}
