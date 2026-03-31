"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { subscribeToCharacter3dJob } from "@/components/Mithril/services/firestore/jobQueue";
import type { Character3dJob } from "../types";
import type { JobQueueDocument } from "@/components/Mithril/services/firestore/jobQueue";
import { useMithrilAuth } from "@/components/Mithril/auth/MithrilAuthContext";

type UIStage =
  | "idle"
  | "uploading"
  | "generating"
  | "quality_gate"
  | "rigging"
  | "completed"
  | "error";

export interface Use3dCharacterGenReturn {
  stage: UIStage;
  job: Character3dJob | null;
  uploadedImageUrl: string | null;
  error: string | null;
  handleImageUpload: (file: File) => Promise<void>;
  handleSubmitGeneration: () => Promise<void>;
  handleApprove: () => Promise<void>;
  handleRegenerate: () => void;
  handleDownload: () => void;
  handleReset: () => void;
}

type Character3dFirestoreDoc = JobQueueDocument & {
  pipeline_stage?: string;
  mesh_glb_url?: string | null;
  rigged_glb_url?: string | null;
  final_glb_url?: string | null;
  animation_ids?: string[];
};

function docToJob(raw: JobQueueDocument): Character3dJob {
  const doc = raw as Character3dFirestoreDoc;
  return {
    id: doc.id,
    status: doc.status as Character3dJob["status"],
    pipelineStage: (doc.pipeline_stage as Character3dJob["pipelineStage"]) ?? "generation",
    progress: doc.progress,
    sourceImageUrl: doc.image_url ?? null,
    meshGlbUrl: doc.mesh_glb_url ?? null,
    riggedGlbUrl: doc.rigged_glb_url ?? null,
    finalGlbUrl: doc.final_glb_url ?? null,
    animationIds: doc.animation_ids ?? [],
    errorMessage: doc.error_message ?? null,
    createdAt: doc.created_at,
    updatedAt: doc.updated_at,
  };
}

export function use3dCharacterGen(): Use3dCharacterGenReturn {
  const { user } = useMithrilAuth();

  const [stage, setStage] = useState<UIStage>("idle");
  const [job, setJob] = useState<Character3dJob | null>(null);
  const [uploadedImageUrl, setUploadedImageUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const jobIdRef = useRef<string | null>(null);
  const unsubscribeRef = useRef<(() => void) | null>(null);

  // Clean up Firestore listener on unmount
  useEffect(() => {
    return () => {
      unsubscribeRef.current?.();
    };
  }, []);

  const _subscribeToJob = useCallback((jobId: string) => {
    unsubscribeRef.current?.();
    unsubscribeRef.current = subscribeToCharacter3dJob(jobId, (doc) => {
      const updatedJob = docToJob(doc);
      setJob(updatedJob);

      switch (updatedJob.status) {
        case "pending":
        case "preparing":
        case "generating":
        case "polling":
          setStage("generating");
          break;
        case "quality_gate":
          setStage("quality_gate");
          break;
        case "rigging":
        case "uploading":
          setStage("rigging");
          break;
        case "completed":
          setStage("completed");
          break;
        case "failed":
        case "cancelled":
          setError(updatedJob.errorMessage ?? "Job failed");
          setStage("error");
          break;
      }
    });
  }, []);

  const handleImageUpload = useCallback(async (file: File) => {
    setError(null);
    setStage("uploading");

    try {
      const userId = user?.id ?? "anonymous";
      const key = `mithril/character-3d-uploads/${userId}/${crypto.randomUUID()}.png`;

      const presignRes = await fetch("/api/mithril/s3/presign", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key, contentType: file.type || "image/png" }),
      });
      const presignData = await presignRes.json();
      if (!presignRes.ok) throw new Error(presignData.error || "Failed to get upload URL");

      const uploadRes = await fetch(presignData.presignedUrl, {
        method: "PUT",
        headers: { "Content-Type": file.type || "image/png" },
        body: file,
      });
      if (!uploadRes.ok) throw new Error("Failed to upload image to S3");

      setUploadedImageUrl(presignData.fileUrl);
      setStage("idle");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
      setStage("error");
    }
  }, [user]);

  const handleSubmitGeneration = useCallback(async () => {
    if (!uploadedImageUrl) return;

    setError(null);
    setStage("generating");

    try {
      const sessionId = user?.id ?? crypto.randomUUID();

      const res = await fetch("/api/tools/character-3d/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sourceImageUrl: uploadedImageUrl, sessionId }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to submit generation job");

      const { jobId } = data;
      jobIdRef.current = jobId;
      _subscribeToJob(jobId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Submission failed");
      setStage("error");
    }
  }, [uploadedImageUrl, user, _subscribeToJob]);

  const handleApprove = useCallback(async () => {
    const jobId = jobIdRef.current;
    if (!jobId) return;

    setStage("rigging");
    setError(null);

    try {
      const sessionId = user?.id ?? crypto.randomUUID();

      const res = await fetch("/api/tools/character-3d/rig", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ jobId, sessionId }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to approve quality gate");
      // Firestore listener continues on same jobId — no re-subscribe needed
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed");
      setStage("error");
    }
  }, [user]);

  const handleRegenerate = useCallback(() => {
    unsubscribeRef.current?.();
    unsubscribeRef.current = null;
    jobIdRef.current = null;
    setJob(null);
    setStage("idle");
    setError(null);
    // Keep uploadedImageUrl so user can regenerate without re-uploading
  }, []);

  const handleDownload = useCallback(() => {
    const url = job?.finalGlbUrl;
    if (!url) return;
    const a = document.createElement("a");
    a.href = url;
    a.download = "character-rigged.glb";
    a.click();
  }, [job]);

  const handleReset = useCallback(() => {
    unsubscribeRef.current?.();
    unsubscribeRef.current = null;
    jobIdRef.current = null;
    setJob(null);
    setStage("idle");
    setError(null);
    setUploadedImageUrl(null);
  }, []);

  return {
    stage,
    job,
    uploadedImageUrl,
    error,
    handleImageUpload,
    handleSubmitGeneration,
    handleApprove,
    handleRegenerate,
    handleDownload,
    handleReset,
  };
}
