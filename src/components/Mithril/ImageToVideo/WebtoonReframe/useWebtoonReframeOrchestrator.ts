import { useCallback, useEffect, useRef, useState, type Dispatch } from 'react';
import {
  subscribeToProjectWebtoonPanelJobs,
  mapJobStatusToWebtoonStatus,
  JobQueueDocument,
} from '../../services/firestore/jobQueue';
import type { WebtoonReframeAction } from './reducer';
import type { BubbleItem, PanelBBox } from './types';

export interface WebtoonJobUpdate {
  jobId: string;
  jobType: 'webtoon_bubble_detect' | 'webtoon_panel';
  status: string;
  progress: number;
  // bubble-detect fields
  pageIndex?: number;
  bubbles?: BubbleItem[];
  // reframe fields
  panelIndex?: number;
  reframedImageRef?: string;
  imageUrl?: string;
  error?: string;
}

function mapJobToUpdate(job: JobQueueDocument): WebtoonJobUpdate {
  const jobType = (job.type === 'webtoon_bubble_detect' ? 'webtoon_bubble_detect' : 'webtoon_panel') as
    | 'webtoon_bubble_detect'
    | 'webtoon_panel';
  return {
    jobId: job.id,
    jobType,
    status: mapJobStatusToWebtoonStatus(job.status, job.retry_count),
    progress: job.progress,
    pageIndex: job.page_index,
    panelIndex: job.clip_index,
    reframedImageRef: (job as JobQueueDocument & { webtoon_reframed_image_ref?: string }).webtoon_reframed_image_ref,
    imageUrl: job.image_url,
    error: job.error_message,
  };
}

// Key a job to its panel (reframe) or page (bubble-detect). Each key may have
// MANY job docs — every reframe/retry creates a new one — so state must be driven
// only by the latest job per key.
function keyForJob(job: JobQueueDocument): string {
  return job.type === 'webtoon_bubble_detect'
    ? `bubble_${job.page_index ?? job.id}`
    : `panel_${job.clip_index ?? job.id}`;
}

function computeLatestByKey(jobs: JobQueueDocument[]): Map<string, JobQueueDocument> {
  const latestByKey = new Map<string, JobQueueDocument>();
  jobs.forEach((job) => {
    if (!job.id) return;
    const key = keyForJob(job);
    const existing = latestByKey.get(key);
    if (
      !existing ||
      (job.created_at && existing.created_at && job.created_at > existing.created_at)
    ) {
      latestByKey.set(key, job);
    }
  });
  return latestByKey;
}

interface UseWebtoonReframeOrchestratorOptions {
  projectId: string | null;
  dispatch: Dispatch<WebtoonReframeAction>;
  onBubbleDetectComplete?: (pageIndex: number, jobId: string) => Promise<void>;
  enabled?: boolean;
}

/**
 * Orchestrator hook for webtoon_bubble_detect and webtoon_panel job types.
 * Implements the standard orchestrator-hook machinery:
 *   - initialSnapshotRef — detect first Firestore snapshot
 *   - processedJobIdsRef — avoid duplicate forwarding
 *   - pendingUpdates + clearPendingUpdates — queue updates for consumer to apply once data is ready
 *   - Reset all on projectId change
 */
export function useWebtoonReframeOrchestrator({
  projectId,
  dispatch,
  onBubbleDetectComplete,
  enabled = true,
}: UseWebtoonReframeOrchestratorOptions) {
  const unsubscribeRef = useRef<(() => void) | null>(null);
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingUpdates, setPendingUpdates] = useState<WebtoonJobUpdate[]>([]);

  const onBubbleDetectCompleteRef = useRef(onBubbleDetectComplete);
  useEffect(() => {
    onBubbleDetectCompleteRef.current = onBubbleDetectComplete;
  }, [onBubbleDetectComplete]);

  const clearPendingUpdates = useCallback(() => {
    setPendingUpdates([]);
  }, []);

  // Reset on projectId change
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    setPendingUpdates([]);
  }, [projectId]);

  const applyUpdate = useCallback(
    (update: WebtoonJobUpdate) => {
      if (update.jobType === 'webtoon_bubble_detect') {
        if (update.pageIndex !== undefined) {
          dispatch({
            type: 'UPDATE_PAGE',
            pageIndex: update.pageIndex,
            updates: {
              bubbleStatus: update.status,
              bubbleJobId: update.jobId,
            },
          });
          if (update.status === 'completed' && update.pageIndex !== undefined) {
            onBubbleDetectCompleteRef.current?.(update.pageIndex, update.jobId);
          }
        }
      } else {
        // webtoon_panel
        if (update.panelIndex !== undefined) {
          dispatch({
            type: 'UPDATE_PANEL',
            panelIndex: update.panelIndex,
            updates: {
              reframeStatus: update.status,
              reframeJobId: update.jobId,
              ...(update.reframedImageRef ? { reframedImageRef: update.reframedImageRef } : {}),
              ...(update.imageUrl ? { imageUrl: update.imageUrl } : {}),
            },
          });
        }
      }
    },
    [dispatch]
  );

  // Subscribe to Firestore job-queue updates
  useEffect(() => {
    if (!enabled || !projectId) return;

    const unsubscribe = subscribeToProjectWebtoonPanelJobs(
      projectId,
      (jobs: JobQueueDocument[]) => {
        const isInitial = initialSnapshotRef.current;

        // Only the LATEST job per key drives panel/page state. A panel accumulates
        // many job docs (every reframe/retry adds one); applying a superseded
        // completed job would overwrite the panel with a stale OLD reframe result.
        const latestByKey = computeLatestByKey(jobs);
        const latestIds = new Set<string>();
        latestByKey.forEach((job) => { if (job.id) latestIds.add(job.id); });

        // Permanently suppress every superseded historical job so a later snapshot
        // (e.g. triggered by clicking Reframe on ONE panel) can never replay them
        // onto other panels.
        jobs.forEach((job) => {
          if (job.id && !latestIds.has(job.id)) {
            processedJobIdsRef.current.add(job.id);
          }
        });

        if (isInitial) {
          initialSnapshotRef.current = false;

          // On initial snapshot: queue latest-per-key as pendingUpdates
          const updates: WebtoonJobUpdate[] = [];
          latestByKey.forEach((job) => {
            const update = mapJobToUpdate(job);
            const isTerminal =
              update.status === 'completed' ||
              update.status === 'failed' ||
              update.status === 'cancelled';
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

        // Subsequent snapshots: apply only the latest job per key, once each.
        latestByKey.forEach((job) => {
          if (!job.id) return;
          if (processedJobIdsRef.current.has(job.id)) return;

          const update = mapJobToUpdate(job);
          applyUpdate(update);

          const isTerminal =
            update.status === 'completed' ||
            update.status === 'failed' ||
            update.status === 'cancelled';
          if (isTerminal) {
            processedJobIdsRef.current.add(job.id);
          }
        });
      }
    );

    unsubscribeRef.current = unsubscribe;

    return () => {
      unsubscribe();
      unsubscribeRef.current = null;
    };
  }, [projectId, enabled, applyUpdate]);

  const submitBubbleDetectJob = useCallback(
    async (params: {
      projectId: string;
      pageIndex: number;
      pageImageRef: string;
      panelBboxes: PanelBBox[];
      apiKey?: string;
    }): Promise<{ jobId: string; status: string; createdAt: string }> => {
      const response = await fetch(
        '/api/webtoon-bubble-detect/orchestrator/submit',
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(params),
        }
      );
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'Failed to submit bubble detect job');
      }
      return data;
    },
    []
  );

  const submitReframeJob = useCallback(
    async (params: {
      projectId: string;
      panelIndex: number;
      pageIndex: number;
      sourceImageRef: string;
      targetWidth: number;
      targetAspectRatio: number;
      stylePrompt: string;
      bubbles?: BubbleItem[];
      apiKey?: string;
      isNsfw?: boolean;
    }): Promise<{ jobId: string; status: string; createdAt: string }> => {
      const response = await fetch(
        '/api/webtoon-reframe/orchestrator/submit',
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            ...params,
            isNsfw: params.isNsfw ?? false,
          }),
        }
      );
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'Failed to submit reframe job');
      }
      return data;
    },
    []
  );

  const cancelJob = useCallback(
    async (jobId: string, type: 'bubble' | 'reframe'): Promise<void> => {
      const endpoint =
        type === 'bubble'
          ? '/api/webtoon-bubble-detect/orchestrator/cancel'
          : '/api/webtoon-reframe/orchestrator/cancel';
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jobId }),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'Failed to cancel job');
      }
    },
    []
  );

  const fetchBubbleDetectStatus = useCallback(
    async (
      jobId: string
    ): Promise<{
      jobId: string;
      status: string;
      pageIndex?: number;
      bubbles?: BubbleItem[];
    }> => {
      const response = await fetch(
        `/api/webtoon-bubble-detect/orchestrator/status?jobId=${encodeURIComponent(jobId)}`
      );
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'Failed to get bubble detect status');
      }
      return data;
    },
    []
  );

  return {
    pendingUpdates,
    clearPendingUpdates,
    applyUpdate,
    submitBubbleDetectJob,
    submitReframeJob,
    cancelJob,
    fetchBubbleDetectStatus,
  };
}
