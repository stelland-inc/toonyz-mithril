"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  subscribeToRc3FrameJobs,
  mapRc3FrameJobToUpdate,
  JobQueueDocument,
  Rc3FrameJobUpdate,
  Rc3ScriptJobStatus,
} from '../../services/firestore/jobQueue';
import { submitFailureText } from '@/lib/credits/refusal';

export type { Rc3FrameJobUpdate };

const TERMINAL_STATUSES: Rc3ScriptJobStatus[] = ['completed', 'failed', 'cancelled'];

interface SubmitJobResponse {
  success: boolean;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
}

interface UseRc3FrameOrchestratorOptions {
  projectId: string | null;
  runId: string | null;
  directionId: string | null;
  /** The storyboard whose frames are drawn; jobs are scoped to it. */
  storyboardId: string | null;
  onJobUpdate?: (update: Rc3FrameJobUpdate) => void;
  enabled?: boolean;
}

/**
 * Tracks the frame (first-image) jobs of one RC3 storyboard (#982). The result of a job is
 * its frame doc, which the page reads through `subscribeToRc3Frames`; this hook submits
 * (re)draws, reports job progress and surfaces a failure the worker could not write.
 *
 * Same shape as the other RC3 hooks, except that a storyboard has one job per shot: on the
 * initial snapshot the latest job of each shot is considered, in-flight ones are re-tracked
 * and finished ones queued in `pendingCompletedUpdates`. All tracking resets when
 * `projectId`, `runId`, `directionId` or `storyboardId` changes.
 */
export function useRc3FrameOrchestrator({
  projectId,
  runId,
  directionId,
  storyboardId,
  onJobUpdate,
  enabled = true,
}: UseRc3FrameOrchestratorOptions) {
  const onJobUpdateRef = useRef(onJobUpdate);
  const activeJobIdsRef = useRef<Set<string>>(new Set());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingCompletedUpdates, setPendingCompletedUpdates] = useState<Rc3FrameJobUpdate[]>([]);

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

    const unsubscribe = subscribeToRc3FrameJobs(
      projectId,
      runId,
      directionId,
      storyboardId,
      (jobs: JobQueueDocument[]) => {
        if (initialSnapshotRef.current) {
          initialSnapshotRef.current = false;

          // Latest job per shot only: older draws of a shot are history on its frame doc.
          const latestByShot = new Map<string, JobQueueDocument>();
          jobs.forEach((job) => {
            const key = job.rc3_shot_id ?? job.id;
            const latest = latestByShot.get(key);
            if (!latest || (job.created_at && latest.created_at && job.created_at > latest.created_at)) {
              latestByShot.set(key, job);
            }
          });

          const queued: Rc3FrameJobUpdate[] = [];
          latestByShot.forEach((job) => {
            const update = mapRc3FrameJobToUpdate(job);
            if (!TERMINAL_STATUSES.includes(update.status)) {
              // Re-track in-flight job
              activeJobIdsRef.current.add(job.id);
            } else if (!processedJobIdsRef.current.has(job.id)) {
              // Queue completed job for deferred application
              processedJobIdsRef.current.add(job.id);
              queued.push(update);
            }
          });
          if (queued.length > 0) {
            setPendingCompletedUpdates((prev) => [...prev, ...queued]);
          }
          return;
        }

        jobs.forEach((job) => {
          if (!job.id || !activeJobIdsRef.current.has(job.id)) return;
          const update = mapRc3FrameJobToUpdate(job);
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

  /**
   * Draw (or redraw) one shot's first frame. `redrawFollowing` (intent rc3-redraws-run-out-of-order)
   * then redraws every later shot of the scene, one after another, each from the frame before it.
   */
  const submitJob = useCallback(
    async (shotId: string, options?: { redrawFollowing?: boolean }): Promise<SubmitJobResponse> => {
      try {
        const response = await fetch('/api/rc3-frame/orchestrator/submit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            projectId,
            runId,
            directionId,
            storyboardId,
            shotId,
            ...(options?.redrawFollowing ? { redrawFollowing: true } : {}),
          }),
        });

        const data = await response.json();

        if (!response.ok) {
          return { success: false, error: submitFailureText(data, 'Failed to submit RC3 frame job') };
        }

        activeJobIdsRef.current.add(data.jobId);
        return { success: true, jobId: data.jobId, status: data.status, createdAt: data.createdAt };
      } catch (error) {
        return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
      }
    },
    [projectId, runId, directionId, storyboardId]
  );

  /**
   * Slice 5: accept the shot's current picture as it is against its fact check, with the owner's reason. No model call,
   * no cost; the card updates from its frame subscription. Resolves to an error to show, or null.
   */
  const acceptFacts = useCallback(
    async (shotId: string, imageKey: string, reason: string): Promise<string | null> => {
      try {
        const response = await fetch('/api/rc3-frame/orchestrator/accept-facts', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ projectId, runId, directionId, storyboardId, shotId, imageKey, reason }),
        });
        if (response.ok) return null;
        const data = await response.json().catch(() => ({}));
        return typeof data.error === 'string' && data.error ? data.error : 'Failed to accept the picture';
      } catch (error) {
        return error instanceof Error ? error.message : 'Unknown error';
      }
    },
    [projectId, runId, directionId, storyboardId]
  );

  const cancelJob = useCallback(async (jobId: string): Promise<{ success: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/rc3-frame/orchestrator/cancel', {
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
    acceptFacts,
    cancelJob,
    pendingCompletedUpdates,
    clearPendingUpdates,
  };
}
