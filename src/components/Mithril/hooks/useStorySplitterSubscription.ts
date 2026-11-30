"use client";

import { useEffect } from "react";
import type { Dispatch, MutableRefObject, SetStateAction } from "react";
import {
  subscribeToProjectStorySplitterJobs,
  mapStorySplitterJobToUpdate,
} from "../services/firestore/jobQueue";
import type { JobQueueDocument } from "../services/firestore/jobQueue";
import { getStorySplits, updateStorySplitsJobId } from "../services/firestore";
import type { StorySplitterState } from "../MithrilContext";

interface UseStorySplitterSubscriptionParams {
  currentProjectId: string | null;
  storySplitterJobIdRef: MutableRefObject<string | null>;
  storySplitterPendingTimeoutRef: MutableRefObject<ReturnType<typeof setTimeout> | null>;
  setStorySplitter: Dispatch<SetStateAction<StorySplitterState>>;
  setStorySplitterJobId: Dispatch<SetStateAction<string | null>>;
  setLastStorySplitterJobId: Dispatch<SetStateAction<string | null>>;
  setStageResults: Dispatch<SetStateAction<Record<number, unknown>>>;
}

/**
 * Subscribes to story splitter job updates for the current project.
 * Handles completed, failed, cancelled, generating, and pending/retrying statuses.
 * Deps: [currentProjectId] — intentionally simple; ref access avoids stale closures.
 */
export function useStorySplitterSubscription({
  currentProjectId,
  storySplitterJobIdRef,
  storySplitterPendingTimeoutRef,
  setStorySplitter,
  setStorySplitterJobId,
  setLastStorySplitterJobId,
  setStageResults,
}: UseStorySplitterSubscriptionParams): void {
  useEffect(() => {
    if (!currentProjectId) return;

    const unsubscribe = subscribeToProjectStorySplitterJobs(
      currentProjectId,
      (jobs: JobQueueDocument[]) => {
        jobs.forEach((job) => {
          const update = mapStorySplitterJobToUpdate(job);
          const currentJobId = storySplitterJobIdRef.current;

          // Only process updates for the current job
          if (!currentJobId || update.jobId !== currentJobId) {
            return;
          }

          if (update.status === "completed") {
            // Job completed — clear the pending timeout and read results
            if (storySplitterPendingTimeoutRef.current) {
              clearTimeout(storySplitterPendingTimeoutRef.current);
              storySplitterPendingTimeoutRef.current = null;
            }
            // Capture last job ID before clearing
            setLastStorySplitterJobId(update.jobId);
            storySplitterJobIdRef.current = null;
            setStorySplitterJobId(null);
            getStorySplits(job.project_id)
              .then((storySplitsData) => {
                const parts = storySplitsData?.parts ?? [];
                const result = { parts };
                setStorySplitter({ isLoading: false, error: null, result });
                setStageResults((prev) => ({ ...prev, 2: result }));
              })
              .catch(() => {
                setStorySplitter((prev) => ({ ...prev, isLoading: false }));
              });
          } else if (update.status === "failed") {
            // Job failed — clear timeout
            if (storySplitterPendingTimeoutRef.current) {
              clearTimeout(storySplitterPendingTimeoutRef.current);
              storySplitterPendingTimeoutRef.current = null;
            }
            storySplitterJobIdRef.current = null;
            setStorySplitterJobId(null);
            setStorySplitter((prev) => ({
              ...prev,
              isLoading: false,
              error:
                update.errorCode === "validation_error"
                  ? `AI output validation failed (${update.validationStage ?? "unknown stage"}): ${update.error ?? ""}`
                  : update.error ?? "Story splitting failed",
            }));
          } else if (update.status === "cancelled") {
            // Finished, with nothing to show and nothing to report (#1062)
            if (storySplitterPendingTimeoutRef.current) {
              clearTimeout(storySplitterPendingTimeoutRef.current);
              storySplitterPendingTimeoutRef.current = null;
            }
            storySplitterJobIdRef.current = null;
            setStorySplitterJobId(null);
            setStorySplitter((prev) => ({ ...prev, isLoading: false, error: null }));
            updateStorySplitsJobId(job.project_id, null).catch((error) =>
              console.error("[story-split] Failed to clear the cancelled job id:", error)
            );
          } else if (update.status === "generating") {
            // Job picked up by worker — clear the pending timeout
            if (storySplitterPendingTimeoutRef.current) {
              clearTimeout(storySplitterPendingTimeoutRef.current);
              storySplitterPendingTimeoutRef.current = null;
            }
            setStorySplitter((prev) => ({
              ...prev,
              isLoading: true,
              error: null,
            }));
          } else if (update.status === "pending" || update.status === "retrying") {
            // Still waiting in queue — keep loading state
            setStorySplitter((prev) => ({ ...prev, isLoading: true, error: null }));
          }
        });
      }
    );

    return () => unsubscribe();
  }, [currentProjectId]); // eslint-disable-line react-hooks/exhaustive-deps
  // Refs (storySplitterJobIdRef, storySplitterPendingTimeoutRef) are intentionally omitted —
  // they are mutable refs, not state, and should not trigger re-subscription.
}
