"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { GUIDED_PART_INDEX } from "../guidedConfig";
import {
  buildEpisodeRunOrder,
  episodeNumber,
  nextEpisodeCursor,
  type EpisodeCursor,
  type EpisodeStage,
} from "../guidedEpisodes";
import type { UseGuidedAdaptation } from "./useGuidedAdaptation";
import type { UseGuidedStoryboard } from "./useGuidedStoryboard";

/**
 * Guided multi-episode run. The first episode (part 0) goes through the normal
 * step chain; once that is finished this hook produces episodes 2..N, strictly
 * one after another:
 *
 *   for each part 1..N-1:  story adaptation(part) -> storyboard(part)
 *
 * With `adaptationOnly` (#930, expert mode) the storyboard step is skipped: a
 * storyboard is built only from an approved plan, and in expert mode that approval
 * is the Approve plan click on stage 35, which then starts that part's storyboard.
 *
 * It does NOT own any job subscription: it drives the SAME useGuidedAdaptation /
 * useGuidedStoryboard instances the page already created (passed in), so there
 * is exactly one orchestrator per stage and never two concurrent generations.
 * Character design is project-level (done once for the whole project) and
 * prop/background design + frame images work off the active storyboard part, so
 * they are intentionally not repeated here; those stay available per part in the
 * regular Image / Video stages.
 *
 * Results land under their own partIndex (adaptation via saveStoryAdaptationResult,
 * storyboard via the context's per-part subscription), which is exactly what the
 * expert stages (StoryAdaptation, StoryboardGenerator, ImageGenerator,
 * WebnovelTrailer part tabs) read.
 */

export type GuidedEpisodesPhase = "idle" | "running" | "done" | "error";

export interface UseGuidedEpisodes {
  phase: GuidedEpisodesPhase;
  error: string | null;
  /** Number of split parts (episodes) in the project. */
  totalEpisodes: number;
  /** 1-based number of the episode currently being produced (0 when idle). */
  currentEpisode: number;
  stage: EpisodeStage | null;
  /** Starts at episode 2. Resolves immediately (phase "done") for single-episode projects. */
  run: () => void;
  /** Re-runs the step that failed / was stopped, then continues. */
  retry: () => void;
  /** Stops the in-flight step and parks in the "error" phase (cancelled by user). */
  cancel: () => Promise<void>;
  reset: () => void;
}

interface Args {
  adaptation: UseGuidedAdaptation;
  storyboard: UseGuidedStoryboard;
  /** Produce each episode's adaptation but no storyboard (#930). */
  adaptationOnly?: boolean;
}

export function useGuidedEpisodes({ adaptation, storyboard, adaptationOnly = false }: Args): UseGuidedEpisodes {
  const { storySplitter, setActiveStoryboardPartIndex, cancelStoryboardGeneration } = useMithril();

  const totalEpisodes = storySplitter.result?.parts?.length ?? 1;

  const [phase, setPhase] = useState<GuidedEpisodesPhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [cursor, setCursor] = useState<EpisodeCursor | null>(null);

  const orderRef = useRef<number[]>([]);
  // `${partIndex}:${stage}` of the step whose completion was already acted on, so a
  // re-render (or strict-mode double effect) can never advance the same step twice.
  const handledRef = useRef<string | null>(null);

  const reset = useCallback(() => {
    orderRef.current = [];
    handledRef.current = null;
    setPhase("idle");
    setError(null);
    setCursor(null);
  }, []);

  /** Kicks off one step. reset() first so the hook's stale "done" from the previous
   *  step/episode can't be mistaken for this one's result. */
  const startStep = useCallback(
    (next: EpisodeCursor) => {
      handledRef.current = null;
      setCursor(next);
      if (next.stage === "adaptation") {
        adaptation.reset();
        void adaptation.run(next.partIndex);
      } else {
        storyboard.reset();
        void storyboard.run(next.partIndex);
      }
    },
    [adaptation, storyboard],
  );

  const run = useCallback(() => {
    const order = buildEpisodeRunOrder(totalEpisodes);
    orderRef.current = order;
    setError(null);
    if (order.length === 0) {
      setPhase("done");
      return;
    }
    setPhase("running");
    startStep({ partIndex: order[0], stage: "adaptation" });
  }, [totalEpisodes, startStep]);

  const retry = useCallback(() => {
    if (!cursor) {
      run();
      return;
    }
    setError(null);
    setPhase("running");
    startStep(cursor);
  }, [cursor, run, startStep]);

  const cancel = useCallback(async () => {
    if (phase !== "running" || !cursor) return;
    // Park first so the advance effect ignores the sub-hook's own cancel/error phase.
    setPhase("error");
    setError("Cancelled by user.");
    if (cursor.stage === "adaptation") {
      await adaptation.cancel();
    } else {
      await cancelStoryboardGeneration();
      storyboard.reset();
    }
  }, [phase, cursor, adaptation, storyboard, cancelStoryboardGeneration]);

  // Advance on step completion / surface failures.
  useEffect(() => {
    if (phase !== "running" || !cursor) return;
    const stepKey = `${cursor.partIndex}:${cursor.stage}`;
    if (handledRef.current === stepKey) return;

    const sub = cursor.stage === "adaptation" ? adaptation : storyboard;
    if (sub.phase === "error") {
      handledRef.current = stepKey;
      setError(sub.error ?? "Unknown error.");
      setPhase("error");
      return;
    }
    if (sub.phase !== "done") return;

    handledRef.current = stepKey;
    const next = nextEpisodeCursor(orderRef.current, cursor, adaptationOnly);
    if (next) {
      startStep(next);
      return;
    }
    // Last episode finished: put the storyboard view back on the first episode
    // (running a part makes it the context's active part).
    setActiveStoryboardPartIndex(GUIDED_PART_INDEX);
    setCursor(null);
    setPhase("done");
  }, [phase, cursor, adaptation, storyboard, startStep, setActiveStoryboardPartIndex, adaptationOnly]);

  return {
    phase,
    error,
    totalEpisodes,
    currentEpisode: cursor ? episodeNumber(cursor.partIndex) : 0,
    stage: cursor?.stage ?? null,
    run,
    retry,
    cancel,
    reset,
  };
}
