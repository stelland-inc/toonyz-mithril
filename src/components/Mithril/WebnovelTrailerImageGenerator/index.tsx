"use client";

import { isAdultProject } from "../config/projectTypes";
import { withAdultHeader } from "@/lib/ai/adultRequest";
import { PageLoading } from "../shared/PageLoading";
import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { createPortal } from "react-dom";
import { v4 as uuidv4 } from "uuid";
import { Loader2, Image as ImageIcon, ChevronDown, Trash2, Sparkles, LayoutGrid, List as ListIcon, Kanban, ArrowLeft, X, Send, Download, Wand2, RefreshCw, FileText, Upload } from "lucide-react";
import ThumbnailCreator from "../VideoGenerator/ThumbnailCreator";
import { useMithril } from "../MithrilContext";
import { StageSidebarPortal } from "../StageSidebarContext";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import { useToast } from "@/hooks/use-toast";
import type { Scene, Continuity } from "../StoryboardGenerator/types";
import type { PropDesignerResultMetadata } from "../PropDesigner/types";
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
  resolvePredecessorTerminalFrame,
  resolvePredecessorFinalClip,
} from "../services/firestore/episodeContinuity";
import { getScenes, getClips } from "../services/firestore/storyboard";
import { useProject } from "@/contexts/ProjectContext";
import { getProjectStylePrompt, pickStageStyle } from "../Studio/styleConfig";
import {
  uploadImageGenFrameImage,
  uploadImageGenRemixImage,
  deleteImageGenFrameImage,
  deleteImageGenRemixImage,
  uploadImageGenReplacementAsset,
  deleteImageGenReplacementAsset,
} from "../services/s3/images";
import FrameCard from "./FrameCard";
import BackgroundSlotSelect from "../shared/BackgroundSlotSelect";
import { StoryboardPopup } from "../StoryAdaptation/StoryboardPopup";
import ImageModal from "./ImageModal";
import { fileToBase64, sanitizeFilename } from "@/utils/fileHelper";
import { useCostTracker } from "../CostContext";
import { compressImage } from "../StoryboardGenerator/utils/imageUtils";
import { anglesWithMasterFallback, getBackgroundSlotNumber, parseBackgroundSlot, pickBackgroundReference, resolveBackgroundForFrame } from "../shared/backgroundResolution";
import { isMockPipelineEnabled, getMockImageUrl } from "../Studio/mockPipeline";
import { shortDisplayName } from "../shared/displayName";
import { StoryboardViewerPopup } from "../StoryAdaptation/StoryboardViewerPopup";
import { usePromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import { humanizeIdTokens } from "../shared/displayName";
import { matchSheetsForPrompt } from "../shared/sheetMatching";
import { downloadFramesZip } from "../shared/frameZip";
import { interpolate } from "@/lib/i18n";
import { withCharacterStageSheets } from "../shared/characterSheetAssets";
import MissingSheetsNotice from "../shared/MissingSheetsNotice";
import { referenceLabel, labelReferenceUrls } from "../shared/referenceLabels";

// Shot group color utility for alternating group colors
const getShotColor = (index: number) => {
  const colors = [
    "border-l-cyan-500",
    "border-l-purple-500",
    "border-l-amber-500",
    "border-l-emerald-500",
    "border-l-indigo-500",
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
  } = useMithril();
  const { currentProject } = useProject();
  const isAdult = isAdultProject(currentProject);
  const [scriptPopupOpen, setScriptPopupOpen] = useState(false);
  // Scene one-liners come from the (often English) script; show a Korean reading on a Korean UI.
  const synopsisReading = usePromptReadingTranslation(currentProjectId);
  const [storyboardViewerOpen, setStoryboardViewerOpen] = useState(false);
  const scriptPartIndex = storyAdaptation.activePartIndex ?? 0;
  const partScriptScenes = storyAdaptation.parts[scriptPartIndex]?.adaptedScenes ?? [];
  const hasPartScript = partScriptScenes.length > 0;
  const { t } = useLanguage();
  const { toast } = useToast();
  const { trackImageGeneration } = useCostTracker();

  // Local state
  const [frames, setFrames] = useState<ImageGenFrame[]>([]);
  const [settings, setSettings] = useState<ImageGenSettings>({
    stylePrompt: pickStageStyle("", getProjectStylePrompt(currentProject), DEFAULT_IMAGEGEN_STYLE_PROMPT),
    aspectRatio: "16:9",
  });
  const [characterAssets, setCharacterAssets] = useState<CharacterAssetRef[]>([]);
  const [backgroundAssets, setBackgroundAssets] = useState<BackgroundAssetRef[]>([]);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [isLoadingData, setIsLoadingData] = useState(false);
  const [isBatchRunning] = useState(false);
  const [bulkBackgroundId, setBulkBackgroundId] = useState("");
  const [selectedImageUrl, setSelectedImageUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isThumbnailDialogOpen, setIsThumbnailDialogOpen] = useState(false);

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

  const [viewMode, setViewMode] = useState<"grid" | "list" | "kanban">("grid");
  // Grid mode: clicking a thumbnail opens a focused single-cut editor with a
  // scrollable cut navigator on the left, instead of editing inline in the grid.
  const [detailFrameId, setDetailFrameId] = useState<string | null>(null);

  // Local uploaded assets state
  const [localAssets, setLocalAssets] = useState<LocalAssetRef[]>([]);

  // Refs for stable references in async operations
  const framesRef = useRef<ImageGenFrame[]>([]);
  const isMountedRef = useRef(true);

  // Keep refs in sync
  useEffect(() => {
    framesRef.current = frames;
  }, [frames]);

  // Cleanup on unmount
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  // Load character and background assets from previous stages
  const loadAssets = useCallback(() => {
    // Load characters AND objects from PropDesigner (Stage 5)
    const propResult = propDesignerGenerator.result;
    if (propResult?.props) {
      // Include both characters and objects as selectable assets
      const characterAndObjectProps = propResult.props.filter(p => p.category === 'character' || p.category === 'object');
      setCharacterAssets(
        withCharacterStageSheets(
          characterAndObjectProps.map((prop) => {
            // Use designSheetImageRef, referenceImageRef, or first item from referenceImageRefs
            let imageUrl = prop.designSheetImageRef || prop.referenceImageRef || "";
            if (!imageUrl && prop.referenceImageRefs && prop.referenceImageRefs.length > 0) {
              imageUrl = prop.referenceImageRefs[0];
            }
            return {
              id: prop.id,
              name: prop.name,
              imageUrl,
            };
          }),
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
    if (currentStage === 7 && hasLoaded) {
      loadAssets();
    }
  }, [currentStage, hasLoaded, loadAssets]);

  // Load frames from Stage 4 storyboard
  const loadFramesFromStoryboard = useCallback((): ImageGenFrame[] => {
    const storyboardData = getStageResult(4) as { scenes: Scene[] } | null;
    if (!storyboardData?.scenes || storyboardData.scenes.length === 0) {
      // Dev-only escape hatch (see mockPipeline.ts): with no real storyboard,
      // hand back four already-"generated" mock frames (two scenes, two clips
      // each — matches buildMockAdaptedScenes) instead of erroring out, so the
      // guided preview stays walkable without a live backend.
      if (isMockPipelineEnabled()) {
        /* eslint-disable mithril/no-raw-hangul -- mock story-content fixture, not UI copy: always Korean regardless of app locale */
        const mockClips: { sceneIndex: number; clipIndex: number; prompt: string }[] = [
          { sceneIndex: 0, clipIndex: 0, prompt: "골목에서 마주치다 — 여름이 놀란 얼굴로 도현을 바라본다." },
          { sceneIndex: 0, clipIndex: 1, prompt: "서로를 알아보다 — 도현이 천천히 다가온다." },
          { sceneIndex: 1, clipIndex: 0, prompt: "뒤쫓기 시작 — 여름이 골목을 따라 달린다." },
          { sceneIndex: 1, clipIndex: 1, prompt: "막다른 길 — 도현이 막다른 벽 앞에 멈춰 선다." },
        ];
        /* eslint-enable mithril/no-raw-hangul */
        return mockClips.map((clip, i) => ({
          id: uuidv4(),
          sceneIndex: clip.sceneIndex,
          clipIndex: clip.clipIndex,
          frameLabel: `${i + 1}`,
          frameNumber: `${String(clip.sceneIndex + 1).padStart(2, "0")}${String(clip.clipIndex + 1).padStart(2, "0")}`,
          shotGroup: i + 1,
          prompt: clip.prompt,
          backgroundId: "",
          refFrame: "",
          imageUrl: getMockImageUrl(i),
          imageBase64: null,
          status: "completed" as const,
          isLoading: false,
          remixPrompt: "",
          remixImageUrl: null,
          remixImageBase64: null,
          hasDrawingEdits: false,
          editedImageUrl: null,
        }));
      }
      setError(t("imagegen_error_no_storyboard"));
      return [];
    }

    const newFrames: ImageGenFrame[] = [];
    let shotGroup = 1;

    storyboardData.scenes.forEach((scene, sceneIndex) => {
      scene.clips.forEach((clip: Continuity, clipIndex) => {
        const frameNumber = `${String(sceneIndex + 1).padStart(2, "0")}${String(clipIndex + 1).padStart(2, "0")}`;

        // Create frame A from imagePrompt
        if (clip.imagePrompt) {
          newFrames.push({
            id: uuidv4(),
            sceneIndex,
            clipIndex,
            clipUid: clip.clipUid,
            frameLabel: clip.imagePromptEnd ? `${shotGroup}A` : `${shotGroup}`,
            frameNumber: clip.imagePromptEnd ? `${frameNumber}A` : frameNumber,
            shotGroup,
            prompt: clip.imagePrompt,
            backgroundId: clip.backgroundId || "",
            refFrame: "",
            imageUrl: clip.imageRef || null,
            imageBase64: null,
            status: clip.imageRef ? "completed" : "pending",
            isLoading: false,
            remixPrompt: "",
            remixImageUrl: null,
            remixImageBase64: null,
            hasDrawingEdits: false,
            editedImageUrl: null,
            story: clip.story,
          });
        }

        // Create frame B from imagePromptEnd if exists
        if (clip.imagePromptEnd) {
          newFrames.push({
            id: uuidv4(),
            sceneIndex,
            clipIndex,
            clipUid: clip.clipUid,
            frameLabel: `${shotGroup}B`,
            frameNumber: `${frameNumber}B`,
            shotGroup,
            prompt: clip.imagePromptEnd,
            backgroundId: clip.backgroundId || "",
            refFrame: "",
            imageUrl: null,
            imageBase64: null,
            status: "pending",
            isLoading: false,
            remixPrompt: "",
            remixImageUrl: null,
            remixImageBase64: null,
            hasDrawingEdits: false,
            editedImageUrl: null,
            story: clip.story,
          });
        }

        shotGroup++;
      });
    });

    return newFrames;
  }, [getStageResult, t]);

  // Best-frame-per-clip thumbnails for the Thumbnail Creator dialog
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
          // Use saved frames - merge with storyboard data for any missing fields
          const storyboardFrames = loadFramesFromStoryboard();

          let mergedFrames: ImageGenFrame[] = [];

          if (storyboardFrames.length > 0) {
            // Create a map of saved frames by their unique key (sceneIndex-clipIndex-frameLabel)
            const savedFrameMap = new Map<string, typeof savedFrames[0]>();
            savedFrames.forEach((f) => {
              // Use frameLabel as key since it's unique per frame
              savedFrameMap.set(f.frameLabel, f);
            });

            // Merge saved frame data with storyboard frames
            // IMPORTANT: Use saved frame's imageRef directly (even if empty) - don't fall back to storyboard
            // This ensures that when user clicks "Apply From Storyboard" to clear images, they stay cleared
            mergedFrames = storyboardFrames.map((sbFrame) => {
              const savedFrame = savedFrameMap.get(sbFrame.frameLabel);
              if (savedFrame) {
                return {
                  ...sbFrame,
                  id: savedFrame.id || sbFrame.id,
                  prompt: savedFrame.prompt || sbFrame.prompt,
                  backgroundId: savedFrame.backgroundId || sbFrame.backgroundId,
                  refFrame: savedFrame.refFrame || sbFrame.refFrame,
                  imageUrl: savedFrame.imageRef || null, // Don't fall back to sbFrame.imageUrl
                  imageUpdatedAt: savedFrame.imageUpdatedAt || (savedFrame.imageRef ? Date.now() : undefined), // For cache busting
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
                    imagePromptEnd: clip.imagePromptEnd,
                    videoPrompt: clip.videoPrompt,
                    soraVideoPrompt: clip.soraVideoPrompt,
                    backgroundPrompt: clip.backgroundPrompt,
                    backgroundId: clip.backgroundId,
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
                  if (clip.imagePrompt) {
                    fbFrames.push({
                      id: uuidv4(),
                      sceneIndex,
                      clipIndex,
                      clipUid: clip.clipUid,
                      frameLabel: clip.imagePromptEnd ? `${shotGroup}A` : `${shotGroup}`,
                      frameNumber: clip.imagePromptEnd ? `${frameNumber}A` : frameNumber,
                      shotGroup,
                      prompt: clip.imagePrompt,
                      backgroundId: clip.backgroundId || "",
                      refFrame: "",
                      imageUrl: clip.imageRef || null,
                      imageBase64: null,
                      status: clip.imageRef ? "completed" : "pending",
                      isLoading: false,
                      remixPrompt: "",
                      remixImageUrl: null,
                      remixImageBase64: null,
                      hasDrawingEdits: false,
                      editedImageUrl: null,
                      story: clip.story,
                    });
                  }
                  if (clip.imagePromptEnd) {
                    fbFrames.push({
                      id: uuidv4(),
                      sceneIndex,
                      clipIndex,
                      clipUid: clip.clipUid,
                      frameLabel: `${shotGroup}B`,
                      frameNumber: `${frameNumber}B`,
                      shotGroup,
                      prompt: clip.imagePromptEnd,
                      backgroundId: clip.backgroundId || "",
                      refFrame: "",
                      imageUrl: null,
                      imageBase64: null,
                      status: "pending",
                      isLoading: false,
                      remixPrompt: "",
                      remixImageUrl: null,
                      remixImageBase64: null,
                      hasDrawingEdits: false,
                      editedImageUrl: null,
                      story: clip.story,
                    });
                  }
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
                backgroundId: sf.backgroundId,
                refFrame: sf.refFrame,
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
        setIsLoadingData(false);
      }
    };

    loadData();
  }, [currentStage, currentProjectId, isContextLoading, hasLoaded, loadAssets, loadFramesFromStoryboard, setStageResult, settings, t]);

  // Group frames by scene, with cuts flattened and numbered sequentially within
  // the scene (matching the storyboard's 씬 / 컷 hierarchy) rather than by the
  // old per-clip shotGroup + A/B pairing.
  const groupedByScene = useMemo(() => {
    const byScene = new Map<number, ImageGenFrame[]>();
    frames.forEach((frame) => {
      const arr = byScene.get(frame.sceneIndex) ?? [];
      arr.push(frame);
      byScene.set(frame.sceneIndex, arr);
    });
    return Array.from(byScene.entries())
      .sort((a, b) => a[0] - b[0])
      .map(([sceneIndex, sceneFrames]) => {
        const sorted = [...sceneFrames].sort(
          (a, b) => a.clipIndex - b.clipIndex || a.frameLabel.localeCompare(b.frameLabel)
        );
        return {
          sceneIndex,
          // One-line scene description from the story adaptation; the first frame's
          // image prompt is only a fallback for scenes without adaptation data.
          synopsis:
            partScriptScenes[sceneIndex]?.narrativeBeat?.trim() ||
            partScriptScenes[sceneIndex]?.sceneTitle?.trim() ||
            sorted.find((f) => f.prompt?.trim())?.prompt?.trim() ||
            '',
          cuts: sorted.map((frame, i) => ({ cutNumber: i + 1, frame })),
        };
      });
  }, [frames, partScriptScenes]);

  // Flat scene/cut order for the detail-view cut navigator (left column).
  const flatCuts = useMemo(
    () => groupedByScene.flatMap((scene) => scene.cuts.map((c) => ({ ...c, sceneIndex: scene.sceneIndex }))),
    [groupedByScene]
  );
  const detailFrame = detailFrameId ? frames.find((f) => f.id === detailFrameId) ?? null : null;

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

        // Cross-episode continuity anchor (#559/#562): opening frame of a
        // 'continues' episode gets the predecessor's terminal frame injected as
        // a reference image. A 'recap' episode falls back to the same behavior
        // when the predecessor has no final clip to insert verbatim.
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

        // Build full prompt (matching reference app format)
        let fullPrompt = "";
        if (continuityHint) {
          fullPrompt += continuityHint;
        }
        if (settings.stylePrompt) {
          fullPrompt += `STYLE: ${settings.stylePrompt.trim()}\n`;
        }
        fullPrompt += `SCENE: ${frame.prompt.trim()}`;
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
              ...(frame.clipUid !== undefined && { clipUid: frame.clipUid }),
              frameLabel: frame.frameLabel,
              frameNumber: frame.frameNumber,
              shotGroup: frame.shotGroup,
              prompt: frame.prompt,
              backgroundId: frame.backgroundId,
              refFrame: frame.refFrame,
              imageRef: imageUrl,
              imageUpdatedAt,
              status: "completed",
              remixPrompt: frame.remixPrompt || "",
              remixImageRef: frame.remixImageUrl || null,
              editedImageRef: frame.editedImageUrl || null,
            });
            savedToFirestore = true;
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
    [isAdult, frames, backgroundAssets, characterAssets, localAssets, settings, customApiKey, currentProjectId, currentProject, toast, setStageResult, trackImageGeneration, t]
  );

  // Upload a user-supplied image as a frame's image, skipping generation.
  // Persists the same way generateFrame does (S3 frame key + saveImageGenFrame).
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
          // Same S3 key as a generated frame, so this overwrites any prior image
          imageUrl = await uploadImageGenFrameImage(currentProjectId, frameId, imageBase64, mimeType);
          // An upload replaces the frame outright, so a remix of the old image is stale
          if (frame.remixImageUrl) {
            try {
              await deleteImageGenRemixImage(currentProjectId, frameId);
            } catch (error) {
              console.warn(`[ImageGen] Failed to delete stale remix image:`, error);
            }
          }
          await saveImageGenFrame(currentProjectId, frameId, {
            sceneIndex: frame.sceneIndex,
            clipIndex: frame.clipIndex,
            ...(frame.clipUid !== undefined && { clipUid: frame.clipUid }),
            frameLabel: frame.frameLabel,
            frameNumber: frame.frameNumber,
            shotGroup: frame.shotGroup,
            prompt: frame.prompt,
            backgroundId: frame.backgroundId,
            refFrame: frame.refFrame,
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

      await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, successfulAssets);

      // Save all frames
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

  // Apply from storyboard - creates fresh frames and saves to Firestore
  const handleApplyFromStoryboard = useCallback(async () => {
    const storyboardFrames = loadFramesFromStoryboard();
    if (storyboardFrames.length === 0) {
      return;
    }

    // Create fresh frames WITHOUT images (like BgSheetGenerator)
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

    // Persist to Firestore immediately so frames survive refresh
    if (currentProjectId) {
      try {
        // Clear existing frames first (like BgSheetGenerator does)
        await clearImageGen(currentProjectId);

        // Save each frame to Firestore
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

  // Run a remix edit on a frame's current image. This was previously wired to
  // a no-op (`onRemix={() => {}}` in renderFrame) — the UI/state/upload
  // helpers (uploadImageGenRemixImage, remixPrompt/remixImageUrl fields) all
  // existed already, but nothing actually called the edit API. Reuses the
  // same reference-image pattern generateFrame uses for backgrounds: fetch
  // the current image as base64 via the image-proxy, then send it alongside
  // the remix prompt to /api/nano_banana as an image-to-image edit.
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
        await saveImageGenMeta(currentProjectId, settings.stylePrompt, settings.aspectRatio, localAssetsForFirestore);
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
      const bgSheetIds = new Set(backgroundAssets.flatMap((bg) => bg.angles?.map((angle) => angle.angle) || []));
      return localAssets.filter((a) => a.category === "background" && !bgSheetIds.has(a.id));
    },
    [localAssets, backgroundAssets]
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

  const renderFrame = (frame: ImageGenFrame, cutNumber?: number) => (
    <div key={frame.id} className="relative rounded-xl overflow-hidden">
      {cutNumber !== undefined && (
        <span className="absolute top-2 left-2 z-20 px-1.5 py-0.5 rounded bg-black/70 text-[10px] font-semibold text-slate-300 pointer-events-none">
          {t("imagegen_cut")} {cutNumber}
        </span>
      )}
      <FrameCard
        frame={frame}
        onPromptChange={handlePromptChange}
        onRemixPromptChange={handleRemixPromptChange}
        onBgChange={handleBgChange}
        onRefChange={handleRefChange}
        onGenerate={generateFrame}
        onUpload={uploadFrameImage}
        onRemix={handleRemix}
        onEdit={() => {}}
        onDownload={handleDownload}
        onOpenModal={setSelectedImageUrl}
        isBatchRunning={isBatchRunning}
        globalIdx={frames.indexOf(frame)}
        characterAssets={characterAssets}
        layout={viewMode === "list" ? "split" : "stacked"}
      />
    </div>
  );

  // Grid mode: image-only thumbnail. Click opens the focused single-cut
  // editor (detailFrameId) instead of editing inline.
  const renderThumbnail = (frame: ImageGenFrame, cutNumber: number) => (
    <button
      key={frame.id}
      type="button"
      onClick={() => setDetailFrameId(frame.id)}
      className="group relative rounded-xl overflow-hidden border text-left transition-colors border-white/10 hover:border-white/25"
    >
      <div className="aspect-video bg-black/30 flex items-center justify-center">
        {frame.isLoading ? (
          <Loader2 className={`w-5 h-5 animate-spin ${frame.status === 'retrying' ? 'text-orange-400' : 'text-[#619CD1]'}`} />
        ) : frame.imageUrl ? (
          <img
            src={frame.imageUrl.startsWith("data:") ? frame.imageUrl : `${frame.imageUrl}${frame.imageUpdatedAt ? `?t=${frame.imageUpdatedAt}` : ""}`}
            alt={`Cut ${cutNumber}`}
            className="w-full h-full object-cover"
          />
        ) : (
          <ImageIcon className="w-6 h-6 text-slate-700" strokeWidth={1.25} />
        )}
      </div>
      {/* Empty tile: hover/keyboard-focus reveals a one-click generate. The
          tile itself (anywhere else) still opens the detail editor. */}
      {!frame.imageUrl && !frame.isLoading && (
        <span
          role="button"
          tabIndex={0}
          aria-disabled={isBatchRunning}
          onClick={(e) => {
            e.stopPropagation();
            if (!isBatchRunning) generateFrame(frame.id);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              e.stopPropagation();
              if (!isBatchRunning) generateFrame(frame.id);
            }
          }}
          className={`absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#619CD1] text-white text-xs font-medium shadow-lg opacity-0 group-hover:opacity-100 focus:opacity-100 transition-opacity hover:bg-[#4A84BA] ${isBatchRunning ? "pointer-events-none !opacity-40" : ""}`}
        >
          <Wand2 className="w-3.5 h-3.5" />
          {t("imagegen_hover_generate")}
        </span>
      )}
      <span className="absolute top-2 left-2 px-1.5 py-0.5 rounded bg-black/70 text-[10px] font-semibold text-slate-300 pointer-events-none">
        {t("imagegen_cut")} {cutNumber}
      </span>
      {/* "클락 인"(finalize) indicator hidden (#5 backlog) — toggleFinalizedImage
          state is untouched, just not surfaced as a control here. */}
    </button>
  );

  return (
    <div className="flex flex-col lg:flex-row gap-6 w-full">
      {/* Settings now render into the pipeline's own left sidebar instead of a
          second, redundant sidebar-shaped column inside this stage. */}
      <StageSidebarPortal>
      <div className="space-y-4">
        {/* Style Section */}
        <div className="bg-white/[0.04] rounded-xl p-4 border border-white/[0.08]">
          <label className="text-[10px] font-bold text-white/45 uppercase tracking-wider block mb-2">
            {t("imagegen_style_prompt")}
          </label>
          <textarea
            value={settings.stylePrompt}
            onChange={(e) => setSettings((prev) => ({ ...prev, stylePrompt: e.target.value }))}
            placeholder={t("imagegen_style_prompt_placeholder")}
            className="w-full h-20 bg-black/40 border border-white/[0.12] rounded-lg p-3 text-sm text-white/90 placeholder-white/35 focus:border-[#619CD1] focus:ring-1 focus:ring-[#619CD1] outline-none resize-none"
          />
        </div>

        {/* Aspect Ratio */}
        <div className="bg-white/[0.04] rounded-xl p-4 border border-white/[0.08]">
          <label className="text-[10px] font-bold text-white/45 uppercase tracking-wider block mb-2">
            {t("imagegen_aspect_ratio")}
          </label>
          <div className="grid grid-cols-3 gap-2">
            {aspectRatios.map((r) => (
              <button
                key={r.value}
                onClick={() => setSettings((prev) => ({ ...prev, aspectRatio: r.value as ImageGenAspectRatio }))}
                className={`py-2 text-[10px] font-bold rounded-lg border transition-all ${
                  settings.aspectRatio === r.value
                    ? "bg-[#619CD1]/[0.12] text-[#8DB9E3] border-[#619CD1]/40"
                    : "bg-white/[0.04] text-white/55 border-white/[0.08] hover:bg-white/[0.07] hover:border-white/[0.14]"
                }`}
              >
                {t(r.labelKey)}
              </button>
            ))}
          </div>
        </div>

        {/* CSV Import Panel removed (#5 backlog) — imagegen_batch_start and this
            CSV storyboard importer both went unused once character-setup no
            longer force-generates the whole set on entry. */}

        {/* Character & Prop Assets */}
        <div className="bg-white/[0.04] rounded-xl p-4 border border-white/[0.08]">
          <div className="flex justify-between items-center mb-3">
            <h3 className="text-[10px] font-black text-white/55 uppercase tracking-wider">
              {t("imagegen_characters_props")} ({visibleCharacterAssets.length + localCharacterAssets.length})
            </h3>
            <label className="cursor-pointer bg-[#619CD1] text-white text-[9px] font-black px-3 py-1 rounded-full hover:bg-[#4A85BA] transition-colors">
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
            <p className="text-[10px] text-white/45 italic text-center py-2">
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
                    className={`bg-white/[0.04] rounded-lg overflow-hidden border group relative ${
                      replaced ? "border-green-500" : "border-white/[0.08]"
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
                        <div className="w-full h-full flex items-center justify-center bg-white/[0.06]">
                          <span className="text-[10px] text-white/45">{t("imagegen_no_img")}</span>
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
                    <div className={`px-1 py-0.5 bg-white/[0.04] border-t ${replaced ? "border-green-500" : "border-white/[0.08]"}`}>
                      <span className="text-[8px] text-white/70 font-bold truncate block">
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
                    className="bg-white/[0.04] rounded-lg overflow-hidden border border-[#619CD1]/40 group relative"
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
                    <div className="px-1 py-0.5 bg-white/[0.04] border-t border-[#619CD1]/40">
                      <span className="text-[8px] text-white/70 font-bold truncate block">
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
        <div className="bg-white/[0.04] rounded-xl p-4 border border-white/[0.08]">
          <div className="flex justify-between items-center mb-3">
            <h3 className="text-[10px] font-black text-white/55 uppercase tracking-wider">
              {t("imagegen_backgrounds")} ({backgroundAssets.reduce((acc, bg) => acc + (bg.angles?.length || 0), 0) + localBackgroundAssets.length})
            </h3>
            <label className="cursor-pointer bg-[#619CD1] text-white text-[9px] font-black px-3 py-1 rounded-full hover:bg-[#4A85BA] transition-colors">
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
            <p className="text-[10px] text-white/45 italic text-center py-2">
              {t("imagegen_no_backgrounds")}
            </p>
          ) : (
            <div className="grid grid-cols-3 gap-2 max-h-48 overflow-y-auto no-scrollbar">
              {/* Stage 4 backgrounds */}
              {(() => {
                // Sort backgrounds by name (same as BgSheetGenerator) to compute consistent slot labels
                const sortedBgs = [...backgroundAssets].sort((a, b) =>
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
                      className={`bg-white/[0.04] rounded-lg overflow-hidden border group relative ${
                        replaced ? "border-green-500" : "border-white/[0.08]"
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
                          <div className="w-full h-full flex items-center justify-center bg-white/[0.06]">
                            <span className="text-[8px] text-white/45">{t("imagegen_no_img")}</span>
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
                      <div className={`px-1 py-0.5 bg-white/[0.04] border-t ${replaced ? "border-green-500" : "border-white/[0.08]"}`}>
                        <span className="text-[8px] text-white/70 font-bold truncate block">
                          {slotLabel}
                        </span>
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
                    className="bg-white/[0.04] rounded-lg overflow-hidden border border-[#619CD1]/40 group relative"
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
                    <div className="px-1 py-0.5 bg-white/[0.04] border-t border-[#619CD1]/40">
                      <span className="text-[8px] text-white/70 font-bold truncate block">
                        {asset.id}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Batch Controls + Progress Bar removed (#5 backlog) — 배치 스타트 deleted;
            each frame generates individually from its own card now. */}

        {/* Save Action */}
        <button
          onClick={handleSaveSettings}
          className="w-full py-2 bg-[#619CD1] text-white text-[10px] font-bold rounded-lg hover:bg-[#4A85BA] transition-colors"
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
      </StageSidebarPortal>

      {/* Storyboard — now the sole column since settings moved to the pipeline sidebar */}
      <div className="flex-1 min-w-0 bg-[#0B0B0D] rounded-2xl border border-white/10 h-[calc(100vh-18rem)] min-h-[480px] flex flex-col">
        {/* Sticky Header */}
        <div className="flex-shrink-0 bg-[#0B0B0D]/95 backdrop-blur-md border-b border-white/10 px-5 py-3.5">
          <MissingSheetsNotice
            ready={hasLoaded && !isLoadingData}
            prompts={frames.map((f) => f.prompt)}
            assets={[...characterAssets, ...localAssets.filter((a) => a.category === "character" && !a.isRemoved)]}
          />
          <div className="flex justify-between items-center gap-3">
            <h2 className="text-base font-semibold text-slate-100">
              {t("imagegen_storyboard")}
            </h2>
            <div className="flex items-center gap-2.5">
              <div className="flex items-center gap-0.5 bg-white/5 p-1 rounded-lg border border-white/10">
                {([
                  { mode: "grid" as const, icon: LayoutGrid, labelKey: "imagegen_view_grid" as const },
                  { mode: "list" as const, icon: ListIcon, labelKey: "imagegen_view_list" as const },
                  { mode: "kanban" as const, icon: Kanban, labelKey: "imagegen_view_kanban" as const },
                ]).map((v) => (
                  <button
                    key={v.mode}
                    type="button"
                    onClick={() => setViewMode(v.mode)}
                    title={t(v.labelKey)}
                    className={`p-1.5 rounded-md transition-colors ${
                      viewMode === v.mode
                        ? "bg-[#619CD1] text-white"
                        : "text-slate-500 hover:text-slate-200 hover:bg-white/5"
                    }`}
                  >
                    <v.icon className="w-3.5 h-3.5" />
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={() => setStoryboardViewerOpen(true)}
                title={t("sbv_open_hint")}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/[0.07] hover:bg-white/[0.12] border border-white/[0.12] text-white/90 text-xs font-medium transition-colors"
              >
                <FileText className="w-3.5 h-3.5" />
                {t("sbv_open_button")}
              </button>
              <button
                type="button"
                onClick={() => void handleDownloadAll()}
                disabled={isZipping || !frames.some((f) => f.imageUrl || f.imageBase64)}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/[0.07] hover:bg-white/[0.12] disabled:opacity-40 disabled:cursor-not-allowed border border-white/[0.12] text-white/90 text-xs font-medium transition-colors"
              >
                {isZipping ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
                {isZipping ? t("imagegen_zip_downloading") : t("imagegen_zip_download")}
              </button>
              {currentProjectId && thumbnailClips.length > 0 && (
                <button
                  onClick={() => setIsThumbnailDialogOpen(true)}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#619CD1] hover:bg-[#4A84BA] text-white text-[13px] font-medium transition-colors"
                >
                  <ImageIcon className="w-3.5 h-3.5" />
                  {t("imagegen_thumbnail_creator")}
                </button>
              )}
              <button
                onClick={() => {
                  setFrames([]);
                  setStageResult(7, null);
                }}
                className="p-2 text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 rounded-lg transition-colors"
                title={t("imagegen_clear_all_frames")}
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>

        {/* Frames Content */}
        {detailFrame ? (
          <div className="flex flex-1 min-h-0">
            {/* Cut navigator — scroll through every cut while staying in the editor */}
            <div className="w-56 shrink-0 border-r border-white/10 flex flex-col min-h-0">
              <div className="px-4 py-3 border-b border-white/10 flex items-center justify-between shrink-0">
                <span className="text-xs font-semibold text-slate-300">{t("imagegen_all_cuts")}</span>
                <span className="text-[11px] text-slate-600">
                  {flatCuts.findIndex((c) => c.frame.id === detailFrame.id) + 1}/{flatCuts.length}
                </span>
              </div>
              <div className="flex-1 overflow-y-auto no-scrollbar p-2 space-y-1.5">
                {flatCuts.map(({ sceneIndex, cutNumber, frame }) => (
                  <button
                    key={frame.id}
                    type="button"
                    onClick={() => setDetailFrameId(frame.id)}
                    className={`w-full flex flex-col gap-1 rounded-lg p-1.5 border text-left transition-colors ${
                      frame.id === detailFrame.id ? 'border-[#619CD1] bg-[#619CD1]/10' : 'border-transparent hover:bg-white/5'
                    }`}
                  >
                    <span className="text-[10px] font-medium text-slate-400 px-0.5">
                      {t("imagegen_scene")} {sceneIndex + 1}/{t("imagegen_cut")} {cutNumber}
                    </span>
                    <div className="aspect-video rounded overflow-hidden bg-black/30 flex items-center justify-center">
                      {frame.imageUrl ? (
                        <img
                          src={frame.imageUrl.startsWith("data:") ? frame.imageUrl : `${frame.imageUrl}${frame.imageUpdatedAt ? `?t=${frame.imageUpdatedAt}` : ""}`}
                          alt={`Cut ${cutNumber}`}
                          className="w-full h-full object-cover"
                        />
                      ) : (
                        <ImageIcon className="w-4 h-4 text-slate-700" strokeWidth={1.25} />
                      )}
                    </div>
                  </button>
                ))}
              </div>
            </div>

            {/* Focused single-cut editor */}
            <div className="flex-1 min-w-0 flex flex-col min-h-0">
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
              {/* GPT-style edit layout (#5 backlog): large image on the left, a
                  chat-style edit panel on the right — the remix prompt/result
                  read as a single conversation turn instead of a collapsible
                  box buried under the original prompt/story fields. */}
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
                        <Loader2 className={`w-6 h-6 animate-spin ${detailFrame.status === 'retrying' ? 'text-orange-400' : 'text-[#619CD1]'}`} />
                        {detailFrame.status === 'retrying' && (
                          <span className="text-[11px] text-orange-400 font-medium">{t("imagegen_retrying")}</span>
                        )}
                      </div>
                    ) : (detailFrame.remixImageUrl || detailFrame.imageUrl) ? (
                      <img
                        src={
                          (() => {
                            const url = detailFrame.remixImageUrl || detailFrame.imageUrl!;
                            return url.startsWith("data:") ? url : `${url}${!detailFrame.remixImageUrl && detailFrame.imageUpdatedAt ? `?t=${detailFrame.imageUpdatedAt}` : ""}`;
                          })()
                        }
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
                    <label
                      className={`shrink-0 p-2.5 text-slate-400 hover:text-white hover:bg-slate-700 rounded-lg transition-colors ${
                        isBatchRunning || detailFrame.isLoading ? "opacity-40 cursor-not-allowed pointer-events-none" : "cursor-pointer"
                      }`}
                      title={t("imagegen_upload_frame")}
                    >
                      <Upload className="w-4 h-4" />
                      <input
                        type="file"
                        accept="image/*"
                        className="hidden"
                        disabled={isBatchRunning || detailFrame.isLoading}
                        onChange={(e) => {
                          const file = e.target.files?.[0];
                          if (file) void uploadFrameImage(detailFrame.id, file);
                          e.target.value = "";
                        }}
                      />
                    </label>
                    {(detailFrame.remixImageUrl || detailFrame.imageUrl) && (
                      <button
                        onClick={() => handleDownload(detailFrame.id, !!detailFrame.remixImageUrl)}
                        className="shrink-0 p-2.5 text-slate-400 hover:text-white hover:bg-slate-700 rounded-lg transition-colors"
                        title={t("imagegen_download")}
                      >
                        <Download className="w-4 h-4" />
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
                    {detailFrame.remixPrompt && (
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

                  {/* Chat-style input bar — always visible once an image exists */}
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
          </div>
        ) : (
        <div className="p-6 space-y-6 overflow-y-auto flex-1 thin-scrollbar">
          {groupedByScene.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-20">
              <ImageIcon className="w-14 h-14 text-slate-700" strokeWidth={1.25} />
              <h2 className="text-sm font-semibold text-slate-400 mt-4">
                {t("imagegen_no_frames")}
              </h2>
              <p className="text-sm text-slate-600 mt-1 text-center">
                {t("imagegen_no_frames_hint")}
              </p>
              <button
                onClick={handleApplyFromStoryboard}
                disabled={!getStageResult(4)}
                className="mt-6 px-6 py-2.5 bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-slate-700 disabled:text-slate-500 disabled:cursor-not-allowed text-white text-sm font-medium rounded-lg transition-colors flex items-center justify-center gap-2"
              >
                <Sparkles className="w-4 h-4" />
                {t("imagegen_apply_from_storyboard")}
              </button>
              {!getStageResult(4) && (
                <p className="text-xs text-slate-600 mt-2">
                  {t("imagegen_apply_disabled_hint")}
                </p>
              )}
            </div>
          ) : viewMode === "kanban" ? (
            <div className="flex gap-4 overflow-x-auto h-full pb-2 thin-scrollbar">
              {groupedByScene.map((scene, sceneIdx) => (
                <div
                  key={scene.sceneIndex}
                  className="w-72 shrink-0 flex flex-col rounded-xl bg-white/[0.03] border border-white/10 overflow-hidden"
                >
                  <div className={`flex flex-col gap-1 px-4 py-2.5 border-b border-white/10 border-l-2 shrink-0 ${getShotColor(sceneIdx)}`}>
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-slate-300">{t("imagegen_scene")} {scene.sceneIndex + 1}</span>
                      <span className="text-[11px] text-slate-600 ml-auto">{scene.cuts.length}</span>
                    </div>
                    {scene.synopsis && (
                      <p
                        ref={(el) => synopsisReading.registerNode(el, scene.synopsis, "video")}
                        className="text-[11px] text-slate-500 line-clamp-2"
                      >
                        {humanizeIdTokens(synopsisReading.getDisplay(scene.synopsis, undefined).text)}
                      </p>
                    )}
                  </div>
                  <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3 thin-scrollbar [&>*]:shrink-0">
                    {scene.cuts.map(({ cutNumber, frame }) => renderFrame(frame, cutNumber))}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            groupedByScene.map((scene, sceneIdx) => (
              <div
                key={scene.sceneIndex}
                className="rounded-xl bg-white/[0.03] border border-white/10 overflow-hidden"
              >
                {/* Scene Header */}
                <div className={`flex flex-col gap-1 px-4 py-2.5 border-b border-white/10 border-l-2 ${getShotColor(sceneIdx)}`}>
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold text-slate-300">{t("imagegen_scene")} {scene.sceneIndex + 1}</span>
                    <span className="text-[11px] text-slate-600 ml-auto">{scene.cuts.length}</span>
                  </div>
                  {scene.synopsis && (
                    <p
                      ref={(el) => synopsisReading.registerNode(el, scene.synopsis, "video")}
                      className="text-[11px] text-slate-500 truncate"
                    >
                      {humanizeIdTokens(synopsisReading.getDisplay(scene.synopsis, undefined).text)}
                    </p>
                  )}
                </div>

                {/* Cuts */}
                <div className={`grid gap-3 p-4 ${viewMode === "list" ? "grid-cols-1" : "grid-cols-3 xl:grid-cols-4"}`}>
                  {scene.cuts.map(({ cutNumber, frame }) =>
                    viewMode === "grid" ? renderThumbnail(frame, cutNumber) : renderFrame(frame, cutNumber)
                  )}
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

      {/* Thumbnail Creator Dialog */}
      {isThumbnailDialogOpen && currentProjectId && typeof document !== "undefined" && createPortal(
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/80 p-4"
          onClick={() => setIsThumbnailDialogOpen(false)}
        >
          <div
            className="w-full max-w-5xl max-h-[90vh] overflow-y-auto relative"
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
