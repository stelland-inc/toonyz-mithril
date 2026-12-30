"use client";

import { useEffect, useRef } from "react";

import { fetchNoStore } from "../IdConverter/fetchNoStore";
import type { ChapterSyncDeps } from "../IdConverter/chapterSync";
import type { IdConverterStep } from "../services/firestore/types";
import { rebuildConversionOutputs, type ConversionRebuildMode } from "./conversionOutputs";

/** `undefined`: no status seen yet for this project; `null`: the project has no story. */
type SeenStep = IdConverterStep | null | undefined;

/**
 * Audit N2: the chapter text (and a one-chapter story's single part) is rebuilt from the prepared story wherever the
 * producer is in the studio, not only while Story setup is open. Story setup used to be the only writer, so a story
 * prepared while the producer was on another step, or with the studio closed, left the Script step with nothing to
 * read ("There is no story text yet") until Story setup was opened.
 *
 * Driven by the studio's one live listener on the story's status (`subscribeStorySetupStatus`):
 * - the step turns `completed` while the studio is open → the `completed` rebuild (what Story setup's own
 *   completion does);
 * - the project opens with the story already prepared → the `opened` rebuild, only when a copy is missing.
 * Once per change of step, never on every snapshot. RC3 only (`enabled`); the old workflow is untouched.
 * Story setup, when open, does the same writes itself; both are idempotent (an unchanged chapter is not rewritten).
 */
export function useConversionOutputsRebuild({
  projectId,
  enabled,
  loaded,
  step,
  onRebuilt,
  savePartDigests,
}: {
  projectId: string | null;
  enabled: boolean;
  /** The status listener has answered for this project. */
  loaded: boolean;
  step: IdConverterStep | null;
  /** Called after a rebuild wrote (the split may have changed under the studio). */
  onRebuilt?: () => void | Promise<void>;
  /** Comic projects only (#1209 D18). */
  savePartDigests?: ChapterSyncDeps["savePartDigests"];
}): void {
  const seen = useRef<{ projectId: string | null; step: SeenStep }>({ projectId: null, step: undefined });
  const onRebuiltRef = useRef(onRebuilt);
  onRebuiltRef.current = onRebuilt;
  const savePartDigestsRef = useRef(savePartDigests);
  savePartDigestsRef.current = savePartDigests;
  // What the studio shows now: a rebuild started for another project or step (another story applied meanwhile, the
  // project switched) writes nothing. A ref, not an effect cleanup, so a re-run of the effect (React's development
  // double run included) never cancels a rebuild that is still current.
  const latest = useRef({ projectId, enabled, step });
  latest.current = { projectId, enabled, step };

  useEffect(() => {
    if (seen.current.projectId !== projectId) seen.current = { projectId, step: undefined };
    if (!enabled || !projectId || !loaded) return;

    const previous = seen.current.step;
    seen.current = { projectId, step };
    if (step !== "completed" || previous === "completed") return;
    const mode: ConversionRebuildMode = previous === undefined ? "opened" : "completed";

    const isCurrent = () =>
      latest.current.projectId === projectId && latest.current.enabled && latest.current.step === "completed";
    void (async () => {
      try {
        const wrote = await rebuildConversionOutputs(projectId, mode, {
          fetchImpl: fetchNoStore,
          isCurrent,
          savePartDigests: savePartDigestsRef.current,
        });
        if (wrote && isCurrent()) await onRebuiltRef.current?.();
      } catch (err) {
        console.error("[Story setup] Could not rebuild the chapter text from the prepared story:", err);
      }
    })();
  }, [projectId, enabled, loaded, step]);
}
