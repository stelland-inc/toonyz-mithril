"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { loadDetectedLocations } from "../../services/firestore";
import { savePartScene, savePartClip } from "../../services/firestore/storyboard";
import type { Scene, Continuity } from "../../StoryboardGenerator/types";
import type { SaveClipInput } from "../../services/firestore/types";
import { formatDurationSeconds, GUIDED_PART_INDEX, resolveGuidedDurationSeconds } from "../guidedConfig";
import { getProjectStylePrompt, resolveStylePrompt, type GuidedStyleId } from "../styleConfig";
import { isMockPipelineEnabled, mockDelay } from "../mockPipeline";
import { resolveStyle } from "@/lib/ai/directing-style";

function buildMockContinuity(focusCharacter: string, action: string): Continuity {
  return {
    story: `${focusCharacter} ${action}`,
    imagePrompt: `${focusCharacter}, ${action}, preview placeholder art`,
    videoPrompt: `${focusCharacter} ${action}`,
    soraVideoPrompt: `${focusCharacter} ${action}`,
    veoVideoPrompt: `${focusCharacter} ${action}`,
    dialogue: "",
    dialogueEn: "",
    narration: "",
    narrationEn: "",
    sfx: "",
    sfxEn: "",
    bgm: "",
    bgmEn: "",
    length: "5",
    accumulatedTime: "0:05",
    backgroundPrompt: "simple interior background, preview placeholder",
    backgroundId: "mock_bg",
  } as Continuity;
}

function buildMockClipInput(focusCharacter: string, action: string): SaveClipInput {
  return {
    ...buildMockContinuity(focusCharacter, action),
  };
}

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
 * run() storyboards PART 0 by default; run(partIndex) storyboards a later episode
 * (driven sequentially by useGuidedEpisodes). Style flows in (frontend-only) as the
 * existing free-text imageGuide param from the PR6 guidedSettings.stylePrompt;
 * a directing style on the project root goes in as styleHint.
 */

export type GuidedStoryboardPhase = "idle" | "running" | "done" | "error";

export interface UseGuidedStoryboard {
  phase: GuidedStoryboardPhase;
  error: string | null;
  scenes: Scene[];
  genre?: string;
  /** Storyboards the given split part (default: the first episode, part 0). */
  run: (partIndex?: number) => Promise<void>;
  reset: () => void;
}

export function useGuidedStoryboard(): UseGuidedStoryboard {
  const {
    storySplitter,
    storyAdaptation,
    storyboardGenerator,
    startStoryboardGeneration,
    setStoryboardGenerator,
    projectType,
    pipelineSettings,
  } = useMithril();
  const { currentProject, currentProjectId } = useProject();

  const [phase, setPhase] = useState<GuidedStoryboardPhase>("idle");
  const [error, setError] = useState<string | null>(null);

  // Guards the local completion watcher so it only reacts to OUR run().
  // (No initialSnapshot/processedJobIds refs here — the storyboard subscription
  // is context-owned; see the header comment.)
  const runningRef = useRef(false);
  // The split part the current run() is storyboarding (0 unless run(partIndex) says otherwise).
  const runPartIndexRef = useRef<number>(GUIDED_PART_INDEX);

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
    // scenes/isGenerating describe the ACTIVE part, so only count them for the part we run.
    if (
      !storyboardGenerator.isGenerating &&
      storyboardGenerator.scenes.length > 0 &&
      storyboardGenerator.activePartIndex === runPartIndexRef.current
    ) {
      runningRef.current = false;
      setPhase("done");
    }
  }, [
    storyboardGenerator.isGenerating,
    storyboardGenerator.scenes.length,
    storyboardGenerator.activePartIndex,
    storyboardGenerator.error,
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
      setError("Complete the Input step first — there is no story text to storyboard.");
      setPhase("error");
      return;
    }

    const adaptation = storyAdaptation.parts[partIndex];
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
      getProjectStylePrompt(currentProject) ||
      (currentProject?.guidedSettings?.stylePrompt ??
        resolveStylePrompt(
          (currentProject?.guidedSettings?.styleId as GuidedStyleId) ?? "anime-2d",
        ));

    // Directing style (project-root styleId) → storyboard styleHint, as the
    // expert Storyboard stage does. resolveStyle returns an empty hint for an
    // unknown id, which covers a visual style pack stored in the same field.
    const directingStyleId = currentProject?.styleId;
    const styleHint = directingStyleId
      ? resolveStyle(directingStyleId, {
          projectFormat: pipelineSettings?.aspectRatio === "9:16" ? "portrait" : "landscape",
        }).storyboardHint || undefined
      : undefined;

    // Map the guided duration onto the storyboard targetTime ("MM:SS").
    const durationSeconds = resolveGuidedDurationSeconds(
      pipelineSettings?.targetDuration,
      currentProject?.guidedSettings,
    );
    const targetTime =
      durationSeconds !== undefined
        ? formatDurationSeconds(durationSeconds).clock
        : undefined;

    // Animation branch: reuse canonical LOCATION entities from ID Converter so
    // the backend can keep the same physical place under a stable background ID
    // (replicates the expert WebnovelStoryboardGenerator logic).
    let detectedLocations:
      | Array<{ id: string; name: string; description: string }>
      | undefined;
    let locationsSource: "glossary" | "empty" | "unavailable" | undefined;
    if (projectType.startsWith("text-to-video")) {
      const load = await loadDetectedLocations(projectId);
      if (load.status === "ok") {
        detectedLocations = load.locations;
        locationsSource = "glossary";
      } else {
        locationsSource = load.status;
      }
    }

    const isTrailer = projectType === "webnovel-trailer";

    setError(null);
    runningRef.current = true;
    setPhase("running");

    if (isMockPipelineEnabled()) {
      await mockDelay(800);

      const mockScenes: Scene[] = [];

      try {
        for (let sceneIndex = 0; sceneIndex < adaptedScenes.length; sceneIndex++) {
          const scene = adaptedScenes[sceneIndex];
          await savePartScene(projectId, partIndex, sceneIndex, { sceneTitle: scene.sceneTitle });

          const clips: Continuity[] = [];
          for (let clipIndex = 0; clipIndex < scene.clips.length; clipIndex++) {
            const clip = scene.clips[clipIndex];
            const focusCharacter = clip.focusCharacter || scene.charactersFeatured[0] || "캐릭터";
            await savePartClip(
              projectId,
              partIndex,
              sceneIndex,
              clipIndex,
              buildMockClipInput(focusCharacter, clip.action),
            );
            clips.push(buildMockContinuity(focusCharacter, clip.action));
          }
          mockScenes.push({ sceneTitle: scene.sceneTitle, clips });
        }
        setStoryboardGenerator((prev) => ({
          ...prev,
          isGenerating: false,
          error: null,
          scenes: mockScenes,
          genre,
          activePartIndex: partIndex,
          parts: {
            ...prev.parts,
            [partIndex]: {
              scenes: mockScenes,
              voicePrompts: prev.voicePrompts,
              characterIdSummary: prev.characterIdSummary,
              genre,
            },
          },
        }));
      } catch (err) {
        runningRef.current = false;
        setError(err instanceof Error ? err.message : "Mock storyboard generation failed.");
        setPhase("error");
      }
      return;
    }

    try {
      await startStoryboardGeneration(
        {
          sourceText,
          storyCondition: "",
          imageCondition: "",
          videoCondition: "",
          soundCondition: "",
          imageGuide: stylePrompt,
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
          locationsSource: isTrailer ? undefined : locationsSource,
          adaptedScenes,
          genre,
          adaptationVersion: isV2 ? "v2" : undefined,
          styleHint,
        },
        partIndex,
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
    pipelineSettings?.targetDuration,
    pipelineSettings?.aspectRatio,
    storySplitter.result,
    storyAdaptation.parts,
    projectType,
    startStoryboardGeneration,
    setStoryboardGenerator,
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
