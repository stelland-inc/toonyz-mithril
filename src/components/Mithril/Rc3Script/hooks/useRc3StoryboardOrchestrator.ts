"use client";

import { useCallback, useContext, useEffect, useRef, useState } from 'react';
import {
  subscribeToRc3StoryboardJobs,
  mapRc3StoryboardJobToUpdate,
  JobQueueDocument,
  Rc3StoryboardJobUpdate,
  Rc3ScriptJobStatus,
} from '../../services/firestore/jobQueue';
import { projectContext } from '@/contexts/ProjectContext';
import { submitFailureText } from '@/lib/credits/refusal';
import { getProjectStylePrompt } from '../../Studio/styleConfig';

export type { Rc3StoryboardJobUpdate };

const TERMINAL_STATUSES: Rc3ScriptJobStatus[] = ['completed', 'failed', 'cancelled'];

interface SubmitJobResponse {
  success: boolean;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
}

interface UseRc3StoryboardOrchestratorOptions {
  projectId: string | null;
  /** The run whose approved script is directed; jobs are scoped to it. */
  runId: string | null;
  /** The approved direction that is storyboarded; jobs are scoped to it. */
  directionId: string | null;
  onJobUpdate?: (update: Rc3StoryboardJobUpdate) => void;
  enabled?: boolean;
}

/**
 * Tracks RC3 storyboard (05) jobs of one direction (#982). The result of a job is its
 * storyboard doc, which the page reads through `subscribeToRc3Storyboards`; this hook only
 * reports whether a job is still running and surfaces a failure the worker could not write.
 *
 * Same shape as `useRc3ScriptOrchestrator`: the initial snapshot is queued in
 * `pendingCompletedUpdates`, an in-flight job is re-tracked after a remount, and all
 * tracking resets when `projectId`, `runId` or `directionId` changes.
 */
export function useRc3StoryboardOrchestrator({
  projectId,
  runId,
  directionId,
  onJobUpdate,
  enabled = true,
}: UseRc3StoryboardOrchestratorOptions) {
  const onJobUpdateRef = useRef(onJobUpdate);
  const activeJobIdsRef = useRef<Set<string>>(new Set());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingCompletedUpdates, setPendingCompletedUpdates] = useState<Rc3StoryboardJobUpdate[]>([]);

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
  }, [projectId, runId, directionId]);

  useEffect(() => {
    if (!enabled || !projectId || !runId || !directionId) {
      return;
    }

    const unsubscribe = subscribeToRc3StoryboardJobs(projectId, runId, directionId, (jobs: JobQueueDocument[]) => {
      if (initialSnapshotRef.current) {
        initialSnapshotRef.current = false;

        // Most recent job only: the page lists older storyboards from their storyboard docs.
        const latestJob = jobs.reduce<JobQueueDocument | null>((latest, job) => {
          if (!latest) return job;
          return job.created_at && latest.created_at && job.created_at > latest.created_at
            ? job
            : latest;
        }, null);

        if (latestJob) {
          const update = mapRc3StoryboardJobToUpdate(latestJob);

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
        const update = mapRc3StoryboardJobToUpdate(job);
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
  }, [projectId, runId, directionId, enabled]);

  // G7 (audit 2026-12-19): the style chosen for the project, the one its sheets are drawn in; '' when none was chosen.
  const projectStyle = getProjectStylePrompt(useContext(projectContext)?.currentProject);

  /**
   * Writes the storyboard text; no picture is drawn. `continueWithHeld`: the person chose to write it although the fact
   * check holds some shots (the others can then be drawn).
   */
  const submitJob = useCallback(async (options?: { continueWithHeld?: boolean }): Promise<SubmitJobResponse> => {
    try {
      const response = await fetch('/api/rc3-storyboard/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId,
          runId,
          directionId,
          ...(options?.continueWithHeld ? { continueWithHeld: true } : {}),
          ...(projectStyle ? { projectStyle } : {}),
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        return { success: false, error: submitFailureText(data, 'Failed to submit RC3 storyboard job') };
      }

      activeJobIdsRef.current.add(data.jobId);
      return { success: true, jobId: data.jobId, status: data.status, createdAt: data.createdAt };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
    }
  }, [projectId, runId, directionId, projectStyle]);

  const cancelJob = useCallback(async (jobId: string): Promise<{ success: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/rc3-storyboard/orchestrator/cancel', {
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
