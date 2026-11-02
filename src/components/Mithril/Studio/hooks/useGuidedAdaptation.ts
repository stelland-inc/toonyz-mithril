"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { useStoryAdaptationOrchestrator } from "../../StoryAdaptation/hooks/useStoryAdaptationOrchestrator";
import type { StoryAdaptationJobUpdate } from "../../StoryAdaptation/hooks/useStoryAdaptationOrchestrator";
import type {
  AdaptedScene,
  AdaptedClip,
  StoryAdaptationDocument,
} from "../../services/firestore/types";
import { resolveCompletedJob } from "../../StoryAdaptation/utils/jobReplay";
import { formatDurationSeconds, GUIDED_PART_INDEX, resolveGuidedDurationSeconds } from "../guidedConfig";
import { isTrailerProjectType } from "../../config/projectTypes";
import { isMockPipelineEnabled, mockDelay, buildMockAdaptedScenes, MOCK_CHARACTER_NAMES } from "../mockPipeline";

/**
 * Guided step 3 (adaptation). Headless hook mirroring useGuidedIngest.ts:
 * it composes the existing useStoryAdaptationOrchestrator (which already
 * implements the mandatory orchestrator pattern — initialSnapshotRef,
 * processedJobIdsRef, in-flight re-adoption, reset-on-projectId, and the
 * pendingCompletedUpdates / clearPendingUpdates queue) and layers on
 * run-scoped tracking + persistence via MithrilContext.
 *
 * run() adapts PART 0 by default; run(partIndex) adapts a later episode (driven
 * sequentially by useGuidedEpisodes). Genre/duration/format flow in from the
 * PR4 guidedSettings + derived projectType. RAG runs as in expert mode
 * (skipRag: false) but its provenance UI is hidden, as are comparison and
 * config UI — the worker just reviews + inline-edits + approves via Next.
 */

export type GuidedAdaptationPhase = "idle" | "running" | "done" | "error";

export interface UseGuidedAdaptation {
  phase: GuidedAdaptationPhase;
  error: string | null;
  result: StoryAdaptationDocument | null;
  /** Adapts the given split part (default: the first episode, part 0). */
  run: (partIndex?: number) => Promise<void>;
  updateClip: (
    sceneIndex: number,
    clipIndex: number,
    patch: Partial<AdaptedClip>,
  ) => Promise<void>;
  updateScene: (sceneIndex: number, patch: Partial<AdaptedScene>) => Promise<void>;
  cancel: () => Promise<void>;
  reset: () => void;
}

export function useGuidedAdaptation(): UseGuidedAdaptation {
  const {
    storySplitter,
    storyAdaptation,
    saveStoryAdaptationResult,
    adoptStoryAdaptationPart,
    setStoryAdaptationGenerating,
    customApiKey,
    projectType,
    pipelineSettings,
  } = useMithril();
  const { currentProject, currentProjectId } = useProject();

  const [phase, setPhase] = useState<GuidedAdaptationPhase>("idle");
  const [error, setError] = useState<string | null>(null);

  // Tracks the job WE submitted in this run, and guards the completion watcher
  // so it only reacts to our own run() (mirrors splittingRef in useGuidedIngest).
  const activeJobIdRef = useRef<string | null>(null);
  const runningRef = useRef(false);
  // Jobs the user stopped. Any late update for them (e.g. the job finishing just
  // before the cancel lands) is ignored so it can't overwrite the result or flip
  // the generating flag back on after the UI already showed "stopped".
  const cancelledJobIdsRef = useRef<Set<string>>(new Set());
  // Set when stop is clicked before submitJob has returned a jobId.
  const cancelRequestedRef = useRef(false);
  // The split part the current run() is adapting (0 unless run(partIndex) says otherwise).
  const runPartIndexRef = useRef<number>(GUIDED_PART_INDEX);

  const adaptationMode: "animation" | "trailer" = isTrailerProjectType(projectType)
    ? "trailer"
    : "animation";

  const reset = useCallback(() => {
    runningRef.current = false;
    activeJobIdRef.current = null;
    setPhase("idle");
    setError(null);
  }, []);

  // Reset on project change.
  useEffect(() => {
    reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // ── Job update handler ────────────────────────────────────────────────────
  // Mirrors the expert StoryAdaptation.handleJobUpdate (index.tsx:87-105) but
  // with the part taken from the job (falling back to the part this run targets).
  const handleJobUpdate = useCallback(
    async (update: StoryAdaptationJobUpdate) => {
      if (cancelledJobIdsRef.current.has(update.jobId)) return;
      const partIndex = update.partIndex ?? runPartIndexRef.current;
      if (update.status === "completed" && update.result) {
        // Same replay guard as the expert stage: this queue is drained on every mount and
        // the save is a setDoc without merge, so an unguarded apply restores the AI
        // original over the director's edits. See StoryAdaptation/utils/jobReplay.ts.
        const { apply, persisted } = await resolveCompletedJob(
          currentProjectId,
          update,
          partIndex,
        );
        if (!apply) {
          // The backend writes the part document before flipping the job to `completed`,
          // so the live completion lands here. Adopt it rather than returning, or the
          // guided flow keeps spinning on a finished job.
          if (persisted) {
            adoptStoryAdaptationPart(partIndex, persisted);
          } else {
            setStoryAdaptationGenerating(false);
          }
          return;
        }
        void saveStoryAdaptationResult({
          partIndex,
          adaptedScenes: update.result.adaptedScenes as AdaptedScene[],
          genre: update.result.genre,
          adaptationNotes: update.result.adaptationNotes,
          estimatedTotalDuration: update.result.estimatedTotalDuration,
          characterSummary: update.result.characterSummary,
          ragReferences: update.result.ragReferences,
          ragSkipped: update.result.ragSkipped,
          coverage: update.result.coverage,
          placeContext: update.result.placeContext,
          jobId: update.jobId,
          llmProvider: update.result.llmProvider,
          llmModel: update.result.llmModel,
        });
      } else if (update.status === "failed") {
        setStoryAdaptationGenerating(false, update.error || "Story adaptation failed.");
      } else if (
        update.status === "generating" ||
        update.status === "pending" ||
        update.status === "retrying"
      ) {
        setStoryAdaptationGenerating(true);
      }
    },
    [currentProjectId, saveStoryAdaptationResult, adoptStoryAdaptationPart, setStoryAdaptationGenerating],
  );

  const { submitJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } =
    useStoryAdaptationOrchestrator({
      projectId: currentProjectId,
      seriesId: currentProject?.seriesId,
      customApiKey,
      onJobUpdate: handleJobUpdate,
      enabled: true,
    });

  // Drain the deferred initial-snapshot completions (index.tsx:115-119 verbatim).
  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach((update) => void handleJobUpdate(update));
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  // ── Local-phase completion watcher ────────────────────────────────────────
  // Flip running → done when the context settles with a result, → error on
  // failure. Gated by runningRef so it only reacts to OUR run().
  useEffect(() => {
    if (!runningRef.current) return;
    if (storyAdaptation.error) {
      runningRef.current = false;
      setError(storyAdaptation.error);
      setPhase("error");
      return;
    }
    // The first episode watches the context's active result (as before); a later
    // episode watches its own part, since the active part stays on 0.
    const runPart = runPartIndexRef.current;
    const partResult =
      runPart === GUIDED_PART_INDEX ? storyAdaptation.result : storyAdaptation.parts[runPart];
    if (!storyAdaptation.isGenerating && partResult) {
      runningRef.current = false;
      setPhase("done");
    }
  }, [
    storyAdaptation.isGenerating,
    storyAdaptation.result,
    storyAdaptation.parts,
    storyAdaptation.error,
  ]);

  // ── Entry point ───────────────────────────────────────────────────────────
  const run = useCallback(async (partIndexArg?: number) => {
    // Defensive: `run` may be handed to an event handler, which would pass an event here.
    const partIndex = typeof partIndexArg === "number" ? partIndexArg : GUIDED_PART_INDEX;
    runPartIndexRef.current = partIndex;
    const projectId = currentProjectId;
    if (!projectId) {
      setError("No project selected.");
      setPhase("error");
      return;
    }

    const sourceText = storySplitter.result?.parts?.[partIndex]?.text;
    if (!sourceText?.trim()) {
      setError("Complete the Input step first — there is no story text to adapt.");
      setPhase("error");
      return;
    }

    const settings = currentProject?.guidedSettings;
    const durationSeconds = resolveGuidedDurationSeconds(
      pipelineSettings?.targetDuration,
      settings,
    );
    // "30s" — the submit proxy normalizes it to the bare seconds the backend parses.
    const targetDuration =
      durationSeconds !== undefined ? `${durationSeconds}s` : undefined;
    // Guided settings win; otherwise fall back to the pipeline settings the
    // /mithril/video quickstart and Stage 1 write before this step runs.
    const genreHint =
      settings?.genre?.trim() || pipelineSettings?.genreHint?.trim() || undefined;
    const customInstruction = pipelineSettings?.customInstruction?.trim() || undefined;

    setError(null);
    cancelRequestedRef.current = false;
    runningRef.current = true;
    setPhase("running");
    // Also clears a stale context error from an earlier failed run, which the
    // completion watcher would otherwise re-read as this run's failure.
    setStoryAdaptationGenerating(true, null);

    if (isMockPipelineEnabled()) {
      await mockDelay(800);
      await saveStoryAdaptationResult({
        partIndex,
        adaptedScenes: buildMockAdaptedScenes(),
        genre: genreHint || "",
        adaptationNotes: "Mock preview data — no real adaptation ran.",
        estimatedTotalDuration: targetDuration || "0:30",
        characterSummary: MOCK_CHARACTER_NAMES,
        jobId: `mock-${Date.now()}`,
      });
      return;
    }

    const response = await submitJob({
      text: sourceText,
      partIndex,
      targetDuration,
      genreHint,
      customInstruction,
      adaptationMode,
      skipRag: false,
    });

    // Stop was clicked while the submit was still in flight: the UI already shows
    // "stopped", so cancel the freshly created job instead of tracking it.
    if (cancelRequestedRef.current) {
      cancelRequestedRef.current = false;
      if (response.success && response.jobId) {
        cancelledJobIdsRef.current.add(response.jobId);
        await cancelJob(response.jobId);
      }
      return;
    }

    if (!response.success) {
      runningRef.current = false;
      setStoryAdaptationGenerating(false, response.error || "Job submission failed.");
      setError(response.error || "Job submission failed.");
      setPhase("error");
      return;
    }

    activeJobIdRef.current = response.jobId ?? null;
  }, [
    currentProjectId,
    currentProject,
    pipelineSettings?.targetDuration,
    pipelineSettings?.genreHint,
    pipelineSettings?.customInstruction,
    storySplitter.result,
    adaptationMode,
    submitJob,
    cancelJob,
    setStoryAdaptationGenerating,
  ]);

  // ── User-initiated stop ───────────────────────────────────────────────────
  // Cancels the in-flight backend job, then surfaces as the same "error" phase
  // the retry UI already handles — reset() + run() from there just resubmits.
  const cancel = useCallback(async () => {
    if (!runningRef.current) return;
    const jobId = activeJobIdRef.current;
    runningRef.current = false;
    activeJobIdRef.current = null;
    if (jobId) cancelledJobIdsRef.current.add(jobId);
    else cancelRequestedRef.current = true;
    setStoryAdaptationGenerating(false);
    setError("Cancelled by user.");
    setPhase("error");
    if (jobId) await cancelJob(jobId);
  }, [cancelJob, setStoryAdaptationGenerating]);

  // ── Inline clip edit ──────────────────────────────────────────────────────
  // Copy of expert handleUpdateClip (index.tsx:337-356) with partIndex 0.
  const updateClip = useCallback(
    async (sceneIndex: number, clipIndex: number, patch: Partial<AdaptedClip>) => {
      const result = storyAdaptation.result;
      if (!result) return;
      const updatedScenes = result.adaptedScenes.map((scene, si) =>
        si !== sceneIndex
          ? scene
          : {
              ...scene,
              clips: (scene.clips ?? []).map((clip, ci) =>
                ci !== clipIndex ? clip : { ...clip, ...patch },
              ),
            },
      );
      await saveStoryAdaptationResult({
        partIndex: GUIDED_PART_INDEX,
        adaptedScenes: updatedScenes,
        genre: result.genre,
        adaptationNotes: result.adaptationNotes,
        estimatedTotalDuration: result.estimatedTotalDuration,
        characterSummary: result.characterSummary,
        jobId: result.jobId,
      });
    },
    [storyAdaptation.result, saveStoryAdaptationResult],
  );

  const updateScene = useCallback(
    async (sceneIndex: number, patch: Partial<AdaptedScene>) => {
      const result = storyAdaptation.result;
      if (!result) return;
      const updatedScenes = result.adaptedScenes.map((scene, si) =>
        si !== sceneIndex ? scene : { ...scene, ...patch },
      );
      await saveStoryAdaptationResult({
        partIndex: GUIDED_PART_INDEX,
        adaptedScenes: updatedScenes,
        genre: result.genre,
        adaptationNotes: result.adaptationNotes,
        estimatedTotalDuration: result.estimatedTotalDuration,
        characterSummary: result.characterSummary,
        jobId: result.jobId,
      });
    },
    [storyAdaptation.result, saveStoryAdaptationResult],
  );

  return {
    phase,
    error,
    result: storyAdaptation.result,
    run,
    updateClip,
    updateScene,
    cancel,
    reset,
  };
}
