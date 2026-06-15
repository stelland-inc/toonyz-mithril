"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import {
  getVideoClips,
  getVideoMeta,
  saveVideoMeta,
  updateVideoClipStatus,
  getActiveProjectJobs,
  mapJobToClipUpdate,
} from "../../services/firestore";
import { getImageGenFrames } from "../../services/firestore/imageGen";
import {
  useVideoOrchestrator,
  type ClipUpdate,
} from "../../VideoGenerator/useVideoOrchestrator";
import { getProviderConstraints, getDefaultProviderId } from "../../VideoGenerator/providers";
import { getProviderPrompt } from "../../VideoGenerator/utils/promptSelection";
import type { Scene } from "../../StoryboardGenerator/types";
import { DEFAULT_GUIDED_ASPECT } from "../guidedConfig";

/**
 * Guided step (video). Headless hook mirroring useGuidedDesign's items[] model —
 * one item per cut of the approved PART 0 storyboard.
 *
 * The video job subscription is COMPOSED here via useVideoOrchestrator (which is
 * hook-owned, not context-owned): it already implements the full standard
 * orchestrator pattern (initialSnapshotRef / processedJobIdsRef / pendingUpdates /
 * clearPendingUpdates / reset-on-projectId). On top of it we keep CONSUMER-side
 * refs (activeJobsRef, isMountedRef, hydratedRef, runningRef) and mirror
 * VideoGeneratorOrchestrator's handleClipUpdate + pendingUpdates-drain effect.
 *
 * SCOPE: Default provider is Seedance (via getDefaultProviderId()). When
 * Seedance is active, scene-continuity is applied: each clip N+1 receives the
 * prior clip's storyboard imageRef (S3 URL) as its imageUrl reference frame
 * anchor, carrying character/scene visual state forward across cuts. Clip 0 of
 * scene 0 falls back to its own imageRef. Non-Seedance providers (Sora/Veo)
 * use the clip's own imageUrl unchanged.
 */

export type GuidedVideoPhase = "idle" | "running" | "done" | "error";

export interface GuidedVideoItem {
  sceneIndex: number;
  clipIndex: number;
  sceneTitle: string;
  videoPrompt: string;
  soraVideoPrompt?: string;
  veoVideoPrompt?: string;
  length: string;
  status: "pending" | "generating" | "completed" | "failed";
  videoUrl: string | null;
  /** Start-frame image URL forwarded to the video provider (optional). */
  imageUrl: string | null;
  s3FileName: string | null;
  jobId: string | null;
  error?: string;
  providerId?: string;
}

export interface UseGuidedVideo {
  phase: GuidedVideoPhase;
  error: string | null;
  items: GuidedVideoItem[];
  hydrating: boolean;
  /** Resolved video provider — follows the expert VideoGenerator rule:
   *  saved videoMeta.providerId, else getDefaultProviderId(). */
  providerId: string;
  /**
   * Kick off batch video generation.
   * Pass `framesMap` (frameId → imageUrl) from the frames pre-step to attach
   * start-frame images to each video job.
   */
  generateAll: (framesMap?: Map<string, string>) => Promise<void>;
  regenerateItem: (item: GuidedVideoItem) => Promise<void>;
  reset: () => void;
}

/** Fallback durations if the provider constraints are unavailable. */
const FALLBACK_DURATIONS = [4, 8, 12];

/** Stable per-cut id used as the items[] key. */
function cutId(sceneIndex: number, clipIndex: number): string {
  return `${sceneIndex}_${clipIndex}`;
}

/** Parse a clip `length` ("4초") to seconds, snapped to the nearest valid
 *  provider duration (mirrors VideoGeneratorOrchestrator.generateClip). */
function snapDuration(length: string, validDurations: number[]): number {
  const match = length.match(/(\d+)/);
  const parsed = match ? parseInt(match[1], 10) : 4;
  const durations = validDurations.length > 0 ? validDurations : FALLBACK_DURATIONS;
  return durations.reduce((prev, curr) =>
    Math.abs(curr - parsed) < Math.abs(prev - parsed) ? curr : prev,
  );
}

/**
 * Returns the imageRef of the clip immediately preceding [sceneIndex, clipIndex].
 * Used to thread Seedance continuity: each clip N+1 receives the prior clip's
 * storyboard imageRef as its reference frame anchor.
 */
function getPriorClipImageRef(
  scenes: Scene[],
  sceneIndex: number,
  clipIndex: number,
): string | null {
  if (clipIndex > 0) {
    return scenes[sceneIndex]?.clips[clipIndex - 1]?.imageRef ?? null;
  }
  if (sceneIndex > 0) {
    const prevScene = scenes[sceneIndex - 1];
    const lastClip = prevScene?.clips[prevScene.clips.length - 1];
    return lastClip?.imageRef ?? null;
  }
  return null;
}

export function useGuidedVideo(): UseGuidedVideo {
  const {
    storyboardGenerator,
    videoApiKey,
    currentProjectId,
    isLoading: projectLoading,
  } = useMithril();
  const { currentProject } = useProject();

  // Output aspect chosen in the Type & Genre step (#257). Absent ⇒ 16:9.
  const aspectRatio =
    currentProject?.guidedSettings?.aspectRatio ?? DEFAULT_GUIDED_ASPECT;

  const [phase, setPhase] = useState<GuidedVideoPhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [items, setItems] = useState<GuidedVideoItem[]>([]);
  // True until the mount-time resume read resolves.
  const [hydrating, setHydrating] = useState(true);
  // Resolved provider: defaults to the expert default, overridden by saved
  // videoMeta.providerId during hydration (mirrors VideoGeneratorOrchestrator).
  // The ref is what the submit/persist callbacks read (avoids stale closures);
  // the state mirror is for the UI label.
  const [providerId, setProviderId] = useState<string>(getDefaultProviderId());
  const providerRef = useRef<string>(getDefaultProviderId());
  const setProvider = useCallback((id: string) => {
    providerRef.current = id;
    setProviderId(id);
  }, []);

  // Mirror the chosen aspect into a ref so the submit/persist callbacks read the
  // latest value without re-creating (avoids stale closures, mirrors providerRef).
  const aspectRef = useRef(aspectRatio);
  aspectRef.current = aspectRatio;

  // Consumer-side refs (the orchestrator hook owns its own snapshot/processed
  // refs). activeJobsRef gates which jobIds we react to in handleClipUpdate.
  const activeJobsRef = useRef<Set<string>>(new Set());
  const isMountedRef = useRef(true);
  const runningRef = useRef(false);
  const hydratedRef = useRef(false);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      activeJobsRef.current.clear();
    };
  }, []);

  // Patch a single item in place by cut id.
  const patchItem = useCallback(
    (id: string, patch: Partial<GuidedVideoItem>) => {
      setItems((prev) =>
        prev.map((it) =>
          cutId(it.sceneIndex, it.clipIndex) === id ? { ...it, ...patch } : it,
        ),
      );
    },
    [],
  );

  // ── Real-time clip update handler (mirror VideoGeneratorOrchestrator) ──────
  const handleClipUpdate = useCallback(
    (update: ClipUpdate) => {
      if (!isMountedRef.current) return;
      if (!update.jobId || !activeJobsRef.current.has(update.jobId)) return;

      const id = cutId(update.sceneIndex, update.clipIndex);

      setItems((prev) => {
        const idx = prev.findIndex(
          (it) =>
            it.sceneIndex === update.sceneIndex &&
            it.clipIndex === update.clipIndex,
        );
        if (idx === -1) return prev;

        const item = prev[idx];
        // Skip if this item is bound to a different (newer) job.
        if (item.jobId && item.jobId !== update.jobId) return prev;

        const next = [...prev];
        const status: GuidedVideoItem["status"] =
          update.status === "retrying" ? "generating" : update.status;
        next[idx] = {
          ...item,
          status,
          videoUrl: update.videoUrl,
          s3FileName: update.s3FileName,
          error: update.error,
          providerId: update.providerId,
          jobId: update.jobId,
        };
        return next;
      });

      // Persist + untrack on terminal states (mirror expert auto-save).
      if (update.status === "completed" && update.videoUrl) {
        activeJobsRef.current.delete(update.jobId);
        const projectId = currentProjectId;
        if (projectId) {
          void (async () => {
            try {
              await saveVideoMeta(
                projectId,
                aspectRef.current,
                providerRef.current,
              );
              await updateVideoClipStatus(
                projectId,
                cutId(update.sceneIndex, update.clipIndex),
                {
                  sceneIndex: update.sceneIndex,
                  clipIndex: update.clipIndex,
                  videoRef: update.videoUrl,
                  s3FileName: update.s3FileName,
                  jobId: update.jobId,
                  status: "completed",
                  providerId: update.providerId,
                },
              );
            } catch {
              // Non-fatal: resume read falls back to the in-flight job stream.
            }
          })();
        }
      } else if (update.status === "failed") {
        activeJobsRef.current.delete(update.jobId);
        patchItem(id, { error: update.error, status: "failed" });
      }
    },
    [currentProjectId, patchItem],
  );

  const { submitJob, submitBatch, pendingUpdates, clearPendingUpdates } =
    useVideoOrchestrator({
      projectId: currentProjectId,
      enabled: true,
      onClipUpdate: handleClipUpdate,
    });

  const resetRefs = useCallback(() => {
    activeJobsRef.current = new Set();
    runningRef.current = false;
  }, []);

  const reset = useCallback(() => {
    resetRefs();
    setPhase("idle");
    setError(null);
    setItems([]);
  }, [resetRefs]);

  // Reset everything when the project changes (re-arm resume hydration too).
  useEffect(() => {
    resetRefs();
    hydratedRef.current = false;
    setHydrating(true);
    setPhase("idle");
    setError(null);
    setItems([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // Build the canonical items[] list from the approved PART 0 storyboard.
  // Optional framesMap maps frameId (`frame_${sceneIndex}_${clipIndex}`) → imageUrl.
  const buildItemsFromStoryboard = useCallback(
    (framesMap?: Map<string, string>): GuidedVideoItem[] => {
      const out: GuidedVideoItem[] = [];
      (storyboardGenerator.scenes ?? []).forEach((scene, sceneIndex) => {
        (scene.clips ?? []).forEach((clip, clipIndex) => {
          const frameId = `frame_${sceneIndex}_${clipIndex}`;
          out.push({
            sceneIndex,
            clipIndex,
            sceneTitle: scene.sceneTitle || `Scene ${sceneIndex + 1}`,
            videoPrompt: clip.videoPrompt || "",
            soraVideoPrompt: clip.soraVideoPrompt || "",
            veoVideoPrompt: clip.veoVideoPrompt || "",
            length: clip.length || "4초",
            status: "pending",
            videoUrl: null,
            imageUrl: framesMap?.get(frameId) ?? clip.imageRef ?? null,
            s3FileName: null,
            jobId: null,
          });
        });
      });
      return out;
    },
    [storyboardGenerator.scenes],
  );

  // ── Resume: rehydrate already-generated videos on mount ───────────────────
  // Generation persists each clip to video_clips (videoRef/status/s3FileName).
  // On remount items[] starts empty; without this the worker would see the
  // "generate" prompt again instead of their finished videos. Merge persisted
  // clip state onto the freshly-built items, re-adopt any in-flight jobs, and
  // jump to the review grid when any clip already completed.
  useEffect(() => {
    if (hydratedRef.current) return;
    if (projectLoading) return;
    const projectId = currentProjectId;
    if (!projectId) return;

    const base = buildItemsFromStoryboard();
    if (base.length === 0) {
      // Storyboard not loaded yet — wait for it before marking hydrated.
      if (!storyboardGenerator.isGenerating) setHydrating(false);
      return;
    }

    hydratedRef.current = true;

    let cancelled = false;
    void (async () => {
      try {
        const [savedClips, savedMeta, activeJobs, savedFrames] = await Promise.all([
          getVideoClips(projectId),
          getVideoMeta(projectId),
          getActiveProjectJobs(projectId),
          getImageGenFrames(projectId),
        ]);
        // Follow the expert VideoGenerator rule: use the saved provider if the
        // project already has one, else keep the default. (Aspect is read from
        // guidedSettings.aspectRatio via aspectRef — see #257.)
        if (savedMeta?.providerId) setProvider(savedMeta.providerId);

        // The curated start frames are the single source of truth (imageGen
        // frames collection, keyed by `frame_${scene}_${clip}`) — NOT the
        // storyboard clip.imageRef, which is never populated in guided mode.
        // Re-attach them so regenerate-after-reload uses the curated frame.
        const frameImageMap = new Map<string, string>();
        savedFrames.forEach((f) => {
          if (f.id && f.imageRef) frameImageMap.set(f.id, f.imageRef);
        });

        const merged = base.map((item) => {
          const frameImg = frameImageMap.get(
            `frame_${item.sceneIndex}_${item.clipIndex}`,
          );
          const withFrame = frameImg ? { ...item, imageUrl: frameImg } : item;
          const saved = savedClips.find(
            (c) =>
              c.sceneIndex === item.sceneIndex &&
              c.clipIndex === item.clipIndex,
          );
          if (!saved) return withFrame;
          return {
            ...withFrame,
            status: (saved.status as GuidedVideoItem["status"]) || "pending",
            videoUrl: saved.videoRef ?? null,
            s3FileName: saved.s3FileName ?? null,
            jobId: saved.jobId ?? null,
            error: saved.error,
            providerId: saved.providerId,
          };
        });

        // Re-adopt active (non-terminal) jobs so real-time updates resume.
        const videoJobs = activeJobs.filter(
          (job) => !job.type || job.type === "video",
        );
        videoJobs.forEach((job) => {
          if (!job.id) return;
          const idx = merged.findIndex(
            (it) =>
              it.sceneIndex === job.scene_index &&
              it.clipIndex === job.clip_index,
          );
          if (idx === -1) return;
          const update = mapJobToClipUpdate(job);
          merged[idx] = {
            ...merged[idx],
            status:
              update.status === "retrying"
                ? "generating"
                : (update.status as GuidedVideoItem["status"]),
            videoUrl: update.videoUrl,
            s3FileName: update.s3FileName,
            error: update.error,
            providerId: update.providerId,
            jobId: update.jobId,
          };
          activeJobsRef.current.add(job.id);
        });

        if (cancelled) return;
        setItems(merged);

        const anyActive = activeJobsRef.current.size > 0;
        if (merged.some((it) => it.status === "completed")) {
          setPhase("done");
        }
        if (anyActive) {
          // A job is still in-flight — keep the completion watcher armed.
          runningRef.current = true;
          setPhase("running");
        }
      } catch {
        // Leave idle — the intro lets the worker (re)generate.
        if (!cancelled) setItems(base);
      } finally {
        if (!cancelled) setHydrating(false);
      }
    })();

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    projectLoading,
    currentProjectId,
    storyboardGenerator.scenes,
    storyboardGenerator.isGenerating,
  ]);

  // Apply pending updates from the orchestrator's initial Firestore snapshot
  // once our items are ready (mirror VideoGeneratorOrchestrator drain effect).
  useEffect(() => {
    if (hydrating || items.length === 0 || pendingUpdates.length === 0) return;

    pendingUpdates.forEach((update) => {
      const isTerminal =
        update.status === "completed" || update.status === "failed";
      if (!isTerminal) {
        activeJobsRef.current.add(update.jobId);
        runningRef.current = true;
      }
      handleClipUpdate(update);
    });
    clearPendingUpdates();
  }, [hydrating, items.length, pendingUpdates, handleClipUpdate, clearPendingUpdates]);

  // ── Generate all (batch) ──────────────────────────────────────────────────
  const generateAll = useCallback(async (framesMap?: Map<string, string>) => {
    const projectId = currentProjectId;
    if (!projectId) {
      setError("No project selected.");
      setPhase("error");
      return;
    }

    const base =
      items.length > 0
        ? // Apply framesMap onto existing items if provided.
          items.map((it) => {
            if (!framesMap) return it;
            const url = framesMap.get(`frame_${it.sceneIndex}_${it.clipIndex}`);
            return url ? { ...it, imageUrl: url } : it;
          })
        : buildItemsFromStoryboard(framesMap);
    if (base.length === 0) {
      setError("Complete the Storyboard step first — there are no cuts to generate.");
      setPhase("error");
      return;
    }

    const constraints = getProviderConstraints(providerRef.current);
    const validDurations = constraints?.durations ?? FALLBACK_DURATIONS;

    // Build a batch job per non-completed cut.
    const targets = base.filter((it) => it.status !== "completed");
    if (targets.length === 0) {
      setPhase("done");
      return;
    }

    const isSeedance = providerRef.current === 'seedance';
    const jobs = targets.map((it) => {
      // Each cut animates from its OWN generated start frame (GuidedFrameCard).
      // it.imageUrl already resolves to the curated frame when framesMap supplied
      // one; fall back to its storyboard imageRef otherwise.
      let imageUrl: string | undefined = it.imageUrl ?? undefined;
      // Seedance continuity is now only a FALLBACK: if this cut has no generated
      // start frame, anchor it to the prior clip's imageRef to carry visual state.
      // The curated frame lives on it.imageUrl (hydrated from the imageGen frames
      // collection on mount, or applied from framesMap above), so derive presence
      // from the item itself — not framesMap, which is empty after a reload.
      const hasGeneratedFrame = Boolean(
        framesMap?.get(`frame_${it.sceneIndex}_${it.clipIndex}`) ?? it.imageUrl,
      );
      if (isSeedance && !hasGeneratedFrame) {
        const priorRef = getPriorClipImageRef(
          storyboardGenerator.scenes ?? [],
          it.sceneIndex,
          it.clipIndex,
        );
        if (priorRef) {
          imageUrl = priorRef;
        }
        // else: keep own imageUrl (clip 0 of scene 0, or prior clip has no imageRef)
      }
      return {
        projectId,
        sceneIndex: it.sceneIndex,
        clipIndex: it.clipIndex,
        providerId: providerRef.current as Parameters<typeof submitJob>[0]["providerId"],
        prompt:
          getProviderPrompt(
            {
              videoPrompt: it.videoPrompt,
              soraVideoPrompt: it.soraVideoPrompt,
              veoVideoPrompt: it.veoVideoPrompt,
            },
            providerRef.current,
          ) || it.videoPrompt,
        imageUrl,
        duration: snapDuration(it.length, validDurations),
        aspectRatio: aspectRef.current,
        apiKey: videoApiKey || undefined,
      };
    });

    setError(null);
    runningRef.current = true;
    // Seed items[] (in case we built fresh) and mark targets generating.
    // Snap length to the actual submitted duration so the badge matches the video.
    setItems(
      base.map((it) =>
        it.status === "completed"
          ? it
          : {
              ...it,
              status: "generating",
              error: undefined,
              jobId: null,
              length: `${snapDuration(it.length, validDurations)}초`,
            },
      ),
    );
    setPhase("running");

    try {
      const response = await submitBatch({
        projectId,
        jobs,
        apiKey: videoApiKey || undefined,
      });

      // submit-batch returns jobs in the same order they were sent.
      response.jobs.forEach((jobRes, i) => {
        const target = targets[i];
        if (!target || !jobRes.jobId) return;
        activeJobsRef.current.add(jobRes.jobId);
        patchItem(cutId(target.sceneIndex, target.clipIndex), {
          jobId: jobRes.jobId,
        });
      });
    } catch (err) {
      runningRef.current = false;
      setError(err instanceof Error ? err.message : "Failed to submit videos.");
      setPhase("error");
    }
  }, [
    currentProjectId,
    items,
    buildItemsFromStoryboard,
    videoApiKey,
    submitBatch,
    patchItem,
    storyboardGenerator.scenes,
  ]);

  // ── Regenerate one cut ────────────────────────────────────────────────────
  const regenerateItem = useCallback(
    async (item: GuidedVideoItem) => {
      const projectId = currentProjectId;
      if (!projectId) return;

      const id = cutId(item.sceneIndex, item.clipIndex);
      const constraints = getProviderConstraints(providerRef.current);
      const validDurations = constraints?.durations ?? FALLBACK_DURATIONS;

      patchItem(id, {
        status: "generating",
        videoUrl: null,
        s3FileName: null,
        jobId: null,
        error: undefined,
        length: `${snapDuration(item.length, validDurations)}초`,
      });
      runningRef.current = true;
      setPhase("running");

      try {
        const response = await submitJob({
          projectId,
          sceneIndex: item.sceneIndex,
          clipIndex: item.clipIndex,
          providerId: providerRef.current as Parameters<typeof submitJob>[0]["providerId"],
          prompt:
            getProviderPrompt(
              {
                videoPrompt: item.videoPrompt,
                soraVideoPrompt: item.soraVideoPrompt,
                veoVideoPrompt: item.veoVideoPrompt,
              },
              providerRef.current,
            ) || item.videoPrompt,
          imageUrl: (() => {
            // Own generated start frame wins; Seedance prior-clip continuity is
            // only a fallback when this cut has no start frame of its own.
            if (item.imageUrl) return item.imageUrl;
            if (providerRef.current === 'seedance') {
              return (
                getPriorClipImageRef(
                  storyboardGenerator.scenes ?? [],
                  item.sceneIndex,
                  item.clipIndex,
                ) ?? undefined
              );
            }
            return undefined;
          })(),
          duration: snapDuration(item.length, validDurations),
          aspectRatio: aspectRef.current,
          apiKey: videoApiKey || undefined,
        });
        if (response.jobId) {
          activeJobsRef.current.add(response.jobId);
          patchItem(id, { jobId: response.jobId });
        }
      } catch (err) {
        patchItem(id, {
          status: "failed",
          error: err instanceof Error ? err.message : "Unknown error",
        });
      }
    },
    [currentProjectId, videoApiKey, submitJob, patchItem, storyboardGenerator.scenes],
  );

  // ── Completion watcher (gated by runningRef) ──────────────────────────────
  useEffect(() => {
    if (!runningRef.current) return;
    if (items.length === 0) return;
    const allTerminal = items.every(
      (it) => it.status === "completed" || it.status === "failed",
    );
    if (allTerminal) {
      runningRef.current = false;
      setPhase("done");
    }
  }, [items]);

  return {
    phase,
    error,
    items,
    hydrating,
    providerId,
    generateAll,
    regenerateItem,
    reset,
  };
}
