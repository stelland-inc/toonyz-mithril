"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import {
  getIdConverter,
  saveIdConverter,
  updateIdConverter,
} from "../../services/firestore";
import { saveChapter } from "../../services/firestore/chapter";
import { deleteStorySplits } from "../../services/firestore/storySplitter";
import {
  useIdConverterOrchestrator,
  type IdConverterJobUpdate,
} from "../../IdConverter/hooks/useIdConverterOrchestrator";
import {
  createChunks,
  glossaryForSubmission,
  loadConvertedText,
} from "../../IdConverter/idConverterChunks";
import type { IdConverterChunk } from "../../services/firestore/types";
import { isMockPipelineEnabled, mockDelay } from "../mockPipeline";

/**
 * Default number of story-splitter parts for guided mode = 1 (the WHOLE story
 * as a single part). Guided output is one short piece (trailer 15–30s / short
 * 90–180s), and PR5 adaptation consumes part 0 only — so the entire converted
 * story must flow into part 0 and get compressed to the target duration there.
 * (The expert flow defaults to 8 for episodic per-part videos; that split would
 * drop 7/8 of the story in guided mode, where only part 0 goes downstream.)
 */
const DEFAULT_NUM_PARTS = 1;

export type GuidedIngestPhase =
  | "idle"
  | "uploading"
  | "converting"
  | "splitting"
  | "done"
  | "error";

export interface UseGuidedIngest {
  phase: GuidedIngestPhase;
  error: string | null;
  progress: { completedChunks: number; totalChunks: number } | null;
  run: (
    text: string,
    opts?: { fileName?: string; numParts?: number; uploadType?: "novel" | "chapter" },
  ) => Promise<void>;
  reset: () => void;
}

/** Read the glossary back from Firestore with eventual-consistency retry.
 *  Mirrors IdConverter.tsx reloadData(expectGlossary=true): glossary is NOT on
 *  the job update — only entitiesCount is — so we must poll the document until
 *  `glossary.length > 0 && currentStep === "analysis"`. */
async function readGlossaryWithRetry(projectId: string, retryCount = 0): ReturnType<typeof getIdConverter> {
  const doc = await getIdConverter(projectId);
  if (
    doc &&
    retryCount < 5 &&
    (!doc.glossary || doc.glossary.length === 0 || doc.currentStep !== "analysis")
  ) {
    const delay = Math.min(500 * Math.pow(2, retryCount), 3000);
    await new Promise((resolve) => setTimeout(resolve, delay));
    return readGlossaryWithRetry(projectId, retryCount + 1);
  }
  return doc;
}

/**
 * Drives the guided step-1 ingest sequence in a single click:
 *   upload text → glossary job → batch ID conversion → story split.
 *
 * Headless: it never mounts IdConverter/ProcessingView (which would
 * double-subscribe and render forbidden expert UI). It owns its own
 * id-converter subscription and drives story splitting via useMithril().
 */
export function useGuidedIngest(): UseGuidedIngest {
  const { currentProjectId } = useProject();
  const { customApiKey, storySplitter, startStorySplit, pipelineSettings } = useMithril();

  const [phase, setPhase] = useState<GuidedIngestPhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<{ completedChunks: number; totalChunks: number } | null>(null);

  // Job-tracking refs (gate EVERY job update on jobId === ref.current — the
  // id-converter subscription delivers ALL project jobs incl. stale ones).
  const glossaryJobIdRef = useRef<string | null>(null);
  const batchJobIdRef = useRef<string | null>(null);

  // Standard orchestrator-pattern refs: ignore the initial snapshot's already
  // completed jobs and never forward the same job twice.
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());

  // Run-scoped context captured at run() time.
  const runTextRef = useRef<string>("");
  // The PD's upload type, saved with the chapter and the converter doc so a reload keeps it.
  const uploadTypeRef = useRef<"novel" | "chapter">("novel");
  const fileNameRef = useRef<string>("");
  // Explicit caller value (opts.numParts), if any. When absent the split reads the
  // project's 몇 화 at SPLIT time (see pipelineEpisodeCountRef), not at run() time:
  // pipelineSettings loads asynchronously, and the split happens minutes after run().
  const explicitNumPartsRef = useRef<number | undefined>(undefined);
  const pipelineEpisodeCountRef = useRef<number | undefined>(pipelineSettings?.episodeCount);
  useEffect(() => {
    pipelineEpisodeCountRef.current = pipelineSettings?.episodeCount;
  }, [pipelineSettings?.episodeCount]);
  const resolveNumParts = () =>
    explicitNumPartsRef.current ?? pipelineEpisodeCountRef.current ?? DEFAULT_NUM_PARTS;
  // Guards the story-split watcher so it only reacts to OUR split.
  const splittingRef = useRef(false);

  const resetRefs = useCallback(() => {
    glossaryJobIdRef.current = null;
    batchJobIdRef.current = null;
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    splittingRef.current = false;
  }, []);

  const reset = useCallback(() => {
    resetRefs();
    setPhase("idle");
    setError(null);
    setProgress(null);
  }, [resetRefs]);

  // Reset everything when the project changes.
  useEffect(() => {
    reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // ── Step 5: glossary ready → kick off the batch job ───────────────────────
  const startBatch = useCallback(async () => {
    const projectId = currentProjectId;
    if (!projectId) return;

    try {
      const idDoc = await readGlossaryWithRetry(projectId);
      const glossary = idDoc?.glossary ?? [];
      if (glossary.length === 0) {
        throw new Error("Glossary analysis returned no entities.");
      }

      const chunks = createChunks(runTextRef.current);
      setProgress({ completedChunks: 0, totalChunks: chunks.length });

      const result = await submitBatchJobRef.current({
        glossary: glossaryForSubmission(glossary),
      });
      if (!result.success || !result.jobId) {
        throw new Error(result.error || "Failed to submit batch conversion job.");
      }

      batchJobIdRef.current = result.jobId;
      await updateIdConverter(projectId, { batchJobId: result.jobId });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start ID conversion.");
      setPhase("error");
    }
  }, [currentProjectId]);

  // ── Step 6-9: batch complete → chapter + split ────────────────────────────
  const finishBatch = useCallback(
    async (update: IdConverterJobUpdate) => {
      const projectId = currentProjectId;
      if (!projectId) return;

      try {
        // Read the doc once — used for the chunk fallback and the QA glossary.
        const idDoc = await getIdConverter(projectId);

        // Legacy jobs carry chunk text on the update; new jobs (#895) store the
        // joined text in S3 and expose it via idDoc.convertedTextUrl.
        const legacyChunks: IdConverterChunk[] = (update.chunksData ?? []).map((c) => ({
          originalIndex: c.originalIndex,
          originalText: c.originalText,
          translatedText: c.translatedText ?? "",
          status: "completed",
        }));
        const convertedText = await loadConvertedText({
          convertedTextUrl: legacyChunks.length > 0 ? null : idDoc?.convertedTextUrl,
          chunks: legacyChunks.length > 0 ? legacyChunks : idDoc?.chunks,
        });
        if (!convertedText) {
          throw new Error("ID conversion produced no output.");
        }

        // Internal QA check (§4.1): flag detected glossary IDs that never made
        // it into the converted text. This is a developer/telemetry signal only
        // — guided-mode users have no ID-converter UI to act on it, so it must
        // NOT surface in the UI or block/delay the flow.
        const detectedIds = (idDoc?.glossary ?? []).flatMap((g) =>
          g.variants.map((v) => v.id),
        );
        const assignedIds = new Set(convertedText.match(/[A-Z]+_[A-Z0-9_]+/g) ?? []);
        const missedIds = Array.from(
          new Set(detectedIds.filter((id) => !assignedIds.has(id))),
        );
        if (missedIds.length > 0) {
          // eslint-disable-next-line no-console
          console.warn(
            `[guided-ingest] QA: ${missedIds.length} detected ID(s) not assigned in converted text:`,
            missedIds,
          );
        }

        // Persist chapter (novel branch) + clear stale splits.
        await saveChapter(projectId, {
          content: convertedText,
          filename: fileNameRef.current,
          uploadType: uploadTypeRef.current,
        });
        await deleteStorySplits(projectId);
        await updateIdConverter(projectId, { currentStep: "completed" });

        // Story split.
        setPhase("splitting");
        splittingRef.current = true;
        await startStorySplit(convertedText, "", resolveNumParts());
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to finalize ID conversion.");
        setPhase("error");
      }
    },
    [currentProjectId, startStorySplit],
  );

  // ── Job update handler (gated on refs) ────────────────────────────────────
  const handleJobUpdate = useCallback(
    (update: IdConverterJobUpdate) => {
      // On the very first snapshot: mark pre-existing TERMINAL jobs as already
      // processed (so stale completed jobs never re-fire our chain), but
      // RE-ADOPT any in-flight glossary/batch job left over from a prior session
      // so its eventual completion resumes the chain (standard orchestrator
      // pattern — "re-track in-flight jobs, queue completed ones"). The
      // initialSnapshotRef flip below transitions these adopted jobs to live
      // handling once the first snapshot drains.
      if (initialSnapshotRef.current) {
        const terminal =
          update.status === "completed" ||
          update.status === "failed" ||
          update.status === "cancelled";
        if (terminal) {
          processedJobIdsRef.current.add(update.jobId);
        } else if (update.jobType === "id_converter_glossary") {
          glossaryJobIdRef.current = update.jobId;
          setPhase("converting");
        } else if (update.jobType === "id_converter_batch") {
          batchJobIdRef.current = update.jobId;
          setPhase("converting");
          if (
            update.completedChunks !== undefined &&
            update.totalChunks !== undefined
          ) {
            setProgress({
              completedChunks: update.completedChunks,
              totalChunks: update.totalChunks,
            });
          }
        }
        return;
      }

      if (processedJobIdsRef.current.has(update.jobId)) return;

      if (update.jobType === "id_converter_glossary") {
        if (update.jobId !== glossaryJobIdRef.current) return;

        if (update.status === "completed") {
          processedJobIdsRef.current.add(update.jobId);
          glossaryJobIdRef.current = null;
          void startBatch();
        } else if (update.status === "failed") {
          processedJobIdsRef.current.add(update.jobId);
          glossaryJobIdRef.current = null;
          setError(update.error || "Glossary analysis failed.");
          setPhase("error");
        }
        return;
      }

      if (update.jobType === "id_converter_batch") {
        if (update.jobId !== batchJobIdRef.current) return;

        if (
          update.completedChunks !== undefined &&
          update.totalChunks !== undefined
        ) {
          setProgress({
            completedChunks: update.completedChunks,
            totalChunks: update.totalChunks,
          });
        }

        if (update.status === "completed") {
          processedJobIdsRef.current.add(update.jobId);
          batchJobIdRef.current = null;
          void finishBatch(update);
        } else if (update.status === "failed") {
          processedJobIdsRef.current.add(update.jobId);
          batchJobIdRef.current = null;
          setError(update.error || "ID conversion failed.");
          setPhase("error");
        }
      }
    },
    [startBatch, finishBatch],
  );

  const { submitGlossaryJob, submitBatchJob, cancelJob } = useIdConverterOrchestrator({
    projectId: currentProjectId || "",
    customApiKey,
    onJobUpdate: handleJobUpdate,
    enabled: !!currentProjectId,
  });

  // Keep a ref to submitBatchJob so startBatch (created before the orchestrator)
  // can call the latest version without a dependency cycle.
  const submitBatchJobRef = useRef(submitBatchJob);
  useEffect(() => {
    submitBatchJobRef.current = submitBatchJob;
  }, [submitBatchJob]);

  // Flip initialSnapshotRef off after the first subscription tick.
  useEffect(() => {
    if (!currentProjectId) return;
    const t = setTimeout(() => {
      initialSnapshotRef.current = false;
    }, 0);
    return () => clearTimeout(t);
  }, [currentProjectId]);

  // ── Watch story splitter result ───────────────────────────────────────────
  useEffect(() => {
    if (!splittingRef.current) return;
    if (storySplitter.error) {
      splittingRef.current = false;
      setError(storySplitter.error);
      setPhase("error");
      return;
    }
    if (!storySplitter.isLoading && storySplitter.result) {
      splittingRef.current = false;
      setPhase("done");
    }
  }, [storySplitter.isLoading, storySplitter.result, storySplitter.error]);

  // ── Entry point ───────────────────────────────────────────────────────────
  const run = useCallback(
    async (text: string, opts?: { fileName?: string; numParts?: number; uploadType?: "novel" | "chapter" }) => {
      const projectId = currentProjectId;
      if (!projectId) {
        setError("No project selected.");
        setPhase("error");
        return;
      }
      if (!text.trim()) {
        setError("Please paste some text first.");
        setPhase("error");
        return;
      }

      // Fresh run.
      resetRefs();
      initialSnapshotRef.current = false; // subscription already warmed up
      setError(null);
      setProgress(null);

      runTextRef.current = text;
      fileNameRef.current = opts?.fileName || "Untitled";
      // Explicit caller value wins, then 몇 화 from Stage 1 (IdConverter), then
      // the guided-mode default of 1 (single part, no split call).
      explicitNumPartsRef.current = opts?.numParts;
      uploadTypeRef.current = opts?.uploadType ?? "novel";

      if (isMockPipelineEnabled()) {
        try {
          setPhase("uploading");
          await mockDelay();

          // Skip the real glossary/ID-conversion job entirely — the mocked
          // pipeline has no ID entities to assign, so the original text
          // passes straight through as the "converted" text.
          setPhase("converting");
          await saveIdConverter(projectId, {
            fileName: fileNameRef.current,
            glossary: [],
            chunks: [],
            currentStep: "completed",
            uploadType: uploadTypeRef.current,
          });
          await saveChapter(projectId, {
            content: text,
            filename: fileNameRef.current,
            uploadType: uploadTypeRef.current,
          });
          await deleteStorySplits(projectId);
          await mockDelay();

          // Story split still runs for real — numParts=1 (the guided default)
          // is already a local-only fast path with no backend call.
          setPhase("splitting");
          splittingRef.current = true;
          await startStorySplit(text, "", resolveNumParts());
        } catch (err) {
          setError(err instanceof Error ? err.message : "Failed to start ingest.");
          setPhase("error");
        }
        return;
      }

      try {
        // 0. Cancel any in-flight conversion BEFORE source.txt is overwritten —
        // the worker reads the source once per attempt, so a surviving job
        // would silently convert the new text (#895). Terminal jobs just no-op.
        const previousDoc = await getIdConverter(projectId).catch(() => null);
        const staleJobIds = [previousDoc?.glossaryJobId, previousDoc?.batchJobId].filter(
          (id): id is string => !!id,
        );
        await Promise.all(staleJobIds.map((id) => cancelJob(id)));

        // 1. Upload text to S3 (avoids Firestore 1MB limit).
        setPhase("uploading");
        const s3Response = await fetch("/api/mithril/s3/text", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ projectId, text }),
        });
        const s3Data = await s3Response.json();
        if (!s3Response.ok || !s3Data.success) {
          throw new Error(s3Data.error || "Failed to upload text to S3.");
        }
        const textFileUrl = s3Data.url;

        // 2. Persist initial ID-converter state.
        await saveIdConverter(projectId, {
          fileName: fileNameRef.current,
          textFileUrl,
          glossary: [],
          chunks: [],
          currentStep: "upload",
          uploadType: uploadTypeRef.current,
        });

        // 3. Submit glossary analysis job.
        setPhase("converting");
        const result = await submitGlossaryJob({});
        if (!result.success || !result.jobId) {
          throw new Error(result.error || "Failed to submit glossary job.");
        }
        glossaryJobIdRef.current = result.jobId;
        await updateIdConverter(projectId, { glossaryJobId: result.jobId });
        // Remaining steps are driven by handleJobUpdate.
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to start ingest.");
        setPhase("error");
      }
    },
    [currentProjectId, resetRefs, submitGlossaryJob, cancelJob, startStorySplit],
  );

  return { phase, error, progress, run, reset };
}
