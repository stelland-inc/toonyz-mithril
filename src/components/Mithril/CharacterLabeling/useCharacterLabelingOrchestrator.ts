"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  CharacterLabelingJobUpdate,
  JobQueueDocument,
  mapCharacterLabelingJobToUpdate,
  subscribeToProjectCharacterLabelingJobs,
} from '../services/firestore/jobQueue';

export type { CharacterLabelingJobUpdate };

interface SubmitCharacterLabelingParams {
  seriesId: string;
  episodeText?: string;
  episodeTextS3Key?: string;
  episodeLabel?: string;
}

interface SubmitJobResponse {
  success: boolean;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
}

interface UseCharacterLabelingOrchestratorOptions {
  projectId: string | null;
  customApiKey?: string;
  onJobUpdate?: (update: CharacterLabelingJobUpdate) => void;
  enabled?: boolean;
}

export function useCharacterLabelingOrchestrator({
  projectId,
  customApiKey,
  onJobUpdate,
  enabled = true,
}: UseCharacterLabelingOrchestratorOptions) {
  const unsubscribeRef = useRef<(() => void) | null>(null);
  const onJobUpdateRef = useRef(onJobUpdate);
  const activeJobIdRef = useRef<string | null>(null);
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingUpdates, setPendingUpdates] = useState<CharacterLabelingJobUpdate[]>([]);

  const clearPendingUpdates = useCallback(() => {
    setPendingUpdates([]);
  }, []);

  useEffect(() => {
    onJobUpdateRef.current = onJobUpdate;
  }, [onJobUpdate]);

  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobIdRef.current = null;
    setPendingUpdates([]);
  }, [projectId]);

  useEffect(() => {
    if (!enabled || !projectId) {
      return;
    }

    const unsubscribe = subscribeToProjectCharacterLabelingJobs(projectId, (jobs: JobQueueDocument[]) => {
      const isInitial = initialSnapshotRef.current;

      if (isInitial) {
        initialSnapshotRef.current = false;

        if (!activeJobIdRef.current) {
          const latestJob = pickLatestJob(jobs);
          if (!latestJob?.id) return;

          const update = mapCharacterLabelingJobToUpdate(latestJob);
          if (isTerminal(update.status)) {
            processedJobIdsRef.current.add(latestJob.id);
            setPendingUpdates([update]);
          } else {
            activeJobIdRef.current = latestJob.id;
            onJobUpdateRef.current?.(update);
          }
          return;
        }
      }

      const selectedJob = activeJobIdRef.current
        ? jobs.find((job) => job.id === activeJobIdRef.current)
        : pickLatestJob(jobs);

      if (!selectedJob?.id || processedJobIdsRef.current.has(selectedJob.id)) return;

      const update = mapCharacterLabelingJobToUpdate(selectedJob);
      onJobUpdateRef.current?.(update);

      if (isTerminal(update.status)) {
        activeJobIdRef.current = null;
        processedJobIdsRef.current.add(selectedJob.id);
      }
    });

    unsubscribeRef.current = unsubscribe;

    return () => {
      unsubscribe();
      unsubscribeRef.current = null;
    };
  }, [projectId, enabled]);

  const submitJob = useCallback(async (params: SubmitCharacterLabelingParams): Promise<SubmitJobResponse> => {
    if (!projectId) {
      return { success: false, error: 'No project ID' };
    }

    if (!params.episodeText && !params.episodeTextS3Key) {
      return { success: false, error: 'Episode text or S3 key is required' };
    }

    try {
      const response = await fetch('/api/character-labeling/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId,
          seriesId: params.seriesId,
          episodeText: params.episodeText,
          episodeTextS3Key: params.episodeTextS3Key,
          episodeLabel: params.episodeLabel,
          apiKey: customApiKey,
        }),
      });

      const data = await response.json();
      if (!response.ok) {
        return { success: false, error: data.error || 'Failed to submit character labeling job' };
      }

      activeJobIdRef.current = data.jobId;
      processedJobIdsRef.current.delete(data.jobId);

      return {
        success: true,
        jobId: data.jobId,
        status: data.status,
        createdAt: data.createdAt,
      };
    } catch (error) {
      return {
        success: false,
        error: error instanceof Error ? error.message : 'Failed to submit character labeling job',
      };
    }
  }, [projectId, customApiKey]);

  const cancelJob = useCallback(async (jobId: string): Promise<void> => {
    const response = await fetch('/api/character-labeling/orchestrator/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jobId }),
    });

    const data = await response.json();
    if (!response.ok) {
      const message: string = data.error || '';
      if (message.includes('cannot be cancelled') || message.includes('already')) return;
      throw new Error(message || 'Failed to cancel character labeling job');
    }
  }, []);

  const getJobStatus = useCallback(async (jobId: string) => {
    const response = await fetch(`/api/character-labeling/orchestrator/status?jobId=${encodeURIComponent(jobId)}`);
    const data = await response.json();

    if (!response.ok) {
      throw new Error(data.error || 'Failed to get character labeling job status');
    }

    return data;
  }, []);

  return {
    submitJob,
    cancelJob,
    getJobStatus,
    pendingUpdates,
    clearPendingUpdates,
  };
}

function pickLatestJob(jobs: JobQueueDocument[]): JobQueueDocument | null {
  let latestJob: JobQueueDocument | null = null;
  jobs.forEach((job) => {
    if (!job.id) return;
    if (!latestJob || (job.created_at && (!latestJob.created_at || job.created_at > latestJob.created_at))) {
      latestJob = job;
    }
  });
  return latestJob;
}

function isTerminal(status: string): boolean {
  return status === 'completed' || status === 'failed' || status === 'cancelled';
}
