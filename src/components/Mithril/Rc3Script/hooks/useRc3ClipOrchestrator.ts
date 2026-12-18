"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  subscribeToRc3ClipJobs,
  mapRc3ClipJobToUpdate,
  JobQueueDocument,
  Rc3ClipJobUpdate,
  Rc3ScriptJobStatus,
} from '../../services/firestore/jobQueue';
import { submitFailureText } from '@/lib/credits/refusal';
import type { Rc3NotReadyShot } from '../../services/firestore/types';

export type { Rc3ClipJobUpdate };

const TERMINAL_STATUSES: Rc3ScriptJobStatus[] = ['completed', 'failed', 'cancelled'];

interface SubmitJobResponse {
  success: boolean;
  /** The backend's refusal code, e.g. AUDIO_PROVIDER_UNAVAILABLE (audit P0.1). */
  code?: string;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
  /** #1120: the shots a `storyboard_not_approved` refusal blocks on, and the reasons to look at. */
  notReady?: Rc3NotReadyShot[];
  review?: Rc3NotReadyShot[];
}

interface UseRc3ClipOrchestratorOptions {
  projectId: string | null;
  runId: string | null;
  directionId: string | null;
  storyboardId: string | null;
  /** The ready plan whose clips are generated; jobs are scoped to it. */
  planId: string | null;
  onJobUpdate?: (update: Rc3ClipJobUpdate) => void;
  enabled?: boolean;
}

/**
 * Tracks the clip jobs of one RC3 video plan (#983). The result of a job is its clip doc,
 * which the page reads through `subscribeToRc3Clips`; this hook submits Generate and Redo,
 * reports job progress and surfaces a failure the worker could not write.
 *
 * Same shape as `useRc3FrameOrchestrator` (one job per shot, latest per shot on the initial
 * snapshot), with one difference: Generate chains, so the backend creates the later jobs
 * itself. After the initial snapshot any job of the plan that appears is tracked, not only the
 * ones this tab submitted. All tracking resets when `projectId`, `runId`, `directionId`,
 * `storyboardId` or `planId` changes.
 */
export function useRc3ClipOrchestrator({
  projectId,
  runId,
  directionId,
  storyboardId,
  planId,
  onJobUpdate,
  enabled = true,
}: UseRc3ClipOrchestratorOptions) {
  const onJobUpdateRef = useRef(onJobUpdate);
  const activeJobIdsRef = useRef<Set<string>>(new Set());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingCompletedUpdates, setPendingCompletedUpdates] = useState<Rc3ClipJobUpdate[]>([]);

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
  }, [projectId, runId, directionId, storyboardId, planId]);

  useEffect(() => {
    if (!enabled || !projectId || !runId || !directionId || !storyboardId || !planId) {
      return;
    }

    const unsubscribe = subscribeToRc3ClipJobs(
      projectId,
      runId,
      directionId,
      storyboardId,
      planId,
      (jobs: JobQueueDocument[]) => {
        if (initialSnapshotRef.current) {
          initialSnapshotRef.current = false;

          // Latest job per shot only: older draws of a shot are history on its clip doc.
          const latestByShot = new Map<string, JobQueueDocument>();
          jobs.forEach((job) => {
            const key = job.rc3_shot_id ?? job.id;
            const latest = latestByShot.get(key);
            if (!latest || (job.created_at && latest.created_at && job.created_at > latest.created_at)) {
              latestByShot.set(key, job);
            }
          });

          const queued: Rc3ClipJobUpdate[] = [];
          latestByShot.forEach((job) => {
            const update = mapRc3ClipJobToUpdate(job);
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
          if (!job.id) return;
          const update = mapRc3ClipJobToUpdate(job);
          const terminal = TERMINAL_STATUSES.includes(update.status);
          // A chained job is created by the backend, so it is adopted when first seen.
          if (!activeJobIdsRef.current.has(job.id)) {
            if (terminal || processedJobIdsRef.current.has(job.id)) return;
            activeJobIdsRef.current.add(job.id);
          }
          if (terminal) {
            if (processedJobIdsRef.current.has(job.id)) return;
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
  }, [projectId, runId, directionId, storyboardId, planId, enabled]);

  /**
   * Generate (`chain`: this shot and every later one without a clip, one after another) or
   * Redo (this shot only). Audio V5: `revoice` voices the finished clip's line again instead.
   */
  const submitJob = useCallback(
    async (
      shotId: string,
      chain = false,
      revoice?: { reason?: string },
      // chainCount and estimate: how many clips the chain makes and what they may cost, for the paid dialog only (the
      // proxy does not forward them).
      options?: { audioMode?: 'voiced' | 'silent_draft'; chainCount?: number; estimate?: { low: number; high: number } }
    ): Promise<SubmitJobResponse> => {
      try {
        const response = await fetch('/api/rc3-clip/orchestrator/submit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            projectId,
            runId,
            directionId,
            storyboardId,
            planId,
            shotId,
            chain,
            ...(revoice ? { revoice: true, revoiceReason: revoice.reason } : {}),
            ...(options?.audioMode ? { audioMode: options.audioMode } : {}),
            ...(chain && typeof options?.chainCount === 'number' ? { chainCount: options.chainCount } : {}),
            ...(options?.estimate ? { estimateUsd: options.estimate.low, estimateMaxUsd: options.estimate.high } : {}),
          }),
        });

        const data = await response.json();

        if (!response.ok) {
          return {
            success: false,
            error: submitFailureText(data, 'Failed to submit RC3 clip job'),
            code: data.code,
            ...(data.notReady ? { notReady: data.notReady, review: data.review } : {}),
          };
        }

        activeJobIdsRef.current.add(data.jobId);
        return { success: true, jobId: data.jobId, status: data.status, createdAt: data.createdAt };
      } catch (error) {
        return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
      }
    },
    [projectId, runId, directionId, storyboardId, planId]
  );

  const cancelJob = useCallback(async (jobId: string): Promise<{ success: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/rc3-clip/orchestrator/cancel', {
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
