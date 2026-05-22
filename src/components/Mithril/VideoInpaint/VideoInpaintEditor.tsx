"use client";

import { useRef, useState, useCallback, useEffect } from "react";
import MaskCanvas from "./MaskCanvas";
import type { MaskCanvasHandle } from "./MaskCanvas";
import { useVideoInpaintOrchestrator } from "./useVideoInpaintOrchestrator";

type Step = "upload" | "mask" | "prompt" | "processing";

const MAX_VIDEO_SIZE_MB = 100;

interface VideoInpaintEditorProps {
  projectId: string;
  /** Pre-load a video from a URL (e.g. an already-generated clip). Skips the upload step. */
  initialVideoUrl?: string;
  /** Called with the resulting video URL when a job completes and the user clicks "Apply". */
  onComplete?: (videoUrl: string, s3FileName?: string | null) => void | Promise<void>;
}

export default function VideoInpaintEditor({ projectId, initialVideoUrl, onComplete }: VideoInpaintEditorProps) {
  const [step, setStep] = useState<Step>(initialVideoUrl ? "mask" : "upload");
  const [videoFile, setVideoFile] = useState<File | null>(null);
  const [videoGcsUri, setVideoGcsUri] = useState<string | null>(null);
  const [maskGcsUri, setMaskGcsUri] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("");
  const [negativePrompt, setNegativePrompt] = useState("");
  const [aspectRatio, setAspectRatio] = useState<"16:9" | "9:16">("16:9");
  const [uploadProgress, setUploadProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);

  const maskRef = useRef<MaskCanvasHandle>(null);
  const { jobs, submitJob, cancelJob, clearPendingUpdates } =
    useVideoInpaintOrchestrator({ projectId });

  const activeJob = jobs.find((j) => j.jobId === activeJobId) ?? null;

  // Signal ready on mount so any pending Firestore updates are applied immediately
  useEffect(() => {
    clearPendingUpdates();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── Step 1: Upload video ───────────────────────────────────────────────────
  const handleVideoSelect = useCallback(
    async (file: File) => {
      setError(null);

      if (file.size > MAX_VIDEO_SIZE_MB * 1024 * 1024) {
        setError(`Video must be under ${MAX_VIDEO_SIZE_MB} MB`);
        return;
      }

      setVideoFile(file);
      setUploadProgress(0);

      // Normalize content type once — must be identical at signing time and upload time
      const contentType = file.type || (file.name.endsWith(".mov") ? "video/quicktime" : "video/mp4");

      try {
        // 1. Get a signed GCS upload URL
        const signedRes = await fetch("/api/video-inpaint/gcs/signed-url", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            projectId,
            fileName: file.name,
            contentType,
            fileType: "video",
          }),
        });
        const signedData = await signedRes.json();
        if (!signedRes.ok) throw new Error(signedData.error || "Failed to get upload URL");

        // 2. Upload directly to GCS using XHR so we get progress events
        await new Promise<void>((resolve, reject) => {
          const xhr = new XMLHttpRequest();
          xhr.open("PUT", signedData.signedUrl);
          xhr.setRequestHeader("Content-Type", contentType);
          xhr.upload.onprogress = (e) => {
            if (e.lengthComputable) {
              setUploadProgress(Math.round((e.loaded / e.total) * 100));
            }
          };
          xhr.onload = () => {
            if (xhr.status >= 200 && xhr.status < 300) resolve();
            else reject(new Error(`GCS upload failed: ${xhr.status}`));
          };
          xhr.onerror = () => reject(new Error("GCS upload network error"));
          xhr.send(file);
        });

        setVideoGcsUri(signedData.gcsUri);
        setStep("mask");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Upload failed");
        setVideoFile(null);
      }
    },
    [projectId]
  );

  // ── Step 2: Export + upload mask ───────────────────────────────────────────
  const handleMaskNext = useCallback(async () => {
    setError(null);
    if (!maskRef.current) return;

    try {
      const maskBlob = await maskRef.current.exportMask();

      const signedRes = await fetch("/api/video-inpaint/gcs/signed-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectId,
          fileName: "mask.png",
          contentType: "image/png",
          fileType: "mask",
        }),
      });
      const signedData = await signedRes.json();
      if (!signedRes.ok) throw new Error(signedData.error || "Failed to get mask upload URL");

      const uploadRes = await fetch(signedData.signedUrl, {
        method: "PUT",
        headers: { "Content-Type": "image/png" },
        body: maskBlob,
      });
      if (!uploadRes.ok) throw new Error(`Mask upload failed: ${uploadRes.status}`);

      setMaskGcsUri(signedData.gcsUri);
      setStep("prompt");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Mask upload failed");
    }
  }, [projectId]);

  // ── Step 3: Submit job ─────────────────────────────────────────────────────
  const handleSubmit = useCallback(async () => {
    setError(null);
    if (!maskGcsUri) return;
    if (!videoGcsUri && !initialVideoUrl) return;
    if (!prompt.trim()) {
      setError("Please enter a prompt describing the object to insert");
      return;
    }

    try {
      const jobId = await submitJob({
        videoGcsUri: videoGcsUri ?? undefined,
        s3VideoUrl: !videoGcsUri && initialVideoUrl ? initialVideoUrl : undefined,
        maskGcsUri,
        prompt: prompt.trim(),
        aspectRatio,
        negativePrompt: negativePrompt.trim() || undefined,
      });
      setActiveJobId(jobId);
      setStep("processing");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Submit failed");
    }
  }, [videoGcsUri, initialVideoUrl, maskGcsUri, prompt, negativePrompt, aspectRatio, submitJob]);

  // ── Step 4: Result / reset ─────────────────────────────────────────────────
  const handleReset = useCallback(() => {
    setStep("upload");
    setVideoFile(null);
    setVideoGcsUri(null);
    setMaskGcsUri(null);
    setPrompt("");
    setNegativePrompt("");
    setUploadProgress(0);
    setActiveJobId(null);
    setError(null);
  }, []);

  // ── Render ─────────────────────────────────────────────────────────────────
  return (
    <div className="max-w-2xl mx-auto flex flex-col gap-6 p-6">
      {/* Step indicators */}
      <StepIndicator current={step} />

      {error && (
        <div className="rounded border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-300">
          {error}
        </div>
      )}

      {/* ── Step 1: Upload ── */}
      {step === "upload" && (
        <UploadStep
          uploadProgress={uploadProgress}
          onFileSelect={handleVideoSelect}
        />
      )}

      {/* ── Step 2: Mask ── */}
      {step === "mask" && (videoFile || initialVideoUrl) && (
        <div className="flex flex-col gap-4">
          <h2 className="text-lg font-semibold text-white">Draw insertion mask</h2>
          <MaskCanvas
            ref={maskRef}
            videoFile={videoFile ?? undefined}
            videoUrl={!videoFile ? initialVideoUrl : undefined}
            width={640}
            height={360}
          />
          <button
            onClick={handleMaskNext}
            className="self-end px-5 py-2 rounded bg-white text-black text-sm font-medium hover:bg-white/90 transition-colors"
          >
            Use this mask
          </button>
        </div>
      )}

      {/* ── Step 3: Prompt ── */}
      {step === "prompt" && (
        <div className="flex flex-col gap-4">
          <h2 className="text-lg font-semibold text-white">Describe the insertion</h2>

          <div className="flex flex-col gap-1">
            <label className="text-sm text-white/70">Prompt *</label>
            <textarea
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="e.g. a glowing neon sign on the wall"
              rows={3}
              className="w-full rounded border border-white/20 bg-white/5 px-3 py-2 text-sm text-white placeholder-white/30 focus:outline-none focus:border-white/40"
            />
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-sm text-white/70">Negative prompt (optional)</label>
            <input
              type="text"
              value={negativePrompt}
              onChange={(e) => setNegativePrompt(e.target.value)}
              placeholder="e.g. blurry, low quality"
              className="w-full rounded border border-white/20 bg-white/5 px-3 py-2 text-sm text-white placeholder-white/30 focus:outline-none focus:border-white/40"
            />
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-sm text-white/70">Aspect ratio</label>
            <div className="flex gap-3">
              {(["16:9", "9:16"] as const).map((ar) => (
                <button
                  key={ar}
                  type="button"
                  onClick={() => setAspectRatio(ar)}
                  className={`px-4 py-2 rounded border text-sm transition-colors ${
                    aspectRatio === ar
                      ? "border-white text-white bg-white/10"
                      : "border-white/20 text-white/50 hover:border-white/40"
                  }`}
                >
                  {ar}
                </button>
              ))}
            </div>
          </div>

          <div className="flex gap-3 justify-end">
            <button
              onClick={() => setStep("mask")}
              className="px-4 py-2 rounded border border-white/20 text-white/70 text-sm hover:text-white hover:border-white/40 transition-colors"
            >
              Back
            </button>
            <button
              onClick={handleSubmit}
              disabled={!prompt.trim()}
              className="px-5 py-2 rounded bg-white text-black text-sm font-medium hover:bg-white/90 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              Generate
            </button>
          </div>
        </div>
      )}

      {/* ── Step 4: Processing / Result ── */}
      {step === "processing" && (
        <ProcessingStep
          job={activeJob}
          onReset={handleReset}
          onCancel={() => activeJobId && cancelJob(activeJobId)}
          onApply={onComplete}
        />
      )}
    </div>
  );
}

// ── Sub-components ─────────────────────────────────────────────────────────

function StepIndicator({ current }: { current: Step }) {
  const steps: { id: Step; label: string }[] = [
    { id: "upload", label: "Upload" },
    { id: "mask", label: "Mask" },
    { id: "prompt", label: "Prompt" },
    { id: "processing", label: "Result" },
  ];
  const order: Step[] = ["upload", "mask", "prompt", "processing"];
  const currentIdx = order.indexOf(current);

  return (
    <ol className="flex items-center gap-0">
      {steps.map((s, i) => {
        const done = i < currentIdx;
        const active = i === currentIdx;
        return (
          <li key={s.id} className="flex items-center">
            <span
              className={`flex items-center justify-center w-7 h-7 rounded-full text-xs font-medium border transition-colors ${
                done
                  ? "bg-white text-black border-white"
                  : active
                  ? "border-white text-white"
                  : "border-white/20 text-white/30"
              }`}
            >
              {done ? "✓" : i + 1}
            </span>
            <span
              className={`ml-2 text-sm ${
                active ? "text-white font-medium" : done ? "text-white/60" : "text-white/30"
              }`}
            >
              {s.label}
            </span>
            {i < steps.length - 1 && (
              <span className="mx-3 text-white/20">→</span>
            )}
          </li>
        );
      })}
    </ol>
  );
}

function UploadStep({
  uploadProgress,
  onFileSelect,
}: {
  uploadProgress: number;
  onFileSelect: (f: File) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);

  return (
    <div className="flex flex-col gap-4">
      <h2 className="text-lg font-semibold text-white">Upload your video</h2>

      <div
        onClick={() => inputRef.current?.click()}
        className="flex flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed border-white/20 p-12 cursor-pointer hover:border-white/40 transition-colors"
      >
        <svg className="w-10 h-10 text-white/30" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
        </svg>
        <p className="text-sm text-white/50">Click to select MP4 or MOV (max 100 MB)</p>
      </div>

      <input
        ref={inputRef}
        type="file"
        accept="video/mp4,video/quicktime,.mp4,.mov"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) onFileSelect(file);
          e.target.value = "";
        }}
      />

      {uploadProgress > 0 && uploadProgress < 100 && (
        <div className="flex flex-col gap-1">
          <div className="h-1.5 rounded-full bg-white/10 overflow-hidden">
            <div
              className="h-full bg-white rounded-full transition-all duration-200"
              style={{ width: `${uploadProgress}%` }}
            />
          </div>
          <p className="text-xs text-white/40 text-right">{uploadProgress}%</p>
        </div>
      )}
    </div>
  );
}

function ProcessingStep({
  job,
  onReset,
  onCancel,
  onApply,
}: {
  job: ReturnType<typeof useVideoInpaintOrchestrator>["jobs"][number] | null;
  onReset: () => void;
  onCancel: () => void;
  onApply?: (videoUrl: string, s3FileName?: string | null) => void | Promise<void>;
}) {
  const statusLabel: Record<string, string> = {
    pending: "Queued",
    submitted: "Submitted to Vertex AI",
    polling: "Generating video…",
    uploading_s3: "Uploading result…",
    completed: "Done",
    failed: "Failed",
    cancelled: "Cancelled",
  };

  const progress = job?.progress ?? 0;
  const status = job?.status ?? "pending";
  const isDone = status === "completed" || status === "failed" || status === "cancelled";
  const [isApplying, setIsApplying] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  const isApplyingRef = useRef(false);

  useEffect(() => {
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const handleApply = useCallback(async () => {
    if (isApplyingRef.current) return;
    if (!onApply || !job?.videoUrl) return;
    isApplyingRef.current = true;
    setIsApplying(true);
    setApplyError(null);
    try {
      await onApply(job.videoUrl, job.s3FileName);
    } catch (err) {
      if (isMountedRef.current) {
        setApplyError(err instanceof Error ? err.message : "Failed to apply edit");
      }
    } finally {
      isApplyingRef.current = false;
      if (isMountedRef.current) {
        setIsApplying(false);
      }
    }
  }, [job?.s3FileName, job?.videoUrl, onApply]);

  return (
    <div className="flex flex-col gap-5">
      <h2 className="text-lg font-semibold text-white">
        {status === "completed" ? "Your video is ready" : "Processing…"}
      </h2>

      {/* Progress bar */}
      {!isDone && (
        <div className="flex flex-col gap-1">
          <div className="h-1.5 rounded-full bg-white/10 overflow-hidden">
            <div
              className="h-full bg-white rounded-full transition-all duration-300"
              style={{ width: `${Math.round(progress * 100)}%` }}
            />
          </div>
          <p className="text-xs text-white/40">{statusLabel[status] ?? status}</p>
        </div>
      )}

      {/* Result video */}
      {status === "completed" && job?.videoUrl && (
        <div className="flex flex-col gap-3">
          <video
            src={job.videoUrl}
            controls
            className="w-full rounded-lg border border-white/10"
          />
          <div className="flex gap-3">
            <a
              href={job.videoUrl}
              download
              className="px-4 py-2 rounded border border-white/20 text-white/70 text-sm hover:text-white hover:border-white/40 transition-colors"
            >
              Download
            </a>
            {onApply ? (
              <button
                onClick={handleApply}
                disabled={isApplying}
                className="px-5 py-2 rounded bg-white text-black text-sm font-medium hover:bg-white/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              >
                {isApplying ? "Applying..." : "Apply to clip"}
              </button>
            ) : (
              <button
                onClick={onReset}
                className="px-5 py-2 rounded bg-white text-black text-sm font-medium hover:bg-white/90 transition-colors"
              >
                New edit
              </button>
            )}
          </div>
          {applyError && <p className="text-sm text-red-300">{applyError}</p>}
        </div>
      )}

      {/* Error */}
      {status === "failed" && (
        <div className="flex flex-col gap-3">
          <p className="text-sm text-red-300">
            {job?.errorMessage || "Generation failed. Please try again."}
          </p>
          <button
            onClick={onReset}
            className="self-start px-5 py-2 rounded bg-white text-black text-sm font-medium hover:bg-white/90 transition-colors"
          >
            Try again
          </button>
        </div>
      )}

      {/* Cancel */}
      {!isDone && (
        <button
          onClick={onCancel}
          className="self-start px-4 py-2 rounded border border-white/20 text-white/50 text-sm hover:text-white hover:border-white/40 transition-colors"
        >
          Cancel
        </button>
      )}
    </div>
  );
}
