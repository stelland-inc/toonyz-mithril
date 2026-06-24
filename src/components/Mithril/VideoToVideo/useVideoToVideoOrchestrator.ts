import { useCallback, useEffect, useRef, useState } from 'react';
import { generateCorrelationId } from '@/lib/ai/logger';
import {
  subscribeToProjectJobs,
  JobQueueDocument,
  JobStatus,
} from '../services/firestore/jobQueue';

interface SubmitRestyleJobParams {
  projectId: string;
  sceneIndex: number;
  clipIndex: number;
  referenceVideoUrl: string;
  referenceAudioUrl?: string;
  prompt: string;
  duration: number;
  aspectRatio: '16:9' | '9:16';
  audioMode: 'original' | 'seedance';
  apiKey?: string;
}

interface RestyleBatchJob {
  sceneIndex: number;
  clipIndex: number;
  referenceVideoUrl: string;
  referenceAudioUrl?: string;
  prompt: string;
  duration: number;
  aspectRatio: '16:9' | '9:16';
  audioMode: 'original' | 'seedance';
}

interface SubmitRestyleBatchParams {
  projectId: string;
  jobs: RestyleBatchJob[];
  apiKey?: string;
}

interface SubmitAssembleJobParams {
  projectId: string;
  restyleJobIds: string[];
  audioMode: 'original' | 'seedance';
  audioUrl?: string;
  aspectRatio: '16:9' | '9:16';
}

interface CancelJobParams {
  jobId: string;
  type: 'video_restyle' | 'video_assemble';
}

interface SubmitJobResponse {
  jobId: string;
  status: string;
  createdAt: string;
}

interface SubmitBatchResponse {
  batchId: string;
  jobs: SubmitJobResponse[];
  totalCount: number;
}

export interface V2VUpdate {
  jobId: string;
  type: 'video_restyle' | 'video_assemble';
  status: 'pending' | 'generating' | 'completed' | 'failed' | 'retrying';
  progress: number;
  // restyle-specific
  shotIndex: number;
  segmentIndex: number;
  videoUrl: string | null;
  s3FileName: string | null;
  error?: string;
  // assemble-specific
  assembledVideoUrl: string | null;
  audioUrl: string | null;
  restyleJobIds?: string[];
}

interface UseVideoToVideoOrchestratorOptions {
  projectId: string | null;
  onV2VUpdate?: (update: V2VUpdate) => void;
  enabled?: boolean;
}

/**
 * Map job status to V2V status. Mirrors the video clip status mapping:
 * - pending with retry_count > 0 means retrying after a failure
 */
function mapJobStatusToV2VStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): 'pending' | 'generating' | 'completed' | 'failed' | 'retrying' {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'submitted':
    case 'polling':
    case 'preparing':
    case 'uploading':
      return 'generating';
    case 'completed':
      return 'completed';
    case 'failed':
    case 'cancelled':
      return 'failed';
    default:
      return 'pending';
  }
}

function mapJobToV2VUpdate(job: JobQueueDocument): V2VUpdate {
  return {
    jobId: job.id,
    type: job.type === 'video_assemble' ? 'video_assemble' : 'video_restyle',
    status: mapJobStatusToV2VStatus(job.status, job.retry_count),
    progress: job.progress,
    shotIndex: job.scene_index,
    segmentIndex: job.clip_index,
    videoUrl: job.video_url || null,
    s3FileName: job.s3_file_name || null,
    error: job.error_message,
    assembledVideoUrl: job.assembled_video_url || null,
    audioUrl: job.audio_url || null,
    restyleJobIds: job.restyle_job_ids,
  };
}

/**
 * Hook for integrating with the video-to-video orchestrator backend.
 * Subscribes to real-time status updates for `video_restyle` and `video_assemble`
 * jobs only — regular `video` jobs are explicitly excluded so they never collide.
 *
 * Returns `pendingUpdates` — job updates from the initial Firestore snapshot that
 * arrived before consumer data was loaded. The consumer should apply these once
 * data is ready, then call `clearPendingUpdates()`.
 */
export function useVideoToVideoOrchestrator({
  projectId,
  onV2VUpdate,
  enabled = true,
}: UseVideoToVideoOrchestratorOptions) {
  const unsubscribeRef = useRef<(() => void) | null>(null);
  const onV2VUpdateRef = useRef(onV2VUpdate);
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingUpdates, setPendingUpdates] = useState<V2VUpdate[]>([]);

  const clearPendingUpdates = useCallback(() => {
    setPendingUpdates([]);
  }, []);

  useEffect(() => {
    onV2VUpdateRef.current = onV2VUpdate;
  }, [onV2VUpdate]);

  // Reset state when projectId changes
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    setPendingUpdates([]);
  }, [projectId]);

  // Subscribe to job updates via Firestore
  useEffect(() => {
    if (!enabled || !projectId) {
      return;
    }

    const unsubscribe = subscribeToProjectJobs(projectId, (allJobs: JobQueueDocument[]) => {
      // Only process video-to-video jobs. Explicitly exclude every other type
      // (including 'video' and 'video_splitter') — they share project_id and
      // scene/clip indices and would otherwise corrupt shot state.
      const jobs = allJobs.filter(
        (job) => job.type === 'video_restyle' || job.type === 'video_assemble'
      );

      const isInitial = initialSnapshotRef.current;

      if (isInitial) {
        initialSnapshotRef.current = false;

        // Key by job.id — an assemble job has no unique clip position, so
        // scene_index-clip_index is not a safe dedup key here.
        const latestById = new Map<string, JobQueueDocument>();
        jobs.forEach((job) => {
          if (!job.id) return;
          latestById.set(job.id, job);
        });

        const updates: V2VUpdate[] = [];
        latestById.forEach((job) => {
          const update = mapJobToV2VUpdate(job);
          const isTerminal = update.status === 'completed' || update.status === 'failed';
          if (isTerminal) {
            processedJobIdsRef.current.add(job.id);
          }
          updates.push(update);
        });

        if (updates.length > 0) {
          setPendingUpdates(updates);
        }
        return;
      }

      jobs.forEach((job) => {
        if (!job.id) return;
        if (processedJobIdsRef.current.has(job.id)) return;

        const update = mapJobToV2VUpdate(job);
        onV2VUpdateRef.current?.(update);

        const isTerminal = update.status === 'completed' || update.status === 'failed';
        if (isTerminal) {
          processedJobIdsRef.current.add(job.id);
        }
      });
    });

    unsubscribeRef.current = unsubscribe;

    return () => {
      unsubscribe();
      unsubscribeRef.current = null;
    };
  }, [projectId, enabled]);

  const submitRestyleJob = useCallback(
    async (params: SubmitRestyleJobParams): Promise<SubmitJobResponse> => {
      const response = await fetch('/api/video-restyle/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...params, correlationId: generateCorrelationId() }),
      });

      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'Failed to submit restyle job');
      }
      return data;
    },
    []
  );

  const submitRestyleBatch = useCallback(
    async (params: SubmitRestyleBatchParams): Promise<SubmitBatchResponse> => {
      const response = await fetch('/api/video-restyle/orchestrator/submit-batch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params),
      });

      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'Failed to submit restyle batch');
      }
      return data;
    },
    []
  );

  const submitAssembleJob = useCallback(
    async (params: SubmitAssembleJobParams): Promise<SubmitJobResponse> => {
      const response = await fetch('/api/video-assemble/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params),
      });

      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'Failed to submit assemble job');
      }
      return data;
    },
    []
  );

  const cancelJob = useCallback(async (params: CancelJobParams): Promise<void> => {
    const endpoint =
      params.type === 'video_assemble'
        ? '/api/video-assemble/orchestrator/cancel'
        : '/api/video-restyle/orchestrator/cancel';

    const response = await fetch(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jobId: params.jobId }),
    });

    const data = await response.json();
    if (!response.ok) {
      const msg: string = data.error || '';
      // Already terminal — treat as success since it's no longer running
      if (msg.includes('cannot be cancelled') || msg.includes('already')) return;
      throw new Error(msg || 'Failed to cancel job');
    }
  }, []);

  const getJobStatus = useCallback(
    async (jobId: string, type: 'video_restyle' | 'video_assemble' = 'video_restyle') => {
      const endpoint =
        type === 'video_assemble'
          ? `/api/video-assemble/orchestrator/status?jobId=${jobId}`
          : `/api/video-restyle/orchestrator/status?jobId=${jobId}`;

      const response = await fetch(endpoint);
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'Failed to get job status');
      }
      return data;
    },
    []
  );

  return {
    submitRestyleJob,
    submitRestyleBatch,
    submitAssembleJob,
    cancelJob,
    getJobStatus,
    pendingUpdates,
    clearPendingUpdates,
  };
}
