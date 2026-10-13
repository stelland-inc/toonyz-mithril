"use client";

import { useEffect, useRef, useState } from "react";
import {
  subscribeToProjectDirectionAnalysisJobs,
  mapDirectionAnalysisJobToUpdate,
} from "../services/firestore/jobQueue";
import type { JobQueueDocument } from "../services/firestore/jobQueue";

// Same orphan rule as useStoryboardSubscription: the query returns every DA job the
// project ever had, so a job a crashed worker never marked terminal would otherwise
// lock video prompts forever. No progress in this long = dead.
export const DA_STALE_JOB_MS = 15 * 60 * 1000;

const parseTs = (s: string | undefined): number => {
  const t = s ? Date.parse(s) : NaN;
  return Number.isNaN(t) ? 0 : t;
};

/** Last time the job showed progress (`updated_at`, else `created_at`), 0 if unknown. */
const lastActivity = (job: JobQueueDocument): number => parseTs(job.updated_at) || parseTs(job.created_at);

/** Non-terminal and progressed within `DA_STALE_JOB_MS`. */
export function isDirectionAnalysisJobLive(job: JobQueueDocument, now: number): boolean {
  const status = mapDirectionAnalysisJobToUpdate(job).status;
  if (status === "completed" || status === "failed" || status === "cancelled") return false;
  const last = lastActivity(job);
  return last !== 0 && now - last <= DA_STALE_JOB_MS;
}

/**
 * Subscribes to direction analysis job updates for the current project.
 * On completion, triggers a full reload of Firestore data so clip
 * directionAnalysis fields become visible in the storyboard.
 *
 * Owns `initialSnapshotRef` and `processedJobIdsRef` internally.
 * Returns `isRunning`: true while any job in the latest snapshot (initial
 * included) is live — DA overwrites clip video prompts, so editors lock on it.
 */
export function useDirectionAnalysisSubscription(
  currentProjectId: string | null,
  loadFromFirestore: () => Promise<void>
): boolean {
  const [isRunning, setIsRunning] = useState(false);
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());

  // Reset tracking state when project changes
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
  }, [currentProjectId]);

  useEffect(() => {
    setIsRunning(false);
    if (!currentProjectId) return;
    // A live job that stops sending snapshots still has to unlock once it goes stale,
    // so re-check when the earliest live job would cross the threshold.
    let staleTimer: ReturnType<typeof setTimeout> | undefined;
    const evaluateRunning = (jobs: JobQueueDocument[]) => {
      clearTimeout(staleTimer);
      const now = Date.now();
      const live = jobs.filter((job) => isDirectionAnalysisJobLive(job, now));
      setIsRunning(live.length > 0);
      if (live.length === 0) return;
      const nextExpiry = Math.min(...live.map((job) => lastActivity(job) + DA_STALE_JOB_MS));
      staleTimer = setTimeout(() => evaluateRunning(jobs), Math.max(0, nextExpiry - now) + 1000);
    };

    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();

    const unsubscribe = subscribeToProjectDirectionAnalysisJobs(
      currentProjectId,
      (jobs: JobQueueDocument[]) => {
        evaluateRunning(jobs);
        const isInitial = initialSnapshotRef.current;
        initialSnapshotRef.current = false;

        if (isInitial) {
          // Seed processed set so we don't reload on the first snapshot —
          // loadFromFirestore() already ran on mount and has current data.
          jobs.forEach((job) => {
            const update = mapDirectionAnalysisJobToUpdate(job);
            if (
              update.status === "completed" ||
              update.status === "failed" ||
              update.status === "cancelled"
            ) {
              processedJobIdsRef.current.add(job.id);
            }
          });
          return;
        }

        jobs.forEach((job) => {
          if (!job.id || processedJobIdsRef.current.has(job.id)) return;
          const update = mapDirectionAnalysisJobToUpdate(job);
          if (update.status === "completed") {
            processedJobIdsRef.current.add(job.id);
            void loadFromFirestore();
          } else if (update.status === "failed" || update.status === "cancelled") {
            processedJobIdsRef.current.add(job.id);
          }
        });
      }
    );

    return () => {
      clearTimeout(staleTimer);
      unsubscribe();
    };
  }, [currentProjectId, loadFromFirestore]);

  return isRunning;
}
