"use client";

import { useEffect, useRef } from "react";
import type { Dispatch, MutableRefObject, SetStateAction } from "react";
import type { Scene, VoicePrompt } from "../StoryboardGenerator/types/index";
import type { StoryAdaptationDocument } from "../services/firestore/types";
import type { StoryboardGeneratorState, SplitResult } from "../MithrilContext";
import type { PendingDataset } from "../services/datasets/types";
import {
  subscribeToProjectStoryboardJobs,
  mapStoryboardJobToUpdate,
} from "../services/firestore/jobQueue";
import type { JobQueueDocument } from "../services/firestore/jobQueue";
import {
  updateStoryboardJobId,
  clearStoryboard,
  saveStoryboardMeta,
  saveVoicePrompts,
  saveScene,
  saveClip,
  clearStoryboardPart,
  savePartMeta,
  savePartVoicePrompts,
  savePartScene,
  savePartClip,
} from "../services/firestore";
import { buildD1, buildD2 } from "../services/datasets/transform";
import { evaluateD1Semantics } from "../services/datasets/evaluate";
import { repairD1 } from "../services/datasets/repair";
import type { GenerationResult, AdaptationLogEntry } from "../StoryboardGenerator/types/index";
import { normalizeClip } from "../utils/normalizeClip";
import { sortPendingDatasets } from "../utils/sortPendingDatasets";

interface UseStoryboardSubscriptionParams {
  currentProjectId: string | null;
  projectName: string | undefined;
  storySplitterResult: SplitResult | null;
  storyAdaptationParts: Record<number, StoryAdaptationDocument>;
  storyboardJobIdRef: MutableRefObject<string | null>;
  storyboardPartIndexRef: MutableRefObject<number>;
  setStoryboardJobId: Dispatch<SetStateAction<string | null>>;
  setLastStoryboardJobId: Dispatch<SetStateAction<string | null>>;
  setStoryboardGenerator: Dispatch<SetStateAction<StoryboardGeneratorState>>;
  setOriginalStoryboard: Dispatch<SetStateAction<{ scenes: Scene[]; voicePrompts: VoicePrompt[]; characterIdSummary?: import("../StoryboardGenerator/types/index").CharacterIdSummary[]; genre?: string } | null>>;
  setPendingDatasets: Dispatch<SetStateAction<PendingDataset[]>>;
}

/**
 * Subscribes to storyboard job updates for the current project.
 * On completion, normalizes the result, updates state, and saves to Firestore
 * (per-part + flat-path for backwards compat). Also builds D1/D2 datasets.
 *
 * Owns internally: `storyboardInitialSnapshotRef`, `storyboardProcessedJobIdsRef`.
 *
 * TODO: storySplitterResult in deps causes re-subscription on each split — fix separately
 */
export function useStoryboardSubscription({
  currentProjectId,
  projectName,
  storySplitterResult,
  storyAdaptationParts,
  storyboardJobIdRef,
  storyboardPartIndexRef,
  setStoryboardJobId,
  setLastStoryboardJobId,
  setStoryboardGenerator,
  setOriginalStoryboard,
  setPendingDatasets,
}: UseStoryboardSubscriptionParams): void {
  const storyboardInitialSnapshotRef = useRef(true);
  const storyboardProcessedJobIdsRef = useRef<Set<string>>(new Set());

  // Reset tracking on project change
  useEffect(() => {
    storyboardInitialSnapshotRef.current = true;
    storyboardProcessedJobIdsRef.current = new Set();
  }, [currentProjectId]);

  useEffect(() => {
    if (!currentProjectId) return;

    // Reset initial snapshot tracking on project change
    storyboardInitialSnapshotRef.current = true;
    storyboardProcessedJobIdsRef.current = new Set();

    const processStoryboardUpdate = (
      update: ReturnType<typeof mapStoryboardJobToUpdate>,
      isInitialSnapshot: boolean = false
    ) => {
      // Skip already-processed jobs
      if (storyboardProcessedJobIdsRef.current.has(update.jobId)) return;

      if (update.status === "completed" && update.scenes) {
        storyboardProcessedJobIdsRef.current.add(update.jobId);

        // Job completed - capture last job ID before clearing
        setLastStoryboardJobId(update.jobId);
        storyboardJobIdRef.current = null;
        setStoryboardJobId(null);
        updateStoryboardJobId(currentProjectId, null).catch((error) => {
          console.error("Error clearing storyboard job ID after completion:", error);
        });

        // Normalize scenes to ensure optional fields have default values
        const normalizedScenes: Scene[] = update.scenes.map((scene) => ({
          sceneTitle: scene.sceneTitle,
          // #807: the handler stamps sceneUid on the scene and on every clip under it.
          sceneUid: scene.sceneUid,
          clips: scene.clips.map((clip) => normalizeClip(clip)),
        }));

        const normalizedVoicePrompts: VoicePrompt[] = (update.voicePrompts || []).map((vp) => ({
          promptKo: vp.promptKo,
          promptEn: vp.promptEn,
        }));

        const normalizedCharacterIdSummary = (update.characterIdSummary || []).map((c) => ({
          characterId: c.characterId,
          description: c.description,
        }));
        const normalizedGenre = update.genre || undefined;

        const result = {
          scenes: normalizedScenes,
          voicePrompts: normalizedVoicePrompts,
          characterIdSummary: normalizedCharacterIdSummary,
          genre: normalizedGenre,
        };

        // Store original for reset functionality
        setOriginalStoryboard(result);

        // Prefer part_index from the job document; fall back to the ref (set when generation starts)
        const partIdx = update.partIndex ?? storyboardPartIndexRef.current;
        setStoryboardGenerator((prev) => ({
          isGenerating: false,
          error: null,
          scenes: normalizedScenes,
          voicePrompts: normalizedVoicePrompts,
          characterIdSummary: normalizedCharacterIdSummary,
          genre: normalizedGenre,
          activePartIndex: partIdx,
          parts: {
            ...prev.parts,
            [partIdx]: {
              scenes: normalizedScenes,
              voicePrompts: normalizedVoicePrompts,
              characterIdSummary: normalizedCharacterIdSummary,
              genre: normalizedGenre,
            },
          },
        }));

        // Save to Firestore only for NEW completions, not initial snapshot replays.
        // On page refresh, the initial snapshot replays already-completed jobs. If we
        // re-save here, clearStoryboard() races against loadFromFirestore and
        // ImageGenerator's direct Firestore reads, causing them to find 0 scenes.
        if (!isInitialSnapshot) {
          (async () => {
            try {
              // Save to per-part path (primary storage)
              await clearStoryboardPart(currentProjectId, partIdx);
              await savePartMeta(currentProjectId, partIdx, {
                partIndex: partIdx,
                characterIdSummary: normalizedCharacterIdSummary,
                genre: normalizedGenre,
                // #865: the per-part doc is the primary storage, so the LLM provenance
                // has to land here — the project-level `storyboard/data` doc the backend
                // stamps is shared by every part and describes only the last generation.
                llmProvider: update.llmProvider,
                llmModel: update.llmModel,
              });
              await savePartVoicePrompts(currentProjectId, partIdx, normalizedVoicePrompts);

              for (let sceneIndex = 0; sceneIndex < normalizedScenes.length; sceneIndex++) {
                const scene = normalizedScenes[sceneIndex];
                await savePartScene(currentProjectId, partIdx, sceneIndex, {
                  sceneTitle: scene.sceneTitle,
                  sceneUid: scene.sceneUid,
                });

                for (let clipIndex = 0; clipIndex < scene.clips.length; clipIndex++) {
                  const clip = scene.clips[clipIndex];
                  await savePartClip(currentProjectId, partIdx, sceneIndex, clipIndex, {
                    clipUid: clip.clipUid,
                    sceneUid: clip.sceneUid ?? scene.sceneUid,
                    // #809: re-passed on every write — both clip writers are setDoc
                    // without merge, so an omitted field erases the producer identity.
                    provider: clip.provider,
                    providerModelVersion: clip.providerModelVersion,
                    generationParams: clip.generationParams,
                    story: clip.story || "",
                    attentionDevice: clip.attentionDevice || "",
                    attentionAction: clip.attentionAction || "",
                    attentionExpression: clip.attentionExpression || "",
                    attentionMood: clip.attentionMood || "",
                    imagePromptA: clip.imagePromptA || "",
                    imagePromptB: clip.imagePromptB || "",
                    imagePromptC: clip.imagePromptC || "",
                    imagePromptD: clip.imagePromptD || "",
                    imagePrompt: clip.imagePrompt || "",
                    imagePromptEnd: clip.imagePromptEnd || "",
                    videoPrompt: clip.videoPrompt || "",
                    videoPromptA: clip.videoPromptA || "",
                    videoPromptB: clip.videoPromptB || "",
                    videoPromptC: clip.videoPromptC || "",
                    videoPromptD: clip.videoPromptD || "",
                    soraVideoPrompt: clip.soraVideoPrompt || "",
                    veoVideoPrompt: clip.veoVideoPrompt || "",
                    pixAiPrompt: clip.pixAiPrompt || "",
                    backgroundPrompt: clip.backgroundPrompt || "",
                    backgroundId: clip.backgroundId || "",
                    backgroundIdA: clip.backgroundIdA || "",
                    backgroundIdB: clip.backgroundIdB || "",
                    backgroundIdC: clip.backgroundIdC || "",
                    backgroundIdD: clip.backgroundIdD || "",
                    dialogue: clip.dialogue || "",
                    dialogueEn: clip.dialogueEn || "",
                    // #938: setDoc without merge — an omitted field erases it.
                    speaker: clip.speaker,
                    glossaryIdLeaks: clip.glossaryIdLeaks,
                    narration: clip.narration || "",
                    narrationEn: clip.narrationEn || "",
                    sfx: clip.sfx || "",
                    sfxEn: clip.sfxEn || "",
                    bgm: clip.bgm || "",
                    bgmEn: clip.bgmEn || "",
                    length: clip.length || "",
                    accumulatedTime: clip.accumulatedTime || "",
                    trailerScriptKo: clip.trailerScriptKo || "",
                    trailerScriptEn: clip.trailerScriptEn || "",
                    patternBeat: clip.patternBeat ?? null,
                    patternBeatIndex: clip.patternBeatIndex ?? null,
                    directionRuleIds: clip.directionRuleIds ?? null,
                  });
                }
              }

              // Also save to flat path (for backwards compat with ImageGenerator reads)
              await clearStoryboard(currentProjectId);
              await saveStoryboardMeta(
                currentProjectId,
                undefined,
                undefined,
                normalizedCharacterIdSummary,
                normalizedGenre
              );
              await saveVoicePrompts(currentProjectId, normalizedVoicePrompts);
              for (let sceneIndex = 0; sceneIndex < normalizedScenes.length; sceneIndex++) {
                const scene = normalizedScenes[sceneIndex];
                await saveScene(currentProjectId, sceneIndex, {
                  sceneTitle: scene.sceneTitle,
                  sceneUid: scene.sceneUid,
                });
                for (let clipIndex = 0; clipIndex < scene.clips.length; clipIndex++) {
                  const clip = scene.clips[clipIndex];
                  await saveClip(currentProjectId, sceneIndex, clipIndex, {
                    clipUid: clip.clipUid,
                    sceneUid: clip.sceneUid ?? scene.sceneUid,
                    // #809: re-passed on every write — both clip writers are setDoc
                    // without merge, so an omitted field erases the producer identity.
                    provider: clip.provider,
                    providerModelVersion: clip.providerModelVersion,
                    generationParams: clip.generationParams,
                    story: clip.story || "",
                    attentionDevice: clip.attentionDevice || "",
                    attentionAction: clip.attentionAction || "",
                    attentionExpression: clip.attentionExpression || "",
                    attentionMood: clip.attentionMood || "",
                    imagePromptA: clip.imagePromptA || "",
                    imagePromptB: clip.imagePromptB || "",
                    imagePromptC: clip.imagePromptC || "",
                    imagePromptD: clip.imagePromptD || "",
                    imagePrompt: clip.imagePrompt || "",
                    imagePromptEnd: clip.imagePromptEnd || "",
                    videoPrompt: clip.videoPrompt || "",
                    videoPromptA: clip.videoPromptA || "",
                    videoPromptB: clip.videoPromptB || "",
                    videoPromptC: clip.videoPromptC || "",
                    videoPromptD: clip.videoPromptD || "",
                    soraVideoPrompt: clip.soraVideoPrompt || "",
                    veoVideoPrompt: clip.veoVideoPrompt || "",
                    pixAiPrompt: clip.pixAiPrompt || "",
                    backgroundPrompt: clip.backgroundPrompt || "",
                    backgroundId: clip.backgroundId || "",
                    backgroundIdA: clip.backgroundIdA || "",
                    backgroundIdB: clip.backgroundIdB || "",
                    backgroundIdC: clip.backgroundIdC || "",
                    backgroundIdD: clip.backgroundIdD || "",
                    dialogue: clip.dialogue || "",
                    dialogueEn: clip.dialogueEn || "",
                    // #938: setDoc without merge — an omitted field erases it.
                    speaker: clip.speaker,
                    glossaryIdLeaks: clip.glossaryIdLeaks,
                    narration: clip.narration || "",
                    narrationEn: clip.narrationEn || "",
                    sfx: clip.sfx || "",
                    sfxEn: clip.sfxEn || "",
                    bgm: clip.bgm || "",
                    bgmEn: clip.bgmEn || "",
                    length: clip.length || "",
                    accumulatedTime: clip.accumulatedTime || "",
                    trailerScriptKo: clip.trailerScriptKo || "",
                    trailerScriptEn: clip.trailerScriptEn || "",
                    patternBeat: clip.patternBeat ?? null,
                    patternBeatIndex: clip.patternBeatIndex ?? null,
                    directionRuleIds: clip.directionRuleIds ?? null,
                  });
                }
              }

              // Build D1/D2 dataset for review (non-blocking — does not affect storyboard UI)
              try {
                const resolvedProjectName = projectName ?? currentProjectId ?? "unknown";
                const sourceText = storySplitterResult?.parts?.[partIdx]?.text ?? "";
                const adaptedScenes = storyAdaptationParts[partIdx]?.adaptedScenes ?? [];
                const generationResult = {
                  scenes: normalizedScenes,
                  voicePrompts: normalizedVoicePrompts,
                  characterIdSummary: normalizedCharacterIdSummary,
                  genre: normalizedGenre,
                  adaptation_log: update.adaptation_log,
                } as unknown as GenerationResult;
                const d1 = buildD1(
                  generationResult,
                  (update.adaptation_log ?? []) as AdaptationLogEntry[],
                  resolvedProjectName,
                  partIdx,
                  { sourceText, adaptedScenes }
                );
                let finalD1 = d1;
                try {
                  const evaluation = await evaluateD1Semantics(d1, sourceText, adaptedScenes);
                  finalD1 = { ...d1, evaluation };

                  const hasRepairableCharacters = evaluation.perCharacter.some(
                    (c) => c.wantScore < 2 || c.needScore < 2
                  );
                  if (!evaluation.passed && hasRepairableCharacters) {
                    const repairedD1 = await repairD1(finalD1, evaluation, sourceText, adaptedScenes);
                    const repairedFields = repairedD1.evaluation?.repairedFields ?? [];
                    const reEvaluation = await evaluateD1Semantics(repairedD1, sourceText, adaptedScenes);
                    finalD1 = { ...repairedD1, evaluation: { ...reEvaluation, repairedFields } };
                  }

                  if (!finalD1.evaluation?.passed) {
                    finalD1 = { ...finalD1, review_status: "needs_review" };
                  }
                } catch (evalErr) {
                  console.error("[MithrilContext:Dataset] Evaluation/repair failed, using raw D1:", evalErr);
                }
                const d2 = buildD2(finalD1);
                setPendingDatasets((prev) =>
                  sortPendingDatasets([
                    { d1: finalD1, d2, partIndex: partIdx },
                    ...prev.filter((dataset) => dataset.partIndex !== partIdx),
                  ])
                );
              } catch (datasetErr) {
                console.error("[MithrilContext:Dataset] ERROR building dataset:", datasetErr);
              }
            } catch (saveErr) {
              console.error("[MithrilContext:StoryboardSave] ERROR saving storyboard:", saveErr);
            }
          })();
        }
      } else if (update.status === "failed") {
        storyboardProcessedJobIdsRef.current.add(update.jobId);
        storyboardJobIdRef.current = null;
        setStoryboardJobId(null);
        updateStoryboardJobId(currentProjectId, null).catch((error) => {
          console.error("Error clearing storyboard job ID after failure:", error);
        });
        setStoryboardGenerator((prev) => ({
          ...prev,
          isGenerating: false,
          error:
            update.errorCode === "validation_error"
              ? `AI output validation failed (${update.validationStage ?? "unknown stage"}): ${update.error ?? ""}`
              : update.error ?? "Storyboard generation failed",
        }));
      } else if (update.status === "generating") {
        // Job is processing - only update if this is our tracked job
        const currentJobId = storyboardJobIdRef.current;
        if (currentJobId && update.jobId === currentJobId) {
          setStoryboardGenerator((prev) => ({
            ...prev,
            isGenerating: true,
            error: null,
          }));
        }
      }
    };

    const unsubscribe = subscribeToProjectStoryboardJobs(
      currentProjectId,
      (jobs: JobQueueDocument[]) => {
        const currentJobId = storyboardJobIdRef.current;
        const isInitial = storyboardInitialSnapshotRef.current;
        storyboardInitialSnapshotRef.current = false;

        if (isInitial && !currentJobId) {
          // Initial snapshot fired before loadFromFirestore restored the jobId.
          // Re-track a genuinely in-flight job so a page refresh mid-generation
          // keeps showing progress.
          //
          // The query returns EVERY storyboard job for the project (no terminal
          // filter / ordering / limit), so we must not blindly re-track the first
          // non-terminal doc we see: an orphaned job stuck in pending/generating
          // (backend crash, never marked terminal) would pin isGenerating=true on
          // every visit. Guard two ways:
          //   1. Only consider the single NEWEST job by created_at.
          //   2. Ignore it if it hasn't progressed in STALE_JOB_MS (treat as dead).
          const STALE_JOB_MS = 15 * 60 * 1000;
          const parseTs = (s: string | undefined): number => {
            const t = s ? Date.parse(s) : NaN;
            return Number.isNaN(t) ? 0 : t;
          };
          const newestJob = jobs
            .slice()
            .sort((a, b) => parseTs(b.created_at) - parseTs(a.created_at))[0];

          if (newestJob) {
            const update = mapStoryboardJobToUpdate(newestJob);
            const isInFlight = update.status === "generating" || update.status === "pending";
            const lastActivity = parseTs(newestJob.updated_at) || parseTs(newestJob.created_at);
            const isStale = lastActivity === 0 || Date.now() - lastActivity > STALE_JOB_MS;

            if (isInFlight && !isStale) {
              // Re-track the in-flight job
              storyboardJobIdRef.current = update.jobId;
              setStoryboardJobId(update.jobId);
              setStoryboardGenerator((prev) => ({
                ...prev,
                isGenerating: true,
                error: null,
              }));
            }
          }
          return;
        }

        jobs.forEach((job) => {
          const update = mapStoryboardJobToUpdate(job);

          // Only process updates for the current tracked job
          if (!currentJobId || update.jobId !== currentJobId) {
            return;
          }

          processStoryboardUpdate(update);
        });
      }
    );

    return () => {
      unsubscribe();
    };
    // TODO: storySplitterResult in deps causes re-subscription on each split — fix separately
  }, [currentProjectId, projectName, storySplitterResult, storyAdaptationParts]); // eslint-disable-line react-hooks/exhaustive-deps
}
