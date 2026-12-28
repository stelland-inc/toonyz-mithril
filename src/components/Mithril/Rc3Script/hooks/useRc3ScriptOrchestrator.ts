"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  subscribeToProjectRc3ScriptJobs,
  mapRc3ScriptJobToUpdate,
  JobQueueDocument,
  Rc3ScriptJobUpdate,
  Rc3ScriptJobStatus,
} from '../../services/firestore/jobQueue';
import { submitFailureText } from '@/lib/credits/refusal';

export type { Rc3ScriptJobUpdate, Rc3ScriptJobStatus };

const TERMINAL_STATUSES: Rc3ScriptJobStatus[] = ['completed', 'failed', 'cancelled'];

interface SubmitJobParams {
  text: string;
  partIndex?: number;
  brief: Record<string, unknown>;
  // Same per-job override Story Adaptation takes; the backend refuses "openai".
  llmProvider?: 'gemini' | 'anthropic';
  /** Audit RC3-03: the applied story this page read the part from; the backend refuses a stale one. */
  sourceRevision?: string | null;
  /**
   * Step 3 M1 H-1: the conversion the page names for the part (the applied story's `batchJobId`). A reference only: the
   * backend checks that it is a completed conversion of this project and takes everything else from its own records.
   * Missing, the run is never bound.
   */
  conversionJobId?: string | null;
}

interface SubmitJobResponse {
  success: boolean;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
  /** Audit N3: why the server refused (e.g. `source_preparing`), when it said. */
  code?: string;
  /** With `already_running`: the job that is running. */
  runningJobId?: string;
}

interface UseRc3ScriptOrchestratorOptions {
  projectId: string | null;
  onJobUpdate?: (update: Rc3ScriptJobUpdate) => void;
  enabled?: boolean;
}

/**
 * Tracks RC3 script jobs (#980). The result of a job is its run doc, which the page reads
 * through `subscribeToRc3Runs`; this hook only reports whether a job is still running and
 * surfaces a failure the worker could not write to the run.
 *
 * Carries the two recurring orchestrator fixes: the initial snapshot is queued in
 * `pendingCompletedUpdates` (the consumer applies it once its data has loaded), and an
 * in-flight job is re-tracked from the initial snapshot after a remount.
 */
export function useRc3ScriptOrchestrator({
  projectId,
  onJobUpdate,
  enabled = true,
}: UseRc3ScriptOrchestratorOptions) {
  const onJobUpdateRef = useRef(onJobUpdate);
  const activeJobIdsRef = useRef<Set<string>>(new Set());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingCompletedUpdates, setPendingCompletedUpdates] = useState<Rc3ScriptJobUpdate[]>([]);

  const clearPendingUpdates = useCallback(() => {
    setPendingCompletedUpdates([]);
  }, []);

  useEffect(() => {
    onJobUpdateRef.current = onJobUpdate;
  }, [onJobUpdate]);

  // Reset all tracking state when projectId changes
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobIdsRef.current = new Set();
    setPendingCompletedUpdates([]);
  }, [projectId]);

  useEffect(() => {
    if (!enabled || !projectId) {
      return;
    }

    const unsubscribe = subscribeToProjectRc3ScriptJobs(projectId, (jobs: JobQueueDocument[]) => {
      if (initialSnapshotRef.current) {
        initialSnapshotRef.current = false;

        // Most recent job only: the page lists older runs from their run docs.
        const latestJob = jobs.reduce<JobQueueDocument | null>((latest, job) => {
          if (!latest) return job;
          return job.created_at && latest.created_at && job.created_at > latest.created_at
            ? job
            : latest;
        }, null);

        if (latestJob) {
          const update = mapRc3ScriptJobToUpdate(latestJob);

          if (!TERMINAL_STATUSES.includes(update.status)) {
            // Re-track in-flight job
            activeJobIdsRef.current.add(latestJob.id);
          } else if (!processedJobIdsRef.current.has(latestJob.id)) {
            // Queue completed job for deferred application
            processedJobIdsRef.current.add(latestJob.id);
            setPendingCompletedUpdates((prev) => [...prev, update]);
          }
        }
        return;
      }

      jobs.forEach((job) => {
        if (!job.id || !activeJobIdsRef.current.has(job.id)) return;
        const update = mapRc3ScriptJobToUpdate(job);
        if (TERMINAL_STATUSES.includes(update.status) && !processedJobIdsRef.current.has(job.id)) {
          processedJobIdsRef.current.add(job.id);
          activeJobIdsRef.current.delete(job.id);
        }
        onJobUpdateRef.current?.(update);
      });
    });

    return () => {
      unsubscribe();
    };
  }, [projectId, enabled]);

  const submitJob = useCallback(async (params: SubmitJobParams): Promise<SubmitJobResponse> => {
    try {
      const response = await fetch('/api/rc3-script/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId,
          text: params.text,
          partIndex: params.partIndex,
          brief: params.brief,
          llmProvider: params.llmProvider,
          sourceRevision: params.sourceRevision ?? null,
          conversionJobId: params.conversionJobId ?? null,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        return {
          success: false,
          error: submitFailureText(data, 'Failed to submit RC3 script job'),
          ...(data.code ? { code: data.code } : {}),
          ...(data.code === 'already_running' && data.jobId ? { runningJobId: data.jobId } : {}),
        };
      }

      activeJobIdsRef.current.add(data.jobId);
      return { success: true, jobId: data.jobId, status: data.status, createdAt: data.createdAt };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
    }
  }, [projectId]);

  const cancelJob = useCallback(async (jobId: string): Promise<{ success: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/rc3-script/orchestrator/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jobId }),
      });

      const data = await response.json();

      if (!response.ok) {
        return { success: false, error: data.error || 'Failed to cancel job' };
      }

      activeJobIdsRef.current.delete(jobId);
      return { success: true };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
    }
  }, []);

  return {
    submitJob,
    cancelJob,
    pendingCompletedUpdates,
    clearPendingUpdates,
  };
}
