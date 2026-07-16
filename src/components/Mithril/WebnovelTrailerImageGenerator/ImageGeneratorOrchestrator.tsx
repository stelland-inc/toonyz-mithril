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

import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { createPortal } from "react-dom";
import { v4 as uuidv4 } from "uuid";
import { Loader2, Image as ImageIcon, ChevronDown, Trash2, Sparkles, X } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useProject } from "@/contexts/ProjectContext";
import { phrase } from "@/utils/phrases";
import { useToast } from "@/hooks/use-toast";
import {
  appendCharacterPromptContext,
  assembleReferencedCharacterPrompts,
  collectReferencedCharacterImageUrls,
  collectSuccessfulCharacterFrameRefs,
  findReferencedMasterCharacters,
  getEpisodeOverrides,
  getMasterCharacters,
  recordSuccessfulCharacterReference,
  type EpisodeOverrideDocument,
  type MasterCharacterDocument,
} from "../services/firestore";
import type { Continuity } from "../StoryboardGenerator/types";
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
import {
  uploadImageGenReplacementAsset,
  deleteImageGenReplacementAsset,
} from "../services/s3/images";
import FrameCard from "./FrameCard";
import ImageModal from "./ImageModal";
import ThumbnailCreator from "../VideoGenerator/ThumbnailCreator";

const getBackgroundLocationNumber = (backgroundName: string, fallbackIndex: number): number => {
  const match = backgroundName.match(/background\s+(\d+)/i);
  return match ? Number(match[1]) : fallbackIndex + 1;
};
const getBackgroundLocationKeyFromName = (backgroundName: string): string => {
  const match = backgroundName.match(/background\s+(\d+)/i);
  return match?.[1] ?? "";
};
const getBackgroundLocationKeyFromId = (backgroundId: string): string => {
  const match = backgroundId.match(/^(\d+)-(\d+)$/);
  return match?.[1] ?? "";
};
const getBackgroundCandidatesForLocation = (
  backgrounds: BackgroundAssetRef[],
  locationKey: string,
  preferredPartIndex: number
): BackgroundAssetRef[] =>
  backgrounds
    .filter((bg) => getBackgroundLocationKeyFromName(bg.name) === locationKey)
    .sort((a, b) => {
      const aPriority = (a.partIndex ?? 0) === preferredPartIndex ? 0 : 1;
      const bPriority = (b.partIndex ?? 0) === preferredPartIndex ? 0 : 1;
      if (aPriority !== bPriority) return aPriority - bPriority;
      return (a.partIndex ?? 0) - (b.partIndex ?? 0);
    });
import { parseCsvData, parseCellReference, colLetterToIndex } from "@/utils/csvHelper";
import { fileToBase64, sanitizeFilename } from "@/utils/fileHelper";
import JSZip from "jszip";
import { saveAs } from "file-saver";
import { useCostTracker } from "../CostContext";
import { compressImage } from "../StoryboardGenerator/utils/imageUtils";
import { useImageOrchestrator, FrameUpdate } from "./useImageOrchestrator";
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

const aspectRatios = [
  { value: "16:9", label: "Landscape (16:9)" },
  { value: "9:16", label: "Portrait (9:16)" },
  { value: "1:1", label: "Square (1:1)" },
];

const BACKGROUND_ANGLES = [
  "Front View",
  "Worm View",
  "Character A View",
  "Character B View",
  "Rear View",
  "Bird's Eye View",
  "Over-Shoulder A",
  "Over-Shoulder B",
  "Floor Close-up",
];

export default function ImageGeneratorOrchestrator() {
  const {
    currentStage,
    currentProjectId,
    getStageResult,
    setStageResult,
    customApiKey,
    isLoading: isContextLoading,
    propDesignerGenerator,
    getScenesForPart,
    getGeneratedPartIndices,
    renameProp,
  } = useMithril();
  const { language, dictionary } = useLanguage();
  const { currentProject } = useProject();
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
  const [masterCharacters, setMasterCharacters] = useState<MasterCharacterDocument[]>([]);
  const [episodeOverrides, setEpisodeOverrides] = useState<EpisodeOverrideDocument[]>([]);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [isLoadingData, setIsLoadingData] = useState(false);
  const [isBatchRunning, setIsBatchRunning] = useState(false);
  const [batchProgress, setBatchProgress] = useState<{ current: number; total: number } | null>(null);
  const [batchRange, setBatchRange] = useState("");
  const [bulkBackgroundId, setBulkBackgroundId] = useState("");
  const [isDownloadingAll, setIsDownloadingAll] = useState(false);
  const [selectedImageUrl, setSelectedImageUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedPartIndex, setSelectedPartIndex] = useState(0);

  // Thumbnail Creator dialog
  const [isThumbnailDialogOpen, setIsThumbnailDialogOpen] = useState(false);

  // Advanced Settings collapse (style prompt, aspect ratio, CSV import)
  const [isAdvancedOpen, setIsAdvancedOpen] = useState(false);

  // Character/Prop and Background asset panel collapse
  const [isCharacterAssetsOpen, setIsCharacterAssetsOpen] = useState(false);
  const [isBackgroundAssetsOpen, setIsBackgroundAssetsOpen] = useState(false);

  // CSV Import state
  const [isCsvPanelOpen, setIsCsvPanelOpen] = useState(false);
  const [parsedCsvData, setParsedCsvData] = useState<Record<string, string>[] | null>(null);
  const [csvHeaders, setCsvHeaders] = useState<string[]>([]);
  const [csvPromptStart, setCsvPromptStart] = useState("H2");
  const [csvPromptEnd, setCsvPromptEnd] = useState("H50");
  const [csvEndFrameCol, setCsvEndFrameCol] = useState("I");
  const [csvBgIdCol, setCsvBgIdCol] = useState("E");
  const generatedPartIndices = getGeneratedPartIndices();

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

  // ESC to close thumbnail dialog + lock body scroll while open
  useEffect(() => {
    if (!isThumbnailDialogOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setIsThumbnailDialogOpen(false);
    };
    document.addEventListener("keydown", handleKeyDown);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = "";
    };
  }, [isThumbnailDialogOpen]);

  // Load series-scoped character masters + episode overrides so generation can
  // inject canonical character continuity (text) and reference images (#443).
  useEffect(() => {
    let cancelled = false;

    const loadCharacterPromptContext = async () => {
      if (!currentProjectId || !currentProject?.seriesId) {
        setMasterCharacters([]);
        setEpisodeOverrides([]);
        return;
      }

      try {
        const [masters, overrides] = await Promise.all([
          getMasterCharacters(currentProject.seriesId),
          getEpisodeOverrides(currentProject.seriesId, currentProjectId),
        ]);
        if (!cancelled) {
          setMasterCharacters(masters);
          setEpisodeOverrides(overrides);
        }
      } catch (error) {
        console.warn("Failed to load character master prompt context:", error);
        if (!cancelled) {
          setMasterCharacters([]);
          setEpisodeOverrides([]);
        }
      }
    };

    void loadCharacterPromptContext();

    return () => {
      cancelled = true;
    };
  }, [currentProjectId, currentProject?.seriesId]);

  // Merge canonical master-character continuity text into a frame's prompt.
  const buildCharacterMergedPrompt = useCallback((frame: ImageGenFrame): string => {
    const assemblies = assembleReferencedCharacterPrompts({
      prompt: frame.prompt,
      masters: masterCharacters,
      overrides: episodeOverrides,
      emotionLabels: {
        frame: frame.frameLabel,
        attention: frame.attentionLabel,
      },
    });

    return appendCharacterPromptContext(frame.prompt, assemblies);
  }, [masterCharacters, episodeOverrides]);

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
    async (frame: ImageGenFrame, imageUrl: string) => {
      const projectId = currentProjectIdRef.current;
      if (!projectId) return;

      try {
        await saveImageGenFrame(projectId, frame.id, {
          sceneIndex: frame.sceneIndex,
          clipIndex: frame.clipIndex,
          partIndex: frame.partIndex ?? 0,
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
            partIndex: f.partIndex ?? 0,
            frameLabel: f.frameLabel,
            imageRef: f.id === frame.id ? imageUrl : f.imageUrl,
            status: f.id === frame.id ? "completed" : f.status,
          })),
          createdAt: Date.now(),
        });
      } catch (err) {
        console.error(`[ImageGenOrchestrator] Error saving frame ${frame.frameLabel}:`, err);
      }

      // CR-6: best-effort reference accumulation — never blocks or fails the frame save.
      const seriesId = currentProject?.seriesId;
      if (seriesId) {
        for (const master of findReferencedMasterCharacters(frame.prompt, masterCharacters)) {
          recordSuccessfulCharacterReference(seriesId, master.id, {
            episodeLabel: projectId,
            batch: frame.frameLabel,
            prompt: frame.prompt,
            referenceImagePath: imageUrl,
          }).catch((err) => {
            console.warn(`[ImageGenOrchestrator] Failed to accumulate reference for ${master.id}:`, err);
          });
        }
      }
    },
    [settings, setStageResult, currentProject?.seriesId, masterCharacters]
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
          };

          return updatedFrames;
        });

        // Persist completed frame to Firestore OUTSIDE the updater
        if (update.status === "completed" && update.imageUrl && frameForSave) {
          trackImageGeneration(1);
          saveCompletedFrame(frameForSave, update.imageUrl);
        }

        // Show toast and clean up tracking for terminal states
        // For completed: only clean up if imageUrl is set (backend may write status before image_url)
        if (update.status === "completed" && update.imageUrl && wasTracked) {
          toast({
            title: "Image Generated",
            description: `Frame ${update.frameLabel} completed successfully`,
          });
          activeJobsRef.current.delete(update.jobId);
          frameToJobMap.current.delete(update.frameId);
        } else if (update.status === "failed" && wasTracked && !shouldStopRef.current) {
          toast({
            title: "Generation Failed",
            description: update.error || "Image generation failed",
            variant: "destructive",
          });
          activeJobsRef.current.delete(update.jobId);
          frameToJobMap.current.delete(update.frameId);
        }
      },
      [toast, trackImageGeneration, saveCompletedFrame]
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
          partIndex: bg.partIndex,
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
    const partIndices = getGeneratedPartIndices();
    if (partIndices.length === 0) {
      setError("No storyboard data found. Please complete Stage 4 first.");
      return [];
    }

    const newFrames: ImageGenFrame[] = [];
    let shotGroup = 1;

    partIndices.forEach((partIdx) => {
      const partScenes = getScenesForPart(partIdx);
      partScenes.forEach((scene, sceneIndex) => {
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
              partIndex: partIdx,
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
    });

    return newFrames;
  }, [getGeneratedPartIndices, getScenesForPart]);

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
              imageUrl: asset.imageUrl,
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
              partIndex: sf.partIndex ?? 0,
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
            }));
          } else {
            const storyboardFrames = loadFramesFromStoryboard();

            if (storyboardFrames.length > 0) {
              const savedFrameMap = new Map<string, typeof savedFrames[0]>();
              savedFrames.forEach((f) => {
                savedFrameMap.set(`${f.partIndex ?? 0}:${f.frameLabel}`, f);
              });

              mergedFrames = storyboardFrames.map((sbFrame) => {
                const savedFrame = savedFrameMap.get(`${sbFrame.partIndex ?? 0}:${sbFrame.frameLabel}`);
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
            } else {
              mergedFrames = savedFrames.map((sf) => ({
                id: sf.id, sceneIndex: sf.sceneIndex, clipIndex: sf.clipIndex,
                partIndex: sf.partIndex ?? 0,
                frameLabel: sf.frameLabel, frameNumber: sf.frameNumber, shotGroup: sf.shotGroup,
                prompt: sf.prompt, backgroundId: sf.backgroundId, refFrame: sf.refFrame,
                attentionLabel: sf.attentionLabel,
                imageUrl: sf.imageRef || null, imageBase64: null,
                imageUpdatedAt: sf.imageUpdatedAt || (sf.imageRef ? Date.now() : undefined),
                status: sf.status || ("pending" as const), isLoading: false,
                remixPrompt: sf.remixPrompt || "", remixImageUrl: sf.remixImageRef || null,
                remixImageBase64: null, hasDrawingEdits: !!sf.editedImageRef,
                editedImageUrl: sf.editedImageRef || null,
              }));
            }
          }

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
              partIndex: f.partIndex ?? 0,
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
        setError("Failed to load data. Please try again.");
      } finally {
        setIsLoadingData(false);
      }
    };

    loadData();
  }, [currentStage, currentProjectId, isContextLoading, hasLoaded, loadAssets, loadFramesFromStoryboard, setStageResult, settings]);

  const framePartIndices = useMemo(() => {
    const indices = Array.from(new Set(frames.map((f) => f.partIndex ?? 0))).sort((a, b) => a - b);
    return indices;
  }, [frames]);

  useEffect(() => {
    if (framePartIndices.length === 0) return;
    if (!framePartIndices.includes(selectedPartIndex)) {
      setSelectedPartIndex(framePartIndices[0]);
    }
  }, [framePartIndices, selectedPartIndex]);

  const filteredFrames = useMemo(() => {
    return frames.filter((f) => (f.partIndex ?? 0) === selectedPartIndex);
  }, [frames, selectedPartIndex]);

  const filteredBackgroundAssets = useMemo(
    () => {
      if (framePartIndices.length <= 1) return backgroundAssets;

      const referencedLocationKeys = new Set<string>();
      const scenes = getScenesForPart(selectedPartIndex);
      for (const scene of scenes) {
        for (const clip of scene.clips) {
          [clip.backgroundId, clip.backgroundIdA, clip.backgroundIdB, clip.backgroundIdC, clip.backgroundIdD]
            .filter((value): value is string => !!value)
            .forEach((bgId) => {
              const locationKey = getBackgroundLocationKeyFromId(bgId);
              if (locationKey) referencedLocationKeys.add(locationKey);
            });
        }
      }

      return backgroundAssets.filter((bg) => {
        if ((bg.partIndex ?? 0) === selectedPartIndex) return true;
        const locationKey = getBackgroundLocationKeyFromName(bg.name);
        return locationKey !== "" && referencedLocationKeys.has(locationKey);
      });
    },
    [backgroundAssets, framePartIndices.length, getScenesForPart, selectedPartIndex]
  );

  const thumbnailClips = useMemo(() => {
    const scenes = getScenesForPart(selectedPartIndex);
    if (scenes.length === 0) return [];

    const attentionPriority: Record<string, number> = {
      Expression: 4,
      Action: 3,
      Mood: 2,
      Device: 1,
    };
    const bestFrameByClip = new Map<string, ImageGenFrame>();

    filteredFrames.forEach((frame) => {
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
  }, [filteredFrames, getScenesForPart, selectedPartIndex]);

  // Group frames by shotGroup for display
  const groupedFrames = useMemo(() => {
    const groups: Record<number, ImageGenFrame[]> = {};
    filteredFrames.forEach((frame) => {
      const group = frame.shotGroup || 0;
      if (!groups[group]) groups[group] = [];
      groups[group].push(frame);
    });
    return Object.entries(groups).sort((a, b) => Number(a[0]) - Number(b[0]));
  }, [filteredFrames]);

  // Collect reference URLs for a frame (backgrounds + characters)
  const collectReferenceUrls = useCallback(
    async (frame: ImageGenFrame): Promise<string[]> => {
      const referenceUrls: string[] = [];

      // 1. Add background reference if specified
      if (frame.backgroundId) {
        // Check local uploaded backgrounds
        const localBg = localAssets.find(
          (a) => a.category === "background" && a.id === frame.backgroundId
        );
        if (localBg?.imageUrl) {
          referenceUrls.push(localBg.imageUrl);
        } else {
          // Check Stage 6 backgrounds using the actual location number in N-M.
          let matchedImageRef = "";
          const slotParts = frame.backgroundId.match(/^(\d+)-(\d+)$/);
          if (slotParts) {
            const locationKey = slotParts[1];
            const angleIndex = parseInt(slotParts[2]) - 1;
            const matchedBg = getBackgroundCandidatesForLocation(
              backgroundAssets,
              locationKey,
              frame.partIndex ?? 0
            ).find((bg) => !!bg.angles[angleIndex]?.imageRef)
              ?? getBackgroundCandidatesForLocation(
                backgroundAssets,
                locationKey,
                frame.partIndex ?? 0
              )[0];
            matchedImageRef = matchedBg?.angles[angleIndex]?.imageRef || "";
          } else {
            // Fallback: backgroundId is a raw angle name (e.g. manually typed "Front View")
            for (const bg of backgroundAssets) {
              const angle = bg.angles.find((a) => a.angle === frame.backgroundId);
              if (angle?.imageRef) { matchedImageRef = angle.imageRef; break; }
            }
          }
          if (matchedImageRef) referenceUrls.push(matchedImageRef);
        }
      }

      // 2. Auto-detect characters in prompt and add their images
      const promptText = frame.prompt;
      const matchedCharacterIds = new Set<string>();

      // Check local replacement assets first
      for (const asset of localAssets.filter((a) => a.category === "character")) {
        const escapedId = asset.id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        const escapedName = asset.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        const regexId = new RegExp(`(^|[^a-zA-Z0-9가-힣])${escapedId}(?![a-zA-Z0-9가-힣])`, "i");
        const regexName = new RegExp(`(^|[^a-zA-Z0-9가-힣])${escapedName}(?![a-zA-Z0-9가-힣])`, "i");

        if ((regexId.test(promptText) || regexName.test(promptText)) && asset.imageUrl) {
          referenceUrls.push(asset.imageUrl);
          matchedCharacterIds.add(asset.id);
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

      // 2b. Master character references (#443): canonical reference images plus
      // prior successful frames of the same character, matched via master
      // id/name/aliases/canonicalIds (covers PropDesigner-linked ID tokens).
      referenceUrls.push(
        ...collectReferencedCharacterImageUrls({
          prompt: promptText,
          masters: masterCharacters,
        }),
        ...collectSuccessfulCharacterFrameRefs({
          prompt: promptText,
          masters: masterCharacters,
          frames: framesRef.current.filter((candidate) => candidate.id !== frame.id),
          getPrompt: (candidate) => candidate.prompt,
          getImageUrl: (candidate) => candidate.imageUrl,
        })
      );

      // 3. Add reference frame if specified
      if (frame.refFrame) {
        const refFrame = framesRef.current.find((f) => f.frameLabel === frame.refFrame.trim());
        if (refFrame?.imageUrl) {
          referenceUrls.push(refFrame.imageUrl);
        }
      }

      return Array.from(new Set(referenceUrls.filter(Boolean)));
    },
    [localAssets, backgroundAssets, characterAssets, masterCharacters]
  );

  // Generate image for a single frame using orchestrator
  const generateFrame = useCallback(
    async (frameId: string) => {
      if (!isClockedIn) {
        toast({
          title: "Clock In Required",
          description: "Please clock in to start generating images.",
          variant: "destructive",
        });
        return;
      }

      if (!currentProjectId) {
        toast({
          title: "Project Required",
          description: "Please save your project first.",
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
        const referenceUrls = await collectReferenceUrls(frame);

        // Inject canonical master-character continuity into the prompt (#443).
        const finalPrompt = buildCharacterMergedPrompt(frame);

        // Submit to orchestrator
        const response = await submitJob({
          projectId: currentProjectId,
          frameId: frame.id,
          sceneIndex: frame.sceneIndex,
          clipIndex: frame.clipIndex,
          frameLabel: frame.frameLabel,
          prompt: finalPrompt,
          stylePrompt: settings.stylePrompt,
          referenceUrls,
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
            title: "Generation Failed",
            description: err.message,
            variant: "destructive",
          });
        }
      }
    },
    [frames, currentProjectId, settings, customApiKey, collectReferenceUrls, buildCharacterMergedPrompt, submitJob, toast, isClockedIn]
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
        title: "No Frames to Process",
        description: "All frames in the specified range already have images.",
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
      title: "Batch Submission Complete",
      description: `Submitted ${framesToProcess.length} image generation jobs.`,
      variant: "default",
    });
  }, [frames, batchRange, generateFrame, toast]);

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
      title: "Batch Stopped",
      description: "All pending jobs have been cancelled.",
    });
  }, [cancelJob, toast]);

  // Save settings to Firestore
  const handleSaveSettings = useCallback(async () => {
    if (!currentProjectId) return;

    try {
      const localAssetsForFirestore = await Promise.all(
        localAssets.map(async (asset) => {
          try {
            if (asset.imageUrl) {
              return {
                id: asset.id,
                name: asset.name,
                imageUrl: asset.imageUrl,
                category: asset.category,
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
      }>;

      // Update local state with S3 URLs so collectReferenceUrls can find them
      if (successfulAssets.length > 0) {
        const urlMap = new Map(successfulAssets.map((a) => [a.id, a.imageUrl]));
        setLocalAssets((prev) =>
          prev.map((a) => urlMap.has(a.id) ? { ...a, imageUrl: urlMap.get(a.id) } : a)
        );
      }

      await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, successfulAssets);

      const frameInputs = frames.map((f) => ({
        id: f.id,
        input: {
          sceneIndex: f.sceneIndex,
          clipIndex: f.clipIndex,
          partIndex: f.partIndex ?? 0,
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
        },
      }));
      await saveImageGenFrames(currentProjectId, frameInputs);

      setStageResult(7, {
        settings,
        frames: frames.map((f) => ({
          id: f.id,
          sceneIndex: f.sceneIndex,
          clipIndex: f.clipIndex,
          partIndex: f.partIndex ?? 0,
          frameLabel: f.frameLabel,
          imageRef: f.imageUrl,
          status: f.status,
        })),
        createdAt: Date.now(),
      });

      toast({
        title: "Saved",
        description: "Settings and frames saved successfully.",
        variant: "default",
      });
    } catch (err) {
      console.error("Error saving:", err);
      toast({
        title: "Save Failed",
        description: "Failed to save settings. Please try again.",
        variant: "destructive",
      });
    }
  }, [currentProjectId, settings, frames, localAssets, setStageResult, toast]);

  // Clear all data
  const handleClear = useCallback(async () => {
    if (!confirm("Are you sure you want to clear all generated images?")) return;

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
      title: "Cleared",
      description: "All generated images have been cleared.",
      variant: "default",
    });
  }, [currentProjectId, loadFramesFromStoryboard, setStageResult, toast]);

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
            partIndex: f.partIndex ?? 0,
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
            partIndex: f.partIndex ?? 0,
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
      title: "Storyboard Applied",
      description: `Loaded ${freshFrames.length} frames from storyboard.`,
      variant: "default",
    });
  }, [currentProjectId, loadFramesFromStoryboard, settings, setStageResult, toast]);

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

  const handleDownloadAll = useCallback(async () => {
    const framesWithImages = frames.filter(
      (f) => f.imageUrl || f.remixImageUrl || f.editedImageUrl
    );
    if (framesWithImages.length === 0) {
      toast({ title: "No Images", description: "No generated images to download.", variant: "destructive" });
      return;
    }

    setIsDownloadingAll(true);
    try {
    const zip = new JSZip();
    let imageCount = 0;

    for (const frame of framesWithImages) {
      const variants: Array<{ url: string; suffix: string }> = [];
      if (frame.imageUrl)       variants.push({ url: frame.imageUrl,       suffix: "" });
      if (frame.editedImageUrl) variants.push({ url: frame.editedImageUrl, suffix: "_edited" });
      if (frame.remixImageUrl)  variants.push({ url: frame.remixImageUrl,  suffix: "_remix" });

      for (const { url, suffix } of variants) {
        try {
          const res = await fetch(`/api/image-proxy?url=${encodeURIComponent(url)}`);
          if (!res.ok) continue;
          const { base64 } = await res.json();
          zip.file(`frame_${frame.frameLabel}${suffix}.png`, base64, { base64: true });
          imageCount++;
        } catch (err) {
          console.error(`Failed to fetch frame ${frame.frameLabel}${suffix}:`, err);
        }
      }
    }

    if (imageCount === 0) {
      toast({ title: "Download Failed", description: "Could not fetch any images.", variant: "destructive" });
      return;
    }

    const content = await zip.generateAsync({ type: "blob" });
    saveAs(content, `frames_${new Date().toISOString().slice(0, 10)}.zip`);
    } finally {
      setIsDownloadingAll(false);
    }
  }, [frames, toast]);

  // Apply bulk background to all frames
  const handleApplyBulkBg = useCallback(() => {
    if (!bulkBackgroundId.trim()) return;
    setFrames((prev) =>
      prev.map((f) => ({ ...f, backgroundId: bulkBackgroundId }))
    );
    toast({
      title: "Applied",
      description: `Background ID "${bulkBackgroundId}" applied to all frames.`,
      variant: "default",
    });
  }, [bulkBackgroundId, toast]);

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
          title: "CSV Loaded",
          description: `Found ${data.length} rows with ${headers.length} columns.`,
          variant: "default",
        });
      } catch (err: any) {
        toast({
          title: "CSV Parse Error",
          description: err.message || "Failed to parse CSV file.",
          variant: "destructive",
        });
      }
    };
    reader.readAsText(file);
    if (e.target) e.target.value = "";
  }, [toast]);

  // Load storyboard frames from CSV (same as original)
  const handleLoadCsvStoryboard = useCallback(async () => {
    if (!parsedCsvData || !csvPromptStart.trim()) {
      toast({
        title: "Missing Data",
        description: "Please upload a CSV file and specify the start cell.",
        variant: "destructive",
      });
      return;
    }

    const start = parseCellReference(csvPromptStart);
    if (!start) {
      toast({
        title: "Invalid Cell Reference",
        description: "Start cell format is invalid (e.g., H2).",
        variant: "destructive",
      });
      return;
    }

    const end = csvPromptEnd.trim() ? parseCellReference(csvPromptEnd) : null;
    const mainColIdx = start.colIndex;
    const endColIdx = csvEndFrameCol.trim() ? colLetterToIndex(csvEndFrameCol.trim().toUpperCase()) : -1;
    const bgColIdx = csvBgIdCol.trim() ? colLetterToIndex(csvBgIdCol.trim().toUpperCase()) : -1;

    const startRowIndex = start.row - 2;
    const endRowIndex = end ? end.row - 2 : parsedCsvData.length - 1;
    const rows = parsedCsvData.slice(Math.max(0, startRowIndex), endRowIndex + 1);

    const mainHeader = csvHeaders[mainColIdx];
    const endHeader = endColIdx !== -1 && csvHeaders[endColIdx] ? csvHeaders[endColIdx] : null;
    const bgHeader = bgColIdx !== -1 && csvHeaders[bgColIdx] ? csvHeaders[bgColIdx] : null;
    const findHeader = (names: string[]): string | null => {
      const exact = csvHeaders.find((header) =>
        names.some((name) => header.trim().toLowerCase() === name.toLowerCase())
      );
      if (exact) return exact;
      const fuzzy = csvHeaders.find((header) =>
        names.some((name) => header.toLowerCase().includes(name.toLowerCase()))
      );
      return fuzzy || null;
    };
    const promptAHeader = findHeader(["Image Prompt A1", "Image Prompt A"]);
    const promptBHeader = findHeader(["Image Prompt B1", "Image Prompt B"]);
    const promptCHeader = findHeader(["Image Prompt C1", "Image Prompt C"]);
    const promptDHeader = findHeader(["Image Prompt D1", "Image Prompt D"]);
    const bgAHeader = findHeader(["Bg ID (A)", "Background ID A", "BG ID A"]);
    const bgBHeader = findHeader(["Bg ID (B)", "Background ID B", "BG ID B"]);
    const bgCHeader = findHeader(["Bg ID (C)", "Background ID C", "BG ID C"]);
    const bgDHeader = findHeader(["Bg ID (D)", "Background ID D", "BG ID D"]);
    const hasAbcdFormat = !!(promptAHeader || promptBHeader || promptCHeader || promptDHeader);

    if (!hasAbcdFormat && !mainHeader) {
      toast({
        title: "Invalid Column",
        description: "Main prompt column not found in CSV headers.",
        variant: "destructive",
      });
      return;
    }

    const newFrames: ImageGenFrame[] = [];
    let seq = 1;
    const extractBackgroundId = (prompt: string): string => {
      const match = prompt.match(/Background\s*ID\s*:\s*([^\r\n]+)/i);
      return match?.[1]?.trim() || "";
    };

    rows.forEach((row, index) => {
      const spreadsheetRow = startRowIndex + index + 2;
      const frameNumBase = String(spreadsheetRow - 1).padStart(3, "0");

      const startPrompt = row[mainHeader]?.trim() || "";
      const endPrompt = endHeader ? row[endHeader]?.trim() || "" : "";
      const bgIdFromColumn = bgHeader ? row[bgHeader]?.trim() || "" : "";
      const startBgId = bgIdFromColumn || extractBackgroundId(startPrompt);
      const endBgId = bgIdFromColumn || extractBackgroundId(endPrompt);
      const promptA = promptAHeader ? row[promptAHeader]?.trim() || "" : "";
      const promptB = promptBHeader ? row[promptBHeader]?.trim() || "" : "";
      const promptC = promptCHeader ? row[promptCHeader]?.trim() || "" : "";
      const promptD = promptDHeader ? row[promptDHeader]?.trim() || "" : "";
      const bgA = bgAHeader ? row[bgAHeader]?.trim() || "" : "";
      const bgB = bgBHeader ? row[bgBHeader]?.trim() || "" : "";
      const bgC = bgCHeader ? row[bgCHeader]?.trim() || "" : "";
      const bgD = bgDHeader ? row[bgDHeader]?.trim() || "" : "";

      const baseFrame = {
        sceneIndex: 0,
        clipIndex: index,
        partIndex: selectedPartIndex,
        backgroundId: "",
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
      };

      if (hasAbcdFormat) {
        const variants = [
          { suffix: "A", prompt: promptA, bg: bgA, attention: "Device" },
          { suffix: "B", prompt: promptB, bg: bgB, attention: "Action" },
          { suffix: "C", prompt: promptC, bg: bgC, attention: "Expression" },
          { suffix: "D", prompt: promptD, bg: bgD, attention: "Mood" },
        ].filter((variant) => variant.prompt);

        variants.forEach((variant) => {
          newFrames.push({
            ...baseFrame,
            backgroundId: variant.bg || extractBackgroundId(variant.prompt) || bgIdFromColumn,
            attentionLabel: variant.attention,
            id: uuidv4(),
            prompt: variant.prompt,
            frameLabel: `${seq}${variant.suffix}`,
            frameNumber: `${frameNumBase}${variant.suffix}`,
            shotGroup: seq,
          });
        });

        if (variants.length > 0) {
          seq++;
        }
      } else if (startPrompt && endPrompt) {
        newFrames.push({
          ...baseFrame,
          backgroundId: startBgId,
          id: uuidv4(),
          prompt: startPrompt,
          frameLabel: `${seq}A`,
          frameNumber: `${frameNumBase}A`,
          shotGroup: seq,
        });
        newFrames.push({
          ...baseFrame,
          backgroundId: endBgId || startBgId,
          id: uuidv4(),
          prompt: endPrompt,
          frameLabel: `${seq}B`,
          frameNumber: `${frameNumBase}B`,
          shotGroup: seq,
        });
        seq++;
      } else if (startPrompt || endPrompt) {
        const singlePrompt = startPrompt || endPrompt;
        const singleBgId = bgIdFromColumn || extractBackgroundId(singlePrompt);
        newFrames.push({
          ...baseFrame,
          backgroundId: singleBgId,
          id: uuidv4(),
          prompt: singlePrompt,
          frameLabel: `${seq}`,
          frameNumber: frameNumBase,
          shotGroup: seq,
        });
        seq++;
      }
    });

    if (newFrames.length === 0) {
      toast({
        title: "No Frames Created",
        description: "No valid prompts found in the specified range.",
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
        // Clear existing frames first (CSV replaces everything)
        await clearImageGen(currentProjectId);

        const frameInputs = newFrames.map((f) => ({
          id: f.id,
          input: {
            sceneIndex: f.sceneIndex,
            clipIndex: f.clipIndex,
            partIndex: f.partIndex ?? 0,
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

        // Also save settings with csv flag so the meta document exists
        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, undefined, 'csv');

        setStageResult(7, {
          settings,
          frames: newFrames.map((f) => ({
            id: f.id,
            sceneIndex: f.sceneIndex,
            clipIndex: f.clipIndex,
            partIndex: f.partIndex ?? 0,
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
      title: "Storyboard Loaded",
      description: `Created ${newFrames.length} frames from CSV.`,
      variant: "default",
    });
  }, [parsedCsvData, csvHeaders, csvPromptStart, csvPromptEnd, csvEndFrameCol, csvBgIdCol, toast, currentProjectId, settings, setStageResult, selectedPartIndex]);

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
          title: "Assets Uploaded",
          description: `Added ${newAssets.length} ${category} asset(s).`,
          variant: "default",
        });
      }

      if (e.target) e.target.value = "";
    },
    [toast, currentProjectId, localAssets, settings.stylePrompt, settings.aspectRatio]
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
          title: "Asset Replaced",
          description: `"${assetName}" has been replaced with your uploaded image.`,
          variant: "default",
        });
      } catch (err) {
        console.error("Error replacing asset:", err);
        toast({
          title: "Replace Failed",
          description: "Failed to replace asset. Please try again.",
          variant: "destructive",
        });
      }

      if (e.target) e.target.value = "";
    },
    [toast, currentProjectId, settings.stylePrompt, settings.aspectRatio]
  );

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

  // Remove an original asset (character or background) so it's excluded from generation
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
      title: "Original Hidden",
      description: `"${assetName}" will no longer be used as a reference image.`,
      variant: "default",
    });
  }, [localAssets, currentProjectId, settings.stylePrompt, settings.aspectRatio, toast]);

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
      const bgSheetIds = new Set(filteredBackgroundAssets.flatMap((bg) => bg.angles?.map((angle) => angle.angle) || []));
      return localAssets.filter((a) => a.category === "background" && !bgSheetIds.has(a.id));
    },
    [localAssets, filteredBackgroundAssets]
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
    return (
      <div className="flex flex-col items-center justify-center py-16 space-y-4">
        <Loader2 className="w-12 h-12 animate-spin text-cyan-500" />
        <p className="text-sm text-slate-400">{phrase(dictionary, "mithril_loading", language)}</p>
      </div>
    );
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
          Retry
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
            Orchestrator Mode (Real-time Updates)
          </p>
        </div>

        {/* Advanced Settings */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-slate-700/50">
          <button
            onClick={() => setIsAdvancedOpen(!isAdvancedOpen)}
            className="w-full flex justify-between items-center text-[10px] font-bold text-yellow-500 uppercase"
          >
            <span>Advanced Settings</span>
            <ChevronDown
              className={`w-4 h-4 transition-transform ${isAdvancedOpen ? "rotate-180" : ""}`}
            />
          </button>

          {isAdvancedOpen && (
            <div className="mt-4 space-y-4">
              {/* Style prompt textarea */}
              <div>
                <label className="text-[10px] font-bold text-yellow-500 uppercase block mb-1">
                  Style Prompt
                </label>
                <textarea
                  value={settings.stylePrompt}
                  onChange={(e) => setSettings((prev) => ({ ...prev, stylePrompt: e.target.value }))}
                  placeholder="2D Anime, High Quality, Cinematic Lighting..."
                  className="w-full h-20 bg-slate-900/80 border border-slate-700 rounded-lg p-3 text-sm text-slate-200 focus:border-cyan-500 outline-none resize-none"
                />
              </div>

              {/* Aspect Ratio */}
              <div>
                <label className="text-[10px] font-bold text-yellow-500 uppercase block mb-2">
                  Aspect Ratio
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
                      {r.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* CSV Import Panel */}
              <div className="bg-slate-900/40 rounded-xl p-3 border border-emerald-500/30">
                <button
                  onClick={() => setIsCsvPanelOpen(!isCsvPanelOpen)}
                  className="w-full flex justify-between items-center text-[10px] font-bold text-emerald-400 uppercase"
                >
                  <span>CSV Storyboard Import</span>
                  <ChevronDown
                    className={`w-4 h-4 transition-transform ${isCsvPanelOpen ? "rotate-180" : ""}`}
                  />
                </button>

                {isCsvPanelOpen && (
                  <div className="mt-4 space-y-3">
                    <div>
                      <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                        Upload CSV File
                      </label>
                      <input
                        type="file"
                        accept=".csv"
                        onChange={handleCsvFileUpload}
                        className="w-full text-[10px] text-slate-400 file:mr-2 file:py-1 file:px-2 file:rounded file:border-0 file:text-[10px] file:font-bold file:bg-emerald-600 file:text-white hover:file:bg-emerald-500"
                      />
                      {parsedCsvData && (
                        <p className="text-[9px] text-emerald-400 mt-1">
                          Loaded: {parsedCsvData.length} rows, {csvHeaders.length} columns
                        </p>
                      )}
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                          Start Cell (e.g., H2)
                        </label>
                        <input
                          type="text"
                          value={csvPromptStart}
                          onChange={(e) => setCsvPromptStart(e.target.value)}
                          placeholder="H2"
                          className="w-full p-2 bg-slate-900/80 border border-slate-700 rounded text-[10px] text-slate-300 outline-none focus:border-emerald-500"
                        />
                      </div>
                      <div>
                        <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                          End Cell (e.g., H50)
                        </label>
                        <input
                          type="text"
                          value={csvPromptEnd}
                          onChange={(e) => setCsvPromptEnd(e.target.value)}
                          placeholder="H50"
                          className="w-full p-2 bg-slate-900/80 border border-slate-700 rounded text-[10px] text-slate-300 outline-none focus:border-emerald-500"
                        />
                      </div>
                      <div>
                        <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                          End Frame Col (e.g., I)
                        </label>
                        <input
                          type="text"
                          value={csvEndFrameCol}
                          onChange={(e) => setCsvEndFrameCol(e.target.value)}
                          placeholder="I"
                          className="w-full p-2 bg-slate-900/80 border border-slate-700 rounded text-[10px] text-slate-300 outline-none focus:border-emerald-500"
                        />
                      </div>
                      <div>
                        <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                          BG ID Col (e.g., E)
                        </label>
                        <input
                          type="text"
                          value={csvBgIdCol}
                          onChange={(e) => setCsvBgIdCol(e.target.value)}
                          placeholder="E"
                          className="w-full p-2 bg-slate-900/80 border border-slate-700 rounded text-[10px] text-slate-300 outline-none focus:border-emerald-500"
                        />
                      </div>
                    </div>

                    <button
                      onClick={handleLoadCsvStoryboard}
                      disabled={!parsedCsvData}
                      className="w-full py-2 bg-emerald-600 text-white text-[10px] font-bold rounded-lg hover:bg-emerald-500 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                    >
                      Load Storyboard from CSV
                    </button>

                    <p className="text-[9px] text-slate-500 italic">
                      CSV should have headers in row 1. Specify prompt column start/end cells (e.g., H2:H50).
                    </p>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Character & Prop Assets */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-yellow-500/30">
          <div className="flex justify-between items-center mb-3">
            <button
              type="button"
              onClick={() => setIsCharacterAssetsOpen((prev) => !prev)}
              className="flex items-center gap-1.5"
            >
              <ChevronDown
                className={`w-3.5 h-3.5 text-yellow-500 transition-transform ${isCharacterAssetsOpen ? "rotate-180" : ""}`}
              />
              <h3 className="text-[10px] font-black text-yellow-500 uppercase">
                Characters & Props ({visibleCharacterAssets.length + localCharacterAssets.length})
              </h3>
            </button>
            <label className="cursor-pointer bg-yellow-500 text-slate-900 text-[9px] font-black px-3 py-1 rounded-full hover:bg-yellow-400 transition-colors">
              UPLOAD
              <input
                type="file"
                multiple
                accept="image/*"
                onChange={(e) => handleAssetUpload(e, "character")}
                className="hidden"
              />
            </label>
          </div>
          {isCharacterAssetsOpen && (visibleCharacterAssets.length === 0 && localCharacterAssets.length === 0 ? (
            <p className="text-[10px] text-slate-500 italic text-center py-2">
              No assets - upload or use Prop Designer
            </p>
          ) : (
            <div className="grid grid-cols-3 gap-2 max-h-40 overflow-y-auto no-scrollbar">
              {visibleCharacterAssets.filter((char) => !isAssetRemoved(char.id)).map((char) => {
                const removed = isAssetRemoved(char.id);
                const replaced = isAssetReplaced(char.id);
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
                          <span className="text-[10px] text-slate-500">No img</span>
                        </div>
                      )}
                      {replaced ? (
                        <button
                          onClick={() => handleRemoveAsset(char.id)}
                          className="absolute top-1 right-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                          title={removed ? "Restore original image" : "Remove replacement"}
                        >
                          x
                        </button>
                      ) : (
                        <>
                          <button
                            onClick={() => handleRemoveOriginalAsset(char.id, char.name, "character")}
                            className="absolute top-1 left-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                            title="Remove original image"
                          >
                            x
                          </button>
                          <label
                            className="absolute top-1 right-1 w-4 h-4 bg-blue-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center cursor-pointer"
                            title="Replace with your image"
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
                      {(replaced || removed) && (
                        <div className={`absolute bottom-0 left-0 right-0 py-0.5 text-center ${removed ? "bg-red-600/80" : "bg-green-600/80"}`}>
                          <span className="text-[7px] font-black text-white uppercase">{removed ? "Removed" : "Replaced"}</span>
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
                          title="Double-click to rename"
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
                        title="Remove"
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
                          title="Double-click to rename"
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
          ))}
        </div>

        {/* Background Assets */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-cyan-500/30">
          <div className="flex justify-between items-center mb-3">
            <button
              type="button"
              onClick={() => setIsBackgroundAssetsOpen((prev) => !prev)}
              className="flex items-center gap-1.5"
            >
              <ChevronDown
                className={`w-3.5 h-3.5 text-cyan-400 transition-transform ${isBackgroundAssetsOpen ? "rotate-180" : ""}`}
              />
              <h3 className="text-[10px] font-black text-cyan-400 uppercase">
                Backgrounds ({backgroundAssets.reduce((acc, bg) => acc + (bg.angles || []).filter((a) => !isAssetRemoved(a.angle)).length, 0) + localBackgroundAssets.length})
              </h3>
            </button>
            <label className="cursor-pointer bg-cyan-500 text-slate-900 text-[9px] font-black px-3 py-1 rounded-full hover:bg-cyan-400 transition-colors">
              UPLOAD
              <input
                type="file"
                multiple
                accept="image/*"
                onChange={(e) => handleAssetUpload(e, "background")}
                className="hidden"
              />
            </label>
          </div>
          {isBackgroundAssetsOpen && (filteredBackgroundAssets.length === 0 && localBackgroundAssets.length === 0 ? (
            <p className="text-[10px] text-slate-500 italic text-center py-2">
              No backgrounds - upload or complete Stage 4
            </p>
          ) : (
            <div className="grid grid-cols-3 gap-2 max-h-48 overflow-y-auto no-scrollbar">
              {(() => {
                // Sort backgrounds by name (same as BgSheetGenerator) to compute consistent slot labels
                const sortedBgs = [...filteredBackgroundAssets].sort((a, b) =>
                  a.name.localeCompare(b.name, undefined, { numeric: true })
                );

                // Flatten all bg.angles across all backgrounds into a single list
                const allEntries = sortedBgs.flatMap((bg, bgSortedIndex) =>
                  (bg.angles || []).map((angle) => ({ bg, bgSortedIndex, angle }))
                );

                return allEntries.filter(({ angle }) => !isAssetRemoved(angle.angle)).map(({ bg, bgSortedIndex, angle }, angleIndex) => {
                  const standardAngleIndex = BACKGROUND_ANGLES.indexOf(angle.angle);
                  const slotLabel = standardAngleIndex >= 0
                    ? `${getBackgroundLocationNumber(bg.name, bgSortedIndex)}-${standardAngleIndex + 1}`
                    : angle.angle;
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
                      title={`${bg.name} - ${slotLabel}`}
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
                            <span className="text-[8px] text-slate-500">No img</span>
                          </div>
                        )}
                        {replaced ? (
                          <button
                            onClick={() => handleRemoveAsset(angleId)}
                            className="absolute top-1 right-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                            title="Remove replacement"
                          >
                            x
                          </button>
                        ) : (
                          <>
                            <button
                              onClick={() => handleRemoveOriginalAsset(angleId, `${bg.name} - ${slotLabel}`, "background")}
                              className="absolute top-1 left-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                              title="Remove original image"
                            >
                              x
                            </button>
                            <label
                              className="absolute top-1 right-1 w-4 h-4 bg-blue-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center cursor-pointer"
                              title="Replace with your image"
                            >
                              ^
                              <input
                                type="file"
                                accept="image/*"
                                onChange={(e) => handleReplaceAsset(e, angleId, `${bg.name} - ${slotLabel}`, "background")}
                                className="hidden"
                              />
                            </label>
                          </>
                        )}
                        {replaced && (
                          <div className="absolute bottom-0 left-0 right-0 bg-green-600/80 py-0.5 text-center">
                            <span className="text-[7px] font-black text-white uppercase">Replaced</span>
                          </div>
                        )}
                      </div>
                      <div className={`px-1 py-0.5 bg-slate-900 border-t ${replaced ? "border-green-500" : "border-slate-700"}`}>
                        <span className="text-[8px] text-cyan-200 font-bold truncate block">
                          {slotLabel}
                        </span>
                      </div>
                    </div>
                  );
                });
              })()}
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
                        title="Remove"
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
          ))}
        </div>

        {/* Detected Characters / IDs */}
        {detectedIds.length > 0 && (
          <div className="bg-slate-800/60 rounded-xl p-4 border border-slate-600/30">
            <div className="flex justify-between items-center mb-3">
              <h3 className="text-[10px] font-black text-slate-300 uppercase">
                Detected Characters / IDs
              </h3>
              <span className="text-[9px] font-bold text-slate-400 bg-slate-700 px-2 py-0.5 rounded-full">
                {detectedIds.length} IDs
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
                    title={hasSheet ? "Character sheet found in Asset Manager" : "No character sheet"}
                  >
                    {id}
                    {hasSheet && <span className="text-emerald-400">✓</span>}
                  </span>
                );
              })}
            </div>
            <p className="text-[8px] text-slate-600 italic mt-2">
              * Extracted from ALL CAPS words in frame prompts. Green = matching character asset found.
            </p>
          </div>
        )}

        {/* Batch Controls */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-cyan-500/30 space-y-3">
          <label className="text-[10px] font-bold text-cyan-400 uppercase block">
            Batch Range (e.g., 1-10, 15)
          </label>
          <input
            type="text"
            value={batchRange}
            onChange={(e) => setBatchRange(e.target.value)}
            placeholder="Leave empty for all pending"
            className="w-full p-2 bg-slate-900/80 border border-slate-700 rounded-lg text-[11px] text-cyan-100 outline-none placeholder-slate-500 focus:border-cyan-500"
          />
          <button
            onClick={isBatchRunning ? handleStopBatch : handleBatchGenerate}
            className={`w-full py-3 font-black rounded-xl shadow-lg transition-all ${
              isBatchRunning
                ? "bg-red-600 hover:bg-red-500 text-white"
                : "bg-cyan-600 hover:bg-cyan-500 text-white"
            }`}
          >
            {isBatchRunning ? (
              <span className="flex items-center justify-center gap-2">
                <Loader2 className="w-4 h-4 animate-spin" />
                STOP ({batchProgress?.current}/{batchProgress?.total})
              </span>
            ) : (
              "BATCH START"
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
          Save All
        </button>

        {/* Error Display */}
        {error && (
          <div className="text-rose-400 text-[10px] text-center font-bold p-2 bg-rose-950/30 rounded-lg border border-rose-500/20">
            {error}
          </div>
        )}
      </div>

      <div className="flex-1 min-w-0 flex flex-col gap-4">

        {/* Right Side - Storyboard */}
        <div className="bg-slate-900/40 rounded-2xl border border-slate-700/50 shadow-inner h-[calc(100vh-6rem)] flex flex-col">
        {/* Sticky Header */}
        <div className="flex-shrink-0 bg-slate-900/95 backdrop-blur-md border-b border-slate-700/50 p-4">
          <div className="flex justify-between items-center">
            <h2 className="text-xl font-black text-cyan-400 uppercase tracking-widest">
              Storyboard
            </h2>
            <div className="flex items-center gap-2">
              <div className="flex items-center gap-3 bg-slate-800/80 p-1.5 rounded-xl border border-slate-700">
                <input
                  type="text"
                  placeholder="Bulk BG ID"
                  value={bulkBackgroundId}
                  onChange={(e) => setBulkBackgroundId(e.target.value)}
                  className="p-1.5 text-[10px] bg-slate-900 border border-slate-700 rounded-lg w-24 outline-none text-slate-300 placeholder-slate-500"
                />
                <button
                  onClick={handleApplyBulkBg}
                  className="px-3 py-1.5 text-[10px] bg-purple-600 text-white rounded-lg font-black hover:bg-purple-500 transition-all"
                >
                  APPLY ALL
                </button>
              </div>
              <button
                onClick={handleDownloadAll}
                disabled={isDownloadingAll}
                className="px-3 py-1.5 text-[10px] bg-blue-600 text-white rounded-lg font-black hover:bg-blue-500 transition-all disabled:opacity-60 disabled:cursor-not-allowed flex items-center gap-1.5"
              >
                {isDownloadingAll && <Loader2 className="w-3 h-3 animate-spin" />}
                {isDownloadingAll ? "DOWNLOADING..." : "DOWNLOAD ALL"}
              </button>
              <button
                onClick={() => {
                  setFrames([]);
                  setStageResult(7, null);
                }}
                className="p-2 bg-red-600 hover:bg-red-700 text-white rounded-lg transition-colors"
                title="Clear all frames"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          </div>
          {framePartIndices.length > 0 && (
            <div className="mt-3 p-1 bg-[#211F21] border border-[#272727] rounded-lg flex gap-1 flex-wrap">
              {framePartIndices.map((partIdx) => (
                <button
                  key={partIdx}
                  onClick={() => setSelectedPartIndex(partIdx)}
                  className={`px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                    selectedPartIndex === partIdx
                      ? "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
                      : "text-gray-400 hover:text-[#E8E8E8]"
                  }`}
                >
                  Part {partIdx + 1}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Frames Content */}
        <div className="p-6 space-y-10 overflow-y-auto flex-1 no-scrollbar">
          {groupedFrames.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-20">
              <div className="opacity-30">
                <ImageIcon className="w-20 h-20 text-slate-600 mx-auto" />
                <h2 className="text-xl font-black text-slate-500 uppercase tracking-widest mt-4">
                  No Frames
                </h2>
                <p className="text-sm text-slate-600 mt-2 text-center">
                  Please complete Stage 5 (Storyboard) first
                </p>
              </div>
              <button
                onClick={handleApplyFromStoryboard}
                disabled={generatedPartIndices.length === 0}
                className="mt-6 px-8 py-3 bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-gray-400 disabled:cursor-not-allowed text-white font-medium rounded-lg transition-all duration-200 flex items-center justify-center gap-2"
              >
                <Sparkles className="w-5 h-5" />
                Apply From Storyboard
              </button>
              {generatedPartIndices.length === 0 && (
                <p className="text-xs text-gray-400 mt-2">
                  Complete Stage 5 (Storyboard) to enable this option
                </p>
              )}
            </div>
          ) : (
            groupedFrames.map(([groupId, groupFrames], shotIdx) => (
              <div
                key={groupId}
                className={`p-5 rounded-2xl border-l-4 ${getShotColor(shotIdx)} shadow-xl relative`}
              >
                {/* Sequence Badge */}
                <div className="absolute -top-3 left-6 px-3 py-1 bg-slate-800 text-slate-400 text-[10px] font-black rounded-full border border-slate-700 shadow-xl tracking-widest uppercase">
                  Sequence {groupId}
                </div>

                {/* Frames Grid */}
                <div className="grid grid-cols-2 gap-4 mt-3">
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
                      isBatchRunning={isBatchRunning}
                      globalIdx={frames.indexOf(frame)}
                      characterAssets={characterAssets}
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
            <button
              onClick={() => setIsThumbnailDialogOpen(true)}
              className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-500 hover:bg-blue-600 text-white text-sm font-medium transition-colors"
            >
              <ImageIcon className="w-4 h-4" />
              Thumbnail Creator
            </button>
          </div>
        )}
      </div>

      {/* Thumbnail Creator Dialog */}
      {isThumbnailDialogOpen && currentProjectId && typeof document !== "undefined" && createPortal(
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/80 p-4"
          onClick={() => setIsThumbnailDialogOpen(false)}
        >
          <div
            className="w-full max-w-2xl max-h-[90vh] overflow-y-auto relative"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              onClick={() => setIsThumbnailDialogOpen(false)}
              className="absolute -top-2 -right-2 z-10 p-2 bg-white/10 hover:bg-white/20 rounded-full text-white transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
            <ThumbnailCreator
              projectId={currentProjectId}
              apiKey={customApiKey || undefined}
              aspectRatio={settings.aspectRatio === "1:1" ? undefined : settings.aspectRatio}
              clips={thumbnailClips}
            />
          </div>
        </div>,
        document.body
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
