"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  subscribeToRc3DirectionJobs,
  mapRc3DirectionJobToUpdate,
  JobQueueDocument,
  Rc3DirectionJobUpdate,
  Rc3ScriptJobStatus,
} from '../../services/firestore/jobQueue';
import { submitFailureText } from '@/lib/credits/refusal';

export type { Rc3DirectionJobUpdate };

const TERMINAL_STATUSES: Rc3ScriptJobStatus[] = ['completed', 'failed', 'cancelled'];

interface SubmitJobResponse {
  success: boolean;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
  /** The backend's refusal code, when it sent one. */
  code?: string;
  /** E-04b: `step3_not_ready`'s list, or a started job's not-yet-approved extras (`step3Gate`). Raw; see `parseStep3Gate`. */
  step3?: unknown;
}

/** E-04b (S3-110): a manual start past the character approval check, with a written reason. */
export interface Rc3Step3Override {
  reason: string;
  ids: string[];
}

interface UseRc3DirectionOrchestratorOptions {
  projectId: string | null;
  /** The run whose approved script is directed; jobs are scoped to it. */
  runId: string | null;
  onJobUpdate?: (update: Rc3DirectionJobUpdate) => void;
  enabled?: boolean;
}

/**
 * Tracks RC3 direction (03) jobs of one run (#981). The result of a job is its direction doc,
 * which the page reads through `subscribeToRc3Directions`; this hook only reports whether a
 * job is still running and surfaces a failure the worker could not write to the direction.
 *
 * Same shape as `useRc3ScriptOrchestrator`: the initial snapshot is queued in
 * `pendingCompletedUpdates`, an in-flight job is re-tracked after a remount, and all
 * tracking resets when `projectId` or `runId` changes.
 */
export function useRc3DirectionOrchestrator({
  projectId,
  runId,
  onJobUpdate,
  enabled = true,
}: UseRc3DirectionOrchestratorOptions) {
  const onJobUpdateRef = useRef(onJobUpdate);
  const activeJobIdsRef = useRef<Set<string>>(new Set());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingCompletedUpdates, setPendingCompletedUpdates] = useState<Rc3DirectionJobUpdate[]>([]);

  const clearPendingUpdates = useCallback(() => {
    setPendingCompletedUpdates([]);
  }, []);

  useEffect(() => {
    onJobUpdateRef.current = onJobUpdate;
  }, [onJobUpdate]);

  // Reset all tracking state when projectId or runId changes
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobIdsRef.current = new Set();
    setPendingCompletedUpdates([]);
  }, [projectId, runId]);

  useEffect(() => {
    if (!enabled || !projectId || !runId) {
      return;
    }

    const unsubscribe = subscribeToRc3DirectionJobs(projectId, runId, (jobs: JobQueueDocument[]) => {
      if (initialSnapshotRef.current) {
        initialSnapshotRef.current = false;

        // Most recent job only: the page lists older directions from their direction docs.
        const latestJob = jobs.reduce<JobQueueDocument | null>((latest, job) => {
          if (!latest) return job;
          return job.created_at && latest.created_at && job.created_at > latest.created_at
            ? job
            : latest;
        }, null);

        if (latestJob) {
          const update = mapRc3DirectionJobToUpdate(latestJob);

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
        const update = mapRc3DirectionJobToUpdate(job);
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
  }, [projectId, runId, enabled]);

  const submitJob = useCallback(async (step3Override?: Rc3Step3Override): Promise<SubmitJobResponse> => {
    try {
      const response = await fetch('/api/rc3-direction/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(step3Override ? { projectId, runId, step3Override } : { projectId, runId }),
      });

      const data = await response.json();

      if (!response.ok) {
        return {
          success: false,
          error: submitFailureText(data, 'Failed to submit RC3 direction job'),
          ...(typeof data.code === 'string' ? { code: data.code } : {}),
          ...(data.step3 !== undefined ? { step3: data.step3 } : {}),
        };
      }

      activeJobIdsRef.current.add(data.jobId);
      return {
        success: true,
        jobId: data.jobId,
        status: data.status,
        createdAt: data.createdAt,
        ...(data.step3Gate !== undefined ? { step3: data.step3Gate } : {}),
      };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
    }
  }, [projectId, runId]);

  const cancelJob = useCallback(async (jobId: string): Promise<{ success: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/rc3-direction/orchestrator/cancel', {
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
