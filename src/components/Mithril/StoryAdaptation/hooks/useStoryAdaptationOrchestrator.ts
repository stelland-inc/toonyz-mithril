"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  subscribeToProjectStoryAdaptationJobs,
  mapStoryAdaptationJobToUpdate,
  JobQueueDocument,
  StoryAdaptationJobUpdate,
  StoryAdaptationJobStatus,
} from '../../services/firestore/jobQueue';

export type { StoryAdaptationJobUpdate, StoryAdaptationJobStatus };

interface SubmitJobParams {
  text: string;
  partIndex?: number;
  genreHint?: string;
  targetDuration?: string;
  customInstruction?: string;
  adaptationMode?: "animation" | "trailer";
  locationEntities?: Array<{ id: string; name: string; description: string }>;
  skipRag?: boolean;
  // #759: picks sourceSegmentId's format on the backend (web-novel vs webtoon).
  projectType?: string;
  // #861: per-job override of the deploy-wide STORY_ADAPTATION_LLM_PROVIDER default.
  llmProvider?: "gemini" | "openai" | "anthropic";
  // "Generate all parts": parts the worker adapts one after another once this job
  // completes, with the same settings. Each becomes its own job, tracked below.
  chainParts?: Array<{ partIndex: number; text: string }>;
}

interface SubmitJobResponse {
  success: boolean;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
}

interface UseStoryAdaptationOrchestratorOptions {
  projectId: string | null;
  // Series this episode belongs to. The worker reads it back off the job doc to
  // load the Series Video Guide (#702) and the character canon (#829) — neither
  // is passed in by the caller, so a job submitted without it silently adapts
  // with no series context at all.
  seriesId?: string;
  customApiKey?: string;
  onJobUpdate?: (update: StoryAdaptationJobUpdate) => void;
  enabled?: boolean;
}

export function useStoryAdaptationOrchestrator({
  projectId,
  seriesId,
  customApiKey,
  onJobUpdate,
  enabled = true,
}: UseStoryAdaptationOrchestratorOptions) {
  const unsubscribeRef = useRef<(() => void) | null>(null);
  const onJobUpdateRef = useRef(onJobUpdate);
  // A set, not a single id: in a "generate all parts" run the next part's job can
  // appear in the same snapshot that completes the previous one, and both must be
  // forwarded.
  const activeJobIdsRef = useRef<Set<string>>(new Set());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingCompletedUpdates, setPendingCompletedUpdates] = useState<StoryAdaptationJobUpdate[]>([]);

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

  // Subscribe to Firestore job updates
  useEffect(() => {
    if (!enabled || !projectId) {
      return;
    }

    const unsubscribe = subscribeToProjectStoryAdaptationJobs(projectId, (allJobs: JobQueueDocument[]) => {
      // Ignore throwaway comparison runs (without-RAG-context A/B side, persist_result === false).
      // They must never be recovered/tracked here, or the orchestrator would persist the
      // without-context result as the canonical adaptation.
      const jobs = allJobs.filter((job) => job.persist_result !== false);
      const isInitial = initialSnapshotRef.current;

      if (isInitial) {
        initialSnapshotRef.current = false;

        // On initial snapshot, find the most recent job and recover state
        const latestJob = jobs.reduce<JobQueueDocument | null>((latest, job) => {
          if (!latest) return job;
          return job.created_at && latest.created_at && job.created_at > latest.created_at
            ? job
            : latest;
        }, null);

        if (latestJob) {
          const terminalStatuses: StoryAdaptationJobStatus[] = ['completed', 'failed', 'cancelled'];
          const update = mapStoryAdaptationJobToUpdate(latestJob);

          if (!terminalStatuses.includes(update.status)) {
            // Re-track in-flight job
            activeJobIdsRef.current.add(latestJob.id);
          } else if (!processedJobIdsRef.current.has(latestJob.id)) {
            // Queue completed job for deferred application
            processedJobIdsRef.current.add(latestJob.id);
            setPendingCompletedUpdates(prev => [...prev, update]);
          }
        }
        return;
      }

      // Subsequent snapshots: forward updates for tracked/new jobs. Oldest first, so a
      // finished part is applied before the part chained after it starts.
      const ordered = [...jobs].sort((a, b) =>
        String(a.created_at ?? '').localeCompare(String(b.created_at ?? ''))
      );
      ordered.forEach((job) => {
        if (!job.id) return;
        const update = mapStoryAdaptationJobToUpdate(job);
        const terminalStatuses: StoryAdaptationJobStatus[] = ['completed', 'failed', 'cancelled'];
        const isTerminal = terminalStatuses.includes(update.status);

        // "Generate all parts": the worker submits each next part itself. Adopt it when
        // it follows a job this hook tracked, so the run stays visible part by part.
        const parentId = update.chainedFromJobId;
        if (
          parentId &&
          !processedJobIdsRef.current.has(job.id) &&
          (activeJobIdsRef.current.has(parentId) || processedJobIdsRef.current.has(parentId))
        ) {
          activeJobIdsRef.current.add(job.id);
        }

        if (activeJobIdsRef.current.has(job.id)) {
          if (isTerminal && !processedJobIdsRef.current.has(job.id)) {
            processedJobIdsRef.current.add(job.id);
            activeJobIdsRef.current.delete(job.id);
          }
          onJobUpdateRef.current?.(update);
        }
      });
    });

    unsubscribeRef.current = unsubscribe;

    return () => {
      unsubscribe();
      unsubscribeRef.current = null;
    };
  }, [projectId, enabled]);

  const submitJob = useCallback(async (params: SubmitJobParams): Promise<SubmitJobResponse> => {
    try {
      const response = await fetch('/api/story-adaptation/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId,
          seriesId,
          text: params.text,
          partIndex: params.partIndex,
          genreHint: params.genreHint,
          targetDuration: params.targetDuration,
          customInstruction: params.customInstruction,
          adaptationMode: params.adaptationMode,
          locationEntities: params.locationEntities,
          skipRag: params.skipRag ?? false,
          apiKey: customApiKey,
          projectType: params.projectType,
          llmProvider: params.llmProvider,
          chainParts: params.chainParts,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        return { success: false, error: data.error || 'Failed to submit story adaptation job' };
      }

      activeJobIdsRef.current.add(data.jobId);
      return { success: true, jobId: data.jobId, status: data.status, createdAt: data.createdAt };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
    }
  }, [projectId, seriesId, customApiKey]);

  const cancelJob = useCallback(async (jobId: string): Promise<{ success: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/story-adaptation/orchestrator/cancel', {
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
