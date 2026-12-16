"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  subscribeToRc3VideoRequestJobs,
  mapRc3VideoRequestJobToUpdate,
  JobQueueDocument,
  Rc3VideoRequestJobUpdate,
  Rc3ScriptJobStatus,
} from '../../services/firestore/jobQueue';
import { submitFailureText } from '@/lib/credits/refusal';
import type { Rc3NotReadyShot } from '../../services/firestore/types';

export type { Rc3VideoRequestJobUpdate };

const TERMINAL_STATUSES: Rc3ScriptJobStatus[] = ['completed', 'failed', 'cancelled'];

interface SubmitJobResponse {
  success: boolean;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
  /** #1120: the shots a `storyboard_not_approved` refusal blocks on, and the reasons to look at. */
  notReady?: Rc3NotReadyShot[];
  review?: Rc3NotReadyShot[];
}

interface UseRc3VideoRequestOrchestratorOptions {
  projectId: string | null;
  runId: string | null;
  directionId: string | null;
  /** The storyboard whose frames the PD approved; jobs are scoped to it. */
  storyboardId: string | null;
  onJobUpdate?: (update: Rc3VideoRequestJobUpdate) => void;
  enabled?: boolean;
}

/**
 * Tracks the RC3 video request (06) jobs of one storyboard (#983). The result of a job is
 * its plan doc, which the page reads through `subscribeToRc3VideoPlans`; this hook submits
 * Build plan, reports whether a job is still running and surfaces a failure the worker could
 * not write.
 *
 * Same shape as `useRc3StoryboardOrchestrator`: the initial snapshot is queued in
 * `pendingCompletedUpdates` (latest job only; older plans come from their docs), an in-flight
 * job is re-tracked after a remount, and all tracking resets when `projectId`, `runId`,
 * `directionId` or `storyboardId` changes.
 */
export function useRc3VideoRequestOrchestrator({
  projectId,
  runId,
  directionId,
  storyboardId,
  onJobUpdate,
  enabled = true,
}: UseRc3VideoRequestOrchestratorOptions) {
  const onJobUpdateRef = useRef(onJobUpdate);
  const activeJobIdsRef = useRef<Set<string>>(new Set());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingCompletedUpdates, setPendingCompletedUpdates] = useState<Rc3VideoRequestJobUpdate[]>([]);

  const clearPendingUpdates = useCallback(() => {
    setPendingCompletedUpdates([]);
  }, []);

  useEffect(() => {
    onJobUpdateRef.current = onJobUpdate;
  }, [onJobUpdate]);

  // Reset all tracking state when the scope changes
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobIdsRef.current = new Set();
    setPendingCompletedUpdates([]);
  }, [projectId, runId, directionId, storyboardId]);

  useEffect(() => {
    if (!enabled || !projectId || !runId || !directionId || !storyboardId) {
      return;
    }

    const unsubscribe = subscribeToRc3VideoRequestJobs(
      projectId,
      runId,
      directionId,
      storyboardId,
      (jobs: JobQueueDocument[]) => {
        if (initialSnapshotRef.current) {
          initialSnapshotRef.current = false;

          // Most recent job only: the page lists older plans from their plan docs.
          const latestJob = jobs.reduce<JobQueueDocument | null>((latest, job) => {
            if (!latest) return job;
            return job.created_at && latest.created_at && job.created_at > latest.created_at
              ? job
              : latest;
          }, null);

          if (latestJob) {
            const update = mapRc3VideoRequestJobToUpdate(latestJob);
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
          const update = mapRc3VideoRequestJobToUpdate(job);
          if (TERMINAL_STATUSES.includes(update.status) && !processedJobIdsRef.current.has(job.id)) {
            processedJobIdsRef.current.add(job.id);
            activeJobIdsRef.current.delete(job.id);
          }
          onJobUpdateRef.current?.(update);
        });
      }
    );

    return () => {
      unsubscribe();
    };
  }, [projectId, runId, directionId, storyboardId, enabled]);

  /** Build the generation plan and run 06 on it, with a hard cost cap in USD. */
  const submitJob = useCallback(
    async (budgetUsd: number): Promise<SubmitJobResponse> => {
      try {
        const response = await fetch('/api/rc3-video-request/orchestrator/submit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ projectId, runId, directionId, storyboardId, budgetUsd }),
        });

        const data = await response.json();

        if (!response.ok) {
          return {
            success: false,
            error: submitFailureText(data, 'Failed to submit RC3 video request job'),
            ...(data.notReady ? { notReady: data.notReady, review: data.review } : {}),
          };
        }

        activeJobIdsRef.current.add(data.jobId);
        return { success: true, jobId: data.jobId, status: data.status, createdAt: data.createdAt };
      } catch (error) {
        return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
      }
    },
    [projectId, runId, directionId, storyboardId]
  );

  const cancelJob = useCallback(async (jobId: string): Promise<{ success: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/rc3-video-request/orchestrator/cancel', {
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
