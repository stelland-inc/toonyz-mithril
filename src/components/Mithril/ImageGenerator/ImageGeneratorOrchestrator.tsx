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
import { Loader2, Image as ImageIcon, ChevronDown, ChevronLeft, ChevronRight, Trash2, Sparkles } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import { useToast } from "@/hooks/use-toast";
import { useProject } from "@/contexts/ProjectContext";
import type { Scene, Continuity } from "../StoryboardGenerator/types";
import type { BgSheetResultMetadata } from "../BgSheetGenerator/types";
import { useTranslateOnSave } from "../hooks/useTranslateOnSave";
import TranslationBadge from "../shared/TranslationBadge";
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
import type {
  ImageGenFrame,
  ImageGenFrameMetadata,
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
  updateImageGenFrame,
  clearImageGen,
  deleteImageGenFramesByPart,
} from "../services/firestore/imageGen";
import { getScenes, getClips } from "../services/firestore/storyboard";
import { getStoryAdaptations } from "../services/firestore/storyAdaptation";
import type { AdaptedScene } from "../services/firestore/types";
import { HookTypeBadge } from "../StoryAdaptation/components/HookTypeBadge";
import {
  uploadImageGenReplacementAsset,
  deleteImageGenReplacementAsset,
  uploadImageGenFrameImage,
  deleteImageGenRemixImage,
} from "../services/s3/images";
import FrameCard from "./FrameCard";
import { usePromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import ImageModal from "./ImageModal";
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
  subscribeToSessionPanelJobs,
  type JobQueueDocument,
} from "../services/firestore/jobQueue";
import { InpaintModal } from "../ImageToVideo/PanelEditor/InpaintModal";
import ThumbnailCreator from "../VideoGenerator/ThumbnailCreator";
import { anglesWithMasterFallback, getBackgroundLocationNumber, getBackgroundSlotNumber, parseBackgroundSlot, resolveBackgroundForFrame, resolveFrameBackgroundRef } from "../shared/backgroundResolution";
import { collectFrameReferences, findAdaptedClip, missingSheetsForFrame } from "../shared/collectFrameReferences";
import { priorFramePolicy, isFrameReferenceBuilderEnabled } from "../shared/frameReferenceFlags";
import { Button } from "@/components/shadcnUI/Button";
import { Card } from "@/components/shadcnUI/Card";
import { Input } from "@/components/shadcnUI/Input";
import { Textarea } from "@/components/shadcnUI/Textarea";
import { Dialog, DialogContent, DialogTitle } from "@/components/shadcnUI/Dialog";
import { shortDisplayName } from "../shared/displayName";
import { matchSheetsForPrompt } from "../shared/sheetMatching";
import { withCharacterStageSheets } from "../shared/characterSheetAssets";
import MissingSheetsNotice from "../shared/MissingSheetsNotice";
import { referenceLabel, labelReferenceUrls } from "../shared/referenceLabels";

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
    characterSheetGenerator,
    getScenesForPart,
    getGeneratedPartIndices,
    getStoryPartIndices,
    renameProp,
  } = useMithril();
const { t } = useLanguage();
  const { currentProject } = useProject();
  const { toast } = useToast();
  const { trackImageGeneration, isClockedIn } = useCostTracker();
  const { save: translateStylePromptOnSave } = useTranslateOnSave();

  // Local state
  const [frames, setFrames] = useState<ImageGenFrame[]>([]);
  const [settings, setSettings] = useState<ImageGenSettings>({
    stylePrompt: "2D Anime, High Quality, Cinematic Lighting",
    aspectRatio: "16:9",
  });
  const [characterAssets, setCharacterAssets] = useState<CharacterAssetRef[]>([]);
  const [backgroundAssets, setBackgroundAssets] = useState<BackgroundAssetRef[]>([]);
  const [masterCharacters, setMasterCharacters] = useState<MasterCharacterDocument[]>([]);
  // #597: adapted scenes per part — the source of each scene's hookType label.
  const [adaptedScenesByPart, setAdaptedScenesByPart] = useState<Record<number, AdaptedScene[]>>({});
  const [episodeOverrides, setEpisodeOverrides] = useState<EpisodeOverrideDocument[]>([]);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [isLoadingData, setIsLoadingData] = useState(false);
  const [isBatchRunning, setIsBatchRunning] = useState(false);
  const [batchProgress, setBatchProgress] = useState<{ current: number; total: number } | null>(null);
  const [batchRange, setBatchRange] = useState("");
  const [isDownloadingAll, setIsDownloadingAll] = useState(false);
  const [selectedImageUrl, setSelectedImageUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedPartIndex, setSelectedPartIndex] = useState<number>(0);
  // Latest selected part for save callbacks (fallback when a frame carries no partIndex)
  const selectedPartIndexRef = useRef(selectedPartIndex);
  selectedPartIndexRef.current = selectedPartIndex;

  // Advanced Settings collapse (style prompt, aspect ratio, CSV import)
  const [isAdvancedOpen, setIsAdvancedOpen] = useState(false);

  // #597: the settings column is an overlay panel over the storyboard grid, not a
  // static column. Closed by default so the grid gets the full width.
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);

  // #597: upstream stage data that failed to load is reported as 미완료 (Incomplete)
  // rather than silently rendering an empty asset list.
  const [assetLoadFailed, setAssetLoadFailed] = useState<{ characters: boolean; backgrounds: boolean }>({
    characters: false,
    backgrounds: false,
  });

  // Thumbnail Creator dialog
  const [isThumbnailDialogOpen, setIsThumbnailDialogOpen] = useState(false);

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

  // Local uploaded assets state
  const [localAssets, setLocalAssets] = useState<LocalAssetRef[]>([]);

  // Inline asset name editing state
  const [editingAssetId, setEditingAssetId] = useState<string | null>(null);
  const [editingAssetName, setEditingAssetName] = useState<string>("");

  // Inpaint state
  const [inpaintFrameId, setInpaintFrameId] = useState<string | null>(null);
  const [inpaintIsLoading, setInpaintIsLoading] = useState(false);
  const [inpaintError, setInpaintError] = useState<string | null>(null);
  const [inpaintingFrameIds, setInpaintingFrameIds] = useState<Set<string>>(new Set());

  // Refs for stable references in async operations
  const framesRef = useRef<ImageGenFrame[]>([]);
  const isBatchRunningRef = useRef(false);
  const isMountedRef = useRef(true);
  const isLoadingDataRef = useRef(false);
  const activeJobsRef = useRef<Set<string>>(new Set());
  const frameToJobMap = useRef<Map<string, string>>(new Map()); // frameId -> jobId mapping
  const shouldStopRef = useRef(false);
  // #804: one reading-layer instance for the whole frames grid, so the
  // IntersectionObserver and the request batching are shared across cards.
  const readTranslation = usePromptReadingTranslation(currentProjectId);

  const currentProjectIdRef = useRef(currentProjectId);
  const inpaintSessionIdRef = useRef(uuidv4());
  const activeInpaintJobsRef = useRef<Map<string, string>>(new Map()); // frameId -> jobId


  // Keep refs in sync
  useEffect(() => {
    framesRef.current = frames;
  }, [frames]);

  useEffect(() => {
    currentProjectIdRef.current = currentProjectId;
  }, [currentProjectId]);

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
      activeInpaintJobsRef.current.clear();
    };
  }, []);

  // Storyboard part indices
  const generatedPartIndices = getGeneratedPartIndices();
  const storyPartIndices = getStoryPartIndices();

  // Auto-select a valid part when parts change
  useEffect(() => {
    const indices = storyPartIndices.length > 0 ? storyPartIndices : generatedPartIndices;
    if (indices.length === 0) return;
    if (!indices.includes(selectedPartIndex)) {
      setSelectedPartIndex(indices[indices.length - 1] ?? 0);
    }
  }, [storyPartIndices, generatedPartIndices, selectedPartIndex]);

  const getFrameMetadataKey = useCallback((frame: Pick<ImageGenFrameMetadata, "id" | "sceneIndex" | "clipIndex" | "partIndex" | "frameLabel">) => {
    return frame.id || `${frame.partIndex ?? 0}:${frame.sceneIndex}:${frame.clipIndex}:${frame.frameLabel}`;
  }, []);

  const frameToMetadata = useCallback((
    frame: ImageGenFrame,
    overrides: Partial<ImageGenFrame> = {}
  ): ImageGenFrameMetadata => {
    const merged = { ...frame, ...overrides };
    return {
      id: merged.id,
      sceneIndex: merged.sceneIndex,
      clipIndex: merged.clipIndex,
      partIndex: merged.partIndex ?? 0,
      frameLabel: merged.frameLabel,
      frameNumber: merged.frameNumber,
      shotGroup: merged.shotGroup,
      prompt: merged.prompt,
      backgroundId: merged.backgroundId,
      refFrame: merged.refFrame,
      attentionLabel: merged.attentionLabel,
      imageRef: merged.imageUrl || "",
      status: merged.status,
      remixPrompt: merged.remixPrompt || "",
      remixImageRef: merged.remixImageUrl || null,
      editedImageRef: merged.editedImageUrl || null,
      inpaintImageRef: merged.inpaintedImageUrl || null,
    };
  }, []);

  const buildStageResult = useCallback((
    sourceFrames: ImageGenFrame[],
    frameOverrides: Record<string, Partial<ImageGenFrame>> = {}
  ) => {
    const existingResult = getStageResult(7) as { frames?: ImageGenFrameMetadata[] } | null;
    const byFrame = new Map<string, ImageGenFrameMetadata>();

    existingResult?.frames?.forEach((frame) => {
      byFrame.set(getFrameMetadataKey(frame), frame);
    });

    sourceFrames.forEach((frame) => {
      byFrame.set(getFrameMetadataKey(frame), frameToMetadata(frame, frameOverrides[frame.id]));
    });

    const mergedFrames = Array.from(byFrame.values()).sort((a, b) => {
      const partDiff = (a.partIndex ?? 0) - (b.partIndex ?? 0);
      if (partDiff !== 0) return partDiff;
      const sceneDiff = a.sceneIndex - b.sceneIndex;
      if (sceneDiff !== 0) return sceneDiff;
      const clipDiff = a.clipIndex - b.clipIndex;
      if (clipDiff !== 0) return clipDiff;
      return a.frameLabel.localeCompare(b.frameLabel, undefined, { numeric: true });
    });

    return {
      settings,
      frames: mergedFrames,
      createdAt: Date.now(),
    };
  }, [getFrameMetadataKey, frameToMetadata, getStageResult, settings]);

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

  // Save a single completed frame to Firestore (called from onFrameUpdate)
  const saveCompletedFrame = useCallback(
    async (frame: ImageGenFrame, imageUrl: string, references?: ImageGenFrame["references"]) => {
      const projectId = currentProjectIdRef.current;
      if (!projectId) return;

      try {
        await saveImageGenFrame(projectId, frame.id, {
          sceneIndex: frame.sceneIndex,
          clipIndex: frame.clipIndex,
          partIndex: frame.partIndex ?? selectedPartIndexRef.current,
          ...(frame.clipUid !== undefined && { clipUid: frame.clipUid }),
          ...(references !== undefined && { references }),
          frameLabel: frame.frameLabel,
          frameNumber: frame.frameNumber,
          shotGroup: frame.shotGroup,
          prompt: frame.prompt,
          story: frame.story,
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
        setStageResult(7, buildStageResult(latestFrames, {
          [frame.id]: { imageUrl, status: "completed", isLoading: false },
        }));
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
    [buildStageResult, setStageResult, currentProject?.seriesId, masterCharacters]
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
          currentFrames.find((f) =>
            f.sceneIndex === update.sceneIndex &&
            f.clipIndex === update.clipIndex &&
            f.frameLabel === update.frameLabel
          ) ||
          null;

        setFrames((prev) => {
          const targetIndex =
            prev.findIndex((f) => f.id === update.frameId) !== -1
              ? prev.findIndex((f) => f.id === update.frameId)
              : prev.findIndex((f) =>
                  f.sceneIndex === update.sceneIndex &&
                  f.clipIndex === update.clipIndex &&
                  f.frameLabel === update.frameLabel
                );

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
          const errorMessage = update.errorCode === 'validation_error'
            ? `AI output validation failed (${update.validationStage ?? 'unknown stage'}): ${update.error ?? ''}`
            : update.error ?? 'Image generation failed';
          toast({
            title: t("imagegen_toast_generation_failed"),
            description: errorMessage,
            variant: "destructive",
          });
          activeJobsRef.current.delete(update.jobId);
          frameToJobMap.current.delete(update.frameId);
        }
      },
      [toast, t, trackImageGeneration, saveCompletedFrame]
    ),
  });

  // Handle inpaint job update from Firestore (panel job)
  const handleInpaintJobUpdate = useCallback((job: JobQueueDocument) => {
    if (!isMountedRef.current) return;
    const frameId = job.panel_id;
    if (!frameId) return;
    if (!activeInpaintJobsRef.current.has(frameId)) return;

    const isTerminal = job.status === 'completed' || job.status === 'failed' || job.status === 'cancelled';

    if (job.status === 'completed' && job.image_url) {
      const imageUrl = job.image_url;
      const now = Date.now();

      // #597: 부분 재생성 is a regenerate mode, so the result lands directly in the
      // frame's main image slot instead of waiting behind a separate "Use" button.
      setFrames((prev) =>
        prev.map((f) =>
          f.id === frameId
            ? { ...f, imageUrl, imageUpdatedAt: now, inpaintedImageUrl: null, status: 'completed' as const }
            : f
        )
      );
      setInpaintingFrameIds((prev) => {
        const next = new Set(prev);
        next.delete(frameId);
        return next;
      });
      activeInpaintJobsRef.current.delete(frameId);

      const projectId = currentProjectIdRef.current;
      if (projectId) {
        updateImageGenFrame(projectId, frameId, {
          imageRef: imageUrl,
          imageUpdatedAt: now,
          status: 'completed',
          inpaintImageRef: null,
        }).catch((err) => {
          console.error('[ImageGenOrchestrator] Failed to persist partial regeneration result:', err);
        });
      }

      toast({ title: t('imagegen_toast_partial_regen_complete'), description: t('imagegen_toast_partial_regen_desc') });
    } else if (isTerminal) {
      setInpaintingFrameIds((prev) => {
        const next = new Set(prev);
        next.delete(frameId);
        return next;
      });
      activeInpaintJobsRef.current.delete(frameId);

      if (job.status === 'failed') {
        toast({ title: t('imagegen_toast_inpaint_failed'), description: job.error_message || t('imagegen_toast_inpaint_failed_desc'), variant: 'destructive' });
      }
    }
  }, [toast, t]);

  // Subscribe to inpaint panel jobs scoped to this component's session
  useEffect(() => {
    if (currentStage !== 7) return;
    const unsub = subscribeToSessionPanelJobs(inpaintSessionIdRef.current, (jobs) => {
      jobs.forEach((job) => handleInpaintJobUpdate(job));
    });
    return () => unsub();
  }, [currentStage, handleInpaintJobUpdate]);

  // Load character and background assets from previous stages
  const loadAssets = useCallback(() => {
    // Load characters AND objects from PropDesigner (Stage 5)
    const propResult = propDesignerGenerator.result;
    if (propResult?.props) {
      const characterAndObjectProps = propResult.props.filter(
        p => (p.category === 'character' || p.category === 'object') && !!p.designSheetImageRef
      );
      setCharacterAssets(
        withCharacterStageSheets(
          characterAndObjectProps.map((prop) => ({
            id: prop.id,
            name: prop.name,
            imageUrl: prop.designSheetImageRef as string,
          })),
          characterSheetGenerator.result?.characters,
        )
      );
      setAssetLoadFailed((prev) => ({ ...prev, characters: false }));
    } else {
      const stageSheets = withCharacterStageSheets([], characterSheetGenerator.result?.characters);
      setCharacterAssets(stageSheets);
      // No upstream result at all — the character design task never completed (#597).
      setAssetLoadFailed((prev) => ({ ...prev, characters: stageSheets.length === 0 }));
    }

    // Load backgrounds from Stage 6
    const bgResult = getStageResult(6) as BgSheetResultMetadata | null;
    if (bgResult?.backgrounds) {
      setBackgroundAssets(
        bgResult.backgrounds.map((bg) => ({
          id: bg.id,
          name: bg.name,
          description: bg.description,
          referenceAnalysis: bg.referenceAnalysis,
          partIndex: bg.partIndex,
          locationNumber: bg.locationNumber,
          masterImageRef: bg.referenceImageUrl || undefined,
          angles: anglesWithMasterFallback(
            (bg.images ?? []).map((img) => ({
              angle: img.angle,
              imageRef: img.imageId || "",
            })),
            bg.referenceImageUrl || undefined,
            `${bg.name} (Master)`
          ),
        }))
      );
      setAssetLoadFailed((prev) => ({ ...prev, backgrounds: false }));
    } else {
      setBackgroundAssets([]);
      // No upstream result at all — the background sheet task never completed (#597).
      setAssetLoadFailed((prev) => ({ ...prev, backgrounds: true }));
    }
  }, [propDesignerGenerator.result, characterSheetGenerator.result, getStageResult]);

  // Reload assets whenever PropDesigner or Stage 6 data changes
  useEffect(() => {
    if (currentStage === 7) {
      loadAssets();
    }
  }, [currentStage, loadAssets]);

  // #597: load the adapted scenes so each scene header can show its hookType.
  // The storyboard handler forbids the model from adding, deleting or merging
  // scenes, so storyboard scene N is adapted scene N and sceneIndex maps directly.
  useEffect(() => {
    if (currentStage !== 7 || !currentProjectId) return;
    let cancelled = false;

    getStoryAdaptations(currentProjectId)
      .then((parts) => {
        if (cancelled) return;
        const byPart: Record<number, AdaptedScene[]> = {};
        Object.entries(parts).forEach(([partIndex, doc]) => {
          byPart[Number(partIndex)] = doc.adaptedScenes || [];
        });
        setAdaptedScenesByPart(byPart);
      })
      .catch((err) => {
        // Non-fatal: without it the scene header simply shows no hook label.
        console.error("[ImageGenOrchestrator] Failed to load story adaptation:", err);
      });

    return () => {
      cancelled = true;
    };
  }, [currentStage, currentProjectId]);

  // Load frames from Stage 4 storyboard
  // If partIndex is provided, loads from that specific part; otherwise falls back to getStageResult(4)
  const loadFramesFromStoryboard = useCallback((partIndex?: number) => {
    const scenes: Scene[] | null =
      partIndex !== undefined
        ? getScenesForPart(partIndex)
        : (getStageResult(4) as { scenes: Scene[] } | null)?.scenes ?? null;

    if (!scenes || scenes.length === 0) {
      setError(t("imagegen_error_no_storyboard"));
      return [];
    }

    const newFrames: ImageGenFrame[] = [];
    let shotGroup = 1;

    scenes.forEach((scene, sceneIndex) => {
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
            partIndex: partIndex ?? 0,
            clipUid: clip.clipUid,
            frameLabel: `${shotGroup}${v.suffix}`,
            frameNumber: `${frameNumber}${v.suffix}`,
            shotGroup,
            prompt: v.prompt!,
            story: clip.story || "",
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
            inpaintedImageUrl: null,
          });
        });

        shotGroup++;
      });
    });

    return newFrames;
  }, [getStageResult, getScenesForPart, t]);

  // Load data from Firestore or initialize from storyboard
  useEffect(() => {
    if (currentStage !== 7) {
      setHasLoaded(false);
      isLoadingDataRef.current = false;
      return;
    }

    if (isContextLoading) {
      return;
    }
    if (hasLoaded) {
      return;
    }
    if (isLoadingDataRef.current) {
      return;
    }

    const loadData = async () => {
      isLoadingDataRef.current = true;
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
            stylePromptSourceKo: savedMeta.stylePromptSourceKo,
          });
          if (savedMeta.localAssets && savedMeta.localAssets.length > 0) {
            // Deduplicate by id (keep last entry) to prevent stale duplicates
            const seen = new Map<string, LocalAssetRef>();
            savedMeta.localAssets.forEach((asset) => {
              seen.set(asset.id, {
                id: asset.id,
                name: asset.name,
                mimeType: 'image/webp',
                category: asset.category,
                imageUrl: asset.imageUrl || undefined,
                isRemoved: !!asset.isRemoved,
              });
            });
            setLocalAssets(Array.from(seen.values()));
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
              clipUid: sf.clipUid,
              frameLabel: sf.frameLabel,
              frameNumber: sf.frameNumber,
              shotGroup: sf.shotGroup,
              prompt: sf.prompt,
              promptSourceKo: sf.promptSourceKo ?? null,
              story: sf.story || "",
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
              inpaintedImageUrl: sf.inpaintImageRef || null,
            }));
          } else {
            // Load storyboard frames for ALL parts so multi-part projects reload correctly.
            const partsToLoad = getGeneratedPartIndices();
            const allStoryboardFrames: ImageGenFrame[] = partsToLoad.length > 0
              ? partsToLoad.flatMap((partIdx) => loadFramesFromStoryboard(partIdx))
              : loadFramesFromStoryboard(); // fallback: active part only

            if (allStoryboardFrames.length > 0) {
              // Key by "partIndex_frameLabel" so labels don't collide across parts
              const savedFrameMap = new Map<string, typeof savedFrames[0]>();
              savedFrames.forEach((f) => {
                savedFrameMap.set(`${f.partIndex ?? 0}_${f.frameLabel}`, f);
              });

              mergedFrames = allStoryboardFrames.map((sbFrame) => {
                const key = `${sbFrame.partIndex ?? 0}_${sbFrame.frameLabel}`;
                const savedFrame = savedFrameMap.get(key);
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
                    inpaintedImageUrl: savedFrame.inpaintImageRef || null,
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
                        partIndex: 0,
                        clipUid: clip.clipUid,
                        frameLabel: `${shotGroup}${v.suffix}`,
                        frameNumber: `${frameNumber}${v.suffix}`,
                        shotGroup, prompt: v.prompt!,
                        story: clip.story || "",
                        backgroundId: v.bgId || clip.backgroundId || "", refFrame: "",
                        attentionLabel: v.attention,
                        imageUrl: null, imageBase64: null,
                        status: "pending", isLoading: false, remixPrompt: "",
                        remixImageUrl: null, remixImageBase64: null,
                        hasDrawingEdits: false, editedImageUrl: null,
                        inpaintedImageUrl: null,
                      });
                    });
                    shotGroup++;
                  });
                });

                const savedFrameMap = new Map<string, typeof savedFrames[0]>();
                savedFrames.forEach((f) => savedFrameMap.set(`${f.partIndex ?? 0}_${f.frameLabel}`, f));

                mergedFrames = fbFrames.map((fbFrame) => {
                  const savedFrame = savedFrameMap.get(`${fbFrame.partIndex ?? 0}_${fbFrame.frameLabel}`);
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
                      inpaintedImageUrl: savedFrame.inpaintImageRef || null,
                    };
                  }
                  return fbFrame;
                });

                setStageResult(4, { scenes: scenesWithClips });
              } else {
                mergedFrames = savedFrames.map((sf) => ({
                  id: sf.id, sceneIndex: sf.sceneIndex, clipIndex: sf.clipIndex,
                  partIndex: sf.partIndex ?? 0,
                  clipUid: sf.clipUid,
                  frameLabel: sf.frameLabel, frameNumber: sf.frameNumber, shotGroup: sf.shotGroup,
                  prompt: sf.prompt, promptSourceKo: sf.promptSourceKo ?? null, story: sf.story || "", backgroundId: sf.backgroundId, refFrame: sf.refFrame,
                  attentionLabel: sf.attentionLabel,
                  imageUrl: sf.imageRef || null, imageBase64: null,
                  imageUpdatedAt: sf.imageUpdatedAt || (sf.imageRef ? Date.now() : undefined),
                  status: sf.status || ("pending" as const), isLoading: false,
                  remixPrompt: sf.remixPrompt || "", remixImageUrl: sf.remixImageRef || null,
                  remixImageBase64: null, hasDrawingEdits: !!sf.editedImageRef,
                  editedImageUrl: sf.editedImageRef || null,
                  inpaintedImageUrl: sf.inpaintImageRef || null,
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
                (f) =>
                  f.id === job.frame_id ||
                  (
                    f.sceneIndex === job.scene_index &&
                    f.clipIndex === job.clip_index &&
                    f.frameLabel === job.frame_label
                  )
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

          setStageResult(7, buildStageResult(mergedFrames));
        } else {
          // No saved frames — show empty state, user can apply from storyboard or import via CSV
          setFrames([]);
        }

        setHasLoaded(true);
      } catch (err) {
        console.error("Error loading ImageGen data:", err);
        setError(t("imagegen_error_load_failed"));
      } finally {
        isLoadingDataRef.current = false;
        setIsLoadingData(false);
      }
    };

    loadData();
  }, [currentStage, currentProjectId, isContextLoading, hasLoaded, loadAssets, loadFramesFromStoryboard, setStageResult, buildStageResult, t]);

  // All available part indices — prefer StorySplitter result, then storyboard context, then frames
  const allPartIndices = useMemo(() => {
    if (storyPartIndices.length > 0) return storyPartIndices;
    if (generatedPartIndices.length > 0) return generatedPartIndices;
    // Fall back to deriving from loaded frames
    const parts = new Set(frames.map((f) => f.partIndex ?? 0));
    return Array.from(parts).sort((a, b) => a - b);
  }, [storyPartIndices, generatedPartIndices, frames]);

  // Frames filtered to the selected part (when multi-part)
  const displayedFrames = useMemo(
    () =>
      allPartIndices.length > 1
        ? frames.filter((f) => (f.partIndex ?? 0) === selectedPartIndex)
        : frames,
    [frames, allPartIndices.length, selectedPartIndex]
  );

  // Background assets relevant to the selected part.
  // Keep the current part's own backgrounds, plus reusable backgrounds from
  // earlier parts whose location numbers are referenced by the selected part.
  const filteredBackgroundAssets = useMemo(
    () => {
      if (allPartIndices.length <= 1) return backgroundAssets;

      const referencedLocationKeys = new Set<string>();
      const scenes = getScenesForPart(selectedPartIndex);
      for (const scene of scenes) {
        for (const clip of scene.clips) {
          [clip.backgroundId, clip.backgroundIdA, clip.backgroundIdB, clip.backgroundIdC, clip.backgroundIdD]
            .filter((value): value is string => !!value)
            .forEach((bgId) => {
              const slot = parseBackgroundSlot(bgId);
              if (slot) referencedLocationKeys.add(slot.locationNumber);
            });
        }
      }

      return backgroundAssets.filter((bg) => {
        if ((bg.partIndex ?? 0) === selectedPartIndex) return true;
        return referencedLocationKeys.has(getBackgroundLocationNumber(bg));
      });
    },
    [backgroundAssets, allPartIndices.length, getScenesForPart, selectedPartIndex]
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

    displayedFrames.forEach((frame) => {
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
  }, [displayedFrames, getScenesForPart, selectedPartIndex]);

  // #597: group by sceneIndex so each header maps to one adapted scene, which is
  // what carries the scene-level hookType label. Frames keep their shotGroup for
  // ordering within the scene.
  const groupedFrames = useMemo(() => {
    const groups: Record<number, ImageGenFrame[]> = {};
    displayedFrames.forEach((frame) => {
      const group = frame.sceneIndex ?? 0;
      if (!groups[group]) groups[group] = [];
      groups[group].push(frame);
    });
    return Object.entries(groups)
      .sort((a, b) => Number(a[0]) - Number(b[0]))
      .map(([sceneIdx, sceneFrames]) => [
        sceneIdx,
        [...sceneFrames].sort(
          (a, b) => (a.shotGroup - b.shotGroup) || a.frameLabel.localeCompare(b.frameLabel)
        ),
      ] as [string, ImageGenFrame[]]);
  }, [displayedFrames]);

  // Build a text description of the background to inject into the image prompt
  const buildBackgroundDescription = useCallback(
    (frame: ImageGenFrame): string => {
      if (!frame.backgroundId) return "";

      // Local uploaded backgrounds don't have structured metadata
      const isLocal = localAssets.some(
        (a) => a.category === "background" && a.id === frame.backgroundId
      );
      if (isLocal) return "";

      let matchedBg: (typeof backgroundAssets)[0] | undefined;
      const slot = parseBackgroundSlot(frame.backgroundId);
      if (slot) {
        matchedBg = resolveBackgroundForFrame(
          frame.backgroundId,
          backgroundAssets,
          frame.partIndex ?? 0
        )[0];
      } else {
        matchedBg = backgroundAssets.find((bg) =>
          bg.angles.some((a) => a.angle === frame.backgroundId)
        );
      }

      if (!matchedBg) return "";

      const parts: string[] = [];
      if (matchedBg.description) parts.push(matchedBg.description);

      const ra = matchedBg.referenceAnalysis;
      if (ra) {
        const elements = [
          ra.floorType,
          ra.rearObject,
          ra.leftObject,
          ra.rightObject,
          ra.ceilingObject,
          ra.topLeftObject,
          ra.topRightObject,
        ].filter(Boolean).join(", ");
        if (elements) parts.push(`Environment elements (maintain consistency): ${elements}`);
      }

      if (parts.length === 0) return "";
      return `BACKGROUND SETTING (use reference image for visual style):\n${parts.join("\n")}`;
    },
    [localAssets, backgroundAssets]
  );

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
          const slot = parseBackgroundSlot(frame.backgroundId);
          if (slot) {
            const candidates = resolveBackgroundForFrame(
              frame.backgroundId,
              backgroundAssets,
              frame.partIndex ?? 0
            );
            const matchedBg = candidates.find((bg) => !!bg.angles[slot.angleIndex]?.imageRef)
              ?? candidates[0];
            // Master-only sheets have no angle images: fall back to the master.
            matchedImageRef = matchedBg?.angles?.[slot.angleIndex]?.imageRef || matchedBg?.masterImageRef || "";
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
      // Sheets this prompt refers to: exact id/name, or the same character under another state tag.
      const sheetMatchIds = new Set(
        matchSheetsForPrompt(promptText, [...localAssets.filter((a) => a.category === "character"), ...characterAssets]).map((a) => a.id)
      );

      // Check local replacement assets first
      for (const asset of localAssets.filter((a) => a.category === "character")) {

        if (sheetMatchIds.has(asset.id)) {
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


        if (sheetMatchIds.has(char.id) && char.imageUrl) {
          referenceUrls.push(char.imageUrl);
        }
      }

      referenceUrls.push(
        ...collectReferencedCharacterImageUrls({
          prompt: frame.prompt,
          masters: masterCharacters,
        }),
        ...collectSuccessfulCharacterFrameRefs({
          prompt: frame.prompt,
          masters: masterCharacters,
          frames: framesRef.current.filter((candidate) => candidate.id !== frame.id),
          getPrompt: (candidate) => candidate.prompt,
          getImageUrl: (candidate) => candidate.imageUrl,
        })
      );

      // 3. Add reference frame if specified
      if (frame.refFrame) {
        const framePartIndex = frame.partIndex ?? 0;
        const refFrame = framesRef.current.find(
          (f) =>
            (f.partIndex ?? 0) === framePartIndex &&
            f.frameLabel === frame.refFrame.trim()
        );
        if (refFrame?.imageUrl) {
          referenceUrls.push(refFrame.imageUrl);
        }
      }

      return Array.from(new Set(referenceUrls.filter(Boolean)));
    },
    [localAssets, backgroundAssets, characterAssets, masterCharacters]
  );

  // #967: the shared builder, used instead of collectReferenceUrls when the gate is on.
  const collectFrameRefs = useCallback(
    (frame: ImageGenFrame) =>
      collectFrameReferences({
        frame,
        frames: framesRef.current,
        localAssets,
        characterAssets,
        masters: masterCharacters,
        background: resolveFrameBackgroundRef(
          frame.backgroundId,
          frame.partIndex ?? 0,
          localAssets.filter((a) => a.category === "background"),
          backgroundAssets,
        ),
        clip: findAdaptedClip(adaptedScenesByPart, frame),
        policy: priorFramePolicy(),
      }),
    [localAssets, characterAssets, masterCharacters, backgroundAssets, adaptedScenesByPart]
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

        // Prepend background spatial description to anchor the model to the reference image
        const backgroundDescription = buildBackgroundDescription(frame);
        const characterMergedPrompt = buildCharacterMergedPrompt(frame);
        const finalPrompt = backgroundDescription
          ? `${backgroundDescription}\n\n${characterMergedPrompt}`
          : characterMergedPrompt;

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
          referenceLabels: frameRefs
            ? frameRefs.map((r) => r.label)
            : labelReferenceUrls(referenceUrls, {
                assets: [...characterAssets, ...localAssets],
                backgrounds: backgroundAssets.map((bg) => ({ name: bg.name, masterImageRef: bg.masterImageRef, angles: bg.angles })),
              }),
          ...(frameRefs && { referenceRoles: frameRefs.map((r) => r.role) }),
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
    [frames, currentProjectId, settings, customApiKey, collectReferenceUrls, collectFrameRefs, buildCharacterMergedPrompt, submitJob, toast, t, isClockedIn]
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
    const framesToProcess = displayedFrames.filter(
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
  }, [displayedFrames, batchRange, generateFrame, toast, t]);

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

      await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, successfulAssets, undefined, undefined, undefined, settings.stylePromptSourceKo ?? null);

      const frameInputs = frames.map((f) => ({
        id: f.id,
        input: {
          sceneIndex: f.sceneIndex,
          clipIndex: f.clipIndex,
          partIndex: f.partIndex,
          ...(f.clipUid !== undefined && { clipUid: f.clipUid }),
          frameLabel: f.frameLabel,
          frameNumber: f.frameNumber,
          shotGroup: f.shotGroup,
          prompt: f.prompt,
          ...(f.promptSourceKo !== undefined && { promptSourceKo: f.promptSourceKo }),
          story: f.story,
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

      setStageResult(7, buildStageResult(frames));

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
  }, [currentProjectId, settings, frames, localAssets, setStageResult, toast, t, buildStageResult]);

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

  // Apply from storyboard - creates fresh frames for the selected part and saves to Firestore
  const handleApplyFromStoryboard = useCallback(async () => {
    const storyboardFrames = loadFramesFromStoryboard(selectedPartIndex);
    if (storyboardFrames.length === 0) {
      return;
    }

    const freshFrames = storyboardFrames.map((f) => ({
      ...f,
      partIndex: selectedPartIndex,
      imageUrl: null,
      imageBase64: null,
      status: "pending" as const,
      remixImageUrl: null,
      remixImageBase64: null,
      hasDrawingEdits: false,
      editedImageUrl: null,
    }));

    // Replace only this part's frames, keeping other parts intact
    const nextFrames = [
      ...framesRef.current.filter((f) => (f.partIndex ?? 0) !== selectedPartIndex),
      ...freshFrames,
    ];
    setFrames(nextFrames);
    setError(null);

    if (currentProjectId) {
      try {
        await deleteImageGenFramesByPart(currentProjectId, selectedPartIndex);

        const frameInputs = freshFrames.map((f) => ({
          id: f.id,
          input: {
            sceneIndex: f.sceneIndex,
            clipIndex: f.clipIndex,
            partIndex: selectedPartIndex,
            ...(f.clipUid !== undefined && { clipUid: f.clipUid }),
            frameLabel: f.frameLabel,
            frameNumber: f.frameNumber,
            shotGroup: f.shotGroup,
            prompt: f.prompt,
            ...(f.promptSourceKo !== undefined && { promptSourceKo: f.promptSourceKo }),
            story: f.story,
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
        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, undefined, 'storyboard', undefined, undefined, settings.stylePromptSourceKo ?? null);

        setStageResult(7, buildStageResult(nextFrames));
      } catch (err) {
        console.error("Failed to save imported frames to Firestore:", err);
      }
    }

    toast({
      title: t("imagegen_toast_storyboard_applied"),
      description: `${t("imagegen_toast_frames_loaded_prefix")}${selectedPartIndex + 1}${t("imagegen_toast_frames_loaded_mid")}${freshFrames.length}${t("imagegen_toast_frames_loaded_suffix")}`,
      variant: "default",
    });
  }, [currentProjectId, loadFramesFromStoryboard, selectedPartIndex, settings, setStageResult, toast, t, buildStageResult]);

  // Frame handlers
  const handlePromptChange = useCallback((id: string, value: string) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, prompt: value } : f)));
  }, []);

  // #804: the Korean the director typed, kept beside the canonical English so
  // reopening the editor shows their own words rather than a fresh round-trip.
  const handlePromptSourceKoChange = useCallback((id: string, value: string | null) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, promptSourceKo: value } : f)));
  }, []);

  const handleOpenInpaint = useCallback((frameId: string) => {
    setInpaintFrameId(frameId);
    setInpaintError(null);
  }, []);

  const handleInpaintSubmit = useCallback(async (
    maskDataUrl: string,
    prompt: string,
    strength: number,
    width: number,
    height: number
  ) => {
    if (!currentProjectId || !inpaintFrameId) return;
    const frame = framesRef.current.find((f) => f.id === inpaintFrameId);
    if (!frame?.imageUrl) return;

    const maskBase64 = maskDataUrl.replace(/^data:image\/[^;]+;base64,/, '');

    setInpaintIsLoading(true);
    setInpaintError(null);

    try {
      const response = await fetch('/api/image/inpaint', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId: currentProjectId,
          inpaintSessionId: inpaintSessionIdRef.current,
          frameId: frame.id,
          imageUrl: frame.imageUrl,
          maskBase64,
          prompt,
          strength,
          width,
          height,
          aspectRatio: settings.aspectRatio,
          apiKey: customApiKey || undefined,
        }),
      });

      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'Failed to submit inpaint job');
      }

      activeInpaintJobsRef.current.set(frame.id, data.jobId);
      setInpaintingFrameIds((prev) => new Set([...prev, frame.id]));
      setInpaintFrameId(null);
    } catch (err: any) {
      setInpaintError(err.message || 'Failed to submit inpaint job');
    } finally {
      setInpaintIsLoading(false);
    }
  }, [currentProjectId, inpaintFrameId, settings.aspectRatio, customApiKey]);

  const handleUseInpaint = useCallback(async (frameId: string) => {
    if (!currentProjectId) return;
    const frame = framesRef.current.find((f) => f.id === frameId);
    if (!frame?.inpaintedImageUrl) return;

    const newImageUrl = frame.inpaintedImageUrl;
    const now = Date.now();

    setFrames((prev) =>
      prev.map((f) =>
        f.id === frameId
          ? { ...f, imageUrl: newImageUrl, inpaintedImageUrl: null, imageUpdatedAt: now }
          : f
      )
    );

    try {
      await saveImageGenFrame(currentProjectId, frameId, {
        sceneIndex: frame.sceneIndex,
        clipIndex: frame.clipIndex,
        partIndex: frame.partIndex ?? selectedPartIndexRef.current,
        ...(frame.clipUid !== undefined && { clipUid: frame.clipUid }),
        frameLabel: frame.frameLabel,
        frameNumber: frame.frameNumber,
        shotGroup: frame.shotGroup,
        prompt: frame.prompt,
        story: frame.story,
        backgroundId: frame.backgroundId,
        refFrame: frame.refFrame,
        imageRef: newImageUrl,
        imageUpdatedAt: now,
        status: "completed",
        remixPrompt: frame.remixPrompt || "",
        remixImageRef: frame.remixImageUrl || null,
        editedImageRef: frame.editedImageUrl || null,
        inpaintImageRef: null,
      });
    } catch (err) {
      console.error('[ImageGenOrchestrator] Error saving frame after use inpaint:', err);
      toast({ variant: "destructive", title: t("imagegen_toast_save_failed"), description: t("imagegen_toast_save_failed_persist") });
    }
  }, [currentProjectId, toast, t]);

  // Upload a user-supplied image as a frame's image, skipping generation.
  // Saved like a completed generation (same S3 frame key + saveImageGenFrame).
  // Remix and inpaint results were made from the replaced image, so both are cleared.
  const uploadFrameImage = useCallback(async (frameId: string, file: File) => {
    const frame = framesRef.current.find((f) => f.id === frameId);
    if (!frame) return;

    setFrames((prev) => prev.map((f) => (f.id === frameId ? { ...f, isLoading: true, error: undefined } : f)));

    try {
      const rawBase64 = await fileToBase64(file);
      // Re-encode so large PNGs stay under the API route's body limit
      const { base64: imageBase64, mimeType } = await compressImage(
        rawBase64,
        file.type || "image/png",
        2048,
        2048,
        0.92
      );
      let imageUrl = `data:${mimeType};base64,${imageBase64}`;
      const imageUpdatedAt = Date.now();

      if (currentProjectId) {
        imageUrl = await uploadImageGenFrameImage(currentProjectId, frameId, imageBase64, mimeType);
        if (frame.remixImageUrl) {
          try {
            await deleteImageGenRemixImage(currentProjectId, frameId);
          } catch (error) {
            console.warn("[ImageGenOrchestrator] Failed to delete stale remix image:", error);
          }
        }
        await saveImageGenFrame(currentProjectId, frameId, {
          sceneIndex: frame.sceneIndex,
          clipIndex: frame.clipIndex,
          partIndex: frame.partIndex ?? selectedPartIndexRef.current,
          ...(frame.clipUid !== undefined && { clipUid: frame.clipUid }),
          frameLabel: frame.frameLabel,
          frameNumber: frame.frameNumber,
          shotGroup: frame.shotGroup,
          prompt: frame.prompt,
          story: frame.story,
          backgroundId: frame.backgroundId,
          refFrame: frame.refFrame,
          attentionLabel: frame.attentionLabel,
          imageRef: imageUrl,
          imageUpdatedAt,
          status: "completed",
          remixPrompt: frame.remixPrompt || "",
          remixImageRef: null,
          editedImageRef: frame.editedImageUrl || null,
          inpaintImageRef: null,
        });
      }

      const uploaded: Partial<ImageGenFrame> = {
        imageUrl,
        imageBase64,
        imageUpdatedAt,
        remixImageUrl: null,
        remixImageBase64: null,
        inpaintedImageUrl: null,
        isLoading: false,
        status: "completed",
      };
      setFrames((prev) => prev.map((f) => (f.id === frameId ? { ...f, ...uploaded } : f)));
      setStageResult(7, buildStageResult(framesRef.current, { [frameId]: uploaded }));

      toast({ title: t("imagegen_toast_frame_uploaded") });
    } catch (err: any) {
      console.error("[ImageGenOrchestrator] Error uploading frame image:", err);
      setFrames((prev) => prev.map((f) => (f.id === frameId ? { ...f, isLoading: false } : f)));
      toast({
        variant: "destructive",
        title: t("imagegen_toast_frame_upload_failed"),
        description: err.message,
      });
    }
  }, [currentProjectId, buildStageResult, setStageResult, toast, t]);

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
      toast({ title: t("imagegen_toast_no_images"), description: t("imagegen_toast_no_images_desc"), variant: "destructive" });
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
      toast({ title: t("imagegen_toast_download_failed"), description: t("imagegen_toast_download_failed_desc"), variant: "destructive" });
      return;
    }

    const content = await zip.generateAsync({ type: "blob" });
    saveAs(content, `frames_${new Date().toISOString().slice(0, 10)}.zip`);
    } finally {
      setIsDownloadingAll(false);
    }
  }, [frames, toast, t]);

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

  // Load storyboard frames from CSV (same as original)
  const handleLoadCsvStoryboard = useCallback(async () => {
    if (!parsedCsvData || !csvPromptStart.trim()) {
      toast({
        title: t("imagegen_toast_missing_data"),
        description: t("imagegen_toast_missing_data_desc"),
        variant: "destructive",
      });
      return;
    }

    const start = parseCellReference(csvPromptStart);
    if (!start) {
      toast({
        title: t("imagegen_toast_invalid_cell"),
        description: t("imagegen_toast_invalid_cell_desc"),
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
    // The storyboard CSV export writes both of these; reading them back keeps
    // imported frames tied to their scene (so scene-level labels resolve) and
    // fills the 스토리 box instead of leaving it blank.
    const sceneHeader = findHeader(["Scene"]);
    const clipHeader = findHeader(["Clip"]);
    const storyHeader = findHeader(["Story"]);
    const hasAbcdFormat = !!(promptAHeader || promptBHeader || promptCHeader || promptDHeader);

    if (!hasAbcdFormat && !mainHeader) {
      toast({
        title: t("imagegen_toast_invalid_column"),
        description: t("imagegen_toast_invalid_column_desc"),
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

      // The export writes Clip as "<scene>-<clip>" (both 1-based) and Scene as
      // "Scene <n>: <title>", so neither is a bare number. Prefer Clip since it
      // carries the clip ordinal too; fall back to the digits in Scene, then to
      // the row position, so a hand-made CSV still imports.
      const clipCell = clipHeader ? row[clipHeader]?.trim() || "" : "";
      const clipMatch = clipCell.match(/^(\d+)\s*-\s*(\d+)$/);
      const sceneMatch = sceneHeader ? (row[sceneHeader]?.trim() || "").match(/(\d+)/) : null;
      const sceneNumber = clipMatch
        ? Number(clipMatch[1])
        : sceneMatch
          ? Number(sceneMatch[1])
          : NaN;
      const sceneIndex = Number.isFinite(sceneNumber) && sceneNumber > 0 ? sceneNumber - 1 : 0;
      const clipIndex = clipMatch ? Number(clipMatch[2]) - 1 : index;

      const baseFrame = {
        sceneIndex,
        clipIndex,
        partIndex: selectedPartIndex,
        story: storyHeader ? row[storyHeader]?.trim() || "" : "",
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
        inpaintedImageUrl: null,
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
        title: t("imagegen_toast_no_frames_created"),
        description: t("imagegen_toast_no_frames_created_desc"),
        variant: "destructive",
      });
      return;
    }

    // Replace only this part's frames, keeping other parts intact
    const nextFrames = [
      ...framesRef.current.filter((f) => (f.partIndex ?? 0) !== selectedPartIndex),
      ...newFrames,
    ];
    setFrames(nextFrames);
    setIsCsvPanelOpen(false);
    setError(null);

    // Persist CSV-imported frames to Firestore so they survive refresh
    if (currentProjectId) {
      try {
        // Clear only this part's frames (CSV replaces this part only)
        await deleteImageGenFramesByPart(currentProjectId, selectedPartIndex);

        const frameInputs = newFrames.map((f) => ({
          id: f.id,
          input: {
            sceneIndex: f.sceneIndex,
            clipIndex: f.clipIndex,
            partIndex: selectedPartIndex,
            ...(f.clipUid !== undefined && { clipUid: f.clipUid }),
            frameLabel: f.frameLabel,
            frameNumber: f.frameNumber,
            shotGroup: f.shotGroup,
            prompt: f.prompt,
            ...(f.promptSourceKo !== undefined && { promptSourceKo: f.promptSourceKo }),
            story: f.story,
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
        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, undefined, 'csv', undefined, undefined, settings.stylePromptSourceKo ?? null);

        setStageResult(7, buildStageResult(nextFrames));

      } catch (err) {
        console.error("[ImageGen] Failed to persist CSV frames to Firestore:", err);
      }
    }

    toast({
      title: t("imagegen_toast_storyboard_loaded"),
      description: `${t("imagegen_toast_created_prefix")}${newFrames.length}${t("imagegen_toast_created_suffix")}`,
      variant: "default",
    });
  }, [parsedCsvData, csvHeaders, csvPromptStart, csvPromptEnd, csvEndFrameCol, csvBgIdCol, toast, t, currentProjectId, selectedPartIndex, settings, setStageResult, buildStageResult]);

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
            await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, assetsForFirestore, undefined, undefined, undefined, settings.stylePromptSourceKo ?? null);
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
    [toast, t, currentProjectId, localAssets, settings.stylePrompt, settings.aspectRatio, settings.stylePromptSourceKo]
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

        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, remainingAssets, undefined, undefined, undefined, settings.stylePromptSourceKo ?? null);
      } catch (err) {
        console.warn(`Failed to update Firestore after removing asset:`, err);
      }
    }

    setLocalAssets((prev) => prev.filter((a) => a.id !== assetId));
  }, [localAssets, currentProjectId, settings.stylePrompt, settings.aspectRatio, settings.stylePromptSourceKo]);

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
            saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, assetsForFirestore, undefined, undefined, undefined, settings.stylePromptSourceKo ?? null)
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
    [toast, t, currentProjectId, settings.stylePrompt, settings.aspectRatio, settings.stylePromptSourceKo]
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
        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, assetsForFirestore, undefined, undefined, undefined, settings.stylePromptSourceKo ?? null);
      } catch (err) {
        console.warn(`Failed to persist removed original asset ${assetId}:`, err);
      }
    }

    toast({
      title: t("imagegen_toast_original_hidden"),
      description: `"${assetName}"${t("imagegen_toast_original_hidden_suffix")}`,
      variant: "default",
    });
  }, [localAssets, currentProjectId, settings.stylePrompt, settings.aspectRatio, settings.stylePromptSourceKo, toast, t]);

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
          .map(({ id, name, imageUrl, category, isRemoved }) => ({ id, name, imageUrl: imageUrl ?? "", category, isRemoved })),
        undefined,
        undefined,
        undefined,
        settings.stylePromptSourceKo ?? null
      );
    },
    [localAssets, currentProjectId, settings.stylePrompt, settings.aspectRatio, settings.stylePromptSourceKo]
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
    if (propDesignerIdsSet.size === 0) {
      return [];
    }

    const ids = new Set<string>();

    // Strict: only show IDs that are present in PropDesigner detectedIds.
    for (const f of frames) {
      if (!f.prompt?.trim()) continue;
      const candidates = extractIdCandidates(f.prompt);
      for (const candidate of candidates) {
        const matched = propDesignerIdsSet.has(candidate);
        if (matched) ids.add(candidate);
      }
    }

    return [...ids].sort();
  }, [frames, propDesignerIdsSet]);

  const characterAssetIdSet = useMemo(() => {
    const set = new Set([
      ...visibleCharacterAssets.map((c) => c.name.toUpperCase()),
      ...localCharacterAssets.map((a) => a.name.toUpperCase()),
    ]);

    return set;
  }, [visibleCharacterAssets, localCharacterAssets]);

  // Loading state
  if (isLoadingData) {
    return <PageLoading message={t("mithril_loading")} />;
  }

  // Error state
  if (error && frames.length === 0) {
    return (
      <div className="text-center py-16">
        <p className="text-red-400 mb-4">{error}</p>
        <Button
          onClick={() => {
            setHasLoaded(false);
            setError(null);
          }}
          className="h-auto px-4 py-2 bg-cyan-600 hover:bg-cyan-500 rounded-lg"
        >
          {t("imagegen_retry")}
        </Button>
      </div>
    );
  }

  return (
    <div className="relative flex flex-col lg:flex-row gap-6 w-full">
      {/* #597: sidebar toggle — the panel floats over the grid instead of taking a column */}
      <Button
        type="button"
        size="icon"
        onClick={() => setIsSidebarOpen((open) => !open)}
        aria-expanded={isSidebarOpen}
        aria-label={isSidebarOpen ? t("imagegen_close_settings") : t("imagegen_open_settings")}
        className={`absolute top-2 left-0 z-40 h-10 w-6 rounded-r-lg rounded-l-none bg-slate-800 border border-l-0 border-slate-600 text-slate-300 hover:bg-slate-700 ${
          isSidebarOpen ? "lg:left-80" : "lg:left-0"
        }`}
      >
        {isSidebarOpen ? <ChevronLeft className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
      </Button>

      {/* Left Sidebar - Settings Panel (overlay on lg+, stacked on mobile) */}
      <div
        className={`w-full lg:w-80 flex-shrink-0 space-y-4 h-[calc(100vh-6rem)] overflow-y-auto no-scrollbar pt-12 lg:pt-3 lg:absolute lg:inset-y-0 lg:left-0 lg:z-30 lg:bg-slate-900/95 lg:backdrop-blur-md lg:border-r lg:border-slate-700/50 lg:rounded-r-2xl lg:px-3 lg:shadow-2xl ${
          isSidebarOpen ? "" : "hidden"
        }`}
      >
        {/* Orchestrator Mode Indicator */}
        <Card hidden className="bg-green-900/30 p-3 border-green-500/30">
          <p className="text-xs text-green-400 font-bold uppercase tracking-wide text-center">
            {t("imagegen_orchestrator_mode")}
          </p>
        </Card>

        {/* Advanced Settings */}
        <Card className="bg-slate-800/60 p-4 border-slate-700/50">
          <Button
            variant="ghost"
            onClick={() => setIsAdvancedOpen(!isAdvancedOpen)}
            className="h-auto w-full justify-between p-0 text-[10px] font-bold text-yellow-500 uppercase hover:bg-transparent"
          >
            <span>{t("imagegen_advanced_settings")}</span>
            <ChevronDown
              className={`w-4 h-4 transition-transform ${isAdvancedOpen ? "rotate-180" : ""}`}
            />
          </Button>

          {isAdvancedOpen && (
            <div className="mt-4 space-y-4">
              {/* Style prompt textarea */}
              <div>
                <label className="text-[10px] font-bold text-yellow-500 uppercase block mb-1">
                  {t("imagegen_style_prompt")}
                </label>
                {settings.stylePromptSourceKo && (
                  <div className="mb-1">
                    <TranslationBadge
                      sourceKo={settings.stylePromptSourceKo}
                      onKeepKorean={() => {
                        const koreanValue = settings.stylePromptSourceKo!;
                        setSettings((prev) => ({ ...prev, stylePrompt: koreanValue, stylePromptSourceKo: undefined }));
                        if (currentProjectId) {
                          saveImageGenMeta(currentProjectId, koreanValue, settings.aspectRatio, undefined, undefined, undefined, undefined, null)
                            .catch((err) => console.error("Error persisting kept Korean style prompt:", err));
                        }
                      }}
                    />
                  </div>
                )}
                <Textarea
                  value={settings.stylePrompt}
                  onChange={(e) => setSettings((prev) => ({ ...prev, stylePrompt: e.target.value }))}
                  onBlur={async () => {
                    if (!currentProjectId) return;
                    const result = await translateStylePromptOnSave(settings.stylePrompt, "image", currentProjectId);
                    if (!result.translated) return;
                    setSettings((prev) => ({ ...prev, stylePrompt: result.finalValue, stylePromptSourceKo: result.sourceKo ?? undefined }));
                    saveImageGenMeta(currentProjectId, result.finalValue, settings.aspectRatio, undefined, undefined, undefined, undefined, result.sourceKo)
                      .catch((err) => console.error("Error persisting translated style prompt:", err));
                  }}
                  placeholder={t("imagegen_style_prompt_placeholder")}
                  className="w-full h-20 bg-slate-900/80 border-slate-700 rounded-lg p-3 !text-sm text-slate-200 focus-visible:border-cyan-500 resize-none"
                />
              </div>

              {/* Aspect Ratio */}
              <div>
                <label className="text-[10px] font-bold text-yellow-500 uppercase block mb-2">
                  {t("imagegen_aspect_ratio")}
                </label>
                <div className="grid grid-cols-3 gap-2">
                  {aspectRatios.map((r) => (
                    <Button
                      key={r.value}
                      variant="outline"
                      onClick={() => setSettings((prev) => ({ ...prev, aspectRatio: r.value as ImageGenAspectRatio }))}
                      className={`h-auto py-2 text-[10px] font-bold rounded-lg ${
                        settings.aspectRatio === r.value
                          ? "bg-yellow-500 text-slate-900 border-yellow-500 hover:bg-yellow-500"
                          : "bg-slate-900 text-slate-400 border-slate-700 hover:border-slate-600 hover:bg-slate-900"
                      }`}
                    >
                      {t(r.labelKey)}
                    </Button>
                  ))}
                </div>
              </div>

              {/* CSV Import Panel */}
              <Card className="bg-slate-900/40 p-3 border-emerald-500/30">
                <Button
                  variant="ghost"
                  onClick={() => setIsCsvPanelOpen(!isCsvPanelOpen)}
                  className="h-auto w-full justify-between p-0 text-[10px] font-bold text-emerald-400 uppercase hover:bg-transparent"
                >
                  <span>{t("imagegen_csv_import")}</span>
                  <ChevronDown
                    className={`w-4 h-4 transition-transform ${isCsvPanelOpen ? "rotate-180" : ""}`}
                  />
                </Button>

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
                          {t("imagegen_csv_start_cell")}
                        </label>
                        <Input
                          type="text"
                          value={csvPromptStart}
                          onChange={(e) => setCsvPromptStart(e.target.value)}
                          placeholder="H2"
                          className="w-full h-auto p-2 bg-slate-900/80 border-slate-700 rounded !text-[10px] text-slate-300 focus-visible:border-emerald-500"
                        />
                      </div>
                      <div>
                        <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                          {t("imagegen_csv_end_cell")}
                        </label>
                        <Input
                          type="text"
                          value={csvPromptEnd}
                          onChange={(e) => setCsvPromptEnd(e.target.value)}
                          placeholder="H50"
                          className="w-full h-auto p-2 bg-slate-900/80 border-slate-700 rounded !text-[10px] text-slate-300 focus-visible:border-emerald-500"
                        />
                      </div>
                      <div>
                        <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                          {t("imagegen_csv_end_frame_col")}
                        </label>
                        <Input
                          type="text"
                          value={csvEndFrameCol}
                          onChange={(e) => setCsvEndFrameCol(e.target.value)}
                          placeholder="I"
                          className="w-full h-auto p-2 bg-slate-900/80 border-slate-700 rounded !text-[10px] text-slate-300 focus-visible:border-emerald-500"
                        />
                      </div>
                      <div>
                        <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">
                          {t("imagegen_csv_bg_id_col")}
                        </label>
                        <Input
                          type="text"
                          value={csvBgIdCol}
                          onChange={(e) => setCsvBgIdCol(e.target.value)}
                          placeholder="E"
                          className="w-full h-auto p-2 bg-slate-900/80 border-slate-700 rounded !text-[10px] text-slate-300 focus-visible:border-emerald-500"
                        />
                      </div>
                    </div>

                    <Button
                      onClick={handleLoadCsvStoryboard}
                      disabled={!parsedCsvData}
                      className="h-auto w-full py-2 bg-emerald-600 hover:bg-emerald-500 text-[10px] font-bold rounded-lg disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      {t("imagegen_csv_load_storyboard")}
                    </Button>

                    <p className="text-[9px] text-slate-500 italic">
                      {t("imagegen_csv_help")}
                    </p>
                  </div>
                )}
              </Card>
            </div>
          )}
        </Card>

        {/* Character & Prop Assets */}
        <Card className="bg-slate-800/60 p-4 border-yellow-500/30">
          <div className="flex justify-between items-center mb-3">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setIsCharacterAssetsOpen((prev) => !prev)}
              className="h-auto p-0 flex items-center gap-1.5 hover:bg-transparent"
            >
              <ChevronDown
                className={`w-3.5 h-3.5 text-yellow-500 transition-transform ${isCharacterAssetsOpen ? "rotate-180" : ""}`}
              />
              <h3 className="text-[10px] font-black text-yellow-500 uppercase">
                {t("imagegen_characters_props")} ({visibleCharacterAssets.length + localCharacterAssets.length})
              </h3>
              {assetLoadFailed.characters && (
                <span
                  className="text-[9px] font-black text-rose-300 bg-rose-900/40 border border-rose-500/50 px-2 py-0.5 rounded-full"
                  title={t("imagegen_characters_load_failed")}
                >
                  {t("imagegen_incomplete")}
                </span>
              )}
            </Button>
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
          {isCharacterAssetsOpen && (visibleCharacterAssets.length === 0 && localCharacterAssets.length === 0 ? (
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
                    title={shortDisplayName(char.name)}
                  >
                    <div className="aspect-square bg-black/40 relative">
                      {hasImage ? (
                        <img
                          src={replaced && replacementAsset ? replacementSrc : char.imageUrl || ""}
                          alt={shortDisplayName(char.name)}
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
                          {shortDisplayName(char.name)}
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
                    title={shortDisplayName(asset.name)}
                  >
                    <div className="aspect-square bg-black/40 relative">
                      <img
                        src={imgSrc}
                        alt={shortDisplayName(asset.name)}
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
                          {shortDisplayName(asset.name)}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          ))}
        </Card>

        {/* Background Assets */}
        <Card className="bg-slate-800/60 p-4 border-cyan-500/30">
          <div className="flex justify-between items-center mb-3">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setIsBackgroundAssetsOpen((prev) => !prev)}
              className="h-auto p-0 flex items-center gap-1.5 hover:bg-transparent"
            >
              <ChevronDown
                className={`w-3.5 h-3.5 text-cyan-400 transition-transform ${isBackgroundAssetsOpen ? "rotate-180" : ""}`}
              />
              <h3 className="text-[10px] font-black text-cyan-400 uppercase">
                {t("imagegen_backgrounds")} ({filteredBackgroundAssets.reduce((acc, bg) => acc + (bg.angles || []).filter((a) => !isAssetRemoved(a.angle)).length, 0) + localBackgroundAssets.length})
              </h3>
              {assetLoadFailed.backgrounds && (
                <span
                  className="text-[9px] font-black text-rose-300 bg-rose-900/40 border border-rose-500/50 px-2 py-0.5 rounded-full"
                  title={t("imagegen_backgrounds_load_failed")}
                >
                  {t("imagegen_incomplete")}
                </span>
              )}
            </Button>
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
          {isBackgroundAssetsOpen && (filteredBackgroundAssets.length === 0 && localBackgroundAssets.length === 0 ? (
            <p className="text-[10px] text-slate-500 italic text-center py-2">
              {t("imagegen_no_backgrounds")}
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
                    ? `${getBackgroundSlotNumber(bg, bgSortedIndex)}-${standardAngleIndex + 1}`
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
                              onClick={() => handleRemoveOriginalAsset(angleId, `${bg.name} - ${slotLabel}`, "background")}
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
                                onChange={(e) => handleReplaceAsset(e, angleId, `${bg.name} - ${slotLabel}`, "background")}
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
                    title={shortDisplayName(asset.name)}
                  >
                    <div className="aspect-video bg-black/40 relative">
                      <img
                        src={imgSrc}
                        alt={shortDisplayName(asset.name)}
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
          ))}
        </Card>

        {/* Detected Characters / IDs */}
        {detectedIds.length > 0 && (
          <Card className="bg-slate-800/60 p-4 border-slate-600/30">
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
              {t("imagegen_detected_ids_note")}
            </p>
          </Card>
        )}

        {/* Batch Controls */}
        <Card className="bg-slate-800/60 p-4 border-cyan-500/30 space-y-3">
          <label className="text-[10px] font-bold text-cyan-400 uppercase block">
            {t("imagegen_batch_range")}
          </label>
          <Input
            type="text"
            value={batchRange}
            onChange={(e) => setBatchRange(e.target.value)}
            placeholder={t("imagegen_batch_range_placeholder")}
            className="w-full h-auto p-2 bg-slate-900/80 border-slate-700 rounded-lg !text-[11px] text-cyan-100 placeholder-slate-500 focus-visible:border-cyan-500"
          />
          <Button
            onClick={isBatchRunning ? handleStopBatch : handleBatchGenerate}
            className={`h-auto w-full py-3 font-black rounded-xl shadow-lg ${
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
          </Button>
        </Card>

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
        <Button
          onClick={handleSaveSettings}
          className="h-auto w-full py-2 bg-green-700 hover:bg-green-600 text-[10px] font-bold rounded-lg"
        >
          {t("imagegen_save_all")}
        </Button>

        {/* Error Display */}
        {error && (
          <div className="text-rose-400 text-[10px] text-center font-bold p-2 bg-rose-950/30 rounded-lg border border-rose-500/20">
            {error}
          </div>
        )}
      </div>

      <div className="flex-1 min-w-0 flex flex-col gap-4 lg:pl-8">


        {/* Right Side - Storyboard */}
        <div className="bg-slate-900/40 rounded-2xl border border-slate-700/50 shadow-inner h-[calc(100vh-18rem)] min-h-[480px] flex flex-col">
        {/* Sticky Header */}
        <div className="flex-shrink-0 bg-slate-900/95 backdrop-blur-md border-b border-slate-700/50 p-4">
          {/* Part selector - visible when at least one storyboard part exists */}
          {allPartIndices.length >= 1 && (
            <div className="flex items-center gap-2 mb-3">
              <span className="text-xs text-gray-400 dark:text-gray-500">{t("imagegen_part")}:</span>
              {allPartIndices.map((partIdx) => (
                <Button
                  key={partIdx}
                  variant="ghost"
                  onClick={() => setSelectedPartIndex(partIdx)}
                  className={`h-auto px-3 py-1.5 rounded-md text-sm font-medium ${
                    selectedPartIndex === partIdx
                      ? "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
                      : "text-gray-400 hover:text-[#E8E8E8] hover:bg-transparent"
                  }`}
                >
                  {partIdx + 1}
                </Button>
              ))}
            </div>
          )}
          {/* Header follows the STEP5 mockup: title, 썸네일 생성, 다운로드, delete */}
          <MissingSheetsNotice
            ready={hasLoaded && !isLoadingData}
            prompts={frames.map((f) => f.prompt)}
            assets={[...characterAssets, ...localAssets.filter((a) => a.category === "character" && !a.isRemoved)]}
          />
          <div className="flex justify-between items-center">
            <h2 className="text-xl font-black text-white-400 tracking-widest">
              {t("imagegen_storyboard")}
            </h2>
            <div className="flex items-center gap-2">
              {currentProjectId && thumbnailClips.length > 0 && (
                <Button
                  onClick={() => setIsThumbnailDialogOpen(true)}
                  className="h-auto px-4 py-1.5 rounded-lg bg-[#619CD1] hover:bg-[#4A84BA] text-[11px] font-bold"
                >
                  <ImageIcon className="w-3.5 h-3.5" />
                  {t("imagegen_create_thumbnail")}
                </Button>
              )}
              <Button
                onClick={handleDownloadAll}
                disabled={isDownloadingAll}
                className="h-auto px-3 py-1.5 text-[11px] bg-slate-700 hover:bg-slate-600 rounded-lg font-bold disabled:opacity-60 disabled:cursor-not-allowed"
              >
                {isDownloadingAll && <Loader2 className="w-3 h-3 animate-spin" />}
                {isDownloadingAll
                  ? t("imagegen_downloading")
                  : t("imagegen_download_all")}
              </Button>
              <Button
                size="icon"
                onClick={() => {
                  setFrames([]);
                  setStageResult(7, null);
                }}
                className="h-9 w-9 bg-red-600 hover:bg-red-700"
                title={t("imagegen_clear_all_frames")}
              >
                <Trash2 className="w-4 h-4" />
              </Button>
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
                  {t("imagegen_no_frames_hint_orch")}
                </p>
              </div>
              <Button
                onClick={handleApplyFromStoryboard}
                disabled={getScenesForPart(selectedPartIndex).length === 0}
                className="h-auto mt-6 px-8 py-3 bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-gray-400 disabled:cursor-not-allowed rounded-lg"
              >
                <Sparkles className="w-5 h-5" />
                {t("imagegen_apply_from_storyboard")}
              </Button>
              {getScenesForPart(selectedPartIndex).length === 0 && (
                <p className="text-xs text-gray-400 mt-2">
                  {t("imagegen_apply_disabled_hint_orch")}
                </p>
              )}
            </div>
          ) : (
            groupedFrames.map(([groupId, groupFrames], shotIdx) => (
              <div
                key={groupId}
                className={`p-5 rounded-2xl border-l-4 ${getShotColor(shotIdx)} shadow-xl relative`}
              >
                {/* Scene header: 장면 N plus the scene's hookType (Figma 171:3339) */}
                <div className="absolute -top-3 left-6 flex items-center gap-2">
                  <div className="px-3 py-1 bg-slate-800 text-slate-300 text-[10px] font-black rounded-full border border-slate-700 shadow-xl tracking-widest">
                    {t("imagegen_scene")} {Number(groupId) + 1}
                  </div>
                  {(() => {
                    const partIndex = groupFrames[0]?.partIndex ?? 0;
                    const hookType =
                      adaptedScenesByPart[partIndex]?.[Number(groupId)]?.hookType;
                    return hookType ? <HookTypeBadge hookType={hookType} /> : null;
                  })()}
                </div>

                {/* Frames Grid */}
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4 mt-3">
                  {groupFrames.map((frame) => (
                    <FrameCard
                      key={frame.id}
                      frame={frame}
                      onPromptChange={handlePromptChange}
                      onBgChange={handleBgChange}
                      onRefChange={handleRefChange}
                      onGenerate={generateFrame}
                      onUpload={uploadFrameImage}
                      onEdit={() => {}}
                      onInpaint={handleOpenInpaint}
                      onUseInpaint={handleUseInpaint}
                      onDownload={handleDownload}
                      onOpenModal={setSelectedImageUrl}
                      isBatchRunning={isBatchRunning}
                      isInpainting={inpaintingFrameIds.has(frame.id)}
                      globalIdx={frames.indexOf(frame)}
                      characterAssets={characterAssets}
                      readTranslation={readTranslation}
                      onPromptSourceKoChange={handlePromptSourceKoChange}
                      projectId={currentProjectId ?? undefined}
                      missingSheets={missingSheetsForFrame({
                        prompt: frame.prompt,
                        clip: findAdaptedClip(adaptedScenesByPart, frame),
                        characterAssets,
                        localAssets,
                      })}
                    />
                  ))}
                </div>
              </div>
            ))
          )}

          </div>
        </div>

      </div>

      {/* Thumbnail Creator Dialog */}
      {currentProjectId && (
        <Dialog
          open={isThumbnailDialogOpen}
          onOpenChange={(open) => { if (!open) setIsThumbnailDialogOpen(false); }}
        >
          <DialogContent
            showCloseButton
            closeOnOutsideClick
            className="max-w-2xl w-full max-h-[90vh] overflow-y-auto p-0 gap-0 border-none bg-transparent shadow-none"
          >
            <DialogTitle className="sr-only">{t("imagegen_thumbnail_creator")}</DialogTitle>
            <ThumbnailCreator
              projectId={currentProjectId}
              apiKey={customApiKey || undefined}
              aspectRatio={settings.aspectRatio === "1:1" ? undefined : settings.aspectRatio}
              clips={thumbnailClips}
            />
          </DialogContent>
        </Dialog>
      )}

      {/* Image Modal */}
      {selectedImageUrl && (
        <ImageModal
          isOpen={!!selectedImageUrl}
          imageUrl={selectedImageUrl}
          onClose={() => setSelectedImageUrl(null)}
        />
      )}

      {inpaintFrameId && (() => {
        const f = framesRef.current.find((fr) => fr.id === inpaintFrameId);
        return f?.imageUrl ? (
          <InpaintModal
            imageUrl={f.imageUrl}
            onClose={() => { setInpaintFrameId(null); setInpaintError(null); }}
            onSubmit={handleInpaintSubmit}
            isLoading={inpaintIsLoading}
            externalError={inpaintError ?? undefined}
          />
        ) : null;
      })()}
    </div>
  );
}
