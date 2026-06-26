"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import { useMithril } from "@/components/Mithril/MithrilContext";

const MAX_FILE_BYTES = 500 * 1024 * 1024; // ~500 MB
const ACCEPTED_EXT = [".mp4", ".mov", ".avi", ".mkv"];
const POLL_INTERVAL_MS = 3000;

type AudioMode = "original" | "seedance";
type AspectRatio = "16:9" | "9:16";

type JobPhase =
  | "idle"
  | "uploading"
  | "pending"
  | "preparing"
  | "generating"
  | "completed"
  | "failed";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function isAcceptedVideo(file: File): boolean {
  if (file.type.startsWith("video/")) return true;
  const lower = file.name.toLowerCase();
  return ACCEPTED_EXT.some((ext) => lower.endsWith(ext));
}

export default function ClipUploadStyle() {
  if (process.env.NEXT_PUBLIC_USE_V2V_ORCHESTRATOR !== "true") {
    return (
      <div className="flex h-64 items-center justify-center text-zinc-400">
        <p>V2V orchestrator not enabled.</p>
      </div>
    );
  }

  return <ClipUploadStyleInner />;
}

function ClipUploadStyleInner() {
  const { currentProjectId } = useMithril();

  const [file, setFile] = useState<File | null>(null);
  const [stylePrompt, setStylePrompt] = useState("");
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("16:9");
  const [audioMode, setAudioMode] = useState<AudioMode>("original");
  const [isDragging, setIsDragging] = useState(false);

  const [phase, setPhase] = useState<JobPhase>("idle");
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  useEffect(() => stopPolling, [stopPolling]);

  const selectFile = useCallback((picked: File) => {
    setError(null);
    if (!isAcceptedVideo(picked)) {
      setError("Unsupported file type. Use mp4, mov, avi, or mkv.");
      return;
    }
    if (picked.size > MAX_FILE_BYTES) {
      setError(`File is too large (${formatBytes(picked.size)}). Max is 500 MB.`);
      return;
    }
    setFile(picked);
  }, []);

  const handleDrop = useCallback(
    (e: React.DragEvent<HTMLDivElement>) => {
      e.preventDefault();
      setIsDragging(false);
      const dropped = e.dataTransfer.files?.[0];
      if (dropped) selectFile(dropped);
    },
    [selectFile]
  );

  const pollStatus = useCallback(
    async (id: string) => {
      try {
        const res = await fetch(
          `/api/video-splitter/orchestrator/status?jobId=${encodeURIComponent(id)}`
        );
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.error || "Failed to fetch job status");
        }

        const status: string = data.status;
        if (status === "completed") {
          stopPolling();
          setPhase("completed");
        } else if (status === "failed" || status === "cancelled") {
          stopPolling();
          setPhase("failed");
          setError(data.error?.message || `Job ${status}`);
        } else if (status === "preparing") {
          setPhase("preparing");
        } else if (
          status === "generating" ||
          status === "uploading" ||
          status === "polling"
        ) {
          setPhase("generating");
        } else {
          setPhase("pending");
        }
      } catch (err) {
        stopPolling();
        setPhase("failed");
        setError(err instanceof Error ? err.message : "Failed to poll job status");
      }
    },
    [stopPolling]
  );

  const handleSubmit = useCallback(async () => {
    if (!currentProjectId) {
      setError("No active project selected.");
      return;
    }
    if (!file) {
      setError("Please select a video clip first.");
      return;
    }

    setError(null);
    setJobId(null);
    setPhase("uploading");

    try {
      // 1) Get a presigned URL and upload the clip directly to S3 from the
      //    browser, bypassing the serverless request-body limit (413).
      const presignRes = await fetch("/api/video-splitter/orchestrator/presign", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectId: currentProjectId,
          contentType: file.type || "video/mp4",
        }),
      });
      const presignData = await presignRes.json();
      if (!presignRes.ok) {
        throw new Error(presignData.error || "Failed to prepare upload");
      }

      const uploadRes = await fetch(presignData.presignedUrl, {
        method: "PUT",
        headers: { "Content-Type": file.type || "video/mp4" },
        body: file,
      });
      if (!uploadRes.ok) {
        throw new Error("Failed to upload clip to storage");
      }

      // 2) Submit the job referencing the uploaded clip's S3 URL.
      const res = await fetch("/api/video-splitter/orchestrator/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectId: currentProjectId,
          audioMode,
          aspectRatio,
          s3VideoUrl: presignData.s3VideoUrl,
          ...(stylePrompt.trim() ? { stylePrompt: stylePrompt.trim() } : {}),
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || "Failed to submit job");
      }

      setJobId(data.jobId);
      setPhase("pending");

      stopPolling();
      pollTimerRef.current = setInterval(() => {
        void pollStatus(data.jobId);
      }, POLL_INTERVAL_MS);
    } catch (err) {
      setPhase("failed");
      setError(err instanceof Error ? err.message : "Failed to submit job");
    }
  }, [currentProjectId, file, audioMode, aspectRatio, stylePrompt, pollStatus, stopPolling]);

  const resetForRetry = useCallback(() => {
    stopPolling();
    setPhase("idle");
    setJobId(null);
    setError(null);
  }, [stopPolling]);

  const busy = phase === "uploading" || phase === "pending" || phase === "preparing" || phase === "generating";

  const statusLabel: Record<JobPhase, string> = {
    idle: "",
    uploading: "Uploading clip…",
    pending: "Queued…",
    preparing: "Preparing…",
    generating: "Splitting into shots…",
    completed: "Done",
    failed: "Failed",
  };

  return (
    <div className="mx-auto max-w-2xl space-y-6 p-4 text-zinc-200">
      <div>
        <h2 className="text-xl font-semibold text-zinc-100">Clip Upload &amp; Style</h2>
        <p className="mt-1 text-sm text-zinc-400">
          Upload a source clip, describe the target style, then split it into shots.
        </p>
      </div>

      {/* Clip upload */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!busy) setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={busy ? undefined : handleDrop}
        onClick={() => !busy && fileInputRef.current?.click()}
        className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed p-8 transition-colors ${
          isDragging
            ? "border-emerald-500 bg-emerald-500/10"
            : "border-zinc-700 bg-zinc-900 hover:border-zinc-600"
        } ${busy ? "pointer-events-none opacity-60" : ""}`}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept="video/*,.mp4,.mov,.avi,.mkv"
          className="hidden"
          onChange={(e) => {
            const picked = e.target.files?.[0];
            if (picked) selectFile(picked);
            e.target.value = "";
          }}
        />
        {file ? (
          <div className="text-center">
            <p className="font-medium text-zinc-100">{file.name}</p>
            <p className="text-sm text-zinc-400">{formatBytes(file.size)}</p>
            <p className="mt-2 text-xs text-zinc-500">Click or drop to replace</p>
          </div>
        ) : (
          <div className="text-center">
            <p className="text-zinc-300">Drag &amp; drop a video here</p>
            <p className="text-sm text-zinc-500">or click to browse (mp4, mov, avi, mkv — max 500 MB)</p>
          </div>
        )}
      </div>

      {/* Style prompt */}
      <div>
        <label className="mb-1 block text-sm font-medium text-zinc-300">
          Style prompt
        </label>
        <textarea
          value={stylePrompt}
          onChange={(e) => setStylePrompt(e.target.value)}
          disabled={busy}
          rows={3}
          placeholder="e.g. 2D anime, soft cel-shaded, Studio Ghibli color palette"
          className="w-full rounded-md border border-zinc-700 bg-zinc-900 p-3 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-emerald-500 focus:outline-none disabled:opacity-60"
        />
      </div>

      {/* Aspect ratio */}
      <div>
        <label className="mb-2 block text-sm font-medium text-zinc-300">
          Aspect ratio
        </label>
        <div className="flex gap-2">
          {(["16:9", "9:16"] as AspectRatio[]).map((ratio) => (
            <button
              key={ratio}
              type="button"
              disabled={busy}
              onClick={() => setAspectRatio(ratio)}
              className={`rounded-md border px-4 py-2 text-sm transition-colors disabled:opacity-60 ${
                aspectRatio === ratio
                  ? "border-emerald-500 bg-emerald-500/15 text-emerald-300"
                  : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:border-zinc-600"
              }`}
            >
              {ratio}
            </button>
          ))}
        </div>
      </div>

      {/* Audio mode */}
      <div>
        <label className="mb-2 block text-sm font-medium text-zinc-300">
          Audio
        </label>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => setAudioMode("original")}
            className={`rounded-md border px-4 py-3 text-left text-sm transition-colors disabled:opacity-60 ${
              audioMode === "original"
                ? "border-emerald-500 bg-emerald-500/15 text-emerald-300"
                : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:border-zinc-600"
            }`}
          >
            <span className="block font-medium">Route A</span>
            <span className="block text-xs text-zinc-400">Keep original audio</span>
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => setAudioMode("seedance")}
            className={`rounded-md border px-4 py-3 text-left text-sm transition-colors disabled:opacity-60 ${
              audioMode === "seedance"
                ? "border-emerald-500 bg-emerald-500/15 text-emerald-300"
                : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:border-zinc-600"
            }`}
          >
            <span className="block font-medium">Route B</span>
            <span className="block text-xs text-zinc-400">Seedance audio</span>
          </button>
        </div>
      </div>

      {/* Error */}
      {error && (
        <div className="rounded-md border border-red-800 bg-red-950/40 p-3 text-sm text-red-300">
          {error}
        </div>
      )}

      {/* Status / actions */}
      {phase === "completed" ? (
        <div className="space-y-3">
          <div className="rounded-md border border-emerald-800 bg-emerald-950/40 p-3 text-sm text-emerald-300">
            Clip split successfully. Shots are ready for the next stage.
          </div>
          <button
            type="button"
            onClick={() => {
              setFile(null);
              resetForRetry();
            }}
            className="rounded-md border border-zinc-700 bg-zinc-900 px-4 py-2 text-sm text-zinc-200 hover:border-zinc-600"
          >
            Upload another clip
          </button>
        </div>
      ) : (
        <div className="flex items-center gap-3">
          <button
            type="button"
            disabled={busy || !file || !currentProjectId}
            onClick={phase === "failed" ? () => { resetForRetry(); void handleSubmit(); } : handleSubmit}
            className="inline-flex items-center gap-2 rounded-md bg-emerald-600 px-5 py-2 text-sm font-medium text-white transition-colors hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy && (
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
            )}
            {busy ? statusLabel[phase] : phase === "failed" ? "Retry" : "Submit"}
          </button>
          {busy && jobId && (
            <span className="text-xs text-zinc-500">Job {jobId}</span>
          )}
        </div>
      )}
    </div>
  );
}
