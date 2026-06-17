"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import {
  useI2VStoryboardOrchestrator,
  type StoryboardJobUpdate,
} from "../../ImageToVideo/ImageToScriptWriter/useI2VStoryboardOrchestrator";
import {
  getImageSplitterMeta,
  getMangaPages,
  getMangaPanels,
  getI2VScenes,
  getI2VClips,
  getI2VVoicePrompts,
  getActiveProjectI2VStoryboardJobs,
} from "../../services/firestore";
import type { Scene, VoicePrompt, Continuity } from "../../ImageToVideo/ImageToScriptWriter/types";

export type GuidedImageScriptPhase = "idle" | "running" | "done" | "error";

export interface UseGuidedImageScript {
  phase: GuidedImageScriptPhase;
  error: string | null;
  scenes: Scene[];
  voicePrompts: VoicePrompt[];
  hasEndPrompts: boolean;
  panelCount: number;
  run: () => Promise<void>;
  cancel: () => Promise<void>;
  reset: () => void;
}

export function useGuidedImageScript(): UseGuidedImageScript {
  const { customApiKey } = useMithril();
  const { currentProject, currentProjectId } = useProject();

  const [phase, setPhase] = useState<GuidedImageScriptPhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [scenes, setScenes] = useState<Scene[]>([]);
  const [voicePrompts, setVoicePrompts] = useState<VoicePrompt[]>([]);
  const [panelCount, setPanelCount] = useState(0);

  // Gates completion watcher — only flip done/error for OUR run()
  const runningRef = useRef(false);
  // Maps referenceImageIndex → panel S3 URL (stored in imageBase64 field per PanelData convention)
  const allPanelsRef = useRef<Array<{ imageBase64: string }>>([]);
  // Prevents double Firestore loads
  const isLoadingRef = useRef(false);

  // Extract completed-update mapping into a stable helper so both the
  // mid-session path and the resume (pendingUpdate drain) path can reuse it
  // without routing through the same gated callback.
  const applyCompletedUpdate = useCallback((update: StoryboardJobUpdate) => {
    if (!update.scenes) return;
    const currentPanels = allPanelsRef.current;
    const mappedScenes: Scene[] = update.scenes.map((scene) => ({
      sceneTitle: scene.sceneTitle,
      clips: scene.clips.map((clip) => {
        let refImage: string | undefined;
        if (
          clip.referenceImageIndex !== undefined &&
          clip.referenceImageIndex >= 0 &&
          clip.referenceImageIndex < currentPanels.length
        ) {
          refImage = currentPanels[clip.referenceImageIndex].imageBase64;
        }
        return {
          story: clip.story,
          storyDetailKo: clip.storyDetailKo,
          storyGroupLabel: clip.storyGroupLabel,
          storyGroupSize: clip.storyGroupSize,
          imagePrompt: clip.imagePrompt,
          imagePromptEnd: clip.imagePromptEnd,
          videoPrompt: clip.videoPrompt,
          videoApi: clip.videoApi || "Grok",
          pixAiPrompt: clip.pixAiPrompt,
          soraVideoPrompt: clip.soraVideoPrompt ?? "",
          dialogue: clip.dialogue,
          dialogueEn: clip.dialogueEn,
          sfx: clip.sfx,
          sfxEn: clip.sfxEn,
          bgm: clip.bgm,
          bgmEn: clip.bgmEn,
          length: clip.length,
          accumulatedTime: clip.accumulatedTime,
          backgroundPrompt: clip.backgroundPrompt,
          backgroundId: clip.backgroundId,
          referenceImageIndex: clip.referenceImageIndex,
          refFileName: clip.refFileName,
          facePresent: clip.facePresent,
          referenceImage: refImage,
        } satisfies Continuity;
      }),
    }));

    setScenes(mappedScenes);
    setVoicePrompts(update.voicePrompts || []);
    setPhase("done");
  }, []);

  // Stable callback for mid-session orchestrator updates.
  // completed is gated on runningRef so stale Firestore snapshots don't
  // flip phase to "done" before the user's run() has a result.
  const handleJobUpdate = useCallback((update: StoryboardJobUpdate) => {
    const inProgressStatuses = [
      "pending",
      "submitted",
      "polling",
      "preparing",
      "generating",
      "uploading",
    ] as const;

    if ((inProgressStatuses as ReadonlyArray<string>).includes(update.status)) {
      setPhase("running");
      return;
    }

    if (update.status === "completed" && update.scenes) {
      // Only apply if this is the result of OUR run() call.
      // Resume completions arrive via the pendingUpdate drain (see below)
      // and are applied unconditionally by applyCompletedUpdate.
      if (!runningRef.current) return;
      runningRef.current = false;
      applyCompletedUpdate(update);
      return;
    }

    if (update.status === "failed" || update.status === "cancelled") {
      if (runningRef.current) {
        runningRef.current = false;
        setPhase("error");
        setError(
          update.status === "failed"
            ? "Storyboard generation failed."
            : "Cancelled."
        );
      }
    }
  }, [applyCompletedUpdate]);

  const orchestrator = useI2VStoryboardOrchestrator({
    projectId: currentProjectId,
    customApiKey,
    onJobUpdate: handleJobUpdate,
    enabled: !!currentProjectId,
  });

  // Keep orchestratorRef in sync so run()/cancel() never get stale references
  const orchestratorRef = useRef(orchestrator);
  useEffect(() => {
    orchestratorRef.current = orchestrator;
  }, [orchestrator]);

  // Reset on project change
  useEffect(() => {
    runningRef.current = false;
    isLoadingRef.current = false;
    setPhase("idle");
    setError(null);
    setScenes([]);
    setVoicePrompts([]);
    setPanelCount(0);
    allPanelsRef.current = [];
  }, [currentProjectId]);

  // Load panels from Firestore + resume check
  useEffect(() => {
    if (!currentProjectId || isLoadingRef.current) return;

    const load = async () => {
      isLoadingRef.current = true;
      try {
        // 1. Check if imageSplitter data exists
        const meta = await getImageSplitterMeta(currentProjectId);
        if (!meta) {
          isLoadingRef.current = false;
          return;
        }

        // 2. Load all pages + panels
        const pages = await getMangaPages(currentProjectId);
        const flatPanels: Array<{ imageBase64: string }> = [];

        for (const page of pages) {
          const panels = await getMangaPanels(currentProjectId, page.pageIndex);
          for (const panel of panels) {
            // panel.imageRef is an S3 URL; stored in imageBase64 field to match PanelData convention
            // Skip panels without an imageRef (not yet uploaded)
            if (panel.imageRef) {
              flatPanels.push({ imageBase64: panel.imageRef });
            }
          }
        }

        allPanelsRef.current = flatPanels;
        setPanelCount(flatPanels.length);

        // 3. Resume check — load existing scenes from Firestore
        const firestoreScenes = await getI2VScenes(currentProjectId);
        if (firestoreScenes.length > 0) {
          const loadedScenes: Scene[] = [];
          for (const scene of firestoreScenes) {
            const firestoreClips = await getI2VClips(
              currentProjectId,
              scene.sceneIndex
            );
            const clips: Continuity[] = firestoreClips.map((c) => ({
              story: c.story || "",
              storyDetailKo: c.storyDetailKo,
              storyGroupLabel: c.storyGroupLabel,
              storyGroupSize: c.storyGroupSize,
              imagePrompt: c.imagePrompt || "",
              imagePromptEnd: c.imagePromptEnd,
              videoPrompt: c.videoPrompt || "",
              videoApi: c.videoApi || "Grok",
              pixAiPrompt: c.pixAiPrompt,
              soraVideoPrompt: c.soraVideoPrompt || "",
              dialogue: c.dialogue || "",
              dialogueEn: c.dialogueEn || "",
              sfx: c.sfx || "",
              sfxEn: c.sfxEn || "",
              bgm: c.bgm || "",
              bgmEn: c.bgmEn || "",
              length: c.length || "",
              accumulatedTime: c.accumulatedTime || "",
              backgroundPrompt: c.backgroundPrompt || "",
              backgroundId: c.backgroundId || "",
              referenceImageIndex: c.referenceImageIndex,
              referenceImageUrl: c.referenceImageUrl,
              refFileName: c.refFileName,
              facePresent: c.facePresent,
              // If a custom reference image URL was saved, use it directly
              referenceImage:
                c.referenceImageUrl ||
                (c.referenceImageIndex !== undefined &&
                c.referenceImageIndex >= 0 &&
                c.referenceImageIndex < flatPanels.length
                  ? flatPanels[c.referenceImageIndex].imageBase64
                  : undefined),
            }));

            loadedScenes.push({ sceneTitle: scene.sceneTitle, clips });
          }

          const vp = await getI2VVoicePrompts(currentProjectId);
          setScenes(loadedScenes);
          setVoicePrompts(
            vp.map((v) => ({ promptKo: v.promptKo, promptEn: v.promptEn }))
          );
          setPhase("done");
        }

        // 4. Check for any in-flight jobs (re-attach polling)
        const activeJobs = await getActiveProjectI2VStoryboardJobs(currentProjectId);
        if (activeJobs.length > 0) {
          const sortedJobs = activeJobs.sort((a, b) =>
            (b.created_at || "").localeCompare(a.created_at || "")
          );
          const latestJob = sortedJobs[0];
          orchestratorRef.current.setActiveJobId(latestJob.id);
          runningRef.current = true;
          setPhase("running");
        }
      } catch (err) {
        console.error("useGuidedImageScript: error loading from Firestore", err);
      } finally {
        isLoadingRef.current = false;
      }
    };

    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // Drain pending (resume) update once panels are loaded.
  // Uses applyCompletedUpdate directly — NOT handleJobUpdate — so the resume
  // path is unconditional and is never blocked by the runningRef gate.
  useEffect(() => {
    if (!orchestrator.pendingUpdate) return;
    if (allPanelsRef.current.length === 0) return;
    applyCompletedUpdate(orchestrator.pendingUpdate);
    orchestrator.clearPendingUpdate();
  }, [orchestrator.pendingUpdate, applyCompletedUpdate, orchestrator.clearPendingUpdate]);

  const run = useCallback(async () => {
    if (!currentProjectId) {
      setError("No project selected.");
      setPhase("error");
      return;
    }

    if (allPanelsRef.current.length === 0) {
      setError("Complete the Panel Review step first — no panels are available.");
      setPhase("error");
      return;
    }

    setError(null);
    runningRef.current = true;
    setPhase("running");

    const panelUrls = allPanelsRef.current.map((p) => p.imageBase64);
    const panelLabels = allPanelsRef.current.map((_, i) =>
      String(i + 1).padStart(3, "0") + ".png"
    );
    const imageGuide =
      currentProject?.guidedSettings?.stylePrompt || undefined;

    const result = await orchestratorRef.current.submitJob({
      panelUrls,
      panelLabels,
      imageGuide,
    });

    if (!result.success) {
      runningRef.current = false;
      setPhase("error");
      setError(result.error || "Failed to submit.");
    }
  }, [currentProjectId, currentProject]);

  const cancel = useCallback(async () => {
    await orchestratorRef.current.cancelJob();
    runningRef.current = false;
    setPhase("error");
    setError("Cancelled.");
  }, []);

  const reset = useCallback(() => {
    runningRef.current = false;
    setPhase("idle");
    setError(null);
    setScenes([]);
    setVoicePrompts([]);
  }, []);

  const hasEndPrompts = scenes.some((s) =>
    s.clips.some((c) => !!c.imagePromptEnd)
  );

  return {
    phase,
    error,
    scenes,
    voicePrompts,
    hasEndPrompts,
    panelCount,
    run,
    cancel,
    reset,
  };
}
