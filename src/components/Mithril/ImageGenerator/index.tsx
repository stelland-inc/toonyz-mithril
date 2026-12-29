"use client";

import { isAdultProject } from "../config/projectTypes";
import { withAdultHeader } from "@/lib/ai/adultRequest";
import { PageLoading } from "../shared/PageLoading";
import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { v4 as uuidv4 } from "uuid";
import { Loader2, Image as ImageIcon, Trash2, Sparkles, ArrowLeft, Download, RefreshCw, Wand2, Send, FileText } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import { useToast } from "@/hooks/use-toast";
import { useProject } from "@/contexts/ProjectContext";
import type { Scene, Continuity } from "../StoryboardGenerator/types";
import type { PropDesignerResultMetadata } from "../PropDesigner/types";
import type { BgSheetResultMetadata } from "../BgSheetGenerator/types";
import {
  appendCharacterPromptContext,
  assembleReferencedCharacterPrompts,
  collectReferencedCharacterImageUrls,
  collectSuccessfulCharacterFrameRefs,
  findReferencedMasterCharacters,
  getEpisodeOverrides,
  getMasterCharacters,
  recordSuccessfulCharacterReference,
  resolvePredecessorTerminalFrame,
  resolvePredecessorFinalClip,
  clearPredecessorTerminalFrameCache,
  type EpisodeOverrideDocument,
  type MasterCharacterDocument,
} from "../services/firestore";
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
  deleteImageGenFramesByPart,
} from "../services/firestore/imageGen";
import { getScenes, getClips } from "../services/firestore/storyboard";
import { updateProject } from "../services/firestore/projects";
import {
  uploadImageGenFrameImage,
  uploadImageGenRemixImage,
  deleteImageGenFrameImage,
  deleteImageGenRemixImage,
  uploadImageGenReplacementAsset,
  deleteImageGenReplacementAsset,
} from "../services/s3/images";
import FrameCard from "./FrameCard";
import { usePromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import ImageModal from "./ImageModal";
import { fileToBase64, sanitizeFilename } from "@/utils/fileHelper";
import { useCostTracker } from "../CostContext";
import { compressImage } from "../StoryboardGenerator/utils/imageUtils";
import { resolveStyle, getStyleEntry, ALL_STYLE_IDS } from "@/lib/ai/directing-style";
import { getProjectStylePrompt, pickStageStyle } from "../Studio/styleConfig";
import { StyleWarningBadge } from "../shared/StyleWarningBadge";
import BackgroundSlotSelect from "../shared/BackgroundSlotSelect";
import { StoryboardPopup } from "../StoryAdaptation/StoryboardPopup";
import { anglesWithMasterFallback, getBackgroundSlotNumber, parseBackgroundSlot, pickBackgroundReference, resolveBackgroundForFrame } from "../shared/backgroundResolution";
import { useGlossaryStaleness } from "../hooks/useGlossaryStaleness";
import { GlossaryStaleBadge } from "../shared/GlossaryStaleBadge";
import { shortDisplayName } from "../shared/displayName";
import { StoryboardViewerPopup } from "../StoryAdaptation/StoryboardViewerPopup";
import { matchSheetsForPrompt } from "../shared/sheetMatching";
import { downloadFramesZip } from "../shared/frameZip";
import { interpolate } from "@/lib/i18n";
import { withCharacterStageSheets } from "../shared/characterSheetAssets";
import MissingSheetsNotice from "../shared/MissingSheetsNotice";
import { referenceLabel, labelReferenceUrls } from "../shared/referenceLabels";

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

function aspectRatioToFormat(ar: string): "landscape" | "portrait" | "square" {
  if (ar === "9:16") return "portrait";
  if (ar === "1:1") return "square";
  return "landscape";
}

const DEFAULT_IMAGEGEN_STYLE_PROMPT = "2D Anime, High Quality, Cinematic Lighting";

export default function ImageGenerator() {
  const {
    currentStage,
    currentProjectId,
    getStageResult,
    setStageResult,
    customApiKey,
    isLoading: isContextLoading,
    propDesignerGenerator,
    characterSheetGenerator,
    storyAdaptation,
    getScenesForPart,
    getGeneratedPartIndices,
    getStoryPartIndices,
    storyboardGenerator,
  } = useMithril();
const { t } = useLanguage();
  const { currentProject } = useProject();
  const isAdult = isAdultProject(currentProject);
  const { toast } = useToast();
  const { trackImageGeneration } = useCostTracker();
  // #804: one reading-layer instance for the whole frames grid, so the
  // IntersectionObserver and the request batching are shared across cards.
  const readTranslation = usePromptReadingTranslation(currentProjectId);

  const { isBackgroundStale } = useGlossaryStaleness(currentProjectId);

  // Local state
  const [frames, setFrames] = useState<ImageGenFrame[]>([]);
  const [settings, setSettings] = useState<ImageGenSettings>({
    stylePrompt: pickStageStyle("", getProjectStylePrompt(currentProject), DEFAULT_IMAGEGEN_STYLE_PROMPT),
    aspectRatio: "16:9",
    styleId: undefined,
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
  const [selectedImageUrl, setSelectedImageUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedPartIndex, setSelectedPartIndex] = useState<number>(0);
  // Latest selected part for save callbacks (fallback when a frame carries no partIndex)
  const selectedPartIndexRef = useRef(selectedPartIndex);
  selectedPartIndexRef.current = selectedPartIndex;
  const [scriptPopupOpen, setScriptPopupOpen] = useState(false);
  const [storyboardViewerOpen, setStoryboardViewerOpen] = useState(false);
  const scriptPartIndex = selectedPartIndex;
  const partScriptScenes = storyAdaptation.parts[scriptPartIndex]?.adaptedScenes ?? [];
  const hasPartScript = partScriptScenes.length > 0;

  // Focused single-cut editor (image left, chat-style remix panel right)
  const [detailFrameId, setDetailFrameId] = useState<string | null>(null);

  // Local uploaded assets state
  const [localAssets, setLocalAssets] = useState<LocalAssetRef[]>([]);

  // Derived: directing-style validation warnings (non-blocking, advisory only)
  const styleWarnings = useMemo(() => {
    // project.styleId may hold a visual-style pack id, which the directing registry does not know.
    if (!settings.styleId || !getStyleEntry(settings.styleId)) return [];
    const projectFormat = aspectRatioToFormat(settings.aspectRatio);
    return resolveStyle(settings.styleId, { projectFormat }).warnings;
  }, [settings.styleId, settings.aspectRatio]);

  // Refs for stable references in async operations
  const framesRef = useRef<ImageGenFrame[]>([]);
  const isBatchRunningRef = useRef(false);
  const isMountedRef = useRef(true);
  const isLoadingDataRef = useRef(false);

  // Keep refs in sync
  useEffect(() => {
    framesRef.current = frames;
  }, [frames]);

  useEffect(() => {
    isBatchRunningRef.current = isBatchRunning;
  }, [isBatchRunning]);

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

  // Cleanup on unmount
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      isBatchRunningRef.current = false;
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

  // Load character and background assets from previous stages
  const loadAssets = useCallback(() => {
    // Load characters AND objects from PropDesigner (Stage 5)
    const propResult = propDesignerGenerator.result;
    if (propResult?.props) {
      // Only include props that have a generated design sheet (not raw reference images)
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
    } else {
      setCharacterAssets(withCharacterStageSheets([], characterSheetGenerator.result?.characters));
    }

    // Load backgrounds from Stage 6
    const bgResult = getStageResult(6) as BgSheetResultMetadata | null;
    if (bgResult?.backgrounds) {
      setBackgroundAssets(
        bgResult.backgrounds.map((bg) => ({
          id: bg.id,
          name: bg.name,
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
    } else {
      setBackgroundAssets([]);
    }
  }, [propDesignerGenerator.result, characterSheetGenerator.result, getStageResult]);

  // Reload assets whenever PropDesigner or Stage 6 data changes
  useEffect(() => {
    if (currentStage === 7) {
      loadAssets();
    }
  }, [currentStage, loadAssets]);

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
            clipUid: clip.clipUid,
            partIndex: partIndex ?? 0,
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
          // No project - just load from storyboard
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
            // Saved user value wins; empty / old default falls back to the project style pack.
            stylePrompt: getProjectStylePrompt(currentProject)
              ? pickStageStyle(savedMeta.stylePrompt, getProjectStylePrompt(currentProject), DEFAULT_IMAGEGEN_STYLE_PROMPT)
              : savedMeta.stylePrompt || "",
            aspectRatio: savedMeta.aspectRatio || "16:9",
            styleId: savedMeta.styleId,
          });
          // Load local assets metadata (lazy loading - base64 loaded on-demand during generation)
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
        } else {
          const projectStyle = getProjectStylePrompt(currentProject);
          if (projectStyle) {
            setSettings((prev) => ({
              ...prev,
              stylePrompt: pickStageStyle(prev.stylePrompt, projectStyle, DEFAULT_IMAGEGEN_STYLE_PROMPT),
            }));
          }
        }

        if (savedFrames.length > 0) {
          // Use saved frames - merge with storyboard data for any missing fields.
          // Load storyboard frames for ALL parts so multi-part projects reload correctly.
          const partsToLoad = getGeneratedPartIndices();
          const allStoryboardFrames: ImageGenFrame[] = partsToLoad.length > 0
            ? partsToLoad.flatMap((partIdx) => loadFramesFromStoryboard(partIdx))
            : loadFramesFromStoryboard(); // fallback: active part only

          let mergedFrames: ImageGenFrame[] = [];

          if (allStoryboardFrames.length > 0) {
            // Key by "partIndex_frameLabel" so labels don't collide across parts
            const savedFrameMap = new Map<string, typeof savedFrames[0]>();
            savedFrames.forEach((f) => {
              savedFrameMap.set(`${f.partIndex ?? 0}_${f.frameLabel}`, f);
            });

            // Merge saved frame data with storyboard frames
            // IMPORTANT: Use saved frame's imageRef directly (even if empty) - don't fall back to storyboard
            // This ensures that when user clicks "Apply From Storyboard" to clear images, they stay cleared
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
                  imageUrl: savedFrame.imageRef || null, // Don't fall back to sbFrame.imageUrl
                  imageUpdatedAt: savedFrame.imageUpdatedAt || (savedFrame.imageRef ? Date.now() : undefined), // For cache busting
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
            // to get the full frame structure including ungenerated placeholders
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
              // Build frames from Firestore storyboard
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
                      sceneIndex,
                      clipIndex,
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

              // Merge saved data onto the Firestore-built frames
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
                    inpaintedImageUrl: savedFrame.inpaintImageRef || null,
                  };
                }
                return fbFrame;
              });

              // Also populate stageResult so other components can use it
              setStageResult(4, { scenes: scenesWithClips });
            } else {
              // No storyboard in Firestore either — use saved frames as-is
              mergedFrames = savedFrames.map((sf) => ({
                id: sf.id,
                sceneIndex: sf.sceneIndex,
                clipIndex: sf.clipIndex,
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
                imageUpdatedAt: sf.imageUpdatedAt || (sf.imageRef ? Date.now() : undefined),
                status: sf.status || ("pending" as const),
                isLoading: false,
                remixPrompt: sf.remixPrompt || "",
                remixImageUrl: sf.remixImageRef || null,
                remixImageBase64: null,
                hasDrawingEdits: !!sf.editedImageRef,
                editedImageUrl: sf.editedImageRef || null,
                inpaintedImageUrl: sf.inpaintImageRef || null,
              }));
            }
          }

          setFrames(mergedFrames);

          // Also set stage result so Stage 7 can access it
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
          // Initialize from storyboard
          const storyboardFrames = loadFramesFromStoryboard();
          setFrames(storyboardFrames);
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
  }, [currentStage, currentProjectId, isContextLoading, hasLoaded, loadAssets, loadFramesFromStoryboard, setStageResult, t]);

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

  // Background assets filtered to the selected part (when multi-part)
  const filteredBackgroundAssets = useMemo(
    () =>
      allPartIndices.length > 1
        ? backgroundAssets.filter((bg) => (bg.partIndex ?? 0) === selectedPartIndex)
        : backgroundAssets,
    [backgroundAssets, allPartIndices.length, selectedPartIndex]
  );

  const detailFrame = detailFrameId ? frames.find((f) => f.id === detailFrameId) ?? null : null;

  // Group frames by shotGroup for display
  const groupedFrames = useMemo(() => {
    const groups: Record<number, ImageGenFrame[]> = {};
    displayedFrames.forEach((frame) => {
      const group = frame.shotGroup || 0;
      if (!groups[group]) groups[group] = [];
      groups[group].push(frame);
    });
    return Object.entries(groups).sort((a, b) => Number(a[0]) - Number(b[0]));
  }, [displayedFrames]);

  // Generate image for a single frame
  const generateFrame = useCallback(
    async (frameId: string) => {
      const frame = frames.find((f) => f.id === frameId);
      if (!frame) return;

      setFrames((prev) =>
        prev.map((f) => (f.id === frameId ? { ...f, isLoading: true, error: undefined } : f))
      );

      try {
        // Delete old frame image from S3 before generating new one
        if (currentProjectId) {
          try {
            await deleteImageGenFrameImage(currentProjectId, frameId);
          } catch (error) {
            console.warn(`[ImageGen] Failed to delete old frame image (may not exist):`, error);
          }
        }

        // Build references
        const references: { backgrounds: any[]; characters: any[] } = {
          backgrounds: [],
          characters: [],
        };

        let bgIdForPrompt = "";

        // 1. Add background reference if specified
        if (frame.backgroundId) {
          // First check local uploaded backgrounds
          const localBg = localAssets.find(
            (a) => a.category === "background" && a.id === frame.backgroundId
          );
          if (localBg) {
            // Lazy load base64 if not already loaded
            let bgBase64 = localBg.base64;
            if (!bgBase64 && localBg.imageUrl) {
              try {
                const proxyUrl = `/api/image-proxy?url=${encodeURIComponent(localBg.imageUrl)}`;
                const response = await fetch(proxyUrl);
                if (response.ok) {
                  const data = await response.json();
                  bgBase64 = data.base64;
                  // Cache the loaded base64 in state for future use
                  setLocalAssets((prev) =>
                    prev.map((a) =>
                      a.id === localBg.id ? { ...a, base64: data.base64, mimeType: data.contentType || 'image/webp' } : a
                    )
                  );
                }
              } catch (err) {
                console.error(`[ImageGen] ✗ Failed to lazy load background ${localBg.id}:`, err);
              }
            }

            if (bgBase64) {
              // Compress local uploaded background before adding
              try {
                const compressed = await compressImage(bgBase64, localBg.mimeType, 768, 768, 0.7);
                references.backgrounds.push({
                  base64: compressed.base64,
                  mimeType: compressed.mimeType,
                  label: "Background: location reference",
                });
              } catch {
                // Fall back to original if compression fails
                references.backgrounds.push({
                  base64: bgBase64,
                  mimeType: localBg.mimeType,
                  label: "Background: location reference",
                });
              }
              bgIdForPrompt = localBg.id;
            }
          } else {
            // Check Stage 6 backgrounds
            // backgroundId is in "N-M" slot format (e.g. "1-3" = 1st bg sorted by name, 3rd angle)
            // which matches the slot labels shown in the asset panel.
            let matchedAngle: { angle: string; imageRef: string } | undefined;
            let matchedBgName = "";

            const slot = parseBackgroundSlot(frame.backgroundId);
            if (slot) {
              const matchedBg = resolveBackgroundForFrame(
                frame.backgroundId,
                backgroundAssets,
                frame.partIndex ?? 0
              )[0];
              const picked = pickBackgroundReference(matchedBg, slot.angleIndex);
              if (picked) {
                matchedAngle = { angle: matchedBg.angles[slot.angleIndex]?.angle ?? "master", imageRef: picked.imageRef };
                matchedBgName = matchedBg.name;
              }
            } else {
              // Fallback: backgroundId is a raw angle name (e.g. manually typed "Front View")
              for (const bg of backgroundAssets) {
                const angle = bg.angles.find((a) => a.angle === frame.backgroundId);
                if (angle?.imageRef) {
                  matchedAngle = angle;
                  matchedBgName = bg.name;
                  break;
                }
              }
            }

            if (matchedAngle?.imageRef) {
              // Fetch, compress, and add the background image
              try {
                const compressed = await compressImage(matchedAngle.imageRef, "image/webp", 768, 768, 0.7);
                references.backgrounds.push({
                  base64: compressed.base64,
                  mimeType: compressed.mimeType,
                  label: "Background: location reference",
                });
                bgIdForPrompt = matchedBgName || frame.backgroundId;
              } catch (err) {
                console.warn(`Failed to fetch/compress background image for ${frame.backgroundId}:`, err);
              }
            }
          }
        }

        // 2. Auto-detect characters in prompt and add their images
        const promptText = frame.prompt;

        // Track which character IDs have been matched to avoid duplicates
        const matchedCharacterIds = new Set<string>();
        // Sheets this prompt refers to: exact id/name, or the same character under another state tag.
        const sheetMatchIds = new Set(
          matchSheetsForPrompt(promptText, [...localAssets.filter((a) => a.category === "character"), ...characterAssets]).map((a) => a.id)
        );

        // Check local uploaded/replacement character assets FIRST (priority over Prop Designer)
        const localCharacters = localAssets.filter((a) => a.category === "character");
        
        for (const asset of localCharacters) {
          if (sheetMatchIds.has(asset.id)) {
            // Explicitly removed original asset: match it to block PropDesigner fallback.
            if (asset.isRemoved) {
              matchedCharacterIds.add(asset.id);
              continue;
            }
            
            // Lazy load base64 if not already loaded
            let assetBase64 = asset.base64;
            if (!assetBase64 && asset.imageUrl) {
              try {
                const proxyUrl = `/api/image-proxy?url=${encodeURIComponent(asset.imageUrl)}`;
                const response = await fetch(proxyUrl);
                if (response.ok) {
                  const data = await response.json();
                  assetBase64 = data.base64;
                  // Cache the loaded base64 in state for future use
                  setLocalAssets((prev) =>
                    prev.map((a) =>
                      a.id === asset.id ? { ...a, base64: data.base64, mimeType: data.contentType || 'image/webp' } : a
                    )
                  );
                }
              } catch (err) {
                console.error(`[ImageGen] ✗ Failed to lazy load asset ${asset.id}:`, err);
              }
            }
            
            // Validate base64 data exists
            if (!assetBase64 || assetBase64.length < 100) {
              console.error(`[ImageGen] ⚠ Replacement asset "${asset.id}" has invalid/empty base64 data! Skipping.`);
              continue;
            }
            
            // Compress local character image before adding
            try {
              const compressed = await compressImage(assetBase64, asset.mimeType, 768, 768, 0.7);
              references.characters.push({
                base64: compressed.base64,
                mimeType: compressed.mimeType,
                label: "Character reference",
              });
            } catch (err) {
              console.warn(`[ImageGen] Compression failed for ${asset.id}, using original:`, err);
              // Fall back to original if compression fails
              references.characters.push({
                base64: assetBase64,
                mimeType: asset.mimeType,
                label: "Character reference",
              });
            }
            // Mark this ID as matched so Prop Designer won't add it again
            matchedCharacterIds.add(asset.id);
          } else {
          }
        }

        // Check Prop Designer character & object assets (skip if already matched from local assets)
        
        for (const char of characterAssets) {
          // Skip if this character was already matched from local assets (replacement)
          if (matchedCharacterIds.has(char.id)) {
            continue;
          }

          if (sheetMatchIds.has(char.id)) {
            // Character found in prompt, fetch and compress their image
            if (char.imageUrl) {
              try {
                const compressed = await compressImage(char.imageUrl, "image/webp", 768, 768, 0.7);
                references.characters.push({
                  base64: compressed.base64,
                  mimeType: compressed.mimeType,
                  label: referenceLabel(char.id, char.name),
                });
              } catch (err) {
                console.warn(`Failed to fetch/compress character image for ${char.id}:`, err);
              }
            }
          }
        }

        const masterReferenceUrls = Array.from(new Set([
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
          }),
        ]));

        for (const referenceUrl of masterReferenceUrls) {
          try {
            const compressed = await compressImage(referenceUrl, "image/webp", 768, 768, 0.7);
            references.characters.push({
              base64: compressed.base64,
              mimeType: compressed.mimeType,
              label: "Character: canonical reference sheet",
            });
          } catch (err) {
            console.warn(`Failed to fetch/compress master character reference image ${referenceUrl}:`, err);
          }
        }

        // Cross-episode continuity anchor (#559/#562): opening frame of a 'continues'
        // episode gets the predecessor's terminal frame injected as a reference image.
        // A 'recap' episode falls back to the same behavior when the predecessor has
        // no final clip to insert verbatim (VideoGenerator, #562).
        let continuityHint = "";
        if (
          (currentProject?.continuity === "continues" || currentProject?.continuity === "recap") &&
          (frame.partIndex ?? 0) === 0 &&
          frame.sceneIndex === 0 &&
          frame.clipIndex === 0
        ) {
          try {
            let shouldInjectAnchor = currentProject.continuity === "continues";
            if (currentProject.continuity === "recap") {
              const finalClip = await resolvePredecessorFinalClip(currentProject);
              shouldInjectAnchor = !finalClip?.videoRef;
            }
            if (shouldInjectAnchor) {
              const anchorUrl = await resolvePredecessorTerminalFrame(currentProject);
              if (anchorUrl) {
                const compressed = await compressImage(anchorUrl, "image/webp", 768, 768, 0.7);
                references.characters.push({
                  base64: compressed.base64,
                  mimeType: compressed.mimeType,
                  label: "Final shot of the previous episode",
                });
                continuityHint = "CONTINUITY: opening continues directly from the previous episode's final shot; match lighting, palette, and character appearance.\n";
              }
            }
          } catch (err) {
            console.warn("Failed to fetch/compress episode continuity anchor:", err);
          }
        }

        // 3. Add reference frame if specified
        if (frame.refFrame) {
          const refFrame = framesRef.current.find((f) => f.frameLabel === frame.refFrame.trim());
          if (refFrame?.imageUrl) {
            try {
              // Compress reference frame image
              if (refFrame.imageUrl.startsWith("data:")) {
                const base64 = refFrame.imageUrl.split(",")[1];
                const compressed = await compressImage(base64, "image/png", 768, 768, 0.7);
                references.characters.push({
                  base64: compressed.base64,
                  mimeType: compressed.mimeType,
                  label: "Previous frame referenced for this shot",
                });
              } else {
                const compressed = await compressImage(refFrame.imageUrl, "image/webp", 768, 768, 0.7);
                references.characters.push({
                  base64: compressed.base64,
                  mimeType: compressed.mimeType,
                  label: "Previous frame referenced for this shot",
                });
              }
            } catch (err) {
              console.warn(`Failed to fetch/compress reference frame image for ${frame.refFrame}:`, err);
            }
          }
        }

        // Build full prompt (matching reference app format)
        // Resolve per-scene styleId override (falls back to project-level settings.stylePrompt)
        let effectiveStylePrompt = settings.stylePrompt;
        const sceneStyleId = storyboardGenerator.scenes[frame.sceneIndex]?.styleId;
        if (sceneStyleId) {
          const projectFormat = aspectRatioToFormat(settings.aspectRatio);
          const resolved = resolveStyle(sceneStyleId, { projectFormat });
          effectiveStylePrompt = resolved.stylePrompt;
        }
        let fullPrompt = "";
        if (continuityHint) {
          fullPrompt += continuityHint;
        }
        if (effectiveStylePrompt) {
          fullPrompt += `STYLE: ${effectiveStylePrompt.trim()}\n`;
        }
        fullPrompt += `SCENE: ${buildCharacterMergedPrompt(frame).trim()}`;
        if (bgIdForPrompt) {
          fullPrompt += `\nBG: ${bgIdForPrompt}`;
        }
        fullPrompt = fullPrompt.trim();


        // Call API
        const response = await fetch("/api/nano_banana", {
          method: "POST",
          headers: withAdultHeader({ "Content-Type": "application/json" }, isAdult),
          body: JSON.stringify({
            prompt: fullPrompt,
            references: references.backgrounds.length > 0 || references.characters.length > 0 ? references : undefined,
            aspectRatio: settings.aspectRatio,
            customApiKey,
          }),
        });

        // Handle non-JSON responses (e.g., Vercel body size limit errors)
        const responseText = await response.text();
        let data: { imageBase64?: string; error?: string };
        try {
          data = JSON.parse(responseText);
        } catch {
          // Response is not JSON - likely a Vercel error like "Request Entity Too Large"
          console.error("[ImageGen] Non-JSON response:", responseText.substring(0, 100));
          throw new Error(responseText || `HTTP ${response.status}`);
        }


        if (!response.ok) {
          throw new Error(data.error || "Failed to generate image");
        }

        if (!data.imageBase64) {
          throw new Error("No image data received from API");
        }

        // Upload to S3
        const imageBase64 = data.imageBase64;
        let imageUrl = `data:image/png;base64,${imageBase64}`;
        
        let savedToFirestore = false;
        if (currentProjectId) {
          try {
            imageUrl = await uploadImageGenFrameImage(currentProjectId, frameId, imageBase64);
            
            // Save full frame data to Firestore
            const imageUpdatedAt = Date.now();
            await saveImageGenFrame(currentProjectId, frameId, {
              sceneIndex: frame.sceneIndex,
              clipIndex: frame.clipIndex,
              partIndex: frame.partIndex ?? selectedPartIndexRef.current,
              ...(frame.clipUid !== undefined && { clipUid: frame.clipUid }),
              frameLabel: frame.frameLabel,
              frameNumber: frame.frameNumber,
              shotGroup: frame.shotGroup,
              prompt: frame.prompt,
              backgroundId: frame.backgroundId,
              refFrame: frame.refFrame,
              attentionLabel: frame.attentionLabel,
              imageRef: imageUrl,
              imageUpdatedAt,
              status: "completed",
              remixPrompt: frame.remixPrompt || "",
              remixImageRef: frame.remixImageUrl || null,
              editedImageRef: frame.editedImageUrl || null,
            });
            savedToFirestore = true;

            // CR-6: best-effort reference accumulation — never blocks or fails the frame save.
            const seriesId = currentProject?.seriesId;
            if (seriesId) {
              for (const master of findReferencedMasterCharacters(frame.prompt, masterCharacters)) {
                recordSuccessfulCharacterReference(seriesId, master.id, {
                  episodeLabel: currentProjectId,
                  batch: frame.frameLabel,
                  prompt: frame.prompt,
                  referenceImagePath: imageUrl,
                }).catch((err) => {
                  console.warn(`[ImageGen] Failed to accumulate reference for ${master.id}:`, err);
                });
              }
            }
          } catch (uploadErr) {
            console.error("[ImageGen] Error uploading to S3 or saving to Firestore:", uploadErr);
            // Keep the base64 URL as fallback but warn user
            toast({
              title: t("imagegen_toast_save_warning"),
              description: t("imagegen_toast_save_warning_desc"),
              variant: "destructive",
            });
          }
        }

        // Track image generation cost
        trackImageGeneration(1);

        setFrames((prev) => {
          const updatedFrames = prev.map((f) =>
            f.id === frameId
              ? { ...f, imageUrl, imageBase64, imageUpdatedAt: Date.now(), isLoading: false, status: "completed" as const }
              : f
          );

          // Auto-save to stage result so Stage 7 can access it
          setStageResult(7, {
            settings,
            frames: updatedFrames.map((f) => ({
              id: f.id,
              sceneIndex: f.sceneIndex,
              clipIndex: f.clipIndex,
              frameLabel: f.frameLabel,
              imageRef: f.imageUrl,
              status: f.status,
            })),
            createdAt: Date.now(),
          });

          return updatedFrames;
        });
      } catch (err: any) {
        console.error("Error generating frame:", err);
        setFrames((prev) =>
          prev.map((f) =>
            f.id === frameId
              ? { ...f, isLoading: false, status: "failed", error: err.message }
              : f
          )
        );
        toast({
          title: t("imagegen_toast_generation_failed"),
          description: err.message,
          variant: "destructive",
        });
      }
    },
    [isAdult, frames, backgroundAssets, characterAssets, localAssets, settings, customApiKey, currentProjectId, toast, t, setStageResult, trackImageGeneration, buildCharacterMergedPrompt, masterCharacters]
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

    // Fresh continuity anchor lookup per batch run (memoized across frames within it).
    clearPredecessorTerminalFrameCache();

    isBatchRunningRef.current = true;
    setIsBatchRunning(true);
    setBatchProgress({ current: 0, total: framesToProcess.length });

    for (let i = 0; i < framesToProcess.length; i++) {
      if (!isBatchRunningRef.current || !isMountedRef.current) break;

      setBatchProgress({ current: i + 1, total: framesToProcess.length });
      await generateFrame(framesToProcess[i].id);

      // Rate limiting delay
      if (i < framesToProcess.length - 1) {
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
    }

    setIsBatchRunning(false);
    setBatchProgress(null);

    toast({
      title: t("imagegen_toast_batch_complete"),
      description: `${t("imagegen_toast_generated_prefix")}${framesToProcess.length}${t("imagegen_toast_generated_suffix")}`,
      variant: "default",
    });
  }, [frames, batchRange, customApiKey, generateFrame, toast, t]);

  // Stop batch generation
  const handleStopBatch = useCallback(() => {
    isBatchRunningRef.current = false;
    setIsBatchRunning(false);
    setBatchProgress(null);
  }, []);

  // Directing style preset handlers
  const handlePresetSelect = useCallback((styleId: string) => {
    const projectFormat = aspectRatioToFormat(settings.aspectRatio);
    const { stylePrompt } = resolveStyle(styleId, { projectFormat });
    setSettings((prev) => ({ ...prev, styleId, stylePrompt }));
    if (currentProjectId) {
      void updateProject(currentProjectId, { styleId });
    }
  }, [settings.aspectRatio, currentProjectId]);

  const handleClearPreset = useCallback(() => {
    setSettings((prev) => ({ ...prev, styleId: undefined }));
    if (currentProjectId) {
      void updateProject(currentProjectId, { styleId: null });
    }
  }, [currentProjectId]);

  // Save settings to Firestore
  const handleSaveSettings = useCallback(async () => {
    if (!currentProjectId) return;

    try {
      // Upload local assets to S3 first and get URLs
      // For assets that already have an imageUrl (loaded from Firestore), reuse it
      // Only upload assets that have base64 data and no imageUrl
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

            // If asset already has an imageUrl, reuse it (no need to re-upload)
            if (asset.imageUrl) {
              return {
                id: asset.id,
                name: asset.name,
                imageUrl: asset.imageUrl,
                category: asset.category,
                isRemoved: false,
              };
            }
            
            // Only upload if we have base64 data
            if (!asset.base64) {
              console.warn(`[ImageGen] Skipping asset ${asset.id} - no base64 data to upload`);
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

      // Filter out failed uploads
      const successfulAssets = localAssetsForFirestore.filter((a) => a !== null) as Array<{
        id: string;
        name: string;
        imageUrl: string;
        category: 'character' | 'background';
        isRemoved?: boolean;
      }>;

      await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, successfulAssets, undefined, undefined, settings.styleId);

      // Save all frames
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
          backgroundId: f.backgroundId,
          refFrame: f.refFrame,
          ...(f.attentionLabel !== undefined && { attentionLabel: f.attentionLabel }),
          imageRef: f.imageUrl || "",
          imageUpdatedAt: f.imageUpdatedAt,
          status: f.status,
          remixPrompt: f.remixPrompt,
          remixImageRef: f.remixImageUrl,
          editedImageRef: f.editedImageUrl,
        },
      }));
      await saveImageGenFrames(currentProjectId, frameInputs);

      // Update stage result for Stage 7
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

    // Reload frames from storyboard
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

    // Create fresh frames WITHOUT images (like BgSheetGenerator)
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
      inpaintedImageUrl: null,
    }));

    // Replace only this part's frames, keeping other parts intact
    setFrames((prev) => [
      ...prev.filter((f) => (f.partIndex ?? 0) !== selectedPartIndex),
      ...freshFrames,
    ]);
    setError(null);

    // Persist to Firestore immediately so frames survive refresh
    if (currentProjectId) {
      try {
        // Delete only frames belonging to this part
        await deleteImageGenFramesByPart(currentProjectId, selectedPartIndex);

        // Save new frames for this part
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

        // Update stage result so it hydrates on refresh
        setStageResult(7, {
          settings,
          frames: freshFrames.map((f) => ({
            id: f.id,
            sceneIndex: f.sceneIndex,
            clipIndex: f.clipIndex,
            partIndex: selectedPartIndex,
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
      description: `${t("imagegen_toast_frames_loaded_prefix")}${selectedPartIndex + 1}${t("imagegen_toast_frames_loaded_mid")}${freshFrames.length}${t("imagegen_toast_frames_loaded_suffix")}`,
      variant: "default",
    });
  }, [currentProjectId, loadFramesFromStoryboard, selectedPartIndex, settings, setStageResult, toast, t]);

  // Frame handlers
  const handlePromptChange = useCallback((id: string, value: string) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, prompt: value } : f)));
  }, []);

  // #804: the Korean the director typed, kept beside the canonical English so
  // reopening the editor shows their own words rather than a fresh round-trip.
  const handlePromptSourceKoChange = useCallback((id: string, value: string | null) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, promptSourceKo: value } : f)));
  }, []);

  const handleRemixPromptChange = useCallback((id: string, value: string) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, remixPrompt: value } : f)));
  }, []);

  // Upload a user-supplied image as a frame's image, skipping generation.
  // Saved like a completed generation (same S3 frame key + saveImageGenFrame).
  // A remix was made from the replaced image, so it is cleared.
  const uploadFrameImage = useCallback(
    async (frameId: string, file: File) => {
      const frame = frames.find((f) => f.id === frameId);
      if (!frame) return;

      setFrames((prev) =>
        prev.map((f) => (f.id === frameId ? { ...f, isLoading: true, error: undefined } : f))
      );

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
              console.warn("[ImageGen] Failed to delete stale remix image:", error);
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
            backgroundId: frame.backgroundId,
            refFrame: frame.refFrame,
            attentionLabel: frame.attentionLabel,
            imageRef: imageUrl,
            imageUpdatedAt,
            status: "completed",
            remixPrompt: frame.remixPrompt || "",
            remixImageRef: null,
            editedImageRef: frame.editedImageUrl || null,
          });
        }

        setFrames((prev) => {
          const updatedFrames = prev.map((f) =>
            f.id === frameId
              ? {
                  ...f,
                  imageUrl,
                  imageBase64,
                  imageUpdatedAt,
                  remixImageUrl: null,
                  remixImageBase64: null,
                  isLoading: false,
                  status: "completed" as const,
                }
              : f
          );

          setStageResult(7, {
            settings,
            frames: updatedFrames.map((f) => ({
              id: f.id,
              sceneIndex: f.sceneIndex,
              clipIndex: f.clipIndex,
              frameLabel: f.frameLabel,
              imageRef: f.imageUrl,
              status: f.status,
            })),
            createdAt: Date.now(),
          });

          return updatedFrames;
        });

        toast({ title: t("imagegen_toast_frame_uploaded"), variant: "default" });
      } catch (err: any) {
        console.error("[ImageGen] Error uploading frame image:", err);
        setFrames((prev) => prev.map((f) => (f.id === frameId ? { ...f, isLoading: false } : f)));
        toast({
          title: t("imagegen_toast_frame_upload_failed"),
          description: err.message,
          variant: "destructive",
        });
      }
    },
    [frames, settings, currentProjectId, toast, setStageResult, t]
  );

  const handleBgChange = useCallback((id: string, value: string) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, backgroundId: value } : f)));
  }, []);

  const handleRefChange = useCallback((id: string, value: string) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, refFrame: value } : f)));
  }, []);

  const handleUseRemix = useCallback(async (frameId: string) => {
    const frame = frames.find((f) => f.id === frameId);
    if (!frame || !frame.remixImageUrl || !currentProjectId) return;

    const newImageUrl = frame.remixImageUrl;
    const now = Date.now();

    setFrames((prev) =>
      prev.map((f) =>
        f.id === frameId
          ? { ...f, imageUrl: newImageUrl, imageBase64: frame.remixImageBase64, remixImageUrl: null, remixImageBase64: null, imageUpdatedAt: now }
          : f
      )
    );

    try {
      await saveImageGenFrame(currentProjectId, frame.id, {
        sceneIndex: frame.sceneIndex,
        clipIndex: frame.clipIndex,
        partIndex: frame.partIndex ?? selectedPartIndexRef.current,
        ...(frame.clipUid !== undefined && { clipUid: frame.clipUid }),
        frameLabel: frame.frameLabel,
        frameNumber: frame.frameNumber,
        shotGroup: frame.shotGroup,
        prompt: frame.prompt,
        backgroundId: frame.backgroundId,
        refFrame: frame.refFrame,
        imageRef: newImageUrl,
        imageUpdatedAt: now,
        status: "completed",
        remixPrompt: frame.remixPrompt || "",
        remixImageRef: null,
      });
    } catch (err) {
      console.error("Failed to save use-remix state:", err);
    }
  }, [frames, currentProjectId]);

  const [isZipping, setIsZipping] = useState(false);
  const handleDownloadAll = useCallback(async () => {
    if (isZipping) return;
    setIsZipping(true);
    try {
      const { added } = await downloadFramesZip(frames, currentProject?.name || "project");
      if (added === 0) {
        toast({ variant: "destructive", title: t("imagegen_zip_none") });
      } else {
        toast({ variant: "success", title: interpolate(t("imagegen_zip_done"), { count: String(added) }) });
      }
    } catch (err) {
      console.error("[ImageGen] zip download failed", err);
      toast({ variant: "destructive", title: t("imagegen_zip_failed") });
    } finally {
      setIsZipping(false);
    }
  }, [isZipping, frames, currentProject?.name, toast, t]);

  const handleDownload = useCallback((id: string, isRemix?: boolean) => {
    const frame = frames.find((f) => f.id === id);
    if (!frame) return;

    const url = isRemix ? frame.remixImageUrl : frame.imageUrl;
    if (!url) return;

    const a = document.createElement("a");
    a.href = url;
    a.download = `frame_${frame.frameLabel}${isRemix ? "_remix" : ""}.png`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }, [frames]);

  // Run a remix edit on a frame's current image (image-to-image via
  // /api/nano_banana). Mirrors WebnovelTrailerImageGenerator.handleRemix: the
  // current image is fetched as base64 through the image-proxy and sent along
  // with the remix prompt; the result lands in remixImageUrl until the
  // director chooses "use" (handleUseRemix).
  const handleRemix = useCallback(
    async (frameId: string) => {
      const frame = frames.find((f) => f.id === frameId);
      if (!frame || !frame.remixPrompt?.trim()) return;

      const baseUrl = frame.remixImageUrl || frame.imageUrl;
      if (!baseUrl) return;

      setFrames((prev) => prev.map((f) => (f.id === frameId ? { ...f, isLoading: true, error: undefined } : f)));

      try {
        const proxyRes = await fetch(`/api/image-proxy?url=${encodeURIComponent(baseUrl)}`);
        if (!proxyRes.ok) throw new Error("Failed to load the current image for editing.");
        const { base64: sourceBase64, contentType: sourceMimeType } = await proxyRes.json();

        const response = await fetch("/api/nano_banana", {
          method: "POST",
          headers: withAdultHeader({ "Content-Type": "application/json" }, isAdult),
          body: JSON.stringify({
            prompt: frame.remixPrompt.trim(),
            references: { backgrounds: [], characters: [{ base64: sourceBase64, mimeType: sourceMimeType }] },
            aspectRatio: settings.aspectRatio,
            customApiKey,
          }),
        });

        const responseText = await response.text();
        let data: { imageBase64?: string; error?: string };
        try {
          data = JSON.parse(responseText);
        } catch {
          throw new Error(responseText || `HTTP ${response.status}`);
        }
        if (!response.ok) throw new Error(data.error || "Failed to remix image");
        if (!data.imageBase64) throw new Error("No image data received from API");

        let remixImageUrl = `data:image/png;base64,${data.imageBase64}`;
        if (currentProjectId) {
          remixImageUrl = await uploadImageGenRemixImage(currentProjectId, frameId, data.imageBase64);
          await saveImageGenFrame(currentProjectId, frameId, {
            sceneIndex: frame.sceneIndex,
            clipIndex: frame.clipIndex,
            partIndex: frame.partIndex ?? selectedPartIndexRef.current,
            ...(frame.clipUid !== undefined && { clipUid: frame.clipUid }),
            frameLabel: frame.frameLabel,
            frameNumber: frame.frameNumber,
            shotGroup: frame.shotGroup,
            prompt: frame.prompt,
            backgroundId: frame.backgroundId,
            refFrame: frame.refFrame,
            imageRef: frame.imageUrl ?? undefined,
            imageUpdatedAt: frame.imageUpdatedAt,
            status: "completed",
            remixPrompt: frame.remixPrompt,
            remixImageRef: remixImageUrl,
          });
        }

        setFrames((prev) =>
          prev.map((f) => (f.id === frameId ? { ...f, isLoading: false, remixImageUrl } : f))
        );
      } catch (err) {
        setFrames((prev) => prev.map((f) => (f.id === frameId ? { ...f, isLoading: false } : f)));
        toast({
          title: t("imagegen_toast_remix_failed"),
          description: err instanceof Error ? err.message : String(err),
          variant: "destructive",
        });
      }
    },
    [isAdult, frames, settings.aspectRatio, customApiKey, currentProjectId, toast, t]
  );

  // Apply bulk background to all frames
  const handleApplyBulkBg = useCallback(() => {
    if (!bulkBackgroundId.trim()) return;
    setFrames((prev) =>
      prev.map((f) => ({ ...f, backgroundId: bulkBackgroundId }))
    );
    toast({
      title: t("imagegen_toast_applied"),
      description: `${t("imagegen_toast_applied_prefix")}"${bulkBackgroundId}"${t("imagegen_toast_applied_suffix")}`,
      variant: "default",
    });
  }, [bulkBackgroundId, toast, t]);

  // Handle asset file upload (characters or backgrounds)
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
          newAssets.push({
            id,
            name: file.name.split(".")[0],
            base64,
            mimeType: file.type || "image/png",
            category,
          });
        } catch (err) {
          console.error(`Error processing file ${file.name}:`, err);
        }
      }

      if (newAssets.length > 0) {
        // Deduplicate: remove existing assets with same IDs, latest upload wins
        const newIds = new Set(newAssets.map((a) => a.id));
        setLocalAssets((prev) => [...prev.filter((a) => !newIds.has(a.id)), ...newAssets]);
        toast({
          title: t("imagegen_toast_assets_uploaded"),
          description: `${t("imagegen_toast_assets_added_prefix")}${newAssets.length}${t("imagegen_toast_assets_added_suffix")}`,
          variant: "default",
        });
      }

      // Reset input so same files can be re-uploaded
      if (e.target) e.target.value = "";
    },
    [toast, t]
  );

  // Remove a local asset
  const handleRemoveAsset = useCallback(async (assetId: string) => {
    const asset = localAssets.find((a) => a.id === assetId);
    if (!asset) return;

    // Delete replacement from S3 if project exists (skip for removal markers)
    if (currentProjectId && !asset.isRemoved) {
      try {
        await deleteImageGenReplacementAsset(currentProjectId, assetId, asset.category);
      } catch (err) {
        console.warn(`Failed to delete replacement asset from S3:`, err);
      }
    }

    // Update Firestore to remove the asset from localAssets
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
        
        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, remainingAssets, undefined, undefined, settings.styleId);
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
        // Remove existing replacement if any
        setLocalAssets((prev) => prev.filter((a) => a.id !== assetId));
        // Add new replacement with same ID
        setLocalAssets((prev) => [
          ...prev,
          {
            id: assetId,
            name: assetName,
            base64,
            mimeType: file.type || "image/png",
            category,
          },
        ]);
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

      // Reset input
      if (e.target) e.target.value = "";
    },
    [toast, t]
  );

  // Remove original PropDesigner character/prop image (can be restored later)
  const handleRemoveOriginalCharacterAsset = useCallback(async (assetId: string, assetName: string) => {
    const updatedAssets: LocalAssetRef[] = [
      ...localAssets.filter((a) => a.id !== assetId),
      {
        id: assetId,
        name: assetName,
        mimeType: "image/webp",
        category: "character",
        isRemoved: true,
      },
    ];

    setLocalAssets(updatedAssets);

    if (currentProjectId) {
      try {
        const localAssetsForFirestore = updatedAssets
          .map((a) => ({
            id: a.id,
            name: a.name,
            imageUrl: a.imageUrl || "",
            category: a.category,
            isRemoved: !!a.isRemoved,
          }))
          .filter((a) => a.isRemoved || !!a.imageUrl);
        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, localAssetsForFirestore, undefined, undefined, settings.styleId);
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
  // Exclude replacement assets (those with IDs matching PropDesigner/BgSheet assets)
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
        {/* Style Section */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-slate-700/50 space-y-3">
          {/* Directing style preset picker */}
          <div>
            <label className="text-[10px] font-bold text-purple-400 uppercase flex items-center gap-2 mb-2">
              {t("imagegen_directing_style")}
              <StyleWarningBadge warnings={styleWarnings} />
            </label>
            <div className="grid grid-cols-1 gap-1.5">
              {ALL_STYLE_IDS.map((id) => {
                const entry = getStyleEntry(id);
                if (!entry) return null;
                const label = `${entry.preset.displayName} / ${t(entry.card.titleKey) || entry.card.filmTitle}`;
                const isActive = settings.styleId === id;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => handlePresetSelect(id)}
                    className={`w-full text-left px-3 py-2 rounded-lg text-[10px] font-semibold border transition-all ${
                      isActive
                        ? "bg-purple-600/20 border-purple-500 text-purple-300"
                        : "bg-slate-900/60 border-slate-700 text-slate-400 hover:border-slate-600"
                    }`}
                  >
                    {label}
                    {isActive && <span className="ml-1 text-purple-400">✓</span>}
                  </button>
                );
              })}
              {settings.styleId && (
                <button
                  type="button"
                  onClick={handleClearPreset}
                  className="text-[9px] text-slate-500 hover:text-slate-400 text-right"
                >
                  {t("imagegen_clear_preset")}
                </button>
              )}
            </div>
          </div>

          {/* Style prompt textarea (override) */}
          <div>
            <label className="text-[10px] font-bold text-yellow-500 uppercase block mb-1">
              {t("imagegen_style_prompt")}{settings.styleId ? t("imagegen_style_prompt_override_suffix") : ""}
            </label>
            <textarea
              value={settings.stylePrompt}
              onChange={(e) => setSettings((prev) => ({ ...prev, stylePrompt: e.target.value, styleId: undefined }))}
              placeholder={t("imagegen_style_prompt_placeholder")}
              className="w-full h-20 bg-slate-900/80 border border-slate-700 rounded-lg p-3 text-sm text-slate-200 focus:border-cyan-500 outline-none resize-none"
            />
          </div>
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
              {/* Prop Designer characters & objects */}
              {visibleCharacterAssets.map((char) => {
                const replaced = isAssetReplaced(char.id);
                const removed = isAssetRemoved(char.id);
                const replacementAsset = localAssets.find((a) => a.id === char.id);
                // For display: use base64 if loaded, otherwise use imageUrl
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
                          ×
                        </button>
                      ) : (
                        <>
                          <button
                            onClick={() => handleRemoveOriginalCharacterAsset(char.id, char.name)}
                            className="absolute top-1 left-1 w-4 h-4 bg-red-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center"
                            title={t("imagegen_remove_original")}
                          >
                            x
                          </button>
                          <label className="absolute top-1 right-1 w-4 h-4 bg-blue-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center cursor-pointer"
                          title={t("imagegen_replace_with_your_image")}
                        >
                          ↑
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
                      <span className="text-[8px] text-yellow-200 font-bold truncate block">
                        {shortDisplayName(char.name)}
                      </span>
                    </div>
                  </div>
                );
              })}
              {/* Locally uploaded characters */}
              {localCharacterAssets.map((asset) => {
                // Use base64 if available, otherwise fall back to imageUrl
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
                        ×
                      </button>
                    </div>
                    <div className="px-1 py-0.5 bg-slate-900 border-t border-yellow-500/50">
                      <span className="text-[8px] text-yellow-200 font-bold truncate block">
                        {shortDisplayName(asset.name)}
                      </span>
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
              {t("imagegen_backgrounds")} ({filteredBackgroundAssets.reduce((acc, bg) => acc + (bg.angles?.length || 0), 0) + localBackgroundAssets.length})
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
          {filteredBackgroundAssets.length === 0 && localBackgroundAssets.length === 0 ? (
            <p className="text-[10px] text-slate-500 italic text-center py-2">
              {t("imagegen_no_backgrounds")}
            </p>
          ) : (
            <div className="grid grid-cols-3 gap-2 max-h-48 overflow-y-auto no-scrollbar">
              {/* Stage 4 backgrounds */}
              {(() => {
                // Sort backgrounds by name (same as BgSheetGenerator) to compute consistent slot labels
                const sortedBgs = [...filteredBackgroundAssets].sort((a, b) =>
                  a.name.localeCompare(b.name, undefined, { numeric: true })
                );

                // Flatten all bg.angles across all backgrounds into a single list
                const allEntries = sortedBgs.flatMap((bg, bgSortedIndex) =>
                  (bg.angles || []).map((angle) => ({ bg, bgSortedIndex, angle }))
                );

                return allEntries.map(({ bg, bgSortedIndex, angle }, angleIndex) => {
                  const standardAngleIndex = BACKGROUND_ANGLES.indexOf(angle.angle);
                  const slotLabel = standardAngleIndex >= 0
                    ? `${getBackgroundSlotNumber(bg, bgSortedIndex)}-${standardAngleIndex + 1}`
                    : angle.angle;
                  const angleId = angle.angle;
                  const replaced = isAssetReplaced(angleId);
                  const replacementAsset = localAssets.find((a) => a.id === angleId);
                  // For display: use base64 if loaded, otherwise use imageUrl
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
                            ×
                          </button>
                        ) : (
                          <label className="absolute top-1 right-1 w-4 h-4 bg-blue-600 text-white rounded-full text-[10px] opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center cursor-pointer"
                            title={t("imagegen_replace_with_your_image")}
                          >
                            ↑
                            <input
                              type="file"
                              accept="image/*"
                              onChange={(e) => handleReplaceAsset(e, angleId, `${bg.name} - ${slotLabel}`, "background")}
                              className="hidden"
                            />
                          </label>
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
                        {isBackgroundStale(bg.id) && <GlossaryStaleBadge compact />}
                      </div>
                    </div>
                  );
                });
              })()}
              {/* Locally uploaded backgrounds */}
              {localBackgroundAssets.map((asset) => {
                // Use base64 if available, otherwise fall back to imageUrl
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
                        ×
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
          {/* Part selector - visible when at least one storyboard part exists */}
          {allPartIndices.length >= 1 && (
            <div className="flex items-center gap-2 mb-3">
              <span className="text-xs text-gray-400 dark:text-gray-500">{t("imagegen_part")}:</span>
              {allPartIndices.map((partIdx) => (
                <button
                  key={partIdx}
                  onClick={() => setSelectedPartIndex(partIdx)}
                  className={`px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                    selectedPartIndex === partIdx
                      ? "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
                      : "text-gray-400 hover:text-[#E8E8E8]"
                  }`}
                >
                  {partIdx + 1}
                </button>
              ))}
            </div>
          )}
          <MissingSheetsNotice
            ready={hasLoaded && !isLoadingData}
            prompts={frames.map((f) => f.prompt)}
            assets={[...characterAssets, ...localAssets.filter((a) => a.category === "character" && !a.isRemoved)]}
          />
          <div className="flex justify-between items-center">
            <h2 className="text-xl font-black text-cyan-400 uppercase tracking-widest">
              {t("imagegen_storyboard")}
            </h2>
            <div className="flex items-center gap-2">
              {/* Batch generate — header toolbar so it sits next to the other main actions */}
              <div className="flex items-center gap-2 bg-slate-800/80 p-1.5 rounded-xl border border-cyan-500/30">
                <input
                  type="text"
                  value={batchRange}
                  onChange={(e) => setBatchRange(e.target.value)}
                  placeholder={t("imagegen_batch_range_placeholder")}
                  title={t("imagegen_batch_range")}
                  className="p-1.5 text-[10px] bg-slate-900 border border-slate-700 rounded-lg w-24 outline-none text-cyan-100 placeholder-slate-500 focus:border-cyan-500"
                />
                <button
                  onClick={isBatchRunning ? handleStopBatch : handleBatchGenerate}
                  className={`px-3 py-1.5 text-[10px] text-white rounded-lg font-black transition-all ${
                    isBatchRunning ? "bg-rose-600 hover:bg-rose-500" : "bg-cyan-600 hover:bg-cyan-500"
                  }`}
                >
                  {isBatchRunning ? (
                    <span className="flex items-center gap-1.5">
                      <Loader2 className="w-3 h-3 animate-spin" />
                      {batchProgress?.current}/{batchProgress?.total} · {t("imagegen_stop_batch")}
                    </span>
                  ) : (
                    t("imagegen_batch_start")
                  )}
                </button>
              </div>
              <div className="flex items-center gap-3 bg-slate-800/80 p-1.5 rounded-xl border border-slate-700">
                <BackgroundSlotSelect
                  backgrounds={filteredBackgroundAssets}
                  value={bulkBackgroundId}
                  onChange={setBulkBackgroundId}
                />
                <button
                  onClick={handleApplyBulkBg}
                  disabled={!bulkBackgroundId}
                  className="px-3 py-1.5 text-[10px] disabled:opacity-40 disabled:cursor-not-allowed bg-purple-600 text-white rounded-lg font-black hover:bg-purple-500 transition-all"
                >
                  {t("imagegen_apply_all")}
                </button>
              </div>
              <button
                type="button"
                onClick={() => setStoryboardViewerOpen(true)}
                title={t("sbv_open_hint")}
                className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-800/80 hover:bg-slate-700 border border-slate-600 text-slate-200 text-xs font-medium transition-colors"
              >
                <FileText className="w-3.5 h-3.5" />
                {t("sbv_open_button")}
              </button>
              <button
                type="button"
                onClick={() => void handleDownloadAll()}
                disabled={isZipping || !frames.some((f) => f.imageUrl || f.imageBase64)}
                className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-800/80 hover:bg-slate-700 disabled:opacity-40 disabled:cursor-not-allowed border border-slate-600 text-slate-200 text-xs font-medium transition-colors"
              >
                {isZipping ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
                {isZipping ? t("imagegen_zip_downloading") : t("imagegen_zip_download")}
              </button>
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

        {/* Batch progress — shown under the header while a batch run is active */}
        {batchProgress && (
          <div className="flex-shrink-0 w-full bg-slate-700 h-1.5 overflow-hidden">
            <div
              className="bg-cyan-500 h-1.5 transition-all duration-300"
              style={{ width: `${(batchProgress.current / batchProgress.total) * 100}%` }}
            />
          </div>
        )}

        {/* Frames Content */}
        {detailFrame ? (
          <div className="flex-1 min-h-0 flex flex-col">
            <div className="px-4 py-3 border-b border-white/10 shrink-0">
              <button
                type="button"
                onClick={() => setDetailFrameId(null)}
                className="flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-white transition-colors"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                {t("imagegen_back_to_grid")}
              </button>
            </div>
            {/* GPT-style edit layout: large image on the left, a chat-style
                edit panel on the right (mirrors WebnovelTrailerImageGenerator). */}
            <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
              {/* Left: image */}
              <div className="lg:w-3/5 flex flex-col min-h-0 gap-3 p-6 border-b lg:border-b-0 lg:border-r border-white/10">
                <div
                  className="relative flex-1 min-h-0 rounded-xl overflow-hidden bg-black/30 border border-white/10 flex items-center justify-center cursor-pointer"
                  onClick={() => {
                    const url = detailFrame.remixImageUrl || detailFrame.imageUrl;
                    if (url) setSelectedImageUrl(url);
                  }}
                >
                  {detailFrame.isLoading ? (
                    <div className="flex flex-col items-center gap-2">
                      <Loader2 className={`w-6 h-6 animate-spin ${detailFrame.status === "retrying" ? "text-orange-400" : "text-[#619CD1]"}`} />
                      {detailFrame.status === "retrying" && (
                        <span className="text-[11px] text-orange-400 font-medium">{t("imagegen_retrying")}</span>
                      )}
                    </div>
                  ) : (detailFrame.remixImageUrl || detailFrame.imageUrl) ? (
                    <img
                      src={(() => {
                        const url = detailFrame.remixImageUrl || detailFrame.imageUrl!;
                        return url.startsWith("data:") ? url : `${url}${!detailFrame.remixImageUrl && detailFrame.imageUpdatedAt ? `?t=${detailFrame.imageUpdatedAt}` : ""}`;
                      })()}
                      alt={`Frame ${detailFrame.frameLabel}`}
                      className="w-full h-full object-contain"
                    />
                  ) : (
                    <ImageIcon className="w-10 h-10 text-slate-700" strokeWidth={1.25} />
                  )}
                  {detailFrame.remixImageUrl && !detailFrame.isLoading && (
                    <span className="absolute bottom-2 left-1/2 -translate-x-1/2 bg-purple-600/80 px-2 py-0.5 rounded text-[9px] font-bold text-white uppercase tracking-wide">
                      {t("imagegen_remix_result")}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    onClick={() => generateFrame(detailFrame.id)}
                    disabled={isBatchRunning || detailFrame.isLoading}
                    className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-medium bg-[#619CD1] text-white rounded-lg hover:bg-[#4A84BA] transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    {detailFrame.isLoading ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : detailFrame.imageUrl ? (
                      <RefreshCw className="w-3.5 h-3.5" />
                    ) : (
                      <Wand2 className="w-3.5 h-3.5" />
                    )}
                    {detailFrame.imageUrl ? t("imagegen_regenerate") : t("imagegen_generate")}
                  </button>
                  {(detailFrame.remixImageUrl || detailFrame.imageUrl) && (
                    <button
                      onClick={() => handleDownload(detailFrame.id, !!detailFrame.remixImageUrl)}
                      className="shrink-0 p-2.5 text-slate-400 hover:text-white hover:bg-slate-700 rounded-lg transition-colors"
                      title={t("imagegen_download")}
                    >
                      <Download className="w-4 h-4" />
                    </button>
                  )}
                  {detailFrame.remixImageUrl && (
                    <button
                      onClick={() => handleUseRemix(detailFrame.id)}
                      disabled={detailFrame.isLoading}
                      className="shrink-0 px-3 py-2 text-xs font-medium bg-purple-600 text-white rounded-lg hover:bg-purple-500 transition-colors disabled:opacity-40"
                      title={t("imagegen_use_as_main")}
                    >
                      {t("imagegen_use")}
                    </button>
                  )}
                </div>
              </div>

              {/* Right: chat-style edit panel */}
              <div className="lg:w-2/5 flex flex-col min-h-0">
                <div className="flex-1 overflow-y-auto no-scrollbar p-4 space-y-3">
                  <div className="bg-slate-800/60 rounded-xl p-3 space-y-1">
                    <label className="text-[10px] font-medium text-slate-500 uppercase tracking-wide">
                      {t("imagegen_original_prompt")}
                    </label>
                    <textarea
                      value={detailFrame.prompt}
                      onChange={(e) => handlePromptChange(detailFrame.id, e.target.value)}
                      rows={3}
                      className="w-full text-xs text-slate-300 bg-transparent outline-none resize-none no-scrollbar"
                    />
                  </div>

                  {detailFrame.story && (
                    <div className="bg-slate-800/30 rounded-xl p-3 space-y-1">
                      <label className="text-[10px] font-medium text-slate-500 uppercase tracking-wide">
                        {t("imagegen_story")}
                      </label>
                      <p className="text-xs text-slate-400 whitespace-pre-wrap">{detailFrame.story}</p>
                    </div>
                  )}

                  {/* Remix turn — shown as a chat exchange once a result exists */}
                  {detailFrame.remixPrompt && detailFrame.remixImageUrl && (
                    <div className="ml-8 bg-[#619CD1]/20 rounded-xl rounded-tr-sm p-3 text-xs text-white">
                      {detailFrame.remixPrompt}
                    </div>
                  )}
                  {detailFrame.remixImageUrl && (
                    <div className="mr-8 bg-slate-800/60 rounded-xl rounded-tl-sm p-2">
                      <img
                        src={detailFrame.remixImageUrl}
                        alt={`Remix ${detailFrame.frameLabel}`}
                        className="w-full rounded-lg object-cover aspect-video cursor-pointer"
                        onClick={() => setSelectedImageUrl(detailFrame.remixImageUrl!)}
                      />
                    </div>
                  )}
                </div>

                {/* Chat-style input bar — enabled once an image exists */}
                <div className="border-t border-white/10 p-3 flex items-end gap-2 shrink-0">
                  <textarea
                    value={detailFrame.remixPrompt || ""}
                    onChange={(e) => handleRemixPromptChange(detailFrame.id, e.target.value)}
                    placeholder={t("imagegen_remix_placeholder")}
                    rows={2}
                    disabled={!detailFrame.imageUrl}
                    className="flex-1 min-w-0 resize-none text-xs text-slate-200 bg-slate-950/60 border border-slate-800 focus:border-[#619CD1] rounded-lg p-2 outline-none no-scrollbar disabled:opacity-40"
                  />
                  <button
                    onClick={() => handleRemix(detailFrame.id)}
                    disabled={detailFrame.isLoading || !detailFrame.remixPrompt?.trim() || !detailFrame.imageUrl}
                    className="shrink-0 p-2.5 rounded-lg bg-[#619CD1] hover:bg-[#4A84BA] disabled:opacity-40 disabled:cursor-not-allowed text-white transition-colors"
                    title={t("imagegen_run_remix")}
                  >
                    {detailFrame.isLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                  </button>
                </div>
              </div>
            </div>
          </div>
        ) : (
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
                disabled={getScenesForPart(selectedPartIndex).length === 0}
                className="mt-6 px-8 py-3 bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-gray-400 disabled:cursor-not-allowed text-white font-medium rounded-lg transition-all duration-200 flex items-center justify-center gap-2"
              >
                <Sparkles className="w-5 h-5" />
                {t("imagegen_apply_from_storyboard")}
              </button>
              {getScenesForPart(selectedPartIndex).length === 0 && (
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
                {/* Sequence Badge */}
                <div className="absolute -top-3 left-6 px-3 py-1 bg-slate-800 text-slate-400 text-[10px] font-black rounded-full border border-slate-700 shadow-xl tracking-widest uppercase">
                  {t("imagegen_sequence")} {groupId}
                </div>

                {/* Frames Grid */}
                <div className="grid grid-cols-2 gap-4 mt-3">
                  {groupFrames.map((frame, idx) => (
                    <FrameCard
                      key={frame.id}
                      frame={frame}
                      onPromptChange={handlePromptChange}
                      onBgChange={handleBgChange}
                      onRefChange={handleRefChange}
                      onGenerate={generateFrame}
                      onUpload={uploadFrameImage}
                      onEdit={() => {}}
                      onDownload={handleDownload}
                      onOpenModal={setSelectedImageUrl}
                      isBatchRunning={isBatchRunning}
                      globalIdx={frames.indexOf(frame)}
                      characterAssets={characterAssets}
                      readTranslation={readTranslation}
                      onPromptSourceKoChange={handlePromptSourceKoChange}
                      projectId={currentProjectId ?? undefined}
                      onOpenEditor={setDetailFrameId}
                    />
                  ))}
                </div>
              </div>
            ))
          )}
        </div>
        )}
      </div>

      {/* Image Modal */}
      {selectedImageUrl && (
        <ImageModal
          isOpen={!!selectedImageUrl}
          imageUrl={selectedImageUrl}
          onClose={() => setSelectedImageUrl(null)}
        />
      )}
      <StoryboardViewerPopup
        open={storyboardViewerOpen}
        onClose={() => setStoryboardViewerOpen(false)}
        projectId={currentProjectId}
        partIndex={scriptPartIndex}
      />
      <StoryboardPopup
        open={scriptPopupOpen}
        readOnly
        scenes={partScriptScenes}
        onClose={() => setScriptPopupOpen(false)}
        projectName={currentProject?.name}
        partNumber={scriptPartIndex + 1}
      />
    </div>
  );
}
