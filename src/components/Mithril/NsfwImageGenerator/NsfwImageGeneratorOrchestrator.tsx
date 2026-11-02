"use client";

/**
 * ImageGeneratorOrchestrator - Orchestrator-based image generation component
 *
 * This component uses the mithril-backend job orchestrator instead of
 * direct API calls. Benefits:
 * - Server-side job queue with retry logic
 * - Real-time status updates via Firestore
 * - Better error handling and recovery
 * - Job resumption on page refresh
 *
 * Enable by setting NEXT_PUBLIC_USE_IMAGE_ORCHESTRATOR=true
 */

import { PageLoading } from "../shared/PageLoading";
import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { v4 as uuidv4 } from "uuid";
import { Loader2, Image as ImageIcon, ChevronDown, Trash2, Sparkles } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import { useToast } from "@/hooks/use-toast";
import type { Scene, Continuity } from "../StoryboardGenerator/types";
import type { BgSheetResultMetadata } from "../BgSheetGenerator/types";
import type {
  ImageGenFrame,
  ImageGenSettings,
  ImageGenAspectRatio,
  CharacterAssetRef,
  BackgroundAssetRef,
  LocalAssetRef,
} from "./types";
import {
  getImageGenMeta,
  getImageGenFrames,
  saveImageGenMeta,
  saveImageGenFrames,
  saveImageGenFrame,
  clearImageGen,
} from "../services/firestore/imageGen";
import { getScenes, getClips } from "../services/firestore/storyboard";
import {
  uploadImageGenReplacementAsset,
  deleteImageGenReplacementAsset,
} from "../services/s3/images";
import FrameCard from "./FrameCard";
import ImageModal from "./ImageModal";
import ThumbnailCreator from "../VideoGenerator/ThumbnailCreator";
import { parseCsvData, colLetterToIndex } from "@/utils/csvHelper";
import { fileToBase64, sanitizeFilename } from "@/utils/fileHelper";
import { useCostTracker } from "../CostContext";
import { compressImage } from "../StoryboardGenerator/utils/imageUtils";
import { useImageOrchestrator, FrameUpdate } from "./useImageOrchestrator";
import { collectFrameReferences, missingSheetsForFrame } from "../shared/collectFrameReferences";
import { priorFramePolicy, isFrameReferenceBuilderEnabled } from "../shared/frameReferenceFlags";
import {
  getActiveProjectImageJobs,
  mapImageJobToFrameUpdate,
} from "../services/firestore/jobQueue";

const ID_CANDIDATE_REGEX = /(?:^|[^A-Z0-9_-])([A-Z][A-Z0-9_-]{2,})(?=$|[^A-Z0-9_-])/g;
function extractIdCandidates(prompt: string): string[] {
  const upper = prompt.toUpperCase();
  const matches: string[] = [];
  for (const m of upper.matchAll(ID_CANDIDATE_REGEX)) {
    const candidate = m[1];
    if (candidate) matches.push(candidate);
  }
  return matches;
}

// Shot group color utility for alternating group colors
const getShotColor = (index: number) => {
  const colors = [
    "border-l-cyan-500/50 bg-cyan-500/5",
    "border-l-purple-500/50 bg-purple-500/5",
    "border-l-amber-500/50 bg-amber-500/5",
    "border-l-emerald-500/50 bg-emerald-500/5",
    "border-l-indigo-500/50 bg-indigo-500/5",
  ];
  return colors[index % colors.length];
};

const aspectRatios: { value: string; labelKey: TranslationKey }[] = [
  { value: "16:9", labelKey: "imagegen_aspect_landscape" },
  { value: "9:16", labelKey: "imagegen_aspect_portrait" },
  { value: "1:1", labelKey: "imagegen_aspect_square" },
];

export default function NsfwImageGeneratorOrchestrator() {
  const {
    currentStage,
    currentProjectId,
    getStageResult,
    setStageResult,
    customApiKey,
    isLoading: isContextLoading,
    propDesignerGenerator,
    renameProp,
  } = useMithril();
  const { t } = useLanguage();
  const { toast } = useToast();
  const { trackImageGeneration, isClockedIn } = useCostTracker();

  // Local state
  const [frames, setFrames] = useState<ImageGenFrame[]>([]);
  const [settings, setSettings] = useState<ImageGenSettings>({
    stylePrompt: "2D Anime, High Quality, Cinematic Lighting",
    aspectRatio: "16:9",
  });
  const [characterAssets, setCharacterAssets] = useState<CharacterAssetRef[]>([]);
  const [backgroundAssets, setBackgroundAssets] = useState<BackgroundAssetRef[]>([]);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [isLoadingData, setIsLoadingData] = useState(false);
  const [isBatchRunning, setIsBatchRunning] = useState(false);
  const [batchProgress, setBatchProgress] = useState<{ current: number; total: number } | null>(null);
  const [batchRange, setBatchRange] = useState("");
  const [selectedImageUrl, setSelectedImageUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // CSV Import state
  const [isCsvPanelOpen, setIsCsvPanelOpen] = useState(false);
  const [parsedCsvData, setParsedCsvData] = useState<Record<string, string>[] | null>(null);
  const [csvHeaders, setCsvHeaders] = useState<string[]>([]);
  const [csvStartRow, setCsvStartRow] = useState("2");
  const [csvPromptACol, setCsvPromptACol] = useState("I");
  const [csvPromptBCol, setCsvPromptBCol] = useState("J");
  const [csvPromptCCol, setCsvPromptCCol] = useState("K");
  const [csvBgIdCol, setCsvBgIdCol] = useState("E");

  // Local uploaded assets state
  const [localAssets, setLocalAssets] = useState<LocalAssetRef[]>([]);

  // Inline asset name editing state
  const [editingAssetId, setEditingAssetId] = useState<string | null>(null);
  const [editingAssetName, setEditingAssetName] = useState<string>("");

  // Refs for stable references in async operations
  const framesRef = useRef<ImageGenFrame[]>([]);
  const isBatchRunningRef = useRef(false);
  const isMountedRef = useRef(true);
  const activeJobsRef = useRef<Set<string>>(new Set());
  const frameToJobMap = useRef<Map<string, string>>(new Map()); // frameId -> jobId mapping
  const shouldStopRef = useRef(false);
  const currentProjectIdRef = useRef(currentProjectId);

  // Keep refs in sync
  useEffect(() => {
    framesRef.current = frames;
  }, [frames]);

  useEffect(() => {
    currentProjectIdRef.current = currentProjectId;
  }, [currentProjectId]);

  useEffect(() => {
    isBatchRunningRef.current = isBatchRunning;
  }, [isBatchRunning]);

  // Cleanup on unmount
  useEffect(() => {
    isMountedRef.current = true;
    shouldStopRef.current = false;
    return () => {
      isMountedRef.current = false;
      shouldStopRef.current = true;
      isBatchRunningRef.current = false;
      activeJobsRef.current.clear();
      frameToJobMap.current.clear();
    };
  }, []);

  // Save a single completed frame to Firestore (called from onFrameUpdate)
  const saveCompletedFrame = useCallback(
    async (frame: ImageGenFrame, imageUrl: string, references?: ImageGenFrame["references"]) => {
      const projectId = currentProjectIdRef.current;
      if (!projectId) return;

      try {
        await saveImageGenFrame(projectId, frame.id, {
          sceneIndex: frame.sceneIndex,
          clipIndex: frame.clipIndex,
          ...(frame.clipUid !== undefined && { clipUid: frame.clipUid }),
          ...(references !== undefined && { references }),
          frameLabel: frame.frameLabel,
          frameNumber: frame.frameNumber,
          shotGroup: frame.shotGroup,
          prompt: frame.prompt,
          backgroundId: frame.backgroundId,
          refFrame: frame.refFrame,
          attentionLabel: frame.attentionLabel,
          imageRef: imageUrl,
          imageUpdatedAt: Date.now(),
          status: "completed",
          remixPrompt: frame.remixPrompt || "",
          remixImageRef: frame.remixImageUrl || null,
          editedImageRef: frame.editedImageUrl || null,
        });

        // Update stage result with latest frames
        const latestFrames = framesRef.current;
        setStageResult(7, {
          settings,
          frames: latestFrames.map((f) => ({
            id: f.id,
            sceneIndex: f.sceneIndex,
            clipIndex: f.clipIndex,
            frameLabel: f.frameLabel,
            imageRef: f.id === frame.id ? imageUrl : f.imageUrl,
            status: f.id === frame.id ? "completed" : f.status,
          })),
          createdAt: Date.now(),
        });
      } catch (err) {
        console.error(`[ImageGenOrchestrator] Error saving frame ${frame.frameLabel}:`, err);
      }
    },
    [settings, setStageResult]
  );

  // Orchestrator hook with real-time Firestore updates
  const { submitJob, cancelJob } = useImageOrchestrator({
    projectId: currentProjectId,
    enabled: currentStage === 7,
    onFrameUpdate: useCallback(
      (update: FrameUpdate) => {
        if (!isMountedRef.current) return;

        // Only process updates for jobs we're actively tracking
        if (!update.jobId || !activeJobsRef.current.has(update.jobId)) {
          return;
        }

        // Check if job was in tracking BEFORE we modify it (for toast logic)
        const wasTracked = activeJobsRef.current.has(update.jobId);

        // Look up the frame from ref BEFORE setFrames (avoids React 18 batching issue)
        const currentFrames = framesRef.current;
        const frameForSave =
          currentFrames.find((f) => f.id === update.frameId) ||
          currentFrames.find((f) => f.sceneIndex === update.sceneIndex && f.clipIndex === update.clipIndex) ||
          null;

        setFrames((prev) => {
          const targetIndex =
            prev.findIndex((f) => f.id === update.frameId) !== -1
              ? prev.findIndex((f) => f.id === update.frameId)
              : prev.findIndex((f) => f.sceneIndex === update.sceneIndex && f.clipIndex === update.clipIndex);

          if (targetIndex === -1) return prev;

          const updatedFrames = [...prev];
          const frame = updatedFrames[targetIndex];

          // Preserve old imageUrl during generation/failure - only update if new imageUrl is valid
          const newImageUrl = update.imageUrl && update.imageUrl.trim() !== ""
            ? update.imageUrl
            : frame.imageUrl;

          updatedFrames[targetIndex] = {
            ...frame,
            status: update.status === "completed" ? "completed" :
                    update.status === "failed" ? "failed" :
                    update.status === "retrying" ? "retrying" :
                    update.status === "preparing" || update.status === "generating" || update.status === "uploading" ? "generating" :
                    "pending",
            imageUrl: newImageUrl,
            imageUpdatedAt: update.imageUrl && update.imageUrl.trim() !== "" ? Date.now() : frame.imageUpdatedAt,
            isLoading: update.status === "preparing" || update.status === "generating" || update.status === "uploading" || update.status === "retrying",
            error: update.error,
            ...(update.references !== undefined && { references: update.references }),
          };

          return updatedFrames;
        });

        // Persist completed frame to Firestore OUTSIDE the updater
        if (update.status === "completed" && update.imageUrl && frameForSave) {
          trackImageGeneration(1);
          saveCompletedFrame(frameForSave, update.imageUrl, update.references);
        }

        // Show toast and clean up tracking for terminal states
        // For completed: only clean up if imageUrl is set (backend may write status before image_url)
        if (update.status === "completed" && update.imageUrl && wasTracked) {
          toast({
            title: t("imagegen_toast_image_generated"),
            description: `${t("imagegen_toast_frame_prefix")}${update.frameLabel}${t("imagegen_toast_frame_completed_suffix")}`,
          });
          activeJobsRef.current.delete(update.jobId);
          frameToJobMap.current.delete(update.frameId);
        } else if (update.status === "failed" && wasTracked && !shouldStopRef.current) {
          toast({
            title: t("imagegen_toast_generation_failed"),
            description: update.error || t("imagegen_toast_generation_failed_desc"),
            variant: "destructive",
          });
          activeJobsRef.current.delete(update.jobId);
          frameToJobMap.current.delete(update.frameId);
        }
      },
      [toast, trackImageGeneration, saveCompletedFrame, t]
    ),
  });

  // Load character and background assets from previous stages
  const loadAssets = useCallback(() => {
    // Load characters AND objects from PropDesigner (Stage 5)
    const propResult = propDesignerGenerator.result;
    if (propResult?.props) {
      const characterAndObjectProps = propResult.props.filter(
        p => (p.category === 'character' || p.category === 'object') && !!p.designSheetImageRef
      );
      setCharacterAssets(
        characterAndObjectProps.map((prop) => ({
          id: prop.id,
          name: prop.name,
          imageUrl: prop.designSheetImageRef,
        }))
      );
    } else {
      setCharacterAssets([]);
    }

    // Load backgrounds from Stage 6
    const bgResult = getStageResult(6) as BgSheetResultMetadata | null;
    if (bgResult?.backgrounds) {
      setBackgroundAssets(
        bgResult.backgrounds.map((bg) => ({
          id: bg.id,
          name: bg.name,
          angles: bg.images.map((img) => ({
            angle: img.angle,
            imageRef: img.imageId || "",
          })),
        }))
      );
    } else {
      setBackgroundAssets([]);
    }
  }, [propDesignerGenerator.result, getStageResult]);

  // Reload assets whenever PropDesigner or Stage 6 data changes
  useEffect(() => {
    if (currentStage === 7 && hasLoaded) {
      loadAssets();
    }
  }, [currentStage, hasLoaded, loadAssets]);

  // Load frames from Stage 4 storyboard
  const loadFramesFromStoryboard = useCallback(() => {
    const storyboardData = getStageResult(4) as { scenes: Scene[] } | null;
    if (!storyboardData?.scenes || storyboardData.scenes.length === 0) {
      setError(t("imagegen_error_no_storyboard"));
      return [];
    }

    const newFrames: ImageGenFrame[] = [];
    let shotGroup = 1;

    storyboardData.scenes.forEach((scene, sceneIndex) => {
      scene.clips.forEach((clip: Continuity, clipIndex) => {
        const frameNumber = `${String(sceneIndex + 1).padStart(2, "0")}${String(clipIndex + 1).padStart(2, "0")}`;

        const variants = [
          { prompt: clip.imagePromptA, bgId: clip.backgroundIdA, suffix: "A", attention: "Device" },
          { prompt: clip.imagePromptB, bgId: clip.backgroundIdB, suffix: "B", attention: "Action" },
          { prompt: clip.imagePromptC, bgId: clip.backgroundIdC, suffix: "C", attention: "Expression" },
          { prompt: clip.imagePromptD, bgId: clip.backgroundIdD, suffix: "D", attention: "Mood" },
        ].filter((v) => v.prompt?.trim());

        variants.forEach((v) => {
          newFrames.push({
            id: uuidv4(),
            sceneIndex,
            clipIndex,
            clipUid: clip.clipUid,
            frameLabel: `${shotGroup}${v.suffix}`,
            frameNumber: `${frameNumber}${v.suffix}`,
            shotGroup,
            prompt: v.prompt!,
            backgroundId: v.bgId || clip.backgroundId || "",
            refFrame: "",
            attentionLabel: v.attention,
            imageUrl: null,
            imageBase64: null,
            status: "pending",
            isLoading: false,
            remixPrompt: "",
            remixImageUrl: null,
            remixImageBase64: null,
            hasDrawingEdits: false,
            editedImageUrl: null,
          });
        });

        shotGroup++;
      });
    });

    return newFrames;
  }, [getStageResult, t]);

  // Load data from Firestore or initialize from storyboard
  useEffect(() => {
    if (currentStage !== 7) {
      setHasLoaded(false);
      return;
    }

    if (isContextLoading) {
      return;
    }
    if (hasLoaded) {
      return;
    }

    const loadData = async () => {
      setIsLoadingData(true);
      setError(null);

      try {
        loadAssets();

        if (!currentProjectId) {
          const storyboardFrames = loadFramesFromStoryboard();
          setFrames(storyboardFrames);
          setHasLoaded(true);
          setIsLoadingData(false);
          return;
        }

        // Try to load existing data from Firestore
        const savedMeta = await getImageGenMeta(currentProjectId);
        const savedFrames = await getImageGenFrames(currentProjectId);

        // Load settings if they exist
        if (savedMeta) {
          setSettings({
            stylePrompt: savedMeta.stylePrompt || "",
            aspectRatio: savedMeta.aspectRatio || "16:9",
          });
          if (savedMeta.localAssets && savedMeta.localAssets.length > 0) {
            const assetMetadata: LocalAssetRef[] = savedMeta.localAssets.map((asset) => ({
              id: asset.id,
              name: asset.name,
              mimeType: 'image/webp',
              category: asset.category,
              imageUrl: asset.imageUrl || undefined,
              isRemoved: !!asset.isRemoved,
            }));
            setLocalAssets(assetMetadata);
          }
        }

        if (savedFrames.length > 0) {
          const frameSource = savedMeta?.frameSource;

          // For CSV imports: reconstruct directly from Firestore (no storyboard merge)
          // For storyboard: merge saved data with storyboard frames
          let mergedFrames: ImageGenFrame[] = [];

          if (frameSource === 'csv') {
            mergedFrames = savedFrames.map((sf) => ({
              id: sf.id,
              sceneIndex: sf.sceneIndex,
              clipIndex: sf.clipIndex,
              clipUid: sf.clipUid,
              frameLabel: sf.frameLabel,
              frameNumber: sf.frameNumber,
              shotGroup: sf.shotGroup,
              prompt: sf.prompt,
              backgroundId: sf.backgroundId,
              refFrame: sf.refFrame,
              attentionLabel: sf.attentionLabel,
              imageUrl: sf.imageRef || null,
              imageBase64: null,
              imageUpdatedAt: sf.imageUpdatedAt || undefined,
              status: sf.status || ("pending" as const),
              isLoading: false,
              remixPrompt: sf.remixPrompt || "",
              remixImageUrl: sf.remixImageRef || null,
              remixImageBase64: null,
              hasDrawingEdits: !!sf.editedImageRef,
              editedImageUrl: sf.editedImageRef || null,
              promptVariant: sf.promptVariant,
              clipNumber: sf.clipNumber,
              isFinalized: sf.isFinalized ?? false,
            }));
          } else {
            const storyboardFrames = loadFramesFromStoryboard();

            if (storyboardFrames.length > 0) {
              const savedFrameMap = new Map<string, typeof savedFrames[0]>();
              savedFrames.forEach((f) => {
                savedFrameMap.set(f.frameLabel, f);
              });

              mergedFrames = storyboardFrames.map((sbFrame) => {
                const savedFrame = savedFrameMap.get(sbFrame.frameLabel);
                if (savedFrame) {
                  return {
                    ...sbFrame,
                    id: savedFrame.id || sbFrame.id,
                    prompt: savedFrame.prompt || sbFrame.prompt,
                    backgroundId: savedFrame.backgroundId || sbFrame.backgroundId,
                    refFrame: savedFrame.refFrame || sbFrame.refFrame,
                    attentionLabel: savedFrame.attentionLabel ?? sbFrame.attentionLabel,
                    imageUrl: savedFrame.imageRef || null,
                    imageUpdatedAt: savedFrame.imageUpdatedAt || (savedFrame.imageRef ? Date.now() : undefined),
                    status: savedFrame.status ?? sbFrame.status,
                    remixPrompt: savedFrame.remixPrompt || "",
                    remixImageUrl: savedFrame.remixImageRef || null,
                    hasDrawingEdits: !!savedFrame.editedImageRef,
                    editedImageUrl: savedFrame.editedImageRef || null,
                  };
                }
                return sbFrame;
              });
            } else if (currentProjectId) {
              // Storyboard context not available — load directly from Firestore
              const firestoreScenes = await getScenes(currentProjectId);
              const scenesWithClips: Scene[] = await Promise.all(
                firestoreScenes.map(async (scene) => {
                  const clips = await getClips(currentProjectId, scene.sceneIndex);
                  return {
                    sceneTitle: scene.sceneTitle,
                    clips: clips.map((clip) => ({
                      story: clip.story,
                      imagePrompt: clip.imagePrompt,
                      imagePromptA: clip.imagePromptA,
                      imagePromptB: clip.imagePromptB,
                      imagePromptC: clip.imagePromptC,
                      imagePromptD: clip.imagePromptD,
                      backgroundId: clip.backgroundId,
                      backgroundIdA: clip.backgroundIdA,
                      backgroundIdB: clip.backgroundIdB,
                      backgroundIdC: clip.backgroundIdC,
                      backgroundIdD: clip.backgroundIdD,
                      attentionDevice: clip.attentionDevice,
                      attentionAction: clip.attentionAction,
                      attentionExpression: clip.attentionExpression,
                      attentionMood: clip.attentionMood,
                      videoPrompt: clip.videoPrompt,
                      soraVideoPrompt: clip.soraVideoPrompt,
                      backgroundPrompt: clip.backgroundPrompt,
                      characterInfo: clip.characterInfo,
                      dialogue: clip.dialogue,
                      dialogueEn: clip.dialogueEn,
                      narration: clip.narration || "",
                      narrationEn: clip.narrationEn || "",
                      sfx: clip.sfx,
                      sfxEn: clip.sfxEn,
                      bgm: clip.bgm,
                      bgmEn: clip.bgmEn,
                      length: clip.length,
                      accumulatedTime: clip.accumulatedTime,
                      imageRef: clip.imageRef,
                    })) as Continuity[],
                  };
                })
              );

              if (scenesWithClips.length > 0) {
                const fbFrames: ImageGenFrame[] = [];
                let shotGroup = 1;
                scenesWithClips.forEach((scene, sceneIndex) => {
                  scene.clips.forEach((clip, clipIndex) => {
                    const frameNumber = `${String(sceneIndex + 1).padStart(2, "0")}${String(clipIndex + 1).padStart(2, "0")}`;
                    const variants = [
                      { prompt: clip.imagePromptA, bgId: clip.backgroundIdA, suffix: "A", attention: "Device" },
                      { prompt: clip.imagePromptB, bgId: clip.backgroundIdB, suffix: "B", attention: "Action" },
                      { prompt: clip.imagePromptC, bgId: clip.backgroundIdC, suffix: "C", attention: "Expression" },
                      { prompt: clip.imagePromptD, bgId: clip.backgroundIdD, suffix: "D", attention: "Mood" },
                    ].filter((v) => v.prompt?.trim());
                    variants.forEach((v) => {
                      fbFrames.push({
                        id: uuidv4(),
                        sceneIndex, clipIndex,
                        clipUid: clip.clipUid,
                        frameLabel: `${shotGroup}${v.suffix}`,
                        frameNumber: `${frameNumber}${v.suffix}`,
                        shotGroup, prompt: v.prompt!,
                        backgroundId: v.bgId || clip.backgroundId || "", refFrame: "",
                        attentionLabel: v.attention,
                        imageUrl: null, imageBase64: null,
                        status: "pending", isLoading: false, remixPrompt: "",
                        remixImageUrl: null, remixImageBase64: null,
                        hasDrawingEdits: false, editedImageUrl: null,
                      });
                    });
                    shotGroup++;
                  });
                });

                const savedFrameMap = new Map<string, typeof savedFrames[0]>();
                savedFrames.forEach((f) => savedFrameMap.set(f.frameLabel, f));

                mergedFrames = fbFrames.map((fbFrame) => {
                  const savedFrame = savedFrameMap.get(fbFrame.frameLabel);
                  if (savedFrame) {
                    return {
                      ...fbFrame,
                      id: savedFrame.id || fbFrame.id,
                      prompt: savedFrame.prompt || fbFrame.prompt,
                      backgroundId: savedFrame.backgroundId || fbFrame.backgroundId,
                      refFrame: savedFrame.refFrame || fbFrame.refFrame,
                      attentionLabel: savedFrame.attentionLabel ?? fbFrame.attentionLabel,
                      imageUrl: savedFrame.imageRef || null,
                      imageUpdatedAt: savedFrame.imageUpdatedAt || (savedFrame.imageRef ? Date.now() : undefined),
                      status: savedFrame.status ?? fbFrame.status,
                      remixPrompt: savedFrame.remixPrompt || "",
                      remixImageUrl: savedFrame.remixImageRef || null,
                      hasDrawingEdits: !!savedFrame.editedImageRef,
                      editedImageUrl: savedFrame.editedImageRef || null,
                    };
                  }
                  return fbFrame;
                });

                setStageResult(4, { scenes: scenesWithClips });
              } else {
                mergedFrames = savedFrames.map((sf) => ({
                  id: sf.id, sceneIndex: sf.sceneIndex, clipIndex: sf.clipIndex, clipUid: sf.clipUid,
                  frameLabel: sf.frameLabel, frameNumber: sf.frameNumber, shotGroup: sf.shotGroup,
                  prompt: sf.prompt, backgroundId: sf.backgroundId, refFrame: sf.refFrame,
                  attentionLabel: sf.attentionLabel,
                  imageUrl: sf.imageRef || null, imageBase64: null,
                  imageUpdatedAt: sf.imageUpdatedAt || (sf.imageRef ? Date.now() : undefined),
                  status: sf.status || ("pending" as const), isLoading: false,
                  remixPrompt: sf.remixPrompt || "", remixImageUrl: sf.remixImageRef || null,
                  remixImageBase64: null, hasDrawingEdits: !!sf.editedImageRef,
                  editedImageUrl: sf.editedImageRef || null,
                  promptVariant: sf.promptVariant,
                  clipNumber: sf.clipNumber,
                  isFinalized: sf.isFinalized ?? false,
                }));
              }
            }
          }

          // #967: the merge paths above rebuild frames from the storyboard, so carry the saved reference snapshot over by id.
          const savedReferences = new Map(savedFrames.map((sf) => [sf.id, sf.references]));
          mergedFrames = mergedFrames.map((f) => {
            const references = savedReferences.get(f.id);
            return references ? { ...f, references } : f;
          });

          // Fetch active jobs from job_queue
          try {
            const activeJobs = await getActiveProjectImageJobs(currentProjectId);

            activeJobs.forEach((job) => {
              const frameIdx = mergedFrames.findIndex(
                (f) => f.id === job.frame_id || (f.sceneIndex === job.scene_index && f.clipIndex === job.clip_index)
              );
              if (frameIdx !== -1) {
                const update = mapImageJobToFrameUpdate(job);

                mergedFrames[frameIdx] = {
                  ...mergedFrames[frameIdx],
                  status: update.status === "completed" ? "completed" :
                          update.status === "failed" ? "failed" : "generating",
                  imageUrl: update.imageUrl || mergedFrames[frameIdx].imageUrl,
                  isLoading: update.status === "preparing" || update.status === "generating" || update.status === "uploading",
                  error: update.error,
                };

                // Add to tracking for real-time updates
                activeJobsRef.current.add(job.id);
                frameToJobMap.current.set(mergedFrames[frameIdx].id, job.id);
              }
            });
          } catch (err) {
            console.error("Error fetching active image jobs:", err);
          }

          setFrames(mergedFrames);

          setStageResult(7, {
            settings,
            frames: mergedFrames.map((f) => ({
              id: f.id,
              sceneIndex: f.sceneIndex,
              clipIndex: f.clipIndex,
              frameLabel: f.frameLabel,
              imageRef: f.imageUrl,
              status: f.status,
            })),
            createdAt: Date.now(),
          });
        } else {
          // No saved frames — show empty state, user can apply from storyboard or import via CSV
          setFrames([]);
        }

        setHasLoaded(true);
      } catch (err) {
        console.error("Error loading ImageGen data:", err);
        setError(t("imagegen_error_load_failed"));
      } finally {
        setIsLoadingData(false);
      }
    };

    loadData();
  }, [currentStage, currentProjectId, isContextLoading, hasLoaded, loadAssets, loadFramesFromStoryboard, setStageResult, settings, t]);

  const thumbnailClips = useMemo(() => {
    const storyboardData = getStageResult(4) as { scenes: Scene[] } | null;
    const scenes = storyboardData?.scenes ?? [];
    if (scenes.length === 0) return [];

    const attentionPriority: Record<string, number> = {
      Expression: 4,
      Action: 3,
      Mood: 2,
      Device: 1,
    };
    const bestFrameByClip = new Map<string, ImageGenFrame>();

    frames.forEach((frame) => {
      const key = `${frame.sceneIndex}-${frame.clipIndex}`;
      if (!frame.imageBase64 && !frame.imageUrl) return;

      const existing = bestFrameByClip.get(key);
      if (!existing) {
        bestFrameByClip.set(key, frame);
        return;
      }

      const existingPriority = attentionPriority[existing.attentionLabel || ""] ?? 0;
      const nextPriority = attentionPriority[frame.attentionLabel || ""] ?? 0;

      if (nextPriority > existingPriority) {
        bestFrameByClip.set(key, frame);
      }
    });

    return scenes.flatMap((scene, sceneIndex) =>
      scene.clips
        .map((clip, clipIndex) => {
          const bestFrame = bestFrameByClip.get(`${sceneIndex}-${clipIndex}`);
          const contextParts = [
            scene.sceneTitle ? `Scene Title: ${scene.sceneTitle}` : "",
            clip.story ? `Story Beat: ${clip.story}` : "",
            clip.videoPrompt ? `Video Prompt: ${clip.videoPrompt}` : "",
            bestFrame?.prompt ? `Reference Frame Prompt: ${bestFrame.prompt}` : "",
            bestFrame?.attentionLabel ? `Reference Focus: ${bestFrame.attentionLabel}` : "",
          ].filter(Boolean);

          return {
            sceneIndex,
            clipIndex,
            sceneTitle: scene.sceneTitle,
            videoPrompt: contextParts.join("\n"),
            imageBase64: bestFrame?.imageBase64 ?? null,
            imageUrl: bestFrame?.imageUrl ?? null,
          };
        })
        .filter((clip) => clip.videoPrompt.trim().length > 0)
    );
  }, [frames, getStageResult]);

  // Group frames by shotGroup for display
  const groupedFrames = useMemo(() => {
    const groups: Record<number, ImageGenFrame[]> = {};
    frames.forEach((frame) => {
      const group = frame.shotGroup || 0;
      if (!groups[group]) groups[group] = [];
      groups[group].push(frame);
    });
    return Object.entries(groups).sort((a, b) => Number(a[0]) - Number(b[0]));
  }, [frames]);

  // Collect reference URLs for a frame (backgrounds + characters)
  // The frame's background image and name: a local upload with that id, else the Stage 6 slot ("N-M" =
  // Nth background by name, Mth angle), else a raw angle name typed by hand.
  const resolveFrameBackground = useCallback(
    (frame: ImageGenFrame): { url: string; name: string } | null => {
      if (!frame.backgroundId) return null;
      const localBg = localAssets.find((a) => a.category === "background" && a.id === frame.backgroundId);
      if (localBg?.imageUrl) return { url: localBg.imageUrl, name: localBg.name };

      // backgroundId is in "N-M" slot format (e.g. "1-3" = 1st bg sorted by name, 3rd angle)
      // which matches the slot labels shown in the asset panel.
      const slotParts = frame.backgroundId.match(/^(\d+)-(\d+)$/);
      if (slotParts) {
        const bgIndex = parseInt(slotParts[1]) - 1;
        const angleIndex = parseInt(slotParts[2]) - 1;
        const sortedBgs = [...backgroundAssets].sort((a, b) =>
          a.name.localeCompare(b.name, undefined, { numeric: true })
        );
        const matchedBg = sortedBgs[bgIndex];
        const url = matchedBg?.angles[angleIndex]?.imageRef || "";
        return url ? { url, name: matchedBg.name } : null;
      }
      // Fallback: backgroundId is a raw angle name (e.g. manually typed "Front View")
      for (const bg of backgroundAssets) {
        const angle = bg.angles.find((a) => a.angle === frame.backgroundId);
        if (angle?.imageRef) return { url: angle.imageRef, name: bg.name };
      }
      return null;
    },
    [localAssets, backgroundAssets]
  );

  const collectReferenceUrls = useCallback(
    async (frame: ImageGenFrame): Promise<string[]> => {
      const referenceUrls: string[] = [];

      // 1. Add background reference if specified
      const background = resolveFrameBackground(frame);
      if (background) referenceUrls.push(background.url);

      // 2. Auto-detect characters in prompt and add their images
      const promptText = frame.prompt;
      const matchedCharacterIds = new Set<string>();

      // Check local replacement assets first
      for (const asset of localAssets.filter((a) => a.category === "character")) {
        const escapedId = asset.id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        const escapedName = asset.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        const regexId = new RegExp(`(^|[^a-zA-Z0-9가-힣])${escapedId}(?![a-zA-Z0-9가-힣])`, "i");
        const regexName = new RegExp(`(^|[^a-zA-Z0-9가-힣])${escapedName}(?![a-zA-Z0-9가-힣])`, "i");

        if (regexId.test(promptText) || regexName.test(promptText)) {
          // Explicitly removed original asset: match it to block PropDesigner fallback.
          if (asset.isRemoved) {
            matchedCharacterIds.add(asset.id);
            continue;
          }
          if (asset.imageUrl) {
            referenceUrls.push(asset.imageUrl);
            matchedCharacterIds.add(asset.id);
          }
        }
      }

      // Check PropDesigner assets (skip if already matched from local)
      for (const char of characterAssets) {
        if (matchedCharacterIds.has(char.id)) continue;

        const escapedId = char.id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        const escapedName = char.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        const regexId = new RegExp(`(^|[^a-zA-Z0-9가-힣])${escapedId}(?![a-zA-Z0-9가-힣])`, "i");
        const regexName = new RegExp(`(^|[^a-zA-Z0-9가-힣])${escapedName}(?![a-zA-Z0-9가-힣])`, "i");

        if ((regexId.test(promptText) || regexName.test(promptText)) && char.imageUrl) {
          referenceUrls.push(char.imageUrl);
        }
      }

      // 3. Add reference frame if specified
      if (frame.refFrame) {
        const refFrame = framesRef.current.find((f) => f.frameLabel === frame.refFrame.trim());
        if (refFrame?.imageUrl) {
          referenceUrls.push(refFrame.imageUrl);
        }
      }

      return referenceUrls;
    },
    [localAssets, characterAssets, resolveFrameBackground]
  );

  // #967: the shared builder, used instead of collectReferenceUrls when the gate is on. NSFW frames have no
  // adaptation roster and no master characters, so the prompt text picks the sheets.
  const collectFrameRefs = useCallback(
    (frame: ImageGenFrame) =>
      collectFrameReferences({
        frame,
        frames: framesRef.current,
        localAssets,
        characterAssets,
        masters: [],
        background: resolveFrameBackground(frame),
        clip: null,
        policy: priorFramePolicy(),
      }),
    [localAssets, characterAssets, resolveFrameBackground]
  );

  // Generate image for a single frame using orchestrator
  const generateFrame = useCallback(
    async (frameId: string) => {
      if (!isClockedIn) {
        toast({
          title: t("imagegen_toast_clock_in_required"),
          description: t("imagegen_toast_clock_in_desc"),
          variant: "destructive",
        });
        return;
      }

      if (!currentProjectId) {
        toast({
          title: t("imagegen_toast_project_required"),
          description: t("imagegen_toast_project_desc"),
          variant: "destructive",
        });
        return;
      }

      const frame = frames.find((f) => f.id === frameId);
      if (!frame) return;

      // Clean up old job for this frame if regenerating
      const oldJobId = frameToJobMap.current.get(frameId);
      if (oldJobId) {
        activeJobsRef.current.delete(oldJobId);
        frameToJobMap.current.delete(frameId);
      }

      // Update status to generating
      setFrames((prev) =>
        prev.map((f) => (f.id === frameId ? { ...f, isLoading: true, error: undefined, status: "generating" } : f))
      );

      try {
        // Collect reference URLs
        const frameRefs = isFrameReferenceBuilderEnabled() ? collectFrameRefs(frame) : null;
        const referenceUrls = frameRefs ? frameRefs.map((r) => r.url) : await collectReferenceUrls(frame);

        // Submit to orchestrator
        const response = await submitJob({
          projectId: currentProjectId,
          frameId: frame.id,
          sceneIndex: frame.sceneIndex,
          clipIndex: frame.clipIndex,
          frameLabel: frame.frameLabel,
          prompt: frame.prompt,
          stylePrompt: settings.stylePrompt,
          referenceUrls,
          ...(frameRefs && {
            referenceLabels: frameRefs.map((r) => r.label),
            referenceRoles: frameRefs.map((r) => r.role),
          }),
          aspectRatio: settings.aspectRatio,
          apiKey: customApiKey || undefined,
        });

        // Track this job for updates
        activeJobsRef.current.add(response.jobId);
        frameToJobMap.current.set(frameId, response.jobId);

        // Status updates will come via Firestore subscription
      } catch (err: any) {
        if (!isMountedRef.current) return;

        console.error("Error submitting image job:", err);
        setFrames((prev) =>
          prev.map((f) =>
            f.id === frameId
              ? { ...f, isLoading: false, status: "failed", error: err.message }
              : f
          )
        );

        if (!shouldStopRef.current) {
          toast({
            title: t("imagegen_toast_generation_failed"),
            description: err.message,
            variant: "destructive",
          });
        }
      }
    },
    [frames, currentProjectId, settings, customApiKey, collectReferenceUrls, collectFrameRefs, submitJob, toast, isClockedIn, t]
  );

  // Parse batch range string
  const parseRangeString = (rangeStr: string): [number, number][] => {
    if (!rangeStr.trim()) return [];
    return rangeStr
      .split(",")
      .map((part) => {
        const bits = part.trim().split("-");
        if (bits.length === 2) {
          return [parseInt(bits[0], 10), parseInt(bits[1], 10)] as [number, number];
        }
        const val = parseInt(bits[0], 10);
        return [val, val] as [number, number];
      })
      .filter((r) => !isNaN(r[0]));
  };

  // Check if frame number is in ranges
  const isFrameInRanges = (frameNumber: string, ranges: [number, number][]): boolean => {
    if (ranges.length === 0) return true;
    const numPart = parseInt(frameNumber.replace(/\D/g, ""), 10);
    return ranges.some(([start, end]) => numPart >= start && numPart <= end);
  };

  // Batch generate frames
  const handleBatchGenerate = useCallback(async () => {
    const ranges = parseRangeString(batchRange);
    const framesToProcess = frames.filter(
      (f) => !f.imageUrl && isFrameInRanges(f.frameNumber, ranges)
    );

    if (framesToProcess.length === 0) {
      toast({
        title: t("imagegen_toast_no_frames_to_process"),
        description: t("imagegen_toast_no_frames_to_process_desc"),
        variant: "default",
      });
      return;
    }

    shouldStopRef.current = false;
    isBatchRunningRef.current = true;
    setIsBatchRunning(true);
    setBatchProgress({ current: 0, total: framesToProcess.length });

    for (let i = 0; i < framesToProcess.length; i++) {
      if (!isBatchRunningRef.current || !isMountedRef.current || shouldStopRef.current) break;

      setBatchProgress({ current: i + 1, total: framesToProcess.length });
      await generateFrame(framesToProcess[i].id);

      // Small delay between submissions
      if (i < framesToProcess.length - 1) {
        await new Promise((resolve) => setTimeout(resolve, 500));
      }
    }

    if (isMountedRef.current) {
      setIsBatchRunning(false);
      setBatchProgress(null);
      shouldStopRef.current = false;
    }

    toast({
      title: t("imagegen_toast_batch_submitted"),
      description: `${t("imagegen_toast_submitted_prefix")}${framesToProcess.length}${t("imagegen_toast_submitted_suffix")}`,
      variant: "default",
    });
  }, [frames, batchRange, generateFrame, toast, t]);

  // Stop batch generation
  const handleStopBatch = useCallback(async () => {
    shouldStopRef.current = true;
    isBatchRunningRef.current = false;
    setIsBatchRunning(false);
    setBatchProgress(null);

    // Cancel all active jobs
    for (const jobId of activeJobsRef.current) {
      try {
        await cancelJob({ jobId });
      } catch {
        // Ignore cancel errors
      }
    }
    activeJobsRef.current.clear();
    frameToJobMap.current.clear();

    toast({
      title: t("imagegen_toast_batch_stopped"),
      description: t("imagegen_toast_batch_stopped_desc"),
    });
  }, [cancelJob, toast, t]);

  // Save settings to Firestore
  const handleSaveSettings = useCallback(async () => {
    if (!currentProjectId) return;

    try {
      const localAssetsForFirestore = await Promise.all(
        localAssets.map(async (asset) => {
          try {
            // Keep explicit "removed original" markers as-is (no upload needed)
            if (asset.isRemoved) {
              return {
                id: asset.id,
                name: asset.name,
                imageUrl: "",
                category: asset.category,
                isRemoved: true,
              };
            }

            if (asset.imageUrl) {
              return {
                id: asset.id,
                name: asset.name,
                imageUrl: asset.imageUrl,
                category: asset.category,
                isRemoved: false,
              };
            }

            if (!asset.base64) {
              return null;
            }

            const imageUrl = await uploadImageGenReplacementAsset(
              currentProjectId,
              asset.id,
              asset.category,
              asset.base64,
              asset.mimeType
            );
            return {
              id: asset.id,
              name: asset.name,
              imageUrl,
              category: asset.category,
              isRemoved: false,
            };
          } catch (err) {
            console.error(`Failed to upload replacement asset ${asset.id}:`, err);
            return null;
          }
        })
      );

      const successfulAssets = localAssetsForFirestore.filter((a) => a !== null) as Array<{
        id: string;
        name: string;
        imageUrl: string;
        category: 'character' | 'background';
        isRemoved?: boolean;
      }>;

      // Update local state with S3 URLs so collectReferenceUrls can find them
      if (successfulAssets.length > 0) {
        const urlMap = new Map(successfulAssets.map((a) => [a.id, a.imageUrl]));
        const removedSet = new Set(successfulAssets.filter((a) => a.isRemoved).map((a) => a.id));
        setLocalAssets((prev) =>
          prev.map((a) =>
            urlMap.has(a.id)
              ? { ...a, imageUrl: urlMap.get(a.id), isRemoved: removedSet.has(a.id) }
              : a
          )
        );
      }

      await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, successfulAssets);

      const frameInputs = frames.map((f) => ({
        id: f.id,
        input: {
          sceneIndex: f.sceneIndex,
          clipIndex: f.clipIndex,
          ...(f.clipUid !== undefined && { clipUid: f.clipUid }),
          frameLabel: f.frameLabel,
          frameNumber: f.frameNumber,
          shotGroup: f.shotGroup,
          prompt: f.prompt,
          backgroundId: f.backgroundId,
          refFrame: f.refFrame,
          status: f.status,
          ...(f.attentionLabel !== undefined && { attentionLabel: f.attentionLabel }),
          ...(f.imageUrl && { imageRef: f.imageUrl }),
          ...(f.remixPrompt && { remixPrompt: f.remixPrompt }),
          ...(f.remixImageUrl !== null && { remixImageRef: f.remixImageUrl }),
          ...(f.editedImageUrl !== null && { editedImageRef: f.editedImageUrl }),
          promptVariant: f.promptVariant,
          clipNumber: f.clipNumber,
          isFinalized: f.isFinalized,
        },
      }));
      await saveImageGenFrames(currentProjectId, frameInputs);

      setStageResult(7, {
        settings,
        frames: frames.map((f) => ({
          id: f.id,
          sceneIndex: f.sceneIndex,
          clipIndex: f.clipIndex,
          frameLabel: f.frameLabel,
          imageRef: f.imageUrl,
          status: f.status,
        })),
        createdAt: Date.now(),
      });

      toast({
        title: t("imagegen_toast_saved"),
        description: t("imagegen_toast_saved_desc"),
        variant: "default",
      });
    } catch (err) {
      console.error("Error saving:", err);
      toast({
        title: t("imagegen_toast_save_failed"),
        description: t("imagegen_toast_save_failed_desc"),
        variant: "destructive",
      });
    }
  }, [currentProjectId, settings, frames, localAssets, setStageResult, toast, t]);

  // Clear all data
  const handleClear = useCallback(async () => {
    if (!confirm(t("imagegen_confirm_clear"))) return;

    if (currentProjectId) {
      try {
        await clearImageGen(currentProjectId);
      } catch (err) {
        console.error("Error clearing:", err);
      }
    }

    const storyboardFrames = loadFramesFromStoryboard();
    setFrames(storyboardFrames);
    setStageResult(7, null);

    toast({
      title: t("imagegen_toast_cleared"),
      description: t("imagegen_toast_cleared_desc"),
      variant: "default",
    });
  }, [currentProjectId, loadFramesFromStoryboard, setStageResult, toast, t]);

  // Apply from storyboard
  const handleApplyFromStoryboard = useCallback(async () => {
    const storyboardFrames = loadFramesFromStoryboard();
    if (storyboardFrames.length === 0) {
      return;
    }

    const freshFrames = storyboardFrames.map((f) => ({
      ...f,
      imageUrl: null,
      imageBase64: null,
      status: "pending" as const,
      remixImageUrl: null,
      remixImageBase64: null,
      hasDrawingEdits: false,
      editedImageUrl: null,
    }));

    setFrames(freshFrames);
    setError(null);

    if (currentProjectId) {
      try {
        await clearImageGen(currentProjectId);

        const frameInputs = freshFrames.map((f) => ({
          id: f.id,
          input: {
            sceneIndex: f.sceneIndex,
            clipIndex: f.clipIndex,
            ...(f.clipUid !== undefined && { clipUid: f.clipUid }),
            frameLabel: f.frameLabel,
            frameNumber: f.frameNumber,
            shotGroup: f.shotGroup,
            prompt: f.prompt,
            backgroundId: f.backgroundId,
            refFrame: f.refFrame,
            imageRef: "",
            status: f.status,
            remixPrompt: "",
            remixImageRef: null,
            editedImageRef: null,
            ...(f.attentionLabel !== undefined && { attentionLabel: f.attentionLabel }),
          },
        }));
        await saveImageGenFrames(currentProjectId, frameInputs);
        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, undefined, 'storyboard');

        setStageResult(7, {
          settings,
          frames: freshFrames.map((f) => ({
            id: f.id,
            sceneIndex: f.sceneIndex,
            clipIndex: f.clipIndex,
            frameLabel: f.frameLabel,
            imageRef: null,
            status: f.status,
          })),
          createdAt: Date.now(),
        });
      } catch (err) {
        console.error("Failed to save imported frames to Firestore:", err);
      }
    }

    toast({
      title: t("imagegen_toast_storyboard_applied"),
      description: `${t("imagegen_toast_frames_loaded_sb_prefix")}${freshFrames.length}${t("imagegen_toast_frames_loaded_sb_suffix")}`,
      variant: "default",
    });
  }, [currentProjectId, loadFramesFromStoryboard, settings, setStageResult, toast, t]);

  // Toggle finalization for a frame variant (only one finalized per clipNumber)
  const handleFinalizeFrame = useCallback((frameId: string) => {
    setFrames((prev) => {
      const frame = prev.find((f) => f.id === frameId);
      if (!frame) return prev;
      const clipNum = frame.clipNumber;
      const wasFinalized = frame.isFinalized;
      return prev.map((f) => {
        if (f.clipNumber !== clipNum) return f;
        return { ...f, isFinalized: wasFinalized ? false : f.id === frameId };
      });
    });
  }, []);

  // Frame handlers
  const handlePromptChange = useCallback((id: string, value: string) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, prompt: value } : f)));
  }, []);

  const handleRemixPromptChange = useCallback((id: string, value: string) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, remixPrompt: value } : f)));
  }, []);

  const handleBgChange = useCallback((id: string, value: string) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, backgroundId: value } : f)));
  }, []);

  const handleRefChange = useCallback((id: string, value: string) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, refFrame: value } : f)));
  }, []);

  const handleDownload = useCallback(async (id: string, isRemix?: boolean) => {
    const frame = frames.find((f) => f.id === id);
    if (!frame) return;

    const url = isRemix ? frame.remixImageUrl : frame.imageUrl;
    if (!url) return;

    const response = await fetch(`/api/image-proxy?url=${encodeURIComponent(url)}`);
    const { base64, contentType } = await response.json();
    const byteArray = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
    const blob = new Blob([byteArray], { type: contentType });
    const objectUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objectUrl;
    a.download = `frame_${frame.frameLabel}${isRemix ? "_remix" : ""}.png`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(objectUrl);
  }, [frames]);

  // Handle CSV file upload
  const handleCsvFileUpload = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (evt) => {
      try {
        const { headers, data } = parseCsvData(evt.target?.result as string);
        setCsvHeaders(headers);
        setParsedCsvData(data);
        toast({
          title: t("imagegen_toast_csv_loaded"),
          description: `${t("imagegen_toast_csv_found_prefix")}${data.length}${t("imagegen_toast_csv_found_mid")}${headers.length}${t("imagegen_toast_csv_found_suffix")}`,
          variant: "default",
        });
      } catch (err: any) {
        toast({
          title: t("imagegen_toast_csv_parse_error"),
          description: err.message || t("imagegen_toast_csv_parse_error_desc"),
          variant: "destructive",
        });
      }
    };
    reader.readAsText(file);
    if (e.target) e.target.value = "";
  }, [toast, t]);

  // Load storyboard frames from CSV (A/B/C variants per clip)
  const handleLoadCsvStoryboard = useCallback(async () => {
    if (!parsedCsvData) {
      toast({
        title: t("imagegen_toast_missing_data"),
        description: t("imagegen_toast_missing_data_desc_csv"),
        variant: "destructive",
      });
      return;
    }

    const startRowNum = parseInt(csvStartRow, 10) || 2;
    const startRowIndex = startRowNum - 2;

    const aColIdx = colLetterToIndex(csvPromptACol.trim().toUpperCase());
    const bColIdx = csvPromptBCol.trim() ? colLetterToIndex(csvPromptBCol.trim().toUpperCase()) : -1;
    const cColIdx = csvPromptCCol.trim() ? colLetterToIndex(csvPromptCCol.trim().toUpperCase()) : -1;
    const bgColIdx = csvBgIdCol.trim() ? colLetterToIndex(csvBgIdCol.trim().toUpperCase()) : -1;

    const aHeader = csvHeaders[aColIdx];
    const bHeader = bColIdx !== -1 ? csvHeaders[bColIdx] || null : null;
    const cHeader = cColIdx !== -1 ? csvHeaders[cColIdx] || null : null;
    const bgHeader = bgColIdx !== -1 ? csvHeaders[bgColIdx] || null : null;

    if (!aHeader) {
      toast({
        title: t("imagegen_toast_invalid_column"),
        description: t("imagegen_toast_invalid_column_desc_a"),
        variant: "destructive",
      });
      return;
    }

    const rows = parsedCsvData.slice(Math.max(0, startRowIndex));
    const newFrames: ImageGenFrame[] = [];

    rows.forEach((row, index) => {
      const clipNumber = index + 1;
      const frameNumBase = String(clipNumber).padStart(3, "0");
      const bgId = bgHeader ? row[bgHeader]?.trim() || "" : "";

      const promptA = row[aHeader]?.trim() || "";
      const promptB = bHeader ? row[bHeader]?.trim() || "" : "";
      const promptC = cHeader ? row[cHeader]?.trim() || "" : "";

      if (!promptA && !promptB && !promptC) return;

      const baseFrame = {
        sceneIndex: 0,
        clipIndex: index,
        shotGroup: clipNumber,
        clipNumber,
        backgroundId: bgId,
        refFrame: "",
        imageUrl: null,
        imageBase64: null,
        status: "pending" as const,
        isLoading: false,
        remixPrompt: "",
        remixImageUrl: null,
        remixImageBase64: null,
        hasDrawingEdits: false,
        editedImageUrl: null,
        isFinalized: false,
      };

      if (promptA) {
        newFrames.push({
          ...baseFrame,
          id: uuidv4(),
          prompt: promptA,
          frameLabel: `${clipNumber}A`,
          frameNumber: `${frameNumBase}A`,
          promptVariant: 'A',
        });
      }
      if (promptB) {
        newFrames.push({
          ...baseFrame,
          id: uuidv4(),
          prompt: promptB,
          frameLabel: `${clipNumber}B`,
          frameNumber: `${frameNumBase}B`,
          promptVariant: 'B',
        });
      }
      if (promptC) {
        newFrames.push({
          ...baseFrame,
          id: uuidv4(),
          prompt: promptC,
          frameLabel: `${clipNumber}C`,
          frameNumber: `${frameNumBase}C`,
          promptVariant: 'C',
        });
      }
    });

    if (newFrames.length === 0) {
      toast({
        title: t("imagegen_toast_no_frames_created"),
        description: t("imagegen_toast_no_frames_created_desc"),
        variant: "destructive",
      });
      return;
    }

    setFrames(newFrames);
    setIsCsvPanelOpen(false);
    setError(null);

    // Persist CSV-imported frames to Firestore so they survive refresh
    if (currentProjectId) {
      try {
        await clearImageGen(currentProjectId);

        const frameInputs = newFrames.map((f) => ({
          id: f.id,
          input: {
            sceneIndex: f.sceneIndex,
            clipIndex: f.clipIndex,
            ...(f.clipUid !== undefined && { clipUid: f.clipUid }),
            frameLabel: f.frameLabel,
            frameNumber: f.frameNumber,
            shotGroup: f.shotGroup,
            prompt: f.prompt,
            backgroundId: f.backgroundId,
            refFrame: f.refFrame,
            imageRef: "",
            status: f.status,
            remixPrompt: "",
            remixImageRef: null,
            editedImageRef: null,
            promptVariant: f.promptVariant,
            clipNumber: f.clipNumber,
            isFinalized: f.isFinalized,
          },
        }));
        await saveImageGenFrames(currentProjectId, frameInputs);
        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, undefined, 'csv');

        setStageResult(7, {
          settings,
          frames: newFrames.map((f) => ({
            id: f.id,
            sceneIndex: f.sceneIndex,
            clipIndex: f.clipIndex,
            frameLabel: f.frameLabel,
            imageRef: null,
            status: f.status,
          })),
          createdAt: Date.now(),
        });

      } catch (err) {
        console.error("[ImageGen] Failed to persist CSV frames to Firestore:", err);
      }
    }

    toast({
      title: t("imagegen_toast_storyboard_loaded"),
      description: `${t("imagegen_toast_created_prefix")}${newFrames.length}${t("imagegen_toast_created_clips_mid")}${Math.max(...newFrames.map(f => f.clipNumber || 0))}${t("imagegen_toast_created_clips_suffix")}`,
      variant: "default",
    });
  }, [parsedCsvData, csvHeaders, csvStartRow, csvPromptACol, csvPromptBCol, csvPromptCCol, csvBgIdCol, toast, currentProjectId, settings, setStageResult, t]);

  // Handle asset file upload - immediately upload to S3 so URLs are available for orchestrator
  const handleAssetUpload = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>, category: "character" | "background") => {
      const files = e.target.files;
      if (!files || files.length === 0) return;

      const newAssets: LocalAssetRef[] = [];

      for (let i = 0; i < files.length; i++) {
        const file = files[i];
        try {
          const base64 = await fileToBase64(file);
          const id = sanitizeFilename(file.name.split(".")[0]);
          const asset: LocalAssetRef = {
            id,
            name: file.name.split(".")[0],
            base64,
            mimeType: file.type || "image/png",
            category,
          };

          // Upload to S3 immediately if project exists (orchestrator needs URLs)
          if (currentProjectId) {
            try {
              const imageUrl = await uploadImageGenReplacementAsset(
                currentProjectId, id, category, base64, file.type || "image/png"
              );
              asset.imageUrl = imageUrl;
            } catch (uploadErr) {
              console.warn(`[ImageGen] Failed to upload asset ${id} to S3, keeping base64 only:`, uploadErr);
            }
          }

          newAssets.push(asset);
        } catch (err) {
          console.error(`Error processing file ${file.name}:`, err);
        }
      }

      if (newAssets.length > 0) {
        setLocalAssets((prev) => [...prev, ...newAssets]);

        // Persist asset metadata to Firestore so they survive refresh
        if (currentProjectId) {
          try {
            const allAssets = [...localAssets, ...newAssets];
            const assetsForFirestore = allAssets
              .map((a) => ({
                id: a.id,
                name: a.name,
                imageUrl: a.imageUrl || "",
                category: a.category,
                isRemoved: !!a.isRemoved,
              }))
              .filter((a) => a.isRemoved || !!a.imageUrl);
            await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, assetsForFirestore);
          } catch (err) {
            console.warn("[ImageGen] Failed to persist asset metadata:", err);
          }
        }

        toast({
          title: t("imagegen_toast_assets_uploaded"),
          description: `${t("imagegen_toast_assets_added_prefix")}${newAssets.length}${t("imagegen_toast_assets_added_suffix")}`,
          variant: "default",
        });
      }

      if (e.target) e.target.value = "";
    },
    [toast, currentProjectId, localAssets, settings.stylePrompt, settings.aspectRatio, t]
  );

  // Remove a local asset
  const handleRemoveAsset = useCallback(async (assetId: string) => {
    const asset = localAssets.find((a) => a.id === assetId);
    if (!asset) return;

    if (currentProjectId && !asset.isRemoved) {
      try {
        await deleteImageGenReplacementAsset(currentProjectId, assetId, asset.category);
      } catch (err) {
        console.warn(`Failed to delete replacement asset from S3:`, err);
      }
    }

    if (currentProjectId) {
      try {
        const remainingAssets = localAssets
          .filter((a) => a.id !== assetId)
          .map((a) => ({
            id: a.id,
            name: a.name,
            imageUrl: a.imageUrl || "",
            category: a.category,
            isRemoved: !!a.isRemoved,
          }))
          .filter((a) => a.isRemoved || !!a.imageUrl);

        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, remainingAssets);
      } catch (err) {
        console.warn(`Failed to update Firestore after removing asset:`, err);
      }
    }

    setLocalAssets((prev) => prev.filter((a) => a.id !== assetId));
  }, [localAssets, currentProjectId, settings.stylePrompt, settings.aspectRatio]);

  // Replace a Prop Designer/BgSheet asset with uploaded file
  const handleReplaceAsset = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>, assetId: string, assetName: string, category: "character" | "background") => {
      const file = e.target.files?.[0];
      if (!file) return;

      try {
        const base64 = await fileToBase64(file);
        const asset: LocalAssetRef = {
          id: assetId,
          name: assetName,
          base64,
          mimeType: file.type || "image/png",
          category,
          isRemoved: false,
        };

        // Upload to S3 immediately if project exists (orchestrator needs URLs)
        if (currentProjectId) {
          try {
            const imageUrl = await uploadImageGenReplacementAsset(
              currentProjectId, assetId, category, base64, file.type || "image/png"
            );
            asset.imageUrl = imageUrl;
          } catch (uploadErr) {
            console.warn(`[ImageGen] Failed to upload replacement ${assetId} to S3:`, uploadErr);
          }
        }

        setLocalAssets((prev) => {
          const updated = prev.filter((a) => a.id !== assetId);
          updated.push(asset);

          // Persist to Firestore
          if (currentProjectId) {
            const assetsForFirestore = updated
              .map((a) => ({
                id: a.id,
                name: a.name,
                imageUrl: a.imageUrl || "",
                category: a.category,
                isRemoved: !!a.isRemoved,
              }))
              .filter((a) => a.isRemoved || !!a.imageUrl);
            saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, assetsForFirestore)
              .catch((err) => console.warn("[ImageGen] Failed to persist asset metadata:", err));
          }

          return updated;
        });

        toast({
          title: t("imagegen_toast_asset_replaced"),
          description: `"${assetName}"${t("imagegen_toast_asset_replaced_suffix")}`,
          variant: "default",
        });
      } catch (err) {
        console.error("Error replacing asset:", err);
        toast({
          title: t("imagegen_toast_replace_failed"),
          description: t("imagegen_toast_replace_failed_desc"),
          variant: "destructive",
        });
      }

      if (e.target) e.target.value = "";
    },
    [toast, currentProjectId, settings.stylePrompt, settings.aspectRatio, t]
  );

  // Remove original PropDesigner character/prop image (can be restored later)
  const handleRemoveOriginalAsset = useCallback(async (assetId: string, assetName: string, category: "character" | "background") => {
    const updatedAssets: LocalAssetRef[] = [
      ...localAssets.filter((a) => a.id !== assetId),
      {
        id: assetId,
        name: assetName,
        mimeType: "image/webp",
        category,
        isRemoved: true,
      },
    ];

    setLocalAssets(updatedAssets);

    if (currentProjectId) {
      try {
        const assetsForFirestore = updatedAssets
          .map((a) => ({
            id: a.id,
            name: a.name,
            imageUrl: a.imageUrl || "",
            category: a.category,
            isRemoved: !!a.isRemoved,
          }))
          .filter((a) => a.isRemoved || !!a.imageUrl);
        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, assetsForFirestore);
      } catch (err) {
        console.warn(`Failed to persist removed original asset ${assetId}:`, err);
      }
    }

    toast({
      title: t("imagegen_toast_original_hidden"),
      description: `"${assetName}"${t("imagegen_toast_original_hidden_suffix")}`,
      variant: "default",
    });
  }, [localAssets, currentProjectId, settings.stylePrompt, settings.aspectRatio, toast, t]);

  // Rename a locally uploaded asset
  const handleRenameLocalAsset = useCallback(
    async (assetId: string, newName: string) => {
      const trimmed = newName.trim();
      if (!trimmed || !currentProjectId) return;
      const updated = localAssets.map((a) => a.id === assetId ? { ...a, name: trimmed } : a);
      setLocalAssets(updated);
      await saveImageGenMeta(
        currentProjectId,
        settings.stylePrompt,
        settings.aspectRatio,
        updated
          .filter((a) => a.isRemoved || !!a.imageUrl)
          .map(({ id, name, imageUrl, category, isRemoved }) => ({ id, name, imageUrl: imageUrl ?? "", category, isRemoved }))
      );
    },
    [localAssets, currentProjectId, settings.stylePrompt, settings.aspectRatio]
  );

  // Rename a prop-designer character/object asset — writes to canonical prop document
  const handleRenameCharAsset = useCallback(
    async (assetId: string, newName: string) => {
      const trimmed = newName.trim();
      if (!trimmed) return;
      await renameProp(assetId, trimmed);
    },
    [renameProp]
  );

  // Check if an asset has been replaced
  const isAssetReplaced = useCallback(
    (assetId: string) => localAssets.some((a) => a.id === assetId),
    [localAssets]
  );
  const isAssetRemoved = useCallback(
    (assetId: string) => !!localAssets.find((a) => a.id === assetId)?.isRemoved,
    [localAssets]
  );

  // Filter local assets by category
  const localCharacterAssets = useMemo(
    () => {
      const propDesignerIds = new Set(characterAssets.map((c) => c.id));
      return localAssets.filter((a) => a.category === "character" && !a.isRemoved && !propDesignerIds.has(a.id));
    },
    [localAssets, characterAssets]
  );
  const localBackgroundAssets = useMemo(
    () => {
      const bgSheetIds = new Set(backgroundAssets.flatMap((bg) => bg.angles?.map((angle) => angle.angle) || []));
      return localAssets.filter((a) => a.category === "background" && !bgSheetIds.has(a.id));
    },
    [localAssets, backgroundAssets]
  );
  const visibleCharacterAssets = useMemo(
    () => characterAssets.filter((c) => !isAssetRemoved(c.id)),
    [characterAssets, isAssetRemoved]
  );

  const propDesignerIdsSet = useMemo(() => {
    const ids = new Set<string>();
    const propResult = propDesignerGenerator.result as { detectedIds?: { id: string }[] } | null;
    for (const d of propResult?.detectedIds ?? []) {
      if (d.id?.trim()) ids.add(d.id.trim().toUpperCase());
    }
    return ids;
  }, [propDesignerGenerator.result]);

  const detectedIds = useMemo(() => {
    if (propDesignerIdsSet.size === 0) return [];
    const ids = new Set<string>();
    for (const f of frames) {
      if (!f.prompt?.trim()) continue;
      for (const candidate of extractIdCandidates(f.prompt)) {
        if (propDesignerIdsSet.has(candidate)) ids.add(candidate);
      }
    }
    return [...ids].sort();
  }, [frames, propDesignerIdsSet]);

  const characterAssetIdSet = useMemo(
    () =>
      new Set([
        ...visibleCharacterAssets.map((c) => c.name.toUpperCase()),
        ...localCharacterAssets.map((a) => a.name.toUpperCase()),
      ]),
    [visibleCharacterAssets, localCharacterAssets]
  );

  // Loading state
  if (isLoadingData) {
    return <PageLoading message={t("mithril_loading")} />;
  }

  // Error state
  if (error && frames.length === 0) {
    return (
      <div className="text-center py-16">
        <p className="text-red-400 mb-4">{error}</p>
        <button
          onClick={() => {
            setHasLoaded(false);
            setError(null);
          }}
          className="px-4 py-2 bg-cyan-600 text-white rounded-lg hover:bg-cyan-500"
        >
          {t("imagegen_retry")}
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col lg:flex-row gap-6 w-full">
      {/* Left Sidebar - Settings Panel */}
      <div className="w-full lg:w-80 flex-shrink-0 space-y-4 h-[calc(100vh-6rem)] overflow-y-auto no-scrollbar">
        {/* Orchestrator Mode Indicator */}
        <div className="bg-green-900/30 rounded-xl p-3 border border-green-500/30">
          <p className="text-xs text-green-400 font-bold uppercase tracking-wide text-center">
            {t("imagegen_orchestrator_mode")}
          </p>
        </div>

        {/* Style Section */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-slate-700/50">
          <label className="text-[10px] font-bold text-yellow-500 uppercase block mb-2">
            {t("imagegen_style_prompt")}
          </label>
          <textarea
            value={settings.stylePrompt}
            onChange={(e) => setSettings((prev) => ({ ...prev, stylePrompt: e.target.value }))}
            placeholder={t("imagegen_style_prompt_placeholder")}
            className="w-full h-20 bg-slate-900/80 border border-slate-700 rounded-lg p-3 text-sm text-slate-200 focus:border-cyan-500 outline-none resize-none"
          />
        </div>

        {/* Aspect Ratio */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-slate-700/50">
          <label className="text-[10px] font-bold text-yellow-500 uppercase block mb-2">
            {t("imagegen_aspect_ratio")}
          </label>
          <div className="grid grid-cols-3 gap-2">
            {aspectRatios.map((r) => (
              <button
                key={r.value}
                onClick={() => setSettings((prev) => ({ ...prev, aspectRatio: r.value as ImageGenAspectRatio }))}
                className={`py-2 text-[10px] font-bold rounded-lg border transition-all ${
                  settings.aspectRatio === r.value
                    ? "bg-yellow-500 text-slate-900 border-yellow-500"
                    : "bg-slate-900 text-slate-400 border-slate-700 hover:border-slate-600"
                }`}
              >
                {t(r.labelKey)}
              </button>
            ))}
          </div>
        </div>

        {/* CSV Import Panel */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-emerald-500/30">
          <button
            onClick={() => setIsCsvPanelOpen(!isCsvPanelOpen)}
            className="w-full flex justify-between items-center text-[10px] font-bold text-emerald-400 uppercase"
          >
            <span>{t("imagegen_csv_import")}</span>
            <ChevronDown
              className={`w-4 h-4 transition-transform ${isCsvPanelOpen ? "rotate-180" : ""}`}
            />
          </button>

          {isCsvPanelOpen && (
            <div className="mt-4 space-y-3">
              <div>
                <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                  {t("imagegen_csv_upload")}
                </label>
                <input
                  type="file"
                  accept=".csv"
                  onChange={handleCsvFileUpload}
                  className="w-full text-[10px] text-slate-400 file:mr-2 file:py-1 file:px-2 file:rounded file:border-0 file:text-[10px] file:font-bold file:bg-emerald-600 file:text-white hover:file:bg-emerald-500"
                />
                {parsedCsvData && (
                  <p className="text-[9px] text-emerald-400 mt-1">
                    {t("imagegen_csv_loaded_prefix")}{parsedCsvData.length}{t("imagegen_csv_rows_suffix")}, {csvHeaders.length}{t("imagegen_csv_columns_suffix")}
                  </p>
                )}
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                    {t("imagegen_csv_start_row")}
                  </label>
                  <input
                    type="number"
                    value={csvStartRow}
                    onChange={(e) => setCsvStartRow(e.target.value)}
                    placeholder="2"
                    className="w-full p-2 bg-slate-900/80 border border-slate-700 rounded text-[10px] text-slate-300 outline-none focus:border-emerald-500"
                  />
                </div>
                <div>
                  <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                    {t("imagegen_csv_bg_id_col_plain")}
                  </label>
                  <input
                    type="text"
                    value={csvBgIdCol}
                    onChange={(e) => setCsvBgIdCol(e.target.value)}
                    placeholder="E"
                    className="w-full p-2 bg-slate-900/80 border border-slate-700 rounded text-[10px] text-slate-300 outline-none focus:border-emerald-500"
                  />
                </div>
                <div>
                  <label className="text-[9px] font-bold text-emerald-500 uppercase block mb-1">
                    {t("imagegen_csv_prompt_a_col")}
                  </label>
                  <input
                    type="text"
                    value={csvPromptACol}
                    onChange={(e) => setCsvPromptACol(e.target.value)}
                    placeholder="I"
                    className="w-full p-2 bg-slate-900/80 border border-emerald-700 rounded text-[10px] text-slate-300 outline-none focus:border-emerald-500"
                  />
                </div>
                <div>
                  <label className="text-[9px] font-bold text-emerald-500 uppercase block mb-1">
                    {t("imagegen_csv_prompt_b_col")}
                  </label>
                  <input
                    type="text"
                    value={csvPromptBCol}
                    onChange={(e) => setCsvPromptBCol(e.target.value)}
                    placeholder="J"
                    className="w-full p-2 bg-slate-900/80 border border-emerald-700 rounded text-[10px] text-slate-300 outline-none focus:border-emerald-500"
                  />
                </div>
                <div className="col-span-2">
                  <label className="text-[9px] font-bold text-emerald-500 uppercase block mb-1">
                    {t("imagegen_csv_prompt_c_col")}
                  </label>
                  <input
                    type="text"
                    value={csvPromptCCol}
                    onChange={(e) => setCsvPromptCCol(e.target.value)}
                    placeholder="K"
                    className="w-full p-2 bg-slate-900/80 border border-emerald-700 rounded text-[10px] text-slate-300 outline-none focus:border-emerald-500"
                  />
                </div>
              </div>

              <button
                onClick={handleLoadCsvStoryboard}
                disabled={!parsedCsvData}
                className="w-full py-2 bg-emerald-600 text-white text-[10px] font-bold rounded-lg hover:bg-emerald-500 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              >
                {t("imagegen_csv_load_storyboard")}
              </button>

              <p className="text-[9px] text-slate-500 italic">
                {t("imagegen_csv_help_abc")}
                {t("imagegen_csv_help_bg_id")}
              </p>
            </div>
          )}
        </div>

        {/* Character & Prop Assets */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-yellow-500/30">
          <div className="flex justify-between items-center mb-3">
            <h3 className="text-[10px] font-black text-yellow-500 uppercase">
              {t("imagegen_characters_props")} ({visibleCharacterAssets.length + localCharacterAssets.length})
            </h3>
            <label className="cursor-pointer bg-yellow-500 text-slate-900 text-[9px] font-black px-3 py-1 rounded-full hover:bg-yellow-400 transition-colors">
              {t("imagegen_upload")}
              <input
                type="file"
                multiple
                accept="image/*"
                onChange={(e) => handleAssetUpload(e, "character")}
                className="hidden"
              />
            </label>
          </div>
          {visibleCharacterAssets.length === 0 && localCharacterAssets.length === 0 ? (
            <p className="text-[10px] text-slate-500 italic text-center py-2">
              {t("imagegen_no_assets")}
            </p>
          ) : (
            <div className="grid grid-cols-3 gap-2 max-h-40 overflow-y-auto no-scrollbar">
              {visibleCharacterAssets.filter((char) => !isAssetRemoved(char.id)).map((char) => {
                const replaced = isAssetReplaced(char.id);
                const removed = isAssetRemoved(char.id);
                const replacementAsset = localAssets.find((a) => a.id === char.id);
                const replacementSrc = replacementAsset?.base64
                  ? `data:${replacementAsset.mimeType};base64,${replacementAsset.base64}`
                  : replacementAsset?.imageUrl || "";
                const hasImage = removed
                  ? false
                  : replaced
                  ? (!!replacementAsset?.base64 || !!replacementAsset?.imageUrl)
                  : !!char.imageUrl;
                return (
                  <div
                    key={char.id}
                    className={`bg-slate-900 rounded-lg overflow-hidden border group relative ${
                      replaced ? "border-green-500" : "border-slate-700"
                    }`}
                    title={char.name}
                  >
                    <div className="aspect-square bg-black/40 relative">
                      {hasImage ? (
                        <img
                          src={replaced && replacementAsset ? replacementSrc : char.imageUrl || ""}
                          alt={char.name}
                          className="w-full h-full object-cover"
                        />
                      ) : (
                        <div className="w-full h-full flex items-center justify-center bg-slate-800">
                          <span className="text-[10px] text-slate-500">{t("imagegen_no_img")}</span>
                        </div>
                      )}
                      {replaced ? (
                        <button
                          onClick={() => handleRemoveAsset(char.id)}
                          className="absolute top-1 right-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                          title={removed ? t("imagegen_restore_original") : t("imagegen_remove_replacement")}
                        >
                          x
                        </button>
                      ) : (
                        <>
                          <button
                            onClick={() => handleRemoveOriginalAsset(char.id, char.name, "character")}
                            className="absolute top-1 left-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                            title={t("imagegen_remove_original")}
                          >
                            x
                          </button>
                          <label
                            className="absolute top-1 right-1 w-4 h-4 bg-blue-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center cursor-pointer"
                            title={t("imagegen_replace_with_your_image")}
                          >
                            ^
                            <input
                              type="file"
                              accept="image/*"
                              onChange={(e) => handleReplaceAsset(e, char.id, char.name, "character")}
                              className="hidden"
                            />
                          </label>
                        </>
                      )}
                      {replaced && (
                        <div className={`absolute bottom-0 left-0 right-0 py-0.5 text-center ${removed ? "bg-red-600/80" : "bg-green-600/80"}`}>
                          <span className="text-[7px] font-black text-white uppercase">{removed ? t("imagegen_removed") : t("imagegen_replaced")}</span>
                        </div>
                      )}
                    </div>
                    <div className={`px-1 py-0.5 bg-slate-900 border-t ${replaced ? "border-green-500" : "border-slate-700"}`}>
                      {editingAssetId === char.id ? (
                        <input
                          autoFocus
                          className="text-[8px] text-yellow-200 font-bold w-full bg-transparent outline-none border-b border-yellow-400"
                          value={editingAssetName}
                          onChange={(e) => setEditingAssetName(e.target.value)}
                          onBlur={() => { handleRenameCharAsset(char.id, editingAssetName); setEditingAssetId(null); }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") { handleRenameCharAsset(char.id, editingAssetName); setEditingAssetId(null); }
                            else if (e.key === "Escape") setEditingAssetId(null);
                          }}
                        />
                      ) : (
                        <span
                          className="text-[8px] text-yellow-200 font-bold truncate block cursor-text"
                          title={t("imagegen_double_click_rename")}
                          onDoubleClick={() => { setEditingAssetId(char.id); setEditingAssetName(char.name); }}
                        >
                          {char.name}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
              {localCharacterAssets.map((asset) => {
                const imgSrc = asset.base64
                  ? `data:${asset.mimeType};base64,${asset.base64}`
                  : asset.imageUrl || "";
                return (
                  <div
                    key={asset.id}
                    className="bg-slate-900 rounded-lg overflow-hidden border border-yellow-500/50 group relative"
                    title={asset.name}
                  >
                    <div className="aspect-square bg-black/40 relative">
                      <img
                        src={imgSrc}
                        alt={asset.name}
                        className="w-full h-full object-cover"
                      />
                      <button
                        onClick={() => handleRemoveAsset(asset.id)}
                        className="absolute top-1 right-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                        title={t("imagegen_remove")}
                      >
                        x
                      </button>
                    </div>
                    <div className="px-1 py-0.5 bg-slate-900 border-t border-yellow-500/50">
                      {editingAssetId === asset.id ? (
                        <input
                          autoFocus
                          className="text-[8px] text-yellow-200 font-bold w-full bg-transparent outline-none border-b border-yellow-400"
                          value={editingAssetName}
                          onChange={(e) => setEditingAssetName(e.target.value)}
                          onBlur={() => { handleRenameLocalAsset(asset.id, editingAssetName); setEditingAssetId(null); }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") { handleRenameLocalAsset(asset.id, editingAssetName); setEditingAssetId(null); }
                            else if (e.key === "Escape") setEditingAssetId(null);
                          }}
                        />
                      ) : (
                        <span
                          className="text-[8px] text-yellow-200 font-bold truncate block cursor-text"
                          title={t("imagegen_double_click_rename")}
                          onDoubleClick={() => { setEditingAssetId(asset.id); setEditingAssetName(asset.name); }}
                        >
                          {asset.name}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Background Assets */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-cyan-500/30">
          <div className="flex justify-between items-center mb-3">
            <h3 className="text-[10px] font-black text-cyan-400 uppercase">
              {t("imagegen_backgrounds")} ({backgroundAssets.reduce((acc, bg) => acc + (bg.angles || []).filter((a) => !isAssetRemoved(a.angle)).length, 0) + localBackgroundAssets.length})
            </h3>
            <label className="cursor-pointer bg-cyan-500 text-slate-900 text-[9px] font-black px-3 py-1 rounded-full hover:bg-cyan-400 transition-colors">
              {t("imagegen_upload")}
              <input
                type="file"
                multiple
                accept="image/*"
                onChange={(e) => handleAssetUpload(e, "background")}
                className="hidden"
              />
            </label>
          </div>
          {backgroundAssets.length === 0 && localBackgroundAssets.length === 0 ? (
            <p className="text-[10px] text-slate-500 italic text-center py-2">
              {t("imagegen_no_backgrounds")}
            </p>
          ) : (
            <div className="grid grid-cols-3 gap-2 max-h-48 overflow-y-auto no-scrollbar">
              {backgroundAssets.map((bg) =>
                bg.angles?.filter((angle) => !isAssetRemoved(angle.angle)).map((angle, angleIndex) => {
                  const angleId = angle.angle;
                  const replaced = isAssetReplaced(angleId);
                  const replacementAsset = localAssets.find((a) => a.id === angleId);
                  const replacementSrc = replacementAsset?.base64
                    ? `data:${replacementAsset.mimeType};base64,${replacementAsset.base64}`
                    : replacementAsset?.imageUrl || "";
                  const hasImage = replaced ? (!!replacementAsset?.base64 || !!replacementAsset?.imageUrl) : !!angle.imageRef;
                  return (
                    <div
                      key={`${bg.id}-${angleIndex}`}
                      className={`bg-slate-900 rounded-lg overflow-hidden border group relative ${
                        replaced ? "border-green-500" : "border-slate-700"
                      }`}
                      title={`${bg.name} - ${angle.angle}`}
                    >
                      <div className="aspect-video bg-black/40 relative">
                        {hasImage ? (
                          <img
                            src={replaced && replacementAsset ? replacementSrc : angle.imageRef || ""}
                            alt={`${bg.id}-${angleIndex + 1}`}
                            className="w-full h-full object-cover"
                          />
                        ) : (
                          <div className="w-full h-full flex items-center justify-center bg-slate-800">
                            <span className="text-[8px] text-slate-500">{t("imagegen_no_img")}</span>
                          </div>
                        )}
                        {replaced ? (
                          <button
                            onClick={() => handleRemoveAsset(angleId)}
                            className="absolute top-1 right-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                            title={t("imagegen_remove_replacement")}
                          >
                            x
                          </button>
                        ) : (
                          <>
                            <button
                              onClick={() => handleRemoveOriginalAsset(angleId, `${bg.name} - ${angle.angle}`, "background")}
                              className="absolute top-1 left-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                              title={t("imagegen_remove_original")}
                            >
                              x
                            </button>
                            <label
                              className="absolute top-1 right-1 w-4 h-4 bg-blue-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center cursor-pointer"
                              title={t("imagegen_replace_with_your_image")}
                            >
                              ^
                              <input
                                type="file"
                                accept="image/*"
                                onChange={(e) => handleReplaceAsset(e, angleId, `${bg.name} - ${angle.angle}`, "background")}
                                className="hidden"
                              />
                            </label>
                          </>
                        )}
                        {replaced && (
                          <div className="absolute bottom-0 left-0 right-0 bg-green-600/80 py-0.5 text-center">
                            <span className="text-[7px] font-black text-white uppercase">{t("imagegen_replaced")}</span>
                          </div>
                        )}
                      </div>
                      <div className={`px-1 py-0.5 bg-slate-900 border-t ${replaced ? "border-green-500" : "border-slate-700"}`}>
                        <span className="text-[8px] text-cyan-200 font-bold truncate block">
                          {angle.angle}
                        </span>
                      </div>
                    </div>
                  );
                })
              )}
              {localBackgroundAssets.map((asset) => {
                const imgSrc = asset.base64
                  ? `data:${asset.mimeType};base64,${asset.base64}`
                  : asset.imageUrl || "";
                return (
                  <div
                    key={asset.id}
                    className="bg-slate-900 rounded-lg overflow-hidden border border-cyan-500/50 group relative"
                    title={asset.name}
                  >
                    <div className="aspect-video bg-black/40 relative">
                      <img
                        src={imgSrc}
                        alt={asset.name}
                        className="w-full h-full object-cover"
                      />
                      <button
                        onClick={() => handleRemoveAsset(asset.id)}
                        className="absolute top-1 right-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                        title={t("imagegen_remove")}
                      >
                        x
                      </button>
                    </div>
                    <div className="px-1 py-0.5 bg-slate-900 border-t border-cyan-500/50">
                      <span className="text-[8px] text-cyan-200 font-bold truncate block">
                        {asset.id}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Detected Characters / IDs */}
        {detectedIds.length > 0 && (
          <div className="bg-slate-800/60 rounded-xl p-4 border border-slate-600/30">
            <div className="flex justify-between items-center mb-3">
              <h3 className="text-[10px] font-black text-slate-300 uppercase">
                {t("imagegen_detected_ids")}
              </h3>
              <span className="text-[9px] font-bold text-slate-400 bg-slate-700 px-2 py-0.5 rounded-full">
                {detectedIds.length}{t("imagegen_detected_ids_suffix")}
              </span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {detectedIds.map((id) => {
                const hasSheet = characterAssetIdSet.has(id.toUpperCase());
                return (
                  <span
                    key={id}
                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[9px] font-bold border ${
                      hasSheet
                        ? "bg-emerald-900/40 border-emerald-500/60 text-emerald-300"
                        : "bg-slate-700/60 border-slate-600/50 text-slate-400"
                    }`}
                    title={hasSheet ? t("imagegen_sheet_found") : t("imagegen_no_sheet")}
                  >
                    {id}
                    {hasSheet && <span className="text-emerald-400">✓</span>}
                  </span>
                );
              })}
            </div>
            <p className="text-[8px] text-slate-600 italic mt-2">
              {t("imagegen_detected_ids_note_caps")}
            </p>
          </div>
        )}

        {/* Batch Controls */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-cyan-500/30 space-y-3">
          <label className="text-[10px] font-bold text-cyan-400 uppercase block">
            {t("imagegen_batch_range")}
          </label>
          <input
            type="text"
            value={batchRange}
            onChange={(e) => setBatchRange(e.target.value)}
            placeholder={t("imagegen_batch_range_placeholder")}
            className="w-full p-2 bg-slate-900/80 border border-slate-700 rounded-lg text-[11px] text-cyan-100 outline-none placeholder-slate-500 focus:border-cyan-500"
          />
          <button
            onClick={isBatchRunning ? handleStopBatch : handleBatchGenerate}
            className={`w-full py-3 font-black rounded-xl shadow-lg transition-all ${
              isBatchRunning
                ? "bg-red-600 hover:bg-red-500 text-white"
                : "bg-[#619CD1] hover:bg-[#4A84BA] text-white"
            }`}
          >
            {isBatchRunning ? (
              <span className="flex items-center justify-center gap-2">
                <Loader2 className="w-4 h-4 animate-spin" />
                {t("imagegen_stop")} ({batchProgress?.current}/{batchProgress?.total})
              </span>
            ) : (
              t("imagegen_batch_start")
            )}
          </button>
        </div>

        {/* Progress Bar */}
        {batchProgress && (
          <div className="w-full bg-slate-700 rounded-full h-2 overflow-hidden">
            <div
              className="bg-cyan-500 h-2 transition-all duration-300"
              style={{ width: `${(batchProgress.current / batchProgress.total) * 100}%` }}
            />
          </div>
        )}

        {/* Save Action */}
        <button
          onClick={handleSaveSettings}
          className="w-full py-2 bg-green-700 text-white text-[10px] font-bold rounded-lg hover:bg-green-600 transition-colors"
        >
          {t("imagegen_save_all")}
        </button>

        {/* Error Display */}
        {error && (
          <div className="text-rose-400 text-[10px] text-center font-bold p-2 bg-rose-950/30 rounded-lg border border-rose-500/20">
            {error}
          </div>
        )}
      </div>

      {/* Right Side - Storyboard */}
      <div className="flex-1 min-w-0 bg-slate-900/40 rounded-2xl border border-slate-700/50 shadow-inner h-[calc(100vh-18rem)] min-h-[480px] flex flex-col">
        {/* Sticky Header */}
        <div className="flex-shrink-0 bg-slate-900/95 backdrop-blur-md border-b border-slate-700/50 p-4">
          <div className="flex justify-between items-center">
            <h2 className="text-xl font-black text-cyan-400 uppercase tracking-widest">
              {t("imagegen_storyboard")}
            </h2>
            <div className="flex items-center gap-2">
              <button
                onClick={() => {
                  setFrames([]);
                  setStageResult(7, null);
                }}
                className="p-2 bg-red-600 hover:bg-red-700 text-white rounded-lg transition-colors"
                title={t("imagegen_clear_all_frames")}
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>

        {/* Frames Content */}
        <div className="p-6 space-y-10 overflow-y-auto flex-1 no-scrollbar">
          {groupedFrames.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-20">
              <div className="opacity-30">
                <ImageIcon className="w-20 h-20 text-slate-600 mx-auto" />
                <h2 className="text-xl font-black text-slate-500 uppercase tracking-widest mt-4">
                  {t("imagegen_no_frames")}
                </h2>
                <p className="text-sm text-slate-600 mt-2 text-center">
                  {t("imagegen_no_frames_hint")}
                </p>
              </div>
              <button
                onClick={handleApplyFromStoryboard}
                disabled={!getStageResult(4)}
                className="mt-6 px-8 py-3 bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-gray-400 disabled:cursor-not-allowed text-white font-medium rounded-lg transition-all duration-200 flex items-center justify-center gap-2"
              >
                <Sparkles className="w-5 h-5" />
                {t("imagegen_apply_from_storyboard")}
              </button>
              {!getStageResult(4) && (
                <p className="text-xs text-gray-400 mt-2">
                  {t("imagegen_apply_disabled_hint")}
                </p>
              )}
            </div>
          ) : (
            groupedFrames.map(([groupId, groupFrames], shotIdx) => (
              <div
                key={groupId}
                className={`p-5 rounded-2xl border-l-4 ${getShotColor(shotIdx)} shadow-xl relative`}
              >
                {/* Clip Badge */}
                <div className="absolute -top-3 left-6 flex items-center gap-2">
                  <span className="px-3 py-1 bg-slate-800 text-slate-400 text-[10px] font-black rounded-full border border-slate-700 shadow-xl tracking-widest uppercase">
                    {t("imagegen_clip")} {groupId}
                  </span>
                  {groupFrames.some((f) => f.isFinalized) && (
                    <span className="px-2 py-1 bg-green-700 text-white text-[9px] font-black rounded-full border border-green-500 shadow-xl uppercase">
                      ✓ {groupFrames.find((f) => f.isFinalized)?.promptVariant}{t("imagegen_selected_suffix")}
                    </span>
                  )}
                </div>

                {/* Frames Grid — 3 columns for A/B/C variants */}
                <div className="grid grid-cols-3 gap-4 mt-3">
                  {groupFrames.map((frame) => (
                    <FrameCard
                      key={frame.id}
                      frame={frame}
                      onPromptChange={handlePromptChange}
                      onRemixPromptChange={handleRemixPromptChange}
                      onBgChange={handleBgChange}
                      onRefChange={handleRefChange}
                      onGenerate={generateFrame}
                      onRemix={() => {}}
                      onEdit={() => {}}
                      onDownload={handleDownload}
                      onOpenModal={setSelectedImageUrl}
                      onFinalize={handleFinalizeFrame}
                      isBatchRunning={isBatchRunning}
                      globalIdx={frames.indexOf(frame)}
                      characterAssets={characterAssets}
                      missingSheets={missingSheetsForFrame({ prompt: frame.prompt, characterAssets, localAssets })}
                    />
                  ))}
                </div>
              </div>
            ))
          )}
        </div>
      </div>

      {currentProjectId && thumbnailClips.length > 0 && (
        <div className="flex-shrink-0">
          <ThumbnailCreator
            projectId={currentProjectId}
            apiKey={customApiKey || undefined}
            aspectRatio={settings.aspectRatio === "1:1" ? undefined : settings.aspectRatio}
            clips={thumbnailClips}
          />
        </div>
      )}

      {/* Image Modal */}
      {selectedImageUrl && (
        <ImageModal
          isOpen={!!selectedImageUrl}
          imageUrl={selectedImageUrl}
          onClose={() => setSelectedImageUrl(null)}
        />
      )}
    </div>
  );
}
