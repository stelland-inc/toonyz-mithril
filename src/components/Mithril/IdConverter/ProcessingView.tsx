"use client";

import { useEffect, useState, useRef, useCallback } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type {
  IdConverterEntity,
  IdConverterChunk,
} from "../services/firestore/types";
import { getIdConverter } from "../services/firestore";
import { JobErrorDetails, type JobErrorDetail } from "./JobErrorDetails";
import {
  useIdConverterOrchestrator,
  IdConverterJobUpdate,
  type ChapterSourceParam,
} from "./hooks/useIdConverterOrchestrator";
import { Button, ProgressBar, Spinner } from "@/ui";
import {
  createChunks,
  glossaryForSubmission,
} from "./idConverterChunks";

/** Diagnostics for a failed conversion. See JobErrorDetails for why it's hidden. */
export type BatchJobError = JobErrorDetail;

/**
 * Instruction from the parent after it checked a tracked batch job that no live
 * subscription will ever report on again (worker died, job doc gone, cancelled).
 * `autoRestart` means retries are left, so recover silently; otherwise show the
 * retry surface carrying whatever detail the status response had.
 */
export interface BatchRecovery {
  autoRestart: boolean;
  error?: BatchJobError;
}

interface ProcessingViewProps {
  projectId: string;
  fileName: string;
  originalText: string;
  glossary: IdConverterEntity[];
  initialChunks: IdConverterChunk[];
  existingBatchJobId?: string | null;
  recovery?: BatchRecovery | null;
  onBatchJobStarted?: (jobId: string) => void;
  onComplete: () => void;
  apiKey?: string;
  /** Single Chapter (#1035): the manual fallback submits these files, not source.txt. */
  chapterSources?: ChapterSourceParam[];
}

/**
 * Runs the ID-converter batch job (entity tagging + chunked conversion) fully
 * behind the scenes — #593 requires this to no longer be a visible feature.
 * Only a generic progress indicator is shown; no entity chips, source/output
 * panes, or manual Start/Stop/Download controls.
 */
export function ProcessingView({
  projectId,
  fileName: _fileName,
  originalText,
  glossary,
  initialChunks,
  existingBatchJobId,
  recovery,
  onBatchJobStarted,
  onComplete,
  apiKey,
  chapterSources,
}: ProcessingViewProps) {
  const { t } = useLanguage();
  const [chunks, setChunks] = useState<IdConverterChunk[]>([]);
  const [isProcessing, setIsProcessing] = useState(false);
  const [batchJobId, setBatchJobId] = useState<string | null>(existingBatchJobId || null);
  const [jobError, setJobError] = useState<BatchJobError | null>(null);

  // Ref to track job ID synchronously (avoids race condition with state)
  const batchJobIdRef = useRef<string | null>(existingBatchJobId || null);
  const initialized = useRef(false);
  const autoStarted = useRef(false);
  const chapterSourcesRef = useRef(chapterSources);
  chapterSourcesRef.current = chapterSources;

  const handleJobUpdate = useCallback((update: IdConverterJobUpdate) => {
    if (update.jobType !== "id_converter_batch") {
      return;
    }

    const currentJobId = batchJobIdRef.current;
    if (!currentJobId || update.jobId !== currentJobId) {
      return;
    }

    if (update.status === "generating") {
      setIsProcessing(true);
      setJobError(null);

      if (update.completedChunks !== undefined && update.totalChunks !== undefined) {
        const jobTotal = update.totalChunks;
        setChunks((prevChunks) => {
          const newChunks = [...prevChunks];
          // Single Chapter: the backend chunks each chapter itself and the browser has no
          // chunk list, so the job's own total sizes the progress bar (#1035).
          if (chapterSourcesRef.current) {
            for (let i = newChunks.length; i < jobTotal; i++) {
              newChunks.push({ originalIndex: i, originalText: "", translatedText: "", status: "pending" });
            }
          }
          // Parallel tagging (#898) completes out of order: prefer the index set,
          // fall back to the first `completedChunks` for sequential jobs.
          const doneIndexes =
            update.completedChunkIndexes ??
            Array.from({ length: update.completedChunks! }, (_, i) => i);
          for (const i of doneIndexes) {
            if (newChunks[i] && newChunks[i].status !== "completed") {
              newChunks[i] = { ...newChunks[i], status: "completed" };
            }
          }
          const currentIdx = update.currentChunkIndex;
          if (
            currentIdx !== undefined &&
            currentIdx < newChunks.length &&
            newChunks[currentIdx].status !== "completed"
          ) {
            newChunks[currentIdx] = { ...newChunks[currentIdx], status: "processing" };
          }
          return newChunks;
        });
      }

      if (update.chunksData) {
        setChunks((prevChunks) => {
          const newChunks = [...prevChunks];
          update.chunksData!.forEach((chunkData, idx) => {
            if (newChunks[idx] && chunkData.translatedText) {
              newChunks[idx] = {
                ...newChunks[idx],
                translatedText: chunkData.translatedText,
                status: "completed",
              };
            }
          });
          return newChunks;
        });
      }
    } else if (update.status === "completed") {
      setIsProcessing(false);
      setJobError(null);

      if (update.chunksData) {
        setChunks((prevChunks) => {
          const newChunks = [...prevChunks];
          update.chunksData!.forEach((chunkData, idx) => {
            if (newChunks[idx]) {
              newChunks[idx] = {
                ...newChunks[idx],
                translatedText: chunkData.translatedText || "",
                status: "completed",
              };
            }
          });
          return newChunks;
        });
      }

      onComplete();
    } else if (update.status === "failed") {
      setIsProcessing(false);
      const detail: BatchJobError = {
        message: update.error,
        code: update.errorCode,
        stage: update.validationStage,
      };
      console.error("[ProcessingView] Batch conversion failed", {
        jobId: update.jobId,
        ...detail,
      });
      setJobError(detail);
    } else if (update.status === "cancelled") {
      setIsProcessing(false);
    }
  }, [onComplete]);

  const { submitBatchJob } = useIdConverterOrchestrator({
    projectId,
    customApiKey: apiKey,
    onJobUpdate: handleJobUpdate,
    enabled: !!projectId,
  });

  // Initialize chunks - only run once or when component remounts
  useEffect(() => {
    if (initialized.current) return;

    if (initialChunks && initialChunks.length > 0) {
      setChunks(initialChunks);
      const hasIncomplete = initialChunks.some(c => c.status === "pending" || c.status === "processing");
      setIsProcessing(hasIncomplete && !!existingBatchJobId);
      initialized.current = true;
    } else if (originalText) {
      const newChunks = createChunks(originalText);
      setChunks(newChunks);
      setIsProcessing(false);
      initialized.current = true;
    }
  }, [originalText, initialChunks, existingBatchJobId]);

  useEffect(() => {
    if (existingBatchJobId) {
      batchJobIdRef.current = existingBatchJobId;
      setBatchJobId(existingBatchJobId);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const startProcessing = useCallback(async () => {
    if (!projectId || chunks.length === 0) return;

    setIsProcessing(true);
    setJobError(null);

    try {
      const result = await submitBatchJob({
        glossary: glossaryForSubmission(glossary),
        chapterSources,
      });

      if (!result.success) {
        throw new Error(result.error || "Failed to submit batch job");
      }

      batchJobIdRef.current = result.jobId || null;
      setBatchJobId(result.jobId || null);

      if (result.jobId && onBatchJobStarted) {
        onBatchJobStarted(result.jobId);
      }
    } catch (error) {
      console.error("Error starting batch processing:", error);
      setJobError({
        code: "submit_failed",
        message: error instanceof Error ? error.message : String(error),
      });
      setIsProcessing(false);
    }
  }, [projectId, chunks, glossary, chapterSources, submitBatchJob, onBatchJobStarted]);

  // Normally the backend auto-chains this job right after glossary analysis
  // completes, so batchJobId is already set. This is only a silent recovery
  // path for the rare case where that auto-chain didn't happen.
  useEffect(() => {
    if (autoStarted.current) return;
    if (batchJobId || isProcessing) return;
    if (chunks.length === 0) return;
    const allPending = chunks.every((c) => c.status === "pending");
    if (!allPending) return;

    autoStarted.current = true;

    (async () => {
      // Re-read before submitting. The worker writes batchJobId to the doc a
      // moment after glossary analysis lands, so a mount landing inside that
      // window sees no job and would submit a duplicate — two jobs converting
      // the same chunks, double credits, interleaved chunk writes. The backend's
      // own idempotency guard reads the same field and can lose the same race.
      try {
        const doc = await getIdConverter(projectId);
        if (doc?.batchJobId) {
          batchJobIdRef.current = doc.batchJobId;
          setBatchJobId(doc.batchJobId);
          setIsProcessing(true);
          return;
        }
      } catch (err) {
        console.warn("[ProcessingView] Pre-submit job check failed:", err);
      }

      startProcessing();
    })();
  }, [projectId, batchJobId, isProcessing, chunks, startProcessing]);

  const retryFailed = useCallback(() => {
    setChunks((prev) =>
      prev.map((chunk) =>
        chunk.status === "error" || chunk.status === "processing"
          ? { ...chunk, status: "pending" }
          : chunk
      )
    );
    setJobError(null);
    startProcessing();
  }, [startProcessing]);

  // Act on the parent's verdict about a job no subscription will report on.
  // Without this the spinner runs forever: the worker died, so no "failed"
  // update is ever delivered and nothing sets jobError.
  const recoveryHandledRef = useRef(false);
  useEffect(() => {
    if (!recovery) return;
    if (recoveryHandledRef.current) return;
    if (chunks.length === 0) return; // wait for chunk init

    recoveryHandledRef.current = true;

    if (recovery.autoRestart) {
      retryFailed();
    } else {
      setIsProcessing(false);
      console.error("[ProcessingView] Batch conversion unrecoverable", {
        projectId,
        jobId: batchJobIdRef.current,
        ...(recovery.error ?? {}),
      });
      setJobError(recovery.error ?? {});
    }
  }, [recovery, chunks.length, retryFailed, projectId]);

  const completedCount = chunks.filter((c) => c.status === "completed").length;
  const totalCount = chunks.length;
  const progressPercent =
    totalCount > 0 ? Math.round((completedCount / totalCount) * 100) : 0;

  return (
    <div className="flex flex-col items-center justify-center gap-4 px-6 py-14 text-center">
      {jobError ? (
        <div className="flex w-full flex-col items-center gap-3">
          <span className="flex size-12 items-center justify-center rounded-2xl bg-status-draft/15 text-status-draft">
            <AlertTriangle className="size-6" aria-hidden />
          </span>
          <p className="text-small text-ink-muted">
            {t("id_converter_processing_error")}
          </p>
          <Button onClick={retryFailed} size="sm">
            <RefreshCw aria-hidden /> {t("id_converter_retry")}
          </Button>
          <JobErrorDetails error={jobError} />
        </div>
      ) : (
        <>
          <span className="flex size-12 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong">
            <Spinner className="size-6" />
          </span>
          <p className="text-small font-medium text-ink">
            {t("id_converter_preparing")}
          </p>
          <ProgressBar
            value={totalCount > 0 ? completedCount / totalCount : undefined}
            label={t("id_converter_preparing")}
            className="w-full max-w-xs"
          />
          {totalCount > 0 && (
            <p className="font-label text-[11px] tabular-nums text-ink-subtle">{progressPercent}%</p>
          )}
        </>
      )}
    </div>
  );
}
