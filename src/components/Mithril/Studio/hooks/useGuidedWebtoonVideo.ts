"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import {
  getActiveProjectJobs,
  mapJobToClipUpdate,
} from "../../services/firestore";
import {
  getI2VVideoClips,
  getI2VVideoMeta,
  saveI2VVideoMeta,
  saveI2VVideoClip,
  updateI2VVideoClipStatus,
} from "../../services/firestore/i2vVideo";
import { getI2VScenes, getI2VClips } from "../../services/firestore/imageToScript";
import { getStyleConverterPanels } from "../../services/firestore/styleConverter";
import {
  useVideoOrchestrator,
  type ClipUpdate,
} from "../../VideoGenerator/useVideoOrchestrator";
import { getProviderConstraints, getDefaultProviderId } from "../../VideoGenerator/providers";
import { DEFAULT_GUIDED_ASPECT } from "../guidedConfig";

/**
 * Guided step (webtoon video). Headless hook for the IMAGE_GUIDED_STEPS video
 * step — one item per I2V clip of the image storyboard.
 *
 * Key differences from useGuidedVideo:
 * - Loads scenes/clips from i2vScript (getI2VScenes + getI2VClips) instead of
 *   storyboardGenerator context.
 * - Resolves per-clip imageUrl from styleConverter panels by referenceImageIndex.
 * - Persists to i2vVideo collection (saveI2VVideoMeta, saveI2VVideoClip,
 *   updateI2VVideoClipStatus, getI2VVideoClips, getI2VVideoMeta).
 * - No Seedance prior-clip continuity; no soraVideoPrompt/veoVideoPrompt variants.
 * - generateAll calls submitBatch then initialises Firestore records via
 *   saveI2VVideoClip per item.
 */

export type GuidedWebtoonVideoPhase = "idle" | "running" | "done" | "error";

export interface GuidedWebtoonVideoItem {
  sceneIndex: number;
  clipIndex: number;
  panelIndex: number;
  sceneTitle: string;
  videoPrompt: string;
  length: string;
  status: "pending" | "generating" | "completed" | "failed";
  videoUrl: string | null;
  /** Start-frame image URL from the styleConverter result panel. */
  imageUrl: string | null;
  s3FileName: string | null;
  jobId: string | null;
  error?: string;
  providerId?: string;
}

export interface UseGuidedWebtoonVideo {
  phase: GuidedWebtoonVideoPhase;
  error: string | null;
  items: GuidedWebtoonVideoItem[];
  hydrating: boolean;
  providerId: string;
  generateAll: () => Promise<void>;
  regenerateItem: (item: GuidedWebtoonVideoItem) => Promise<void>;
  reset: () => void;
}

/** Fallback durations if the provider constraints are unavailable. */
const FALLBACK_DURATIONS = [4, 8, 12];

/** Stable per-cut id used as the items[] key. */
function cutId(sceneIndex: number, clipIndex: number): string {
  return `${sceneIndex}_${clipIndex}`;
}

/** Parse a clip `length` ("4초") to seconds, snapped to the nearest valid
 *  provider duration. */
function snapDuration(length: string, validDurations: number[]): number {
  const match = length.match(/(\d+)/);
  const parsed = match ? parseInt(match[1], 10) : 4;
  const durations = validDurations.length > 0 ? validDurations : FALLBACK_DURATIONS;
  return durations.reduce((prev, curr) =>
    Math.abs(curr - parsed) < Math.abs(prev - parsed) ? curr : prev,
  );
}

export function useGuidedWebtoonVideo(): UseGuidedWebtoonVideo {
  const { videoApiKey, currentProjectId, isLoading: projectLoading } = useMithril();
  const { currentProject } = useProject();

  const aspectRatio =
    currentProject?.guidedSettings?.aspectRatio ?? DEFAULT_GUIDED_ASPECT;

  const [phase, setPhase] = useState<GuidedWebtoonVideoPhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [items, setItems] = useState<GuidedWebtoonVideoItem[]>([]);
  const [hydrating, setHydrating] = useState(true);
  const [providerId, setProviderId] = useState<string>(getDefaultProviderId());
  const providerRef = useRef<string>(getDefaultProviderId());
  const setProvider = useCallback((id: string) => {
    providerRef.current = id;
    setProviderId(id);
  }, []);

  const aspectRef = useRef(aspectRatio);
  aspectRef.current = aspectRatio;

  // Consumer-side refs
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
    (id: string, patch: Partial<GuidedWebtoonVideoItem>) => {
      setItems((prev) =>
        prev.map((it) =>
          cutId(it.sceneIndex, it.clipIndex) === id ? { ...it, ...patch } : it,
        ),
      );
    },
    [],
  );

  // ── Real-time clip update handler ─────────────────────────────────────────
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
        if (item.jobId && item.jobId !== update.jobId) return prev;

        const next = [...prev];
        const status: GuidedWebtoonVideoItem["status"] =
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

      // Persist + untrack on terminal states.
      if (update.status === "completed" && update.videoUrl) {
        activeJobsRef.current.delete(update.jobId);
        const projectId = currentProjectId;
        if (projectId) {
          void (async () => {
            try {
              await saveI2VVideoMeta(
                projectId,
                aspectRef.current,
                providerRef.current,
              );
              await updateI2VVideoClipStatus(
                projectId,
                cutId(update.sceneIndex, update.clipIndex),
                {
                  videoRef: update.videoUrl,
                  s3FileName: update.s3FileName,
                  jobId: update.jobId,
                  status: "completed",
                  providerId: update.providerId,
                },
              );
            } catch {
              // Non-fatal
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

  // Reset everything when the project changes.
  useEffect(() => {
    resetRefs();
    hydratedRef.current = false;
    setHydrating(true);
    setPhase("idle");
    setError(null);
    setItems([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  /**
   * Build items[] from I2V scenes/clips + styleConverter panels.
   * `panelsByIndex` maps panelIndex → imageUrl (resultImageRef ?? originalImageRef).
   */
  const buildItemsFromI2VStoryboard = useCallback(
    (
      scenes: Array<{ sceneIndex: number; sceneTitle: string }>,
      clipsByScene: Map<number, Array<{
        clipIndex: number;
        referenceImageIndex: number;
        videoPrompt: string;
        length: string;
      }>>,
      panelsByIndex: Map<number, string>,
    ): GuidedWebtoonVideoItem[] => {
      const out: GuidedWebtoonVideoItem[] = [];
      scenes.forEach((scene) => {
        const clips = clipsByScene.get(scene.sceneIndex) ?? [];
        clips.forEach((clip) => {
          const imageUrl = panelsByIndex.get(clip.referenceImageIndex) ?? null;
          out.push({
            sceneIndex: scene.sceneIndex,
            clipIndex: clip.clipIndex,
            panelIndex: clip.referenceImageIndex,
            sceneTitle: scene.sceneTitle || `Scene ${scene.sceneIndex + 1}`,
            videoPrompt: clip.videoPrompt || "",
            length: clip.length || "4초",
            status: "pending",
            videoUrl: null,
            imageUrl,
            s3FileName: null,
            jobId: null,
          });
        });
      });
      return out;
    },
    [],
  );

  // ── Resume: rehydrate already-generated videos on mount ──────────────────
  useEffect(() => {
    if (hydratedRef.current) return;
    if (projectLoading) return;
    const projectId = currentProjectId;
    if (!projectId) return;

    hydratedRef.current = true;

    let cancelled = false;
    void (async () => {
      try {
        // Load I2V scenes in parallel with clips + styleConverter panels +
        // saved video clips + meta + active jobs.
        const scenes = await getI2VScenes(projectId);

        if (scenes.length === 0) {
          // Script not generated yet — show idle state immediately.
          if (!cancelled) {
            setHydrating(false);
          }
          return;
        }

        // Load per-scene clips in parallel.
        const clipsBySceneArr = await Promise.all(
          scenes.map((s) => getI2VClips(projectId, s.sceneIndex)),
        );
        const clipsByScene = new Map<number, Array<{
          clipIndex: number;
          referenceImageIndex: number;
          videoPrompt: string;
          length: string;
        }>>();
        scenes.forEach((s, i) => {
          const raw = clipsBySceneArr[i];
          clipsByScene.set(
            s.sceneIndex,
            raw.map((c) => ({
              clipIndex: c.clipIndex,
              referenceImageIndex: c.referenceImageIndex,
              videoPrompt: c.videoPrompt,
              length: c.length,
            })),
          );
        });

        const [styleConverterPanels, savedClips, savedMeta, activeJobs] =
          await Promise.all([
            getStyleConverterPanels(projectId),
            getI2VVideoClips(projectId),
            getI2VVideoMeta(projectId),
            getActiveProjectJobs(projectId),
          ]);

        // Build panelsByIndex map: panelIndex → resolved image URL.
        const panelsByIndex = new Map<number, string>();
        styleConverterPanels.forEach((p) => {
          const url = p.resultImageRef ?? p.originalImageRef;
          if (url) panelsByIndex.set(p.panelIndex, url);
        });

        const base = buildItemsFromI2VStoryboard(
          scenes.map((s) => ({ sceneIndex: s.sceneIndex, sceneTitle: s.sceneTitle })),
          clipsByScene,
          panelsByIndex,
        );

        // Apply saved provider if available.
        if (savedMeta?.providerId) setProvider(savedMeta.providerId);

        // Merge persisted clip state onto the freshly-built items.
        const merged = base.map((item) => {
          const saved = savedClips.find(
            (c) =>
              c.sceneIndex === item.sceneIndex &&
              c.clipIndex === item.clipIndex,
          );
          if (!saved) return item;
          return {
            ...item,
            status: (saved.status as GuidedWebtoonVideoItem["status"]) || "pending",
            videoUrl: saved.videoRef ?? null,
            s3FileName: saved.s3FileName ?? null,
            jobId: saved.jobId ?? null,
            error: saved.error,
            providerId: saved.providerId,
          };
        });

        // Re-adopt active video jobs so real-time updates resume.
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
          const latestItem = merged[idx] as GuidedWebtoonVideoItem;
          merged[idx] = {
            ...latestItem,
            status:
              update.status === "retrying"
                ? "generating"
                : (update.status as GuidedWebtoonVideoItem["status"]),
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
          runningRef.current = true;
          setPhase("running");
        }
      } catch {
        // Leave idle — the intro lets the user regenerate.
      } finally {
        if (!cancelled) setHydrating(false);
      }
    })();

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectLoading, currentProjectId]);

  // Apply pending updates from the orchestrator's initial Firestore snapshot
  // once our items are ready.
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

  // ── Generate all (batch) ─────────────────────────────────────────────────
  const generateAll = useCallback(async () => {
    const projectId = currentProjectId;
    if (!projectId) {
      setError("No project selected.");
      setPhase("error");
      return;
    }

    // Reload from Firestore if items[] is still empty (e.g., storyboard completed
    // after initial hydration).
    let base = items;
    if (base.length === 0) {
      try {
        const scenes = await getI2VScenes(projectId);
        if (scenes.length === 0) {
          setError("Complete the Script & Storyboard step first.");
          setPhase("error");
          return;
        }
        const clipsBySceneArr = await Promise.all(
          scenes.map((s) => getI2VClips(projectId, s.sceneIndex)),
        );
        const clipsByScene = new Map<number, Array<{
          clipIndex: number;
          referenceImageIndex: number;
          videoPrompt: string;
          length: string;
        }>>();
        scenes.forEach((s, i) => {
          const raw = clipsBySceneArr[i];
          clipsByScene.set(
            s.sceneIndex,
            raw.map((c) => ({
              clipIndex: c.clipIndex,
              referenceImageIndex: c.referenceImageIndex,
              videoPrompt: c.videoPrompt,
              length: c.length,
            })),
          );
        });
        const styleConverterPanels = await getStyleConverterPanels(projectId);
        const panelsByIndex = new Map<number, string>();
        styleConverterPanels.forEach((p) => {
          const url = p.resultImageRef ?? p.originalImageRef;
          if (url) panelsByIndex.set(p.panelIndex, url);
        });
        base = buildItemsFromI2VStoryboard(
          scenes.map((s) => ({ sceneIndex: s.sceneIndex, sceneTitle: s.sceneTitle })),
          clipsByScene,
          panelsByIndex,
        );
      } catch {
        setError("Failed to load storyboard data.");
        setPhase("error");
        return;
      }
    }

    if (base.length === 0) {
      setError("Complete the Script & Storyboard step first — there are no cuts to generate.");
      setPhase("error");
      return;
    }

    const constraints = getProviderConstraints(providerRef.current);
    const validDurations = constraints?.durations ?? FALLBACK_DURATIONS;

    const targets = base.filter((it) => it.status !== "completed");
    if (targets.length === 0) {
      setPhase("done");
      return;
    }

    const jobs = targets.map((it) => ({
      projectId,
      sceneIndex: it.sceneIndex,
      clipIndex: it.clipIndex,
      providerId: providerRef.current as Parameters<typeof submitJob>[0]["providerId"],
      prompt: it.videoPrompt,
      imageUrl: it.imageUrl ?? undefined,
      duration: snapDuration(it.length, validDurations),
      aspectRatio: aspectRef.current,
      apiKey: videoApiKey || undefined,
    }));

    setError(null);
    runningRef.current = true;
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

      // Initialise Firestore records per item after batch submission succeeds.
      await Promise.allSettled(
        targets.map((it) =>
          saveI2VVideoClip(projectId, cutId(it.sceneIndex, it.clipIndex), {
            clipIndex: it.clipIndex,
            sceneIndex: it.sceneIndex,
            sceneTitle: it.sceneTitle,
            videoPrompt: it.videoPrompt,
            length: it.length,
          }),
        ),
      );

      // Track active job ids.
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
    buildItemsFromI2VStoryboard,
    videoApiKey,
    submitBatch,
    patchItem,
  ]);

  // ── Regenerate one cut ───────────────────────────────────────────────────
  const regenerateItem = useCallback(
    async (item: GuidedWebtoonVideoItem) => {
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
          prompt: item.videoPrompt,
          imageUrl: item.imageUrl ?? undefined,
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
    [currentProjectId, videoApiKey, submitJob, patchItem],
  );

  // ── Completion watcher ───────────────────────────────────────────────────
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
