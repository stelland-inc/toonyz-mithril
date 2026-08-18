"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  subscribeToProjectDirectionAnalysisJobs,
  mapDirectionAnalysisJobToUpdate,
  JobQueueDocument,
  DirectionAnalysisJobUpdate,
  DirectionAnalysisJobStatus,
} from '../../services/firestore/jobQueue';
import { useLanguage } from '@/contexts/LanguageContext';

export type { DirectionAnalysisJobUpdate, DirectionAnalysisJobStatus };

interface SubmitJobParams {
  partIndex?: number;
}

interface SubmitJobResponse {
  success: boolean;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
}

interface UseDirectionAnalysisOrchestratorOptions {
  projectId: string | null;
  customApiKey?: string;
  onJobUpdate?: (update: DirectionAnalysisJobUpdate) => void;
  enabled?: boolean;
}

export function useDirectionAnalysisOrchestrator({
  projectId,
  customApiKey,
  onJobUpdate,
  enabled = true,
}: UseDirectionAnalysisOrchestratorOptions) {
  const { t } = useLanguage();
  const unsubscribeRef = useRef<(() => void) | null>(null);
  const onJobUpdateRef = useRef(onJobUpdate);
  const activeJobIdRef = useRef<string | null>(null);
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingCompletedUpdates, setPendingCompletedUpdates] = useState<DirectionAnalysisJobUpdate[]>([]);

  const clearPendingUpdates = useCallback(() => {
    setPendingCompletedUpdates([]);
  }, []);

  useEffect(() => {
    onJobUpdateRef.current = onJobUpdate;
  }, [onJobUpdate]);

  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobIdRef.current = null;
    setPendingCompletedUpdates([]);
  }, [projectId]);

  useEffect(() => {
    if (!enabled || !projectId) {
      return;
    }

    const unsubscribe = subscribeToProjectDirectionAnalysisJobs(projectId, (jobs: JobQueueDocument[]) => {
      const isInitial = initialSnapshotRef.current;

      if (isInitial) {
        initialSnapshotRef.current = false;

        const terminalStatuses: DirectionAnalysisJobStatus[] = ['completed', 'failed', 'cancelled'];
        const toTimestamp = (job: JobQueueDocument) => {
          const raw = job.updated_at || job.created_at;
          const parsed = raw ? Date.parse(raw) : NaN;
          return Number.isFinite(parsed) ? parsed : 0;
        };

        const latestInFlight = jobs
          .map((job) => ({ job, update: mapDirectionAnalysisJobToUpdate(job) }))
          .filter(({ update }) => !terminalStatuses.includes(update.status))
          .sort((a, b) => toTimestamp(b.job) - toTimestamp(a.job))[0];

        if (latestInFlight) {
          activeJobIdRef.current = latestInFlight.job.id;
          onJobUpdateRef.current?.(latestInFlight.update);
          return;
        }

        const latestTerminal = jobs
          .map((job) => ({ job, update: mapDirectionAnalysisJobToUpdate(job) }))
          .filter(({ update }) => terminalStatuses.includes(update.status))
          .sort((a, b) => toTimestamp(b.job) - toTimestamp(a.job))[0];

        if (latestTerminal && !processedJobIdsRef.current.has(latestTerminal.job.id)) {
          processedJobIdsRef.current.add(latestTerminal.job.id);
          setPendingCompletedUpdates(prev => [...prev, latestTerminal.update]);
        }
        return;
      }

      jobs.forEach((job) => {
        if (!job.id) return;
        const update = mapDirectionAnalysisJobToUpdate(job);
        const isTracked = activeJobIdRef.current === job.id;
        const terminalStatuses: DirectionAnalysisJobStatus[] = ['completed', 'failed', 'cancelled'];
        const isTerminal = terminalStatuses.includes(update.status);

        if (isTracked) {
          if (isTerminal && !processedJobIdsRef.current.has(job.id)) {
            processedJobIdsRef.current.add(job.id);
            activeJobIdRef.current = null;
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

  const submitJob = useCallback(async (params: SubmitJobParams = {}): Promise<SubmitJobResponse> => {
    try {
      const response = await fetch('/api/direction-analysis/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId,
          partIndex: params.partIndex,
          apiKey: customApiKey,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        return { success: false, error: data.error || t('direction_analysis_submit_job_failed') };
      }

      activeJobIdRef.current = data.jobId;
      return { success: true, jobId: data.jobId, status: data.status, createdAt: data.createdAt };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : t('direction_analysis_unknown_error') };
    }
  }, [projectId, customApiKey, t]);

  const cancelJob = useCallback(async (jobId: string): Promise<{ success: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/direction-analysis/orchestrator/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jobId }),
      });

      const data = await response.json();

      if (!response.ok) {
        return { success: false, error: data.error || t('direction_analysis_cancel_job_failed') };
      }

      activeJobIdRef.current = null;
      return { success: true };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : t('direction_analysis_unknown_error') };
    }
  }, [t]);

  return {
    submitJob,
    cancelJob,
    pendingCompletedUpdates,
    clearPendingUpdates,
  };
}
