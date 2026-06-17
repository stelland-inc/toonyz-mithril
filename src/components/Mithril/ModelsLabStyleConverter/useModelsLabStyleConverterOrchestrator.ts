"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import { ProcessingStatus, AppConfig } from '../StyleConverter/types';
import {
  subscribeToSessionModelsLabStyleConverterJobs,
  mapStyleConverterJobToUpdate,
  getActiveSessionModelsLabStyleConverterJobs,
  type JobQueueDocument,
} from '../services/firestore/jobQueue';
import { compressImage } from '../ImageToVideo/ImageToScriptWriter/utils/imageCompression';
import { useMithrilAuth } from '../auth/MithrilAuthContext';

// ── Local helpers ─────────────────────────────────────────────────────────────

function getLatestJobsByPanel(
  jobs: JobQueueDocument[],
): JobQueueDocument[] {
  const latestJobs = new Map<string, JobQueueDocument>();

  for (const job of jobs) {
    const panelId = job.panel_id || '';
    if (!panelId) continue;

    const current = latestJobs.get(panelId);
    if (!current) {
      latestJobs.set(panelId, job);
      continue;
    }

    const currentTime = Date.parse(current.updated_at || current.created_at || '');
    const nextTime = Date.parse(job.updated_at || job.created_at || '');
    if (Number.isNaN(currentTime) || nextTime >= currentTime) {
      latestJobs.set(panelId, job);
    }
  }

  return Array.from(latestJobs.values());
}

function mapBackendStatus(status: string): ProcessingStatus {
  switch (status) {
    case 'completed': return ProcessingStatus.Success;
    case 'failed':
    case 'cancelled': return ProcessingStatus.Error;
    default: return ProcessingStatus.Pending;
  }
}

// ── Public types ──────────────────────────────────────────────────────────────

export interface PendingStyleUpdate {
  panelId: string;
  jobId: string;
  uiStatus: ProcessingStatus;
  imageUrl?: string;
  error?: string;
  progress?: number;
}

interface Props {
  projectId: string | null;
  sessionId: string;
  config: AppConfig;
  onPanelUpdate: (panelId: string, update: {
    uiStatus: ProcessingStatus;
    imageUrl?: string;
    error?: string;
    progress?: number;
    jobId?: string;
  }) => void;
  onFirestorePersist?: (panelId: string, update: {
    status: ProcessingStatus;
    resultImageRef?: string;
    error?: string;
  }) => void;
}

interface Return {
  submitSinglePanel: (panelId: string, panelData: {
    file?: File;
    originalImageRef?: string;
    fileName?: string;
    prompt?: string;
  }) => Promise<void>;
  cancelPanel: (panelId: string) => void;
  cancelAll: () => Promise<void>;
  pendingUpdates: PendingStyleUpdate[];
  clearPendingUpdates: () => void;
  activeJobsRef: React.MutableRefObject<Map<string, string>>;
  setRestoredWithResult: (ids: Set<string>) => void;
  isProcessing: boolean;
}

// ── Hook ──────────────────────────────────────────────────────────────────────

export function useModelsLabStyleConverterOrchestrator({
  projectId,
  sessionId,
  config,
  onPanelUpdate,
  onFirestorePersist,
}: Props): Return {
  const { refreshSession } = useMithrilAuth();

  // ── Refs ──────────────────────────────────────────────────────────────────
  const activeJobsRef = useRef<Map<string, string>>(new Map());
  const cancelledJobsRef = useRef<Set<string>>(new Set());
  const restoredWithResultRef = useRef<Set<string>>(new Set());
  const cancelBatchRef = useRef(false);
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());

  // ── State ─────────────────────────────────────────────────────────────────
  const [pendingUpdates, setPendingUpdates] = useState<PendingStyleUpdate[]>([]);
  const [isProcessing, setIsProcessing] = useState(false);

  // ── Stable callbacks ──────────────────────────────────────────────────────
  const clearPendingUpdates = useCallback(() => setPendingUpdates([]), []);

  const setRestoredWithResult = useCallback((ids: Set<string>) => {
    restoredWithResultRef.current = new Set(ids);
  }, []);

  // ── Reset on sessionId change ─────────────────────────────────────────────
  useEffect(() => {
    if (!sessionId) return;
    processedJobIdsRef.current = new Set();
    cancelledJobsRef.current = new Set();
    activeJobsRef.current = new Map();
    setPendingUpdates([]);
    initialSnapshotRef.current = true;
    const t = setTimeout(() => {
      initialSnapshotRef.current = false;
    }, 0);
    return () => clearTimeout(t);
  }, [sessionId]);

  // ── Firestore subscription ─────────────────────────────────────────────────
  useEffect(() => {
    if (!sessionId) return;

    const unsubscribe = subscribeToSessionModelsLabStyleConverterJobs(sessionId, (jobs) => {
      const latestJobs = getLatestJobsByPanel(jobs);

      const isInitial = initialSnapshotRef.current;
      if (isInitial) {
        initialSnapshotRef.current = false;
        // Re-adopt in-flight jobs on initial snapshot
        void getActiveSessionModelsLabStyleConverterJobs(sessionId).then((activeJobs) => {
          for (const job of activeJobs) {
            const panelId = job.panel_id || '';
            if (panelId && job.id) {
              activeJobsRef.current.set(panelId, job.id);
            }
          }
        });
      }

      const pendingToQueue: PendingStyleUpdate[] = [];

      latestJobs.forEach((job) => {
        const update = mapStyleConverterJobToUpdate(job);
        const uiStatus = mapBackendStatus(update.status);
        const trackedJobId = activeJobsRef.current.get(update.panelId);
        const isCancelled = cancelledJobsRef.current.has(update.jobId);

        if (isCancelled) return;
        if (trackedJobId && trackedJobId !== update.jobId) return;

        if (update.panelId && update.jobId) {
          activeJobsRef.current.set(update.panelId, update.jobId);
        }

        const hasRestoredResult = restoredWithResultRef.current.has(update.panelId);

        // Dedup terminal updates
        const terminalStatuses = ['completed', 'failed', 'cancelled'];
        if (terminalStatuses.includes(update.status)) {
          const dedupeKey = `${update.jobId}:${update.status}`;
          if (processedJobIdsRef.current.has(dedupeKey)) return;
          processedJobIdsRef.current.add(dedupeKey);
        }

        const panelUpdate = {
          panelId: update.panelId,
          jobId: update.jobId,
          uiStatus,
          imageUrl: (!hasRestoredResult && update.imageUrl) ? update.imageUrl : undefined,
          error: uiStatus === ProcessingStatus.Error ? update.error : undefined,
          progress: update.progress,
        };

        if (isInitial) {
          pendingToQueue.push(panelUpdate);
        } else {
          onPanelUpdate(update.panelId, {
            uiStatus,
            imageUrl: panelUpdate.imageUrl,
            error: panelUpdate.error,
            progress: update.progress,
            jobId: update.jobId,
          });
          if (onFirestorePersist) {
            onFirestorePersist(update.panelId, {
              status: uiStatus,
              ...(!hasRestoredResult && update.imageUrl ? { resultImageRef: update.imageUrl } : {}),
              error: update.error,
            });
          }
        }
      });

      if (isInitial && pendingToQueue.length > 0) {
        setPendingUpdates((prev) => [...prev, ...pendingToQueue]);
      }

      const activeStatuses = ['pending', 'preparing', 'generating', 'uploading', 'retrying'];
      const hasActive = latestJobs.some((j) => activeStatuses.includes(j.status));
      if (!hasActive) {
        setIsProcessing(false);
      }
    });

    return () => unsubscribe();
  // onPanelUpdate and onFirestorePersist are intentionally excluded to avoid
  // subscription churn from inline arrow functions in parent.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  // ── submitSinglePanel ──────────────────────────────────────────────────────
  const submitSinglePanel = useCallback(async (
    panelId: string,
    panelData: {
      file?: File;
      originalImageRef?: string;
      fileName?: string;
      prompt?: string;
    },
  ) => {
    restoredWithResultRef.current.delete(panelId);

    try {
      let file = panelData.file;
      if (!file) {
        if (!panelData.originalImageRef) return;
        const res = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(panelData.originalImageRef)}`);
        if (!res.ok) throw new Error('Failed to fetch panel image');
        const blob = await res.blob();
        file = new File([blob], panelData.fileName ?? '', { type: blob.type || 'image/jpeg' });
      }

      const imageBase64 = await compressImage(file, 1500, 0.8);
      const mimeType = 'image/jpeg';
      const prompts = panelData.prompt?.trim() || 'masterpiece, best quality, detailed illustration, anime style';

      const response = await fetch('/api/modelslab-style-converter/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId: projectId || 'default',
          sessionId,
          panelId,
          fileName: panelData.fileName ?? file.name,
          imageBase64,
          mimeType,
          prompts,
          targetAspectRatio: config.targetAspectRatio,
        }),
      });

      const responseText = await response.text();
      let data: { jobId?: string; error?: string };
      try {
        data = JSON.parse(responseText);
      } catch {
        throw new Error(responseText || `Submit failed (${response.status})`);
      }

      if (response.status === 401) {
        await refreshSession();
        throw new Error('Session expired. Please log in again.');
      }
      if (!response.ok) throw new Error(data.error || `Submit failed (${response.status})`);

      if (data.jobId) {
        activeJobsRef.current.set(panelId, data.jobId);
      }
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : 'Unknown error';
      onPanelUpdate(panelId, { uiStatus: ProcessingStatus.Error, error: message });
    }
  }, [config.targetAspectRatio, projectId, sessionId, refreshSession, onPanelUpdate]);

  // ── cancelPanel ───────────────────────────────────────────────────────────
  const cancelPanel = useCallback((panelId: string) => {
    const jobId = activeJobsRef.current.get(panelId);
    if (jobId) {
      cancelledJobsRef.current.add(jobId);
      fetch('/api/modelslab-style-converter/orchestrator/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jobId }),
      }).catch(() => undefined);
      activeJobsRef.current.delete(panelId);
    }
  }, []);

  // ── cancelAll ─────────────────────────────────────────────────────────────
  const cancelAll = useCallback(async () => {
    cancelBatchRef.current = true;

    const cancelPromises: Promise<void>[] = [];
    activeJobsRef.current.forEach((jobId) => {
      cancelPromises.push(
        fetch('/api/modelslab-style-converter/orchestrator/cancel', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ jobId }),
        }).then(() => undefined).catch(() => undefined)
      );
    });
    await Promise.all(cancelPromises);
    activeJobsRef.current.clear();
    setIsProcessing(false);
  }, []);

  return {
    submitSinglePanel,
    cancelPanel,
    cancelAll,
    pendingUpdates,
    clearPendingUpdates,
    activeJobsRef,
    setRestoredWithResult,
    isProcessing,
  };
}
