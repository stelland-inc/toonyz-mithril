"use client";

/**
 * PARKED — intentionally unreferenced, do not delete as dead code.
 *
 * Natural-language per-scene storyboard revision (#254). Its only consumers were
 * the guided StoryboardReview / StoryboardStep screens, retired when simple mode
 * moved to the quickstart flow. The quickstart has no revision surface yet, so
 * this hook and its route (src/app/api/storyboard/revise-scene/route.ts) are kept
 * in place: cheap to hold, expensive to rebuild. Rewire it when the guided flow
 * grows a storyboard review screen again.
 */

import { useState, useCallback } from "react";
import type { Scene } from "../../StoryboardGenerator/types";
import { recordPromptProvenance } from "../../services/firestore/promptProvenance";
import type { PromptProvenance } from "@/lib/ai/prompts/provenance";

export interface UseSceneRevisionReturn {
  revisingSceneIndex: number | null;
  instruction: string;
  error: string | null;
  isSubmitting: boolean;
  setInstruction: (v: string) => void;
  startRevise: (sceneIndex: number) => void;
  cancelRevise: () => void;
  submitRevise: (
    sceneIndex: number,
    scene: Scene,
    onSuccess: (sceneIndex: number, revisedScene: Scene) => void
  ) => Promise<void>;
}

interface UseSceneRevisionOptions {
  projectId: string | null;
  apiKey?: string;
}

export function useSceneRevision({
  projectId,
  apiKey,
}: UseSceneRevisionOptions): UseSceneRevisionReturn {
  const [revisingSceneIndex, setRevisingSceneIndex] = useState<number | null>(null);
  const [instruction, setInstruction] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const startRevise = useCallback((sceneIndex: number) => {
    setRevisingSceneIndex(sceneIndex);
    setInstruction("");
    setError(null);
  }, []);

  const cancelRevise = useCallback(() => {
    setRevisingSceneIndex(null);
    setInstruction("");
    setError(null);
    setIsSubmitting(false);
  }, []);

  const submitRevise = useCallback(
    async (
      sceneIndex: number,
      scene: Scene,
      onSuccess: (sceneIndex: number, revisedScene: Scene) => void
    ): Promise<void> => {
      setIsSubmitting(true);
      setError(null);

      try {
        const res = await fetch("/api/storyboard/revise-scene", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            projectId,
            sceneIndex,
            scene,
            instruction,
            apiKey,
          }),
        });

        const data = (await res.json()) as {
          revisedScene?: Scene;
          error?: string;
          promptProvenance?: PromptProvenance[];
        };

        // #712 — direct routes are the pipeline's only unversioned edge
        // (logAICall is a prod no-op). Best-effort inside the helper.
        if (projectId) {
          await recordPromptProvenance(projectId, data.promptProvenance);
        }

        if (!res.ok || !data.revisedScene) {
          setError(data.error ?? "Revision failed. Please try again.");
          return;
        }

        onSuccess(sceneIndex, data.revisedScene);
        cancelRevise();
      } catch (err: unknown) {
        const message =
          err instanceof Error ? err.message : "Revision failed. Please try again.";
        setError(message);
      } finally {
        setIsSubmitting(false);
      }
    },
    [projectId, instruction, apiKey, cancelRevise]
  );

  return {
    revisingSceneIndex,
    instruction,
    error,
    isSubmitting,
    setInstruction,
    startRevise,
    cancelRevise,
    submitRevise,
  };
}
