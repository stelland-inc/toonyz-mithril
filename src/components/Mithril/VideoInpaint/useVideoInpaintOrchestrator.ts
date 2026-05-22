"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import {
  subscribeToProjectVideoInpaintJobs,
  getActiveProjectVideoInpaintJobs,
  JobQueueDocument,
} from "@/components/Mithril/services/firestore/jobQueue";

export type InpaintJobStatus =
  | "idle"
  | "uploading"      // Client-side: uploading video/mask to GCS
  | "pending"
  | "submitted"
  | "polling"
  | "uploading_s3"   // Backend: uploading result to S3
  | "completed"
  | "failed"
  | "cancelled";

export interface InpaintJob {
  jobId: string;
  status: InpaintJobStatus;
  progress: number;
  videoUrl: string | null;
  s3FileName: string | null;
  errorMessage: string | null;
}

function mapDocStatus(doc: JobQueueDocument): InpaintJobStatus {
  switch (doc.status) {
    case "pending": return "pending";
    case "submitted": return "submitted";
    case "polling": return "polling";
    case "uploading": return "uploading_s3";
    case "completed": return "completed";
    case "failed": return "failed";
    case "cancelled": return "cancelled";
    default: return "pending";
  }
}

function docToJob(doc: JobQueueDocument): InpaintJob {
  return {
    jobId: doc.id,
    status: mapDocStatus(doc),
    progress: doc.progress ?? 0,
    videoUrl: doc.video_url ?? null,
    s3FileName: doc.s3_file_name ?? null,
    errorMessage: doc.error_message ?? null,
  };
}

interface UseVideoInpaintOrchestratorOptions {
  projectId: string | null;
}

export function useVideoInpaintOrchestrator({
  projectId,
}: UseVideoInpaintOrchestratorOptions) {
  const [jobs, setJobs] = useState<InpaintJob[]>([]);
  const [pendingUpdates, setPendingUpdates] = useState<JobQueueDocument[]>([]);
  const [isReady, setIsReady] = useState(false);

  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const activeJobsRef = useRef<Map<string, string>>(new Map()); // jobId → status

  // Apply pending updates once the consumer signals it's ready
  const clearPendingUpdates = useCallback(() => {
    setIsReady(true);
  }, []);

  useEffect(() => {
    if (!isReady || pendingUpdates.length === 0) return;

    setPendingUpdates((prev) => {
      if (prev.length > 0) {
        setJobs((current) => {
          const map = new Map(current.map((j) => [j.jobId, j]));
          for (const doc of prev) {
            map.set(doc.id, docToJob(doc));
          }
          return Array.from(map.values());
        });
      }
      return [];
    });
  }, [isReady, pendingUpdates]);

  useEffect(() => {
    if (!projectId) {
      setJobs([]);
      setIsReady(false);
      initialSnapshotRef.current = true;
      processedJobIdsRef.current = new Set();
      activeJobsRef.current = new Map();
      return;
    }

    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobsRef.current = new Map();
    setIsReady(false);

    const unsubscribe = subscribeToProjectVideoInpaintJobs(
      projectId,
      (docs: JobQueueDocument[]) => {
        if (initialSnapshotRef.current) {
          initialSnapshotRef.current = false;

          // On initial snapshot, re-track in-flight jobs + queue completed ones
          for (const doc of docs) {
            const terminalStatuses = ["completed", "failed", "cancelled"];
            if (!terminalStatuses.includes(doc.status)) {
              activeJobsRef.current.set(doc.id, doc.status);
            }
            processedJobIdsRef.current.add(doc.id);
          }

          setPendingUpdates(docs);
          return;
        }

        // Subsequent snapshots
        const updates: JobQueueDocument[] = [];
        for (const doc of docs) {
          if (!processedJobIdsRef.current.has(doc.id)) {
            processedJobIdsRef.current.add(doc.id);
          }
          updates.push(doc);
        }

        if (updates.length > 0) {
          if (isReady) {
            setJobs((current) => {
              const map = new Map(current.map((j) => [j.jobId, j]));
              for (const doc of updates) {
                map.set(doc.id, docToJob(doc));
              }
              return Array.from(map.values());
            });
          } else {
            setPendingUpdates((prev) => [...prev, ...updates]);
          }
        }
      }
    );

    return () => {
      unsubscribe();
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  const submitJob = useCallback(
    async (params: {
      videoGcsUri?: string;
      s3VideoUrl?: string;
      maskGcsUri: string;
      prompt: string;
      aspectRatio: "16:9" | "9:16";
      negativePrompt?: string;
    }): Promise<string> => {
      if (!projectId) throw new Error("No projectId");

      const response = await fetch("/api/video-inpaint/orchestrator/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ projectId, ...params }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Submit failed");

      return data.jobId as string;
    },
    [projectId]
  );

  const cancelJob = useCallback(async (jobId: string): Promise<void> => {
    const response = await fetch("/api/video-inpaint/orchestrator/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jobId }),
    });
    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.error || "Cancel failed");
    }
  }, []);

  return {
    jobs,
    submitJob,
    cancelJob,
    clearPendingUpdates,
    isReady,
  };
}
