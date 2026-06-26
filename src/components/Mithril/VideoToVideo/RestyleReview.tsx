"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Loader2,
  Play,
  Video,
  AlertCircle,
  CheckCircle,
  Volume2,
} from "lucide-react";
import { useMithril } from "@/components/Mithril/MithrilContext";
import {
  subscribeToProjectJobs,
  JobQueueDocument,
} from "../services/firestore/jobQueue";
import {
  useVideoToVideoOrchestrator,
  V2VUpdate,
} from "./useVideoToVideoOrchestrator";

type ShotStatus = "pending" | "generating" | "completed" | "failed" | "retrying";
type AudioMode = "original" | "seedance";
type AspectRatio = "16:9" | "9:16";

interface ShotSegment {
  shot_index: number;
  segment_index: number;
  start_sec: number;
  end_sec: number;
  duration: number;
  s3_clip_url: string;
}

interface ShotState extends ShotSegment {
  jobId: string | null;
  status: ShotStatus;
  videoUrl: string | null;
  error?: string;
  progress: number;
  // Per-shot style prompt override. Empty string means "inherit the scene prompt".
  prompt: string;
}

const STATUS_BADGE: Record<ShotStatus, { label: string; className: string }> = {
  pending: { label: "Pending", className: "bg-zinc-700/60 text-zinc-300" },
  generating: { label: "Restyling", className: "bg-amber-500/15 text-amber-300" },
  completed: { label: "Done", className: "bg-emerald-500/15 text-emerald-300" },
  failed: { label: "Failed", className: "bg-red-500/15 text-red-300" },
  retrying: { label: "Retrying", className: "bg-amber-500/15 text-amber-300" },
};

function ShotCard({
  shot,
  scenePrompt,
  onPromptChange,
  onRestyle,
  disabled,
}: {
  shot: ShotState;
  scenePrompt: string;
  onPromptChange: (value: string) => void;
  onRestyle: () => void;
  disabled: boolean;
}) {
  const badge = STATUS_BADGE[shot.status];
  const inFlight = shot.status === "generating" || shot.status === "retrying";
  return (
    <div className="flex flex-col rounded-lg border border-zinc-700 bg-zinc-900 p-3">
      <div className="mb-2 flex items-center justify-between">
        <span className="text-sm font-medium text-zinc-100">
          Shot {shot.shot_index + 1}-{shot.segment_index + 1}
        </span>
        <span className={`rounded px-2 py-0.5 text-xs font-medium ${badge.className}`}>
          {badge.label}
        </span>
      </div>

      <div className="relative flex aspect-video w-full items-center justify-center overflow-hidden rounded-md border border-zinc-800 bg-zinc-950">
        {shot.status === "completed" && shot.videoUrl ? (
          <video
            src={shot.videoUrl}
            controls
            className="h-full w-full object-contain"
          />
        ) : shot.status === "generating" || shot.status === "retrying" ? (
          <div className="flex flex-col items-center gap-2 text-zinc-400">
            <Loader2 className="h-6 w-6 animate-spin" />
            <span className="text-xs">{shot.progress}%</span>
          </div>
        ) : shot.status === "failed" ? (
          <div className="flex flex-col items-center gap-1 px-3 text-center text-red-300">
            <AlertCircle className="h-6 w-6" />
            <span className="text-xs">{shot.error || "Restyle failed"}</span>
          </div>
        ) : shot.s3_clip_url ? (
          <video src={shot.s3_clip_url} className="h-full w-full object-contain opacity-60" />
        ) : (
          <Video className="h-6 w-6 text-zinc-600" />
        )}
      </div>

      <textarea
        value={shot.prompt}
        onChange={(e) => onPromptChange(e.target.value)}
        disabled={disabled || inFlight}
        rows={2}
        placeholder={
          scenePrompt
            ? `Override scene prompt: "${scenePrompt}"`
            : "Style prompt for this shot (optional)"
        }
        className="mt-2 w-full resize-none rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-200 placeholder:text-zinc-600 focus:border-zinc-500 focus:outline-none disabled:opacity-50"
      />

      <div className="mt-2 flex items-center justify-between gap-2">
        <p className="text-xs text-zinc-500">{shot.duration.toFixed(1)}s</p>
        <button
          type="button"
          onClick={onRestyle}
          disabled={disabled || inFlight}
          className="inline-flex items-center gap-1 rounded bg-zinc-700 px-2.5 py-1 text-xs font-medium text-zinc-100 transition-colors hover:bg-zinc-600 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {inFlight ? (
            <Loader2 className="h-3 w-3 animate-spin" />
          ) : (
            <Play className="h-3 w-3" />
          )}
          {shot.status === "completed" ? "Restyle again" : "Restyle"}
        </button>
      </div>
    </div>
  );
}

export default function RestyleReview() {
  const { currentProjectId } = useMithril();

  const [shots, setShots] = useState<ShotState[]>([]);
  const [audioMode, setAudioMode] = useState<AudioMode>("original");
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("16:9");
  const [stylePrompt, setStylePrompt] = useState("");
  const [manifestLoaded, setManifestLoaded] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [assembleJobId, setAssembleJobId] = useState<string | null>(null);
  const [assembledVideoUrl, setAssembledVideoUrl] = useState<string | null>(null);
  const [assembleStatus, setAssembleStatus] = useState<ShotStatus | null>(null);
  // Audio route the user is reviewing in the assembled player
  const [reviewAudioMode, setReviewAudioMode] = useState<AudioMode>("original");

  const shotsReady = shots.length > 0;
  const dataReadyRef = useRef(false);
  // Id of the splitter job whose manifest currently populates `shots`.
  // Used to re-initialize when the source job changes instead of latching once.
  const sourceJobIdRef = useRef<string | null>(null);

  // Apply a single V2V update to local state
  const applyUpdate = useCallback((update: V2VUpdate) => {
    if (update.type === "video_assemble") {
      setAssembleStatus(update.status);
      if (update.assembledVideoUrl) {
        setAssembledVideoUrl(update.assembledVideoUrl);
      }
      return;
    }

    // video_restyle — match by shot/segment index
    setShots((prev) =>
      prev.map((shot) =>
        shot.shot_index === update.shotIndex &&
        shot.segment_index === update.segmentIndex
          ? {
              ...shot,
              jobId: update.jobId,
              status: update.status,
              videoUrl: update.videoUrl ?? shot.videoUrl,
              error: update.error,
              progress: update.progress,
            }
          : shot
      )
    );
  }, []);

  const {
    submitRestyleJob,
    submitRestyleBatch,
    submitAssembleJob,
    pendingUpdates,
    clearPendingUpdates,
  } = useVideoToVideoOrchestrator({
      projectId: currentProjectId,
      onV2VUpdate: applyUpdate,
      enabled: Boolean(currentProjectId),
    });

  // Load the most recent completed video_splitter job's shot manifest
  useEffect(() => {
    if (!currentProjectId) return;

    setManifestLoaded(false);
    dataReadyRef.current = false;
    sourceJobIdRef.current = null;

    const unsubscribe = subscribeToProjectJobs(
      currentProjectId,
      (allJobs: JobQueueDocument[]) => {
        const byRecency = (a: JobQueueDocument, b: JobQueueDocument) => {
          const aTime = a.completed_at || a.created_at || "";
          const bTime = b.completed_at || b.created_at || "";
          return aTime < bTime ? -1 : aTime > bTime ? 1 : 0;
        };

        const assembleJobs = allJobs
          .filter((job) => job.type === "video_assemble")
          .sort(byRecency);
        const latestAssemble = assembleJobs.at(-1);
        if (latestAssemble && !dataReadyRef.current) {
          if (
            latestAssemble.status === "completed" &&
            latestAssemble.assembled_video_url
          ) {
            setAssembledVideoUrl(latestAssemble.assembled_video_url);
            setAssembleStatus("completed");
            setAssembleJobId(latestAssemble.id);
          } else if (
            ["pending", "preparing", "generating", "uploading"].includes(
              latestAssemble.status
            )
          ) {
            setAssembleJobId(latestAssemble.id);
            setAssembleStatus("pending");
          }
        }

        // Only consider completed splitter jobs that actually carry a manifest.
        // A job can be `completed` but have an empty/unhydrated shot_manifest on
        // an early snapshot, or a newer re-run can land empty — picking it would
        // hide an older, valid manifest.
        const splitterJobs = allJobs
          .filter(
            (job) =>
              job.type === "video_splitter" &&
              job.status === "completed" &&
              (job.shot_manifest?.length ?? 0) > 0
          )
          .sort(byRecency);

        // Most recent completed splitter job that has a manifest.
        const source = splitterJobs.at(-1);
        if (!source) {
          setManifestLoaded(true);
          return;
        }

        const manifest = source.shot_manifest ?? [];

        setAudioUrl(source.audio_url ?? null);
        if (source.audio_mode === "original" || source.audio_mode === "seedance") {
          setAudioMode(source.audio_mode);
          setReviewAudioMode(source.audio_mode);
        }
        if (source.aspect_ratio === "16:9" || source.aspect_ratio === "9:16") {
          setAspectRatio(source.aspect_ratio);
        }

        // Initialize shots only when the source job changes; once initialized
        // from a given job, don't clobber in-progress restyle state or the
        // user's prompt edits.
        if (sourceJobIdRef.current !== source.id) {
          sourceJobIdRef.current = source.id;
          dataReadyRef.current = true;
          setStylePrompt(source.style_prompt ?? "");
          setShots(
            manifest.map((seg) => ({
              ...seg,
              jobId: null,
              status: "pending" as ShotStatus,
              videoUrl: null,
              progress: 0,
              prompt: "",
            }))
          );
        }
        setManifestLoaded(true);
      }
    );

    return () => unsubscribe();
  }, [currentProjectId]);

  // Apply deferred updates from the initial Firestore snapshot once shots are loaded
  useEffect(() => {
    if (!shotsReady || pendingUpdates.length === 0) return;
    pendingUpdates.forEach(applyUpdate);
    clearPendingUpdates();
  }, [shotsReady, pendingUpdates, applyUpdate, clearPendingUpdates]);

  const handleRestyleAll = useCallback(async () => {
    if (!currentProjectId || shots.length === 0) return;

    setError(null);
    setSubmitting(true);
    setAssembledVideoUrl(null);
    setAssembleStatus(null);

    try {
      const batchRes = await submitRestyleBatch({
        projectId: currentProjectId,
        jobs: shots.map((shot) => ({
          sceneIndex: shot.shot_index,
          clipIndex: shot.segment_index,
          referenceVideoUrl: shot.s3_clip_url,
          prompt: shot.prompt.trim() || stylePrompt.trim(),
          duration: shot.duration,
          aspectRatio,
          audioMode,
        })),
      });

      // Optimistically mark all shots as generating
      setShots((prev) =>
        prev.map((shot) => ({ ...shot, status: "generating" as ShotStatus, progress: 0 }))
      );

      const restyleJobIds = batchRes.jobs.map((j) => j.jobId);

      const assembleRes = await submitAssembleJob({
        projectId: currentProjectId,
        restyleJobIds,
        audioMode,
        audioUrl: audioUrl ?? undefined,
        aspectRatio,
      });

      setAssembleJobId(assembleRes.jobId);
      setAssembleStatus("pending");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start restyle");
    } finally {
      setSubmitting(false);
    }
  }, [
    currentProjectId,
    shots,
    audioUrl,
    aspectRatio,
    audioMode,
    stylePrompt,
    submitRestyleBatch,
    submitAssembleJob,
  ]);

  // Restyle a single shot without touching the others. The orchestrator
  // subscription forwards status updates back via applyUpdate (matched by
  // shot/segment index), so we only optimistically flip this one to generating.
  const updateShot = useCallback(
    (shotIndex: number, segmentIndex: number, patch: Partial<ShotState>) => {
      setShots((prev) =>
        prev.map((s) =>
          s.shot_index === shotIndex && s.segment_index === segmentIndex
            ? { ...s, ...patch }
            : s
        )
      );
    },
    []
  );

  const handleRestyleShot = useCallback(
    async (shot: ShotState) => {
      if (!currentProjectId) return;
      setError(null);
      updateShot(shot.shot_index, shot.segment_index, {
        status: "generating",
        progress: 0,
        error: undefined,
        videoUrl: null,
      });

      try {
        const res = await submitRestyleJob({
          projectId: currentProjectId,
          sceneIndex: shot.shot_index,
          clipIndex: shot.segment_index,
          referenceVideoUrl: shot.s3_clip_url,
          prompt: shot.prompt.trim() || stylePrompt.trim(),
          duration: shot.duration,
          aspectRatio,
          audioMode,
        });
        updateShot(shot.shot_index, shot.segment_index, { jobId: res.jobId });
      } catch (err) {
        updateShot(shot.shot_index, shot.segment_index, {
          status: "failed",
          error: err instanceof Error ? err.message : "Failed to start restyle",
        });
      }
    },
    [
      currentProjectId,
      audioUrl,
      aspectRatio,
      audioMode,
      stylePrompt,
      submitRestyleJob,
      updateShot,
    ]
  );

  // Assemble the completed restyled shots into one scene video. Used after
  // restyling shots individually (the batch flow assembles automatically).
  const handleAssemble = useCallback(async () => {
    if (!currentProjectId) return;
    const restyleJobIds = shots
      .filter((s) => s.status === "completed" && s.jobId)
      .map((s) => s.jobId as string);
    if (restyleJobIds.length === 0) {
      setError("No completed shots to assemble yet.");
      return;
    }

    setError(null);
    setAssembledVideoUrl(null);
    try {
      const assembleRes = await submitAssembleJob({
        projectId: currentProjectId,
        restyleJobIds,
        audioMode,
        audioUrl: audioUrl ?? undefined,
        aspectRatio,
      });
      setAssembleJobId(assembleRes.jobId);
      setAssembleStatus("pending");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start assemble");
    }
  }, [currentProjectId, shots, audioMode, audioUrl, aspectRatio, submitAssembleJob]);

  const completedCount = useMemo(
    () => shots.filter((s) => s.status === "completed").length,
    [shots]
  );

  const allDone = useMemo(
    () => shotsReady && shots.every((s) => s.status === "completed"),
    [shotsReady, shots]
  );

  if (!currentProjectId) {
    return (
      <div className="flex h-64 items-center justify-center text-zinc-400">
        <p>No active project selected.</p>
      </div>
    );
  }

  if (!manifestLoaded) {
    return (
      <div className="flex h-64 items-center justify-center text-zinc-400">
        <Loader2 className="mr-2 h-5 w-5 animate-spin" />
        <span>Loading shots…</span>
      </div>
    );
  }

  if (!shotsReady) {
    return (
      <div className="flex h-64 items-center justify-center text-zinc-400">
        <p>Complete Stage 1 to detect shots.</p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-4 text-zinc-200">
      <div>
        <h2 className="text-xl font-semibold text-zinc-100">Restyle &amp; Review</h2>
        <p className="mt-1 text-sm text-zinc-400">
          Restyle each detected shot into 2D animation with Seedance, then review the
          assembled result.
        </p>
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-md border border-red-800 bg-red-950/40 p-3 text-sm text-red-300">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Scene-level style prompt (applies to every shot unless overridden) */}
      <div>
        <label className="mb-1 block text-sm font-medium text-zinc-300">
          Scene style prompt
        </label>
        <textarea
          value={stylePrompt}
          onChange={(e) => setStylePrompt(e.target.value)}
          rows={2}
          placeholder="Describe the target style for the whole scene (e.g. soft 2D anime, watercolor)…"
          className="w-full resize-none rounded-md border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-200 placeholder:text-zinc-600 focus:border-zinc-500 focus:outline-none"
        />
        <p className="mt-1 text-xs text-zinc-500">
          Applied to all shots. Per-shot prompts below override this.
        </p>
      </div>

      {/* Shot grid */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {shots.map((shot) => (
          <ShotCard
            key={`${shot.shot_index}-${shot.segment_index}`}
            shot={shot}
            scenePrompt={stylePrompt}
            onPromptChange={(value) =>
              updateShot(shot.shot_index, shot.segment_index, { prompt: value })
            }
            onRestyle={() => handleRestyleShot(shot)}
            disabled={submitting}
          />
        ))}
      </div>

      {/* Restyle actions */}
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          disabled={submitting || allDone}
          onClick={handleRestyleAll}
          className="inline-flex items-center gap-2 rounded-md bg-emerald-600 px-5 py-2 text-sm font-medium text-white transition-colors hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {submitting ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Play className="h-4 w-4" />
          )}
          {allDone ? "Restyle complete" : submitting ? "Submitting…" : "Restyle All"}
        </button>

        <button
          type="button"
          disabled={completedCount === 0}
          onClick={handleAssemble}
          className="inline-flex items-center gap-2 rounded-md border border-zinc-600 bg-zinc-800 px-5 py-2 text-sm font-medium text-zinc-100 transition-colors hover:bg-zinc-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Video className="h-4 w-4" />
          Assemble ({completedCount}/{shots.length})
        </button>

        {allDone && <CheckCircle className="h-5 w-5 text-emerald-400" />}
      </div>

      {/* Assembled video */}
      {(assembleJobId || assembledVideoUrl) && (
        <div className="space-y-3 rounded-lg border border-zinc-700 bg-zinc-900 p-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-zinc-100">Assembled Video</h3>
            {assembleStatus && (
              <span
                className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_BADGE[assembleStatus].className}`}
              >
                {STATUS_BADGE[assembleStatus].label}
              </span>
            )}
          </div>

          {assembledVideoUrl ? (
            <>
              <video
                key={reviewAudioMode}
                src={assembledVideoUrl}
                controls
                className="aspect-video w-full rounded-md border border-zinc-800 bg-zinc-950"
              />

              {/* Audio route toggle */}
              <div>
                <div className="mb-2 flex items-center gap-2 text-sm font-medium text-zinc-300">
                  <Volume2 className="h-4 w-4" />
                  Audio route
                </div>
                {audioMode === "original" ? (
                  <p className="text-xs text-zinc-500">
                    Only Route A (original audio) is available for this assembly.
                  </p>
                ) : (
                  <div className="flex gap-2">
                    {(
                      [
                        { mode: "original" as AudioMode, label: "Original Audio" },
                        { mode: "seedance" as AudioMode, label: "Seedance Audio" },
                      ]
                    ).map(({ mode, label }) => (
                      <button
                        key={mode}
                        type="button"
                        onClick={() => setReviewAudioMode(mode)}
                        className={`rounded-md border px-4 py-2 text-sm transition-colors ${
                          reviewAudioMode === mode
                            ? "border-emerald-500 bg-emerald-500/15 text-emerald-300"
                            : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:border-zinc-600"
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </>
          ) : (
            <div className="flex h-40 items-center justify-center gap-2 text-zinc-400">
              <Loader2 className="h-5 w-5 animate-spin" />
              <span>Assembling final video…</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
