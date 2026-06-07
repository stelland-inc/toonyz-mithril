"use client";

import { useEffect, useRef } from "react";
import {
  subscribeToProjectDirectionAnalysisJobs,
  mapDirectionAnalysisJobToUpdate,
} from "../services/firestore/jobQueue";
import type { JobQueueDocument } from "../services/firestore/jobQueue";

/**
 * Subscribes to direction analysis job updates for the current project.
 * On completion, triggers a full reload of Firestore data so clip
 * directionAnalysis fields become visible in the storyboard.
 *
 * Owns `initialSnapshotRef` and `processedJobIdsRef` internally.
 */
export function useDirectionAnalysisSubscription(
  currentProjectId: string | null,
  loadFromFirestore: () => Promise<void>
): void {
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());

  // Reset tracking state when project changes
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
  }, [currentProjectId]);

  useEffect(() => {
    if (!currentProjectId) return;

    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();

    const unsubscribe = subscribeToProjectDirectionAnalysisJobs(
      currentProjectId,
      (jobs: JobQueueDocument[]) => {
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
      unsubscribe();
    };
  }, [currentProjectId, loadFromFirestore]);
}
