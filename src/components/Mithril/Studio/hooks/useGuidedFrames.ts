"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import {
  getImageGenFrames,
  updateImageGenFrame,
} from "../../services/firestore/imageGen";
import { updatePartClipImage } from "../../services/firestore/storyboard";
import { getCharacters } from "../../services/firestore/characterSheet";
import type { CharacterDocument } from "../../services/firestore/types";
import { DEFAULT_GUIDED_ASPECT } from "../guidedConfig";
import { getProjectStylePrompt } from "../styleConfig";
import { isMockPipelineEnabled, mockDelay, MOCK_IMAGE_URL } from "../mockPipeline";
import {
  subscribeToProjectImageJobs,
  getActiveProjectImageJobs,
  mapImageJobToFrameUpdate,
  type FrameUpdate,
  type FrameStatus,
  type JobQueueDocument,
} from "../../services/firestore/jobQueue";

/**
 * Guided frame generation step (before video).
 * Generates one start-frame image per cut of the approved PART 0 storyboard
 * using the image orchestrator (POST /api/image/orchestrator/submit).
 *
 * Follows the standard orchestrator hook pattern:
 * – initialSnapshotRef / processedJobIdsRef / pendingUpdates drain
 * – hydratedRef guards the one-time mount resume
 * – runningRef gates the completion watcher
 */

export type GuidedFramePhase = "idle" | "generating" | "done" | "error";

export interface GuidedFrameItem {
  frameId: string;       // `frame_${sceneIndex}_${clipIndex}`
  sceneIndex: number;
  clipIndex: number;
  sceneTitle: string;
  frameLabel: string;    // `Scene ${sceneIndex + 1} – Cut ${clipIndex + 1}`
  imagePrompt: string;
  imageUrl: string | null;
  status: "pending" | "generating" | "completed" | "failed";
  jobId: string | null;
  error?: string;
}

export interface UseGuidedFrames {
  phase: GuidedFramePhase;
  error: string | null;
  items: GuidedFrameItem[];
  hydrating: boolean;
  generateFrames: () => Promise<void>;
  regenerateItem: (item: GuidedFrameItem) => Promise<void>;
  reset: () => void;
}

const FRAME_CONCURRENCY = 2;

/**
 * Returns S3 reference URLs for every character whose name appears in the
 * given prompt text. Uses word-boundary matching that supports both ASCII and
 * Korean characters.
 */
function collectCharacterRefs(
  characters: CharacterDocument[],
  promptText: string,
): string[] {
  const urls: string[] = [];
  for (const char of characters) {
    const ref = char.masterSheetImageRef || char.imageRef;
    if (!ref) continue;

    // Match by human name (word-boundary aware, handles ASCII + Korean).
    const escapedName = char.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const nameRegex = new RegExp(
      `(^|[^a-zA-Z0-9가-힣])${escapedName}(?![a-zA-Z0-9가-힣])`,
      "i",
    );
    if (nameRegex.test(promptText)) {
      urls.push(ref);
      continue;
    }

    // Fall back to matching any canonical ID stored from the IDConverter
    // glossary (e.g. "C_HANYEOREUM_ORIGINAL_YOUNG"). The storyboard
    // imagePrompt echoes these IDs verbatim, so a simple substring check
    // is sufficient.
    if (char.canonicalIds?.some((cid) => promptText.includes(cid))) {
      urls.push(ref);
    }
  }
  return urls;
}

function makeFrameId(sceneIndex: number, clipIndex: number): string {
  return `frame_${sceneIndex}_${clipIndex}`;
}

function frameStatusFromFirestore(fs: FrameStatus): GuidedFrameItem["status"] {
  switch (fs) {
    case "completed":
      return "completed";
    case "failed":
      return "failed";
    case "retrying":
    case "preparing":
    case "generating":
    case "uploading":
      return "generating";
    default:
      return "pending";
  }
}

export function useGuidedFrames(): UseGuidedFrames {
  const {
    storyboardGenerator,
    customApiKey,
    currentProjectId,
    isLoading: projectLoading,
  } = useMithril();
  const { currentProject } = useProject();

  const [phase, setPhase] = useState<GuidedFramePhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [items, setItems] = useState<GuidedFrameItem[]>([]);
  const [hydrating, setHydrating] = useState(true);

  // Standard orchestrator refs
  const activeJobsRef = useRef<Set<string>>(new Set());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingUpdates, setPendingUpdates] = useState<FrameUpdate[]>([]);

  const hydratedRef = useRef(false);
  const runningRef = useRef(false);
  const isMountedRef = useRef(true);
  const characterDocsRef = useRef<CharacterDocument[]>([]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      activeJobsRef.current.clear();
    };
  }, []);

  // ── Build base items from approved storyboard ─────────────────────────────
  const buildItemsFromStoryboard = useCallback((): GuidedFrameItem[] => {
    const out: GuidedFrameItem[] = [];
    (storyboardGenerator.scenes ?? []).forEach((scene, sceneIndex) => {
      (scene.clips ?? []).forEach((clip, clipIndex) => {
        const frameId = makeFrameId(sceneIndex, clipIndex);
        out.push({
          frameId,
          sceneIndex,
          clipIndex,
          sceneTitle: scene.sceneTitle || `Scene ${sceneIndex + 1}`,
          frameLabel: `Scene ${sceneIndex + 1} – Cut ${clipIndex + 1}`,
          imagePrompt: clip.imagePrompt || "",
          imageUrl: clip.imageRef ?? null,
          status: clip.imageRef ? "completed" : "pending",
          jobId: null,
        });
      });
    });
    return out;
  }, [storyboardGenerator.scenes]);

  // ── Patch a single item ───────────────────────────────────────────────────
  const patchItem = useCallback(
    (frameId: string, patch: Partial<GuidedFrameItem>) => {
      setItems((prev) =>
        prev.map((it) => (it.frameId === frameId ? { ...it, ...patch } : it)),
      );
    },
    [],
  );

  // ── Handle a FrameUpdate from the orchestrator ────────────────────────────
  const handleFrameUpdate = useCallback(
    (update: FrameUpdate) => {
      if (!isMountedRef.current) return;
      if (!update.jobId || !activeJobsRef.current.has(update.jobId)) return;

      const frameId = update.frameId;
      const status = frameStatusFromFirestore(update.status);

      patchItem(frameId, {
        status,
        imageUrl: update.imageUrl,
        error: update.error,
        jobId: update.jobId,
      });

      if (update.status === "completed" || update.status === "failed") {
        activeJobsRef.current.delete(update.jobId);
      }
      if (update.status === "completed" && update.imageUrl) {
        const projectId = currentProjectId;
        if (projectId) {
          void updateImageGenFrame(projectId, frameId, {
            imageRef: update.imageUrl,
            status: "completed",
          }).catch(() => {
            // Non-fatal — resume read falls back to the in-flight job stream.
          });
        }
      }
    },
    [currentProjectId, patchItem],
  );

  // ── Reset everything ──────────────────────────────────────────────────────
  const resetRefs = useCallback(() => {
    activeJobsRef.current = new Set();
    processedJobIdsRef.current = new Set();
    initialSnapshotRef.current = true;
    runningRef.current = false;
  }, []);

  const reset = useCallback(() => {
    resetRefs();
    hydratedRef.current = false;
    setPhase("idle");
    setError(null);
    setItems([]);
    setPendingUpdates([]);
    setHydrating(true);
  }, [resetRefs]);

  // Reset on project change.
  useEffect(() => {
    resetRefs();
    hydratedRef.current = false;
    characterDocsRef.current = [];
    setHydrating(true);
    setPhase("idle");
    setError(null);
    setItems([]);
    setPendingUpdates([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // ── Mount-time hydration ──────────────────────────────────────────────────
  useEffect(() => {
    if (hydratedRef.current) return;
    if (projectLoading) return;
    const projectId = currentProjectId;
    if (!projectId) return;

    const base = buildItemsFromStoryboard();
    if (base.length === 0) {
      if (!storyboardGenerator.isGenerating) setHydrating(false);
      return;
    }

    hydratedRef.current = true;
    // If an earlier run of this effect already saw an empty storyboard and
    // cleared `hydrating`, restore it now — otherwise a consumer gating on
    // `hydrating` (e.g. QuickstartIngest's frame-generation effect) can
    // observe the still-empty `items` in the gap before this fetch resolves.
    setHydrating(true);
    let cancelled = false;

    void (async () => {
      try {
        const [savedFrames, activeJobs, characterDocs] = await Promise.all([
          getImageGenFrames(projectId),
          getActiveProjectImageJobs(projectId),
          getCharacters(projectId),
        ]);
        characterDocsRef.current = characterDocs;

        // Merge persisted frame docs (only frame_ prefixed ones relevant here).
        const merged = base.map((item) => {
          const saved = savedFrames.find(
            (f) => f.id === item.frameId,
          );
          if (!saved) return item;
          return {
            ...item,
            imageUrl: saved.imageRef || null,
            status: (saved.status === "completed"
              ? "completed"
              : saved.status === "failed"
              ? "failed"
              : item.status) as GuidedFrameItem["status"],
          };
        });

        // Re-adopt active image jobs for frame_ prefixed IDs.
        const frameJobs = activeJobs.filter(
          (job) => job.frame_id?.startsWith("frame_"),
        );
        frameJobs.forEach((job) => {
          if (!job.id || !job.frame_id) return;
          const frameId = job.frame_id;
          const idx = merged.findIndex((it) => it.frameId === frameId);
          if (idx === -1) return;
          const update = mapImageJobToFrameUpdate(job);
          const mergedItem = merged[idx] as GuidedFrameItem;
          merged[idx] = {
            ...mergedItem,
            status: frameStatusFromFirestore(update.status),
            imageUrl: update.imageUrl,
            error: update.error,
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
          setPhase("generating");
        }
      } catch {
        if (!cancelled) setItems(buildItemsFromStoryboard());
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

  // ── Real-time Firestore subscription (standard pattern) ───────────────────
  useEffect(() => {
    const projectId = currentProjectId;
    if (!projectId) return;

    const unsubscribe = subscribeToProjectImageJobs(
      projectId,
      (jobs: JobQueueDocument[]) => {
        // Filter to frame_-prefixed image jobs only.
        const frameJobs = jobs.filter((j) => j.frame_id?.startsWith("frame_"));

        if (initialSnapshotRef.current) {
          initialSnapshotRef.current = false;
          // Queue all in-flight + completed frame jobs as pendingUpdates.
          const updates: FrameUpdate[] = [];
          frameJobs.forEach((job) => {
            if (!job.id) return;
            const update = mapImageJobToFrameUpdate(job);
            if (
              update.status !== "failed" &&
              !processedJobIdsRef.current.has(job.id)
            ) {
              processedJobIdsRef.current.add(job.id);
              // Re-track active jobs.
              if (update.status !== "completed") {
                activeJobsRef.current.add(job.id);
              }
              updates.push(update);
            }
          });
          if (updates.length > 0) {
            setPendingUpdates((prev) => [...prev, ...updates]);
          }
          return;
        }

        // Subsequent snapshots: process updates for tracked jobs.
        // Only activeJobsRef gates processing — processedJobIdsRef is intentionally
        // NOT checked here because it can block terminal updates for re-generated jobs.
        frameJobs.forEach((job) => {
          if (!job.id) return;
          if (!activeJobsRef.current.has(job.id)) return;
          const update = mapImageJobToFrameUpdate(job);
          handleFrameUpdate(update);
        });
      },
    );

    return unsubscribe;
  }, [currentProjectId, handleFrameUpdate]);

  // ── Drain pendingUpdates once items are ready ─────────────────────────────
  useEffect(() => {
    if (hydrating || items.length === 0 || pendingUpdates.length === 0) return;

    pendingUpdates.forEach((update) => {
      const isTerminal =
        update.status === "completed" || update.status === "failed";
      // Track the job before dispatching: handleFrameUpdate guards on
      // activeJobsRef, so terminal (completed/failed) updates delivered only via
      // the initial snapshot would otherwise be dropped. handleFrameUpdate
      // removes terminal jobs itself (and persists completed frames) after
      // applying them.
      activeJobsRef.current.add(update.jobId);
      if (!isTerminal) {
        runningRef.current = true;
      }
      handleFrameUpdate(update);
    });
    setPendingUpdates([]);
  }, [hydrating, items.length, pendingUpdates, handleFrameUpdate]);

  // ── Completion watcher ────────────────────────────────────────────────────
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

  // ── Submit a single frame job ─────────────────────────────────────────────
  const submitFrameJob = useCallback(
    async (projectId: string, item: GuidedFrameItem, stylePrompt: string, referenceUrls: string[]) => {
      // Use the chosen output aspect (#257) so start frames match the video
      // aspect — keeps frame↔video consistent for Seedance image-to-video.
      const aspectRatio =
        currentProject?.guidedSettings?.aspectRatio ?? DEFAULT_GUIDED_ASPECT;
      const res = await fetch("/api/image/orchestrator/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectId,
          frameId: item.frameId,
          sceneIndex: item.sceneIndex,
          clipIndex: item.clipIndex,
          frameLabel: item.frameLabel,
          prompt: item.imagePrompt,
          stylePrompt: stylePrompt || undefined,
          referenceUrls,
          aspectRatio,
          apiKey: customApiKey || undefined,
        }),
      });
      const data = await res.json() as { error?: string; jobId?: string };
      if (!res.ok) throw new Error(data?.error || "Frame image submission failed.");
      return data.jobId ?? null;
    },
    [customApiKey, currentProject],
  );

  // ── Generate all pending frames ───────────────────────────────────────────
  const generateFrames = useCallback(async () => {
    const projectId = currentProjectId;
    if (!projectId) {
      setError("No project selected.");
      setPhase("error");
      return;
    }

    const base = items.length > 0 ? items : buildItemsFromStoryboard();
    if (base.length === 0) {
      setError("Complete the Storyboard step first.");
      setPhase("error");
      return;
    }

    const targets = base.filter((it) => it.status !== "completed");
    if (targets.length === 0) {
      setPhase("done");
      return;
    }

    const stylePrompt = getProjectStylePrompt(currentProject);

    setError(null);
    runningRef.current = true;
    setItems(
      base.map((it) =>
        it.status === "completed"
          ? it
          : { ...it, status: "generating", error: undefined, jobId: null },
      ),
    );
    setPhase("generating");

    if (isMockPipelineEnabled()) {
      await mockDelay(800);
      try {
        await Promise.all(
          targets.map((item) =>
            Promise.all([
              updateImageGenFrame(projectId, item.frameId, { imageRef: MOCK_IMAGE_URL, status: "completed" }),
              updatePartClipImage(projectId, 0, item.sceneIndex, item.clipIndex, MOCK_IMAGE_URL),
            ]),
          ),
        );
        setItems(
          base.map((it) => ({ ...it, status: "completed", imageUrl: MOCK_IMAGE_URL, error: undefined })),
        );
        runningRef.current = false;
        setPhase("done");
      } catch (err) {
        runningRef.current = false;
        setError(err instanceof Error ? err.message : "Mock frame generation failed.");
        setPhase("error");
      }
      return;
    }

    const queue = [...targets];

    const worker = async () => {
      for (;;) {
        const item = queue.shift();
        if (!item) break;
        try {
          const referenceUrls = collectCharacterRefs(
            characterDocsRef.current,
            item.imagePrompt,
          );
          const jobId = await submitFrameJob(projectId, item, stylePrompt, referenceUrls);
          if (jobId) {
            activeJobsRef.current.add(jobId);
            patchItem(item.frameId, { jobId });
          }
        } catch (err) {
          patchItem(item.frameId, {
            status: "failed",
            error: err instanceof Error ? err.message : "Unknown error",
          });
        }
      }
    };

    const workers = Array.from(
      { length: Math.min(FRAME_CONCURRENCY, Math.max(1, targets.length)) },
      () => worker(),
    );
    await Promise.all(workers);
  }, [
    currentProjectId,
    items,
    buildItemsFromStoryboard,
    currentProject,
    submitFrameJob,
    patchItem,
  ]);

  // ── Regenerate one item ───────────────────────────────────────────────────
  const regenerateItem = useCallback(
    async (item: GuidedFrameItem) => {
      const projectId = currentProjectId;
      if (!projectId) return;

      const stylePrompt = getProjectStylePrompt(currentProject);
      const referenceUrls = collectCharacterRefs(
        characterDocsRef.current,
        item.imagePrompt,
      );

      patchItem(item.frameId, {
        status: "generating",
        imageUrl: null,
        jobId: null,
        error: undefined,
      });
      runningRef.current = true;
      // Do NOT setPhase("generating") here — that hides all other cards' Regenerate
      // buttons. Only the individual item's status changes; the completion watcher
      // will advance phase to "done" when this item settles.

      try {
        const jobId = await submitFrameJob(projectId, item, stylePrompt, referenceUrls);
        if (jobId) {
          activeJobsRef.current.add(jobId);
          patchItem(item.frameId, { jobId });
        }
      } catch (err) {
        patchItem(item.frameId, {
          status: "failed",
          error: err instanceof Error ? err.message : "Unknown error",
        });
      }
    },
    [currentProjectId, currentProject, submitFrameJob, patchItem],
  );

  return {
    phase,
    error,
    items,
    hydrating,
    generateFrames,
    regenerateItem,
    reset,
  };
}
