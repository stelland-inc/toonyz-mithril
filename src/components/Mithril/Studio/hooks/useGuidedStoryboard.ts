"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { getIdConverter } from "../../services/firestore";
import type { Scene } from "../../StoryboardGenerator/types";
import { formatDurationSeconds } from "../guidedConfig";
import { resolveStylePrompt, type GuidedStyleId } from "../styleConfig";

/**
 * Guided step (storyboard). Headless hook mirroring useGuidedAdaptation.ts.
 *
 * Unlike the adaptation/design hooks, the storyboard job subscription is NOT
 * composed here: it is OWNED BY MithrilContext (hooks/useStoryboardSubscription.ts),
 * which already implements the full standard orchestrator pattern
 * (initialSnapshotRef, processedJobIdsRef, in-flight re-adoption, pendingUpdates /
 * clearPendingUpdates, reset-on-projectId) and writes results straight into
 * storyboardGenerator.scenes. So we deliberately do NOT add those refs here —
 * we only submit via startStoryboardGeneration and watch the context state to
 * surface a local run phase. Resume is free: the context rehydrates
 * storyboardGenerator.scenes from Firestore on project load.
 *
 * Guided mode generates PART 0 ONLY. Style flows in (frontend-only) as the
 * existing free-text imageGuide param from the PR6 guidedSettings.stylePrompt.
 */

export type GuidedStoryboardPhase = "idle" | "running" | "done" | "error";

export interface UseGuidedStoryboard {
  phase: GuidedStoryboardPhase;
  error: string | null;
  scenes: Scene[];
  genre?: string;
  run: () => Promise<void>;
  reset: () => void;
}

/** Guided mode only ever storyboards the first split part. */
const GUIDED_PART_INDEX = 0;

export function useGuidedStoryboard(): UseGuidedStoryboard {
  const {
    storySplitter,
    storyAdaptation,
    storyboardGenerator,
    startStoryboardGeneration,
    projectType,
  } = useMithril();
  const { currentProject, currentProjectId } = useProject();

  const [phase, setPhase] = useState<GuidedStoryboardPhase>("idle");
  const [error, setError] = useState<string | null>(null);

  // Guards the local completion watcher so it only reacts to OUR run().
  // (No initialSnapshot/processedJobIds refs here — the storyboard subscription
  // is context-owned; see the header comment.)
  const runningRef = useRef(false);

  const reset = useCallback(() => {
    runningRef.current = false;
    setPhase("idle");
    setError(null);
  }, []);

  // Reset on project change.
  useEffect(() => {
    reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // ── Local-phase completion watcher ────────────────────────────────────────
  // Flip running → done when the context settles with scenes, → error on
  // failure. Gated by runningRef so it only reacts to OUR run().
  useEffect(() => {
    if (!runningRef.current) return;
    if (storyboardGenerator.error) {
      runningRef.current = false;
      setError(storyboardGenerator.error);
      setPhase("error");
      return;
    }
    if (!storyboardGenerator.isGenerating && storyboardGenerator.scenes.length > 0) {
      runningRef.current = false;
      setPhase("done");
    }
  }, [
    storyboardGenerator.isGenerating,
    storyboardGenerator.scenes.length,
    storyboardGenerator.error,
  ]);

  // ── Entry point ───────────────────────────────────────────────────────────
  const run = useCallback(async () => {
    const projectId = currentProjectId;
    if (!projectId) {
      setError("No project selected.");
      setPhase("error");
      return;
    }

    const sourceText = storySplitter.result?.parts?.[GUIDED_PART_INDEX]?.text;
    if (!sourceText?.trim()) {
      setError("Complete the Input step first — there is no story text to storyboard.");
      setPhase("error");
      return;
    }

    const adaptation = storyAdaptation.parts[GUIDED_PART_INDEX];
    const adaptedScenes = adaptation?.adaptedScenes;
    if (!adaptedScenes || adaptedScenes.length === 0) {
      setError("Complete the Adaptation step first — there is no adapted story to storyboard.");
      setPhase("error");
      return;
    }

    const genre = adaptation?.genre || undefined;
    const isV2 = adaptedScenes.some((scene) => scene.clips && scene.clips.length > 0);

    // Style (load-bearing): inject the chosen guided style into every image
    // prompt via the existing free-text imageGuide param. Prefer the persisted
    // resolved prompt; fall back to resolving the preset id (default anime-2d).
    const stylePrompt =
      currentProject?.guidedSettings?.stylePrompt ??
      resolveStylePrompt(
        (currentProject?.guidedSettings?.styleId as GuidedStyleId) ?? "anime-2d",
      );

    // Map the guided duration onto the storyboard targetTime ("MM:SS").
    const durationSeconds = currentProject?.guidedSettings?.durationSeconds;
    const targetTime =
      typeof durationSeconds === "number"
        ? formatDurationSeconds(durationSeconds).clock
        : undefined;

    // Animation branch: reuse canonical LOCATION entities from ID Converter so
    // the backend can keep the same physical place under a stable background ID
    // (replicates the expert WebnovelStoryboardGenerator logic).
    let detectedLocations:
      | Array<{ id: string; name: string; description: string }>
      | undefined;
    if (projectType === "text-to-video") {
      try {
        const idConverterDoc = await getIdConverter(projectId);
        if (idConverterDoc?.glossary) {
          detectedLocations = idConverterDoc.glossary
            .filter((entity) => entity.type === "LOCATION")
            .flatMap((entity) =>
              entity.variants.map((variant) => ({
                id: variant.id,
                name: entity.name,
                description: variant.description,
              })),
            );
        }
      } catch {
        // Non-fatal: continue without location data if ID Converter is unavailable.
      }
    }

    const isTrailer = projectType === "webnovel-trailer";

    setError(null);
    runningRef.current = true;
    setPhase("running");

    try {
      await startStoryboardGeneration(
        {
          sourceText,
          storyCondition: "",
          imageCondition: "",
          videoCondition: "",
          soundCondition: "",
          imageGuide: stylePrompt,
          videoGuide: "",
          targetTime,
          imagePromptQA: "",
          // Trailer mode submits with an EMPTY selected script: the backend
          // handler gates the trailer-script path on a NON-empty script
          // (storyboard_generation.py:1091), so it cleanly falls through to the
          // standard adaptation-driven path. Trailer-script selection UI is out
          // of scope for guided mode.
          selectedTrailerScript: "",
          isTrailerMode: isTrailer,
          detectedLocations: isTrailer ? undefined : detectedLocations,
          adaptedScenes,
          genre,
          adaptationVersion: isV2 ? "v2" : undefined,
        },
        GUIDED_PART_INDEX,
      );
    } catch (err: unknown) {
      runningRef.current = false;
      const message =
        err instanceof Error ? err.message : "Storyboard generation failed.";
      setError(message);
      setPhase("error");
    }
  }, [
    currentProjectId,
    currentProject,
    storySplitter.result,
    storyAdaptation.parts,
    projectType,
    startStoryboardGeneration,
  ]);

  return {
    phase,
    error,
    scenes: storyboardGenerator.scenes,
    genre: storyboardGenerator.genre,
    run,
    reset,
  };
}
