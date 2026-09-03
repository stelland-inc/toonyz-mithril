"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  subscribeToProjectStoryAdaptationJobs,
  mapStoryAdaptationJobToUpdate,
  JobQueueDocument,
  StoryAdaptationJobUpdate,
  StoryAdaptationJobStatus,
} from "../../services/firestore/jobQueue";

const TERMINAL_STATUSES: StoryAdaptationJobStatus[] = [
  "completed",
  "failed",
  "cancelled",
];

export interface ComparisonRun {
  withId: string;
  skipId: string;
  partIndex: number;
}

export interface StartComparisonParams {
  text: string;
  partIndex: number;
  genreHint?: string;
  targetDuration?: string;
  customInstruction?: string;
  adaptationMode?: "animation" | "trailer";
  locationEntities?: Array<{ id: string; name: string; description: string }>;
}

interface StartComparisonResult {
  success: boolean;
  error?: string;
}

interface UseAdaptationComparisonOptions {
  projectId: string | null;
  // Series this episode belongs to — the worker reads it back off the job doc
  // for the Series Video Guide (#702) and the character canon (#829). Both arms
  // of the comparison carry it, so the only difference between them stays RAG.
  seriesId?: string;
  customApiKey?: string;
  enabled?: boolean;
}

async function submitOne(
  projectId: string,
  seriesId: string | undefined,
  customApiKey: string | undefined,
  params: StartComparisonParams,
  skipRag: boolean,
  persistResult: boolean
): Promise<{ success: boolean; jobId?: string; error?: string }> {
  try {
    const response = await fetch("/api/story-adaptation/orchestrator/submit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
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
        skipRag,
        persistResult,
        apiKey: customApiKey,
      }),
    });
    const data = await response.json();
    if (!response.ok) {
      return {
        success: false,
        error: data.error || "Failed to submit story adaptation job",
      };
    }
    return { success: true, jobId: data.jobId };
  } catch (error) {
    return {
      success: false,
      error: error instanceof Error ? error.message : "Unknown error",
    };
  }
}

async function cancelOne(jobId: string): Promise<void> {
  try {
    await fetch("/api/story-adaptation/orchestrator/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jobId }),
    });
  } catch {
    // best-effort cancel
  }
}

export function useAdaptationComparison({
  projectId,
  seriesId,
  customApiKey,
  enabled = true,
}: UseAdaptationComparisonOptions) {
  const [comparisonRun, setComparisonRun] = useState<ComparisonRun | null>(null);
  const [withUpdate, setWithUpdate] = useState<StoryAdaptationJobUpdate | null>(null);
  const [skipUpdate, setSkipUpdate] = useState<StoryAdaptationJobUpdate | null>(null);
  const [pendingUpdates, setPendingUpdates] = useState<StoryAdaptationJobUpdate[]>([]);

  // Ref mirror of comparisonRun so the subscription closure reads the latest ids.
  const comparisonRunRef = useRef<ComparisonRun | null>(null);
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());

  const clearPendingUpdates = useCallback(() => {
    setPendingUpdates([]);
  }, []);

  const resetTracking = useCallback(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    setPendingUpdates([]);
    setWithUpdate(null);
    setSkipUpdate(null);
  }, []);

  // Reset everything when project changes.
  useEffect(() => {
    comparisonRunRef.current = null;
    setComparisonRun(null);
    resetTracking();
  }, [projectId, resetTracking]);

  // Keep the ref in sync.
  useEffect(() => {
    comparisonRunRef.current = comparisonRun;
  }, [comparisonRun]);

  // Subscribe to all story_adaptation jobs; filter to the two tracked ids.
  useEffect(() => {
    if (!enabled || !projectId) return;

    const unsubscribe = subscribeToProjectStoryAdaptationJobs(
      projectId,
      (jobs: JobQueueDocument[]) => {
        const run = comparisonRunRef.current;

        const isInitial = initialSnapshotRef.current;
        if (isInitial) {
          initialSnapshotRef.current = false;
          if (!run) return;

          jobs.forEach((job) => {
            if (!job.id) return;
            if (job.id !== run.withId && job.id !== run.skipId) return;
            const update = mapStoryAdaptationJobToUpdate(job);
            const isTerminal = TERMINAL_STATUSES.includes(update.status);

            // Reflect the recovered state into the UI immediately.
            if (job.id === run.withId) {
              setWithUpdate(update);
            } else {
              setSkipUpdate(update);
            }

            if (isTerminal && !processedJobIdsRef.current.has(job.id)) {
              // Queue terminal jobs so the consumer can run one-time side
              // effects (e.g. canonical save) on initial-snapshot recovery.
              processedJobIdsRef.current.add(job.id);
              setPendingUpdates((prev) => [...prev, update]);
            }
          });
          return;
        }

        if (!run) return;

        jobs.forEach((job) => {
          if (!job.id) return;
          if (job.id !== run.withId && job.id !== run.skipId) return;
          const update = mapStoryAdaptationJobToUpdate(job);
          const isTerminal = TERMINAL_STATUSES.includes(update.status);

          if (isTerminal && !processedJobIdsRef.current.has(job.id)) {
            processedJobIdsRef.current.add(job.id);
          }

          if (job.id === run.withId) {
            setWithUpdate(update);
          } else {
            setSkipUpdate(update);
          }
        });
      }
    );

    return () => {
      unsubscribe();
    };
  }, [projectId, enabled]);

  const startComparison = useCallback(
    async (params: StartComparisonParams): Promise<StartComparisonResult> => {
      if (!projectId) {
        return { success: false, error: "No project selected." };
      }

      // Fresh run — reset tracking so prior updates don't leak in.
      resetTracking();
      comparisonRunRef.current = null;
      setComparisonRun(null);

      const withRes = await submitOne(projectId, seriesId, customApiKey, params, false, true);
      if (!withRes.success || !withRes.jobId) {
        return { success: false, error: withRes.error || "Submission failed." };
      }

      const skipRes = await submitOne(projectId, seriesId, customApiKey, params, true, false);
      if (!skipRes.success || !skipRes.jobId) {
        // Cancel the with-context job that already started.
        await cancelOne(withRes.jobId);
        return { success: false, error: skipRes.error || "Submission failed." };
      }

      // The just-submitted jobs may already appear in the FIRST live snapshot.
      // The subscription is still on its initial snapshot until it fires, so
      // mark it as no-longer-initial to forward live updates immediately.
      initialSnapshotRef.current = false;

      const run: ComparisonRun = {
        withId: withRes.jobId,
        skipId: skipRes.jobId,
        partIndex: params.partIndex,
      };
      comparisonRunRef.current = run;
      setComparisonRun(run);

      return { success: true };
    },
    [projectId, seriesId, customApiKey, resetTracking]
  );

  const cancelComparison = useCallback(async () => {
    const run = comparisonRunRef.current;
    if (run) {
      await Promise.all([cancelOne(run.withId), cancelOne(run.skipId)]);
    }
    comparisonRunRef.current = null;
    setComparisonRun(null);
    resetTracking();
  }, [resetTracking]);

  return {
    startComparison,
    cancelComparison,
    comparisonRun,
    withUpdate,
    skipUpdate,
    pendingUpdates,
    clearPendingUpdates,
  };
}
