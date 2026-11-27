"use client";

import { useCallback, useRef } from "react";
import type { Dispatch, MutableRefObject, SetStateAction } from "react";
import { deleteStorySplits, markStorySplitJobCancelled, updateStorySplitsJobId } from "../services/firestore";
import type { StorySplitterState } from "../MithrilContext";

/**
 * Cancel a split job and remember that it was cancelled. Best effort: neither failure is shown,
 * and each half still protects the producer if the other fails.
 */
export async function abandonStorySplitJob(
  projectId: string,
  jobId: string,
  options: { clearJobId: boolean } = { clearJobId: true }
): Promise<void> {
  await Promise.all([
    markStorySplitJobCancelled(projectId, jobId, options).catch((error) =>
      console.error("[story-split] Failed to record the cancelled job:", error)
    ),
    // The route reads the job id from the body, not the query string.
    fetch("/api/story-splitter/orchestrator/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jobId }),
    }).catch((error) => console.error("[story-split] Failed to cancel the job:", error)),
  ]);
}

interface UseStorySplitJobControlParams {
  currentProjectId: string | null;
  storySplitterJobIdRef: MutableRefObject<string | null>;
  storySplitterPendingTimeoutRef: MutableRefObject<ReturnType<typeof setTimeout> | null>;
  setStorySplitter: Dispatch<SetStateAction<StorySplitterState>>;
  setStorySplitterJobId: Dispatch<SetStateAction<string | null>>;
}

/** Which split run and job the page is following, and how it lets go of them (#1062). */
export function useStorySplitJobControl({
  currentProjectId,
  storySplitterJobIdRef,
  storySplitterPendingTimeoutRef,
  setStorySplitter,
  setStorySplitterJobId,
}: UseStorySplitJobControlParams) {
  // Bumped on every start, cancel and clear: a submit still in flight sees it was overtaken.
  const runRef = useRef(0);
  const jobProjectRef = useRef<string | null>(null);

  const beginStorySplitRun = useCallback(() => {
    const run = ++runRef.current;
    return () => run !== runRef.current;
  }, []);

  const trackStorySplitJob = useCallback(
    (projectId: string, jobId: string | null) => {
      jobProjectRef.current = projectId;
      storySplitterJobIdRef.current = jobId;
      setStorySplitterJobId(jobId);
    },
    [storySplitterJobIdRef, setStorySplitterJobId]
  );

  /** Stop following the run. Returns the job to cancel, if this project has one running. */
  const releaseStorySplitJob = useCallback((): string | null => {
    runRef.current += 1;
    if (storySplitterPendingTimeoutRef.current) {
      clearTimeout(storySplitterPendingTimeoutRef.current);
      storySplitterPendingTimeoutRef.current = null;
    }
    const jobId = storySplitterJobIdRef.current;
    storySplitterJobIdRef.current = null;
    setStorySplitterJobId(null);
    // Never cancel another project's job.
    return jobProjectRef.current === currentProjectId ? jobId : null;
  }, [currentProjectId, storySplitterJobIdRef, storySplitterPendingTimeoutRef, setStorySplitterJobId]);

  const cancelStorySplit = useCallback(async () => {
    const jobId = releaseStorySplitJob();
    // The screen is released at once; the worker stops at its next check.
    setStorySplitter((prev) => ({ ...prev, isLoading: false, error: null }));
    if (currentProjectId && jobId) await abandonStorySplitJob(currentProjectId, jobId);
  }, [currentProjectId, releaseStorySplitJob, setStorySplitter]);

  /** Drop the split, saved copy included. A job still running would save over it, so it is cancelled. */
  const discardStorySplit = useCallback(async () => {
    const jobId = releaseStorySplitJob();
    setStorySplitter({ isLoading: false, error: null, result: null });
    if (!currentProjectId) return;
    try {
      await deleteStorySplits(currentProjectId);
    } catch (error) {
      console.error("Error deleting story splits from Firestore:", error);
    }
    // After the delete, so the record of the cancelled job survives it. Not awaited: the caller
    // does not wait on the backend to replace the story.
    if (jobId) void abandonStorySplitJob(currentProjectId, jobId);
  }, [currentProjectId, releaseStorySplitJob, setStorySplitter]);

  return { beginStorySplitRun, trackStorySplitJob, cancelStorySplit, discardStorySplit };
}

interface RestoreStorySplitJobParams {
  projectId: string;
  jobId: string;
  storySplitterJobIdRef: MutableRefObject<string | null>;
  trackStorySplitJob: (projectId: string, jobId: string | null) => void;
  setStorySplitter: Dispatch<SetStateAction<StorySplitterState>>;
  setStageResults: Dispatch<SetStateAction<Record<number, unknown>>>;
}

/** On opening a project with a saved job id and no parts: pick the job up, or settle it. */
export async function restoreStorySplitJob({
  projectId,
  jobId,
  storySplitterJobIdRef,
  trackStorySplitJob,
  setStorySplitter,
  setStageResults,
}: RestoreStorySplitJobParams): Promise<void> {
  const settle = (next: (prev: StorySplitterState) => StorySplitterState) => {
    trackStorySplitJob(projectId, null);
    setStorySplitter(next);
  };
  const idle = (prev: StorySplitterState) => ({ ...prev, isLoading: false, error: null });

  trackStorySplitJob(projectId, jobId);
  setStorySplitter((prev) => ({ ...prev, isLoading: true, error: null }));
  try {
    const response = await fetch(`/api/story-splitter/orchestrator/status?jobId=${jobId}`);
    const jobStatus = response.ok ? await response.json() : null;
    // Cancelled, cleared or resolved while we were asking.
    if (storySplitterJobIdRef.current !== jobId) return;

    if (!jobStatus) {
      settle(idle);
    } else if (jobStatus.status === "completed" && jobStatus.parts) {
      settle(() => ({ isLoading: false, error: null, result: { parts: jobStatus.parts } }));
      setStageResults((prev) => ({ ...prev, 2: { parts: jobStatus.parts } }));
    } else if (jobStatus.status === "failed") {
      settle((prev) => ({ ...prev, isLoading: false, error: jobStatus.error || "Story splitting failed" }));
    } else if (jobStatus.status === "cancelled") {
      settle(idle);
      await updateStorySplitsJobId(projectId, null);
    } else if (jobStatus.status === "pending") {
      const createdAt = jobStatus.createdAt ? new Date(jobStatus.createdAt).getTime() : 0;
      if (Date.now() - createdAt > 45_000) {
        settle((prev) => ({
          ...prev,
          isLoading: false,
          error: "A previous job timed out in queue. The backend worker may be unavailable. Please try again.",
        }));
        await abandonStorySplitJob(projectId, jobId);
      }
    }
  } catch (error) {
    console.error("[MithrilContext] Error fetching story splitter job status:", error);
    if (storySplitterJobIdRef.current === jobId) settle(idle);
  }
}
