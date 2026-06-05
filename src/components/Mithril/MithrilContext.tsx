"use client";

import { createContext, useContext, useState, useCallback, useEffect, useMemo, ReactNode, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import type { Scene, VoicePrompt, CharacterIdSummary } from "./StoryboardGenerator/types";
import type { BgSheetResultMetadata } from "./BgSheetGenerator/types";
import type { CharacterSheetResultMetadata, Character } from "./CharacterSheetGenerator/types";
import type { PropDesignerResultMetadata, Prop, DetectedId, PropDesignerSettings } from "./PropDesigner/types";
import { useProject } from "@/contexts/ProjectContext";
import { ProjectType, getTotalStages, isValidStage, getDefaultProjectType, getPipelineStages, isPipelineStage, getStageConfig } from "./config/projectTypes";

// Story Splitter orchestrator
import {
  subscribeToProjectStorySplitterJobs,
  mapStorySplitterJobToUpdate,
  JobQueueDocument,
  StorySplitterJobUpdate,
  // Storyboard orchestrator
  subscribeToProjectStoryboardJobs,
  mapStoryboardJobToUpdate,
  StoryboardJobUpdate,
  // Direction analysis orchestrator
  subscribeToProjectDirectionAnalysisJobs,
  mapDirectionAnalysisJobToUpdate,
} from "./services/firestore/jobQueue";

// Story Adaptation Firestore service
import {
  getStoryAdaptation,
  getStoryAdaptations,
  saveStoryAdaptation,
  deleteStoryAdaptation,
  type AdaptedScene,
} from "./services/firestore/storyAdaptation";

// Firestore services
import {
  getMetadata,
  updateCurrentStage as updateCurrentStageFirestore,
  getChapter,
  getStorySplits,
  saveStorySplits,
  deleteStorySplits,
  updateStorySplitsJobId,
  getCharacterSheetSettings,
  getCharacters,
  saveCharacterSheetSettings,
  saveCharacter,
  clearCharacterSheet,
  getBgSheetSettings,
  getBackgrounds,
  saveBgSheetSettings,
  saveBackground,
  clearBgSheet,
  getStoryboardMeta,
  getScenes,
  getClips,
  getVoicePrompts,
  saveStoryboardMeta,
  saveScene,
  saveClip,
  saveVoicePrompts,
  updateStoryboardJobId,
  updateClipField as updateClipFieldFirestore,
  clearStoryboard,
  // Part-namespaced storyboard functions
  getAvailablePartIndices,
  loadStoryboardPart,
  savePartMeta,
  savePartVoicePrompts,
  savePartScene,
  savePartClip,
  updatePartClipField as updatePartClipFieldFirestore,
  clearStoryboardPart,
  // ImageGen (Stage 7)
  getImageGenMeta,
  getImageGenFrames,
  // PropDesigner (Stage 5)
  getPropDesignerSettings,
  getProps,
  getDetectedIds,
  savePropDesignerSettings,
  saveProp,
  updateProp,
  updateBackground,
  saveDetectedIds,
  clearPropDesigner,
  pushPropsToAssets as pushPropsToAssetsFirestore,
  pushBgsToAssets as pushBgsToAssetsFirestore,
  // Image-to-Video: Stage 1 - ImageSplitter
  getImageSplitterMeta,
  getMangaPages,
  getMangaPanels,
} from "./services/firestore";
import type { UploadType, StoryAdaptationDocument } from "./services/firestore/types";
import { deleteAllBackgroundImages, uploadDataset } from "./services/s3";
import { buildD1, buildD2 } from "./services/datasets/transform";
import type { PendingDataset } from "./services/datasets/types";
import { evaluateD1Semantics } from "./services/datasets/evaluate";
import { repairD1 } from "./services/datasets/repair";
import { extractExamplesFromD1, approveExample } from "./services/examples";

const TOTAL_STAGES = 8;

// Editable clip field type (shared across components)
export type EditableClipField = 'imagePrompt' | 'imagePromptEnd' | 'imagePromptA' | 'imagePromptB' | 'imagePromptC' | 'imagePromptD' | 'attentionDevice' | 'attentionAction' | 'attentionExpression' | 'attentionMood' | 'videoPrompt' | 'videoPromptA' | 'videoPromptB' | 'videoPromptC' | 'videoPromptD' | 'dialogue' | 'dialogueEn' | 'sfx' | 'sfxEn' | 'bgm' | 'bgmEn' | 'story' | 'soraVideoPrompt' | 'veoVideoPrompt' | 'pixAiPrompt' | 'narration' | 'narrationEn' | 'trailerScriptKo' | 'trailerScriptEn' | 'backgroundId' | 'backgroundPrompt' | 'backgroundIdA' | 'backgroundIdB' | 'backgroundIdC' | 'backgroundIdD';

// Types for Story Splitter
interface Cliffhanger {
  sentence: string;
  reason: string;
}

interface PartWithAnalysis {
  text: string;
  cliffhangers: Cliffhanger[];
}

interface SplitResult {
  parts: PartWithAnalysis[];
}

interface StorySplitterState {
  isLoading: boolean;
  error: string | null;
  result: SplitResult | null;
}

// Types for Story Adaptation (Stage 4a)
interface StoryAdaptationState {
  isGenerating: boolean;
  error: string | null;
  result: StoryAdaptationDocument | null;
  activePartIndex: number;
  parts: Record<number, StoryAdaptationDocument>;
}

// Types for Storyboard Generator
type StoryboardPartData = {
  scenes: Scene[];
  voicePrompts: VoicePrompt[];
  characterIdSummary?: CharacterIdSummary[];
  genre?: string;
};

interface StoryboardGeneratorState {
  isGenerating: boolean;
  error: string | null;
  // Convenience accessors — always reflect parts[activePartIndex]
  scenes: Scene[];
  voicePrompts: VoicePrompt[];
  characterIdSummary?: CharacterIdSummary[];
  genre?: string;
  // Multi-part state
  activePartIndex: number;
  parts: Record<number, StoryboardPartData>;
}

// Types for BgSheet Generator
interface BgSheetGeneratorState {
  isAnalyzing: boolean;
  error: string | null;
  result: BgSheetResultMetadata | null;
  activeBgPartIndex: number;
}

// Types for Character Sheet Generator
interface CharacterSheetGeneratorState {
  isAnalyzing: boolean;
  error: string | null;
  result: CharacterSheetResultMetadata | null;
}

// Types for Prop Designer Generator (Stage 5)
interface PropDesignerGeneratorState {
  isAnalyzing: boolean;
  error: string | null;
  result: PropDesignerResultMetadata | null;
}

interface BgSheetBackground {
  id: string;
  name: string;
  description: string;
  partIndex?: number;
  images: {
    angle: string;
    prompt: string;
    imageBase64: string;
    imageUrl?: string;  // S3 URL after upload
    isGenerating: boolean;
  }[];
}

const BACKGROUND_ANGLES = [
  "Front View",
  "Side View (Left)",
  "Side View (Right)",
  "Rear View",
  "Low Angle",
  "High Angle",
  "Wide Shot",
  "Close-up Detail",
];

interface GenerateStoryboardParams {
  sourceText: string;
  storyCondition: string;
  imageCondition: string;
  videoCondition: string;
  soundCondition: string;
  imageGuide: string;
  videoGuide: string;
  // New configuration parameters (from reference)
  targetTime?: string;
  customInstruction?: string;
  backgroundInstruction?: string;
  negativeInstruction?: string;
  videoInstruction?: string;
  // NSFW storyboard extra params
  imageInstruction?: string;
  clipCount?: string;
  // Trailer-specific params
  imagePromptQA?: string;
  selectedTrailerScript?: string;
  isTrailerMode?: boolean;
  // ID Converter location data
  detectedLocations?: Array<{ id: string; name: string; description: string }>;
  // Story Adaptation (Stage 4a) output
  adaptedScenes?: AdaptedScene[];
  // Genre (from Stage 4a adaptation) — drives production-template selection on the backend
  genre?: string;
  skipRag?: boolean;
}

// Types for shared state
interface MithrilContextProps {
  // Loading state
  isLoading: boolean;

  // Current project ID
  currentProjectId: string | null;

  // Project type
  projectType: ProjectType;
  totalStages: number;

  // Navigation
  currentStage: number;
  setCurrentStage: (stage: number) => void;
  goToNextStage: () => void;
  goToPreviousStage: () => void;

  // File management (Stage 1 - Upload Manager)
  uploadedFiles: File[];
  setUploadedFiles: (files: File[]) => void;
  addFile: (file: File) => void;
  removeFile: (index: number) => void;

  // Stage results (outputs that become inputs for other stages)
  stageResults: Record<number, unknown>;
  setStageResult: (stage: number, result: unknown) => void;
  getStageResult: (stage: number) => unknown;

  // Custom API Key for image generation (to avoid rate limits)
  customApiKey: string;
  setCustomApiKey: (key: string) => void;

  // Video API Key for video generation (separate from image gen)
  videoApiKey: string;
  setVideoApiKey: (key: string) => void;

  // Story Splitter (Stage 2)
  storySplitter: StorySplitterState;
  startStorySplit: (text: string, guidelines: string, numParts: number) => Promise<void>;
  clearStorySplit: () => void;

  // Story Adaptation (Stage 4a)
  storyAdaptation: StoryAdaptationState;
  saveStoryAdaptationResult: (data: Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>) => Promise<void>;
  clearStoryAdaptation: (partIndex?: number) => Promise<void>;
  setStoryAdaptationGenerating: (isGenerating: boolean, error?: string | null) => void;
  setStoryAdaptationActivePartIndex: (partIndex: number) => void;

  // Storyboard Generator (Stage 5)
  storyboardGenerator: StoryboardGeneratorState;
  startStoryboardGeneration: (params: GenerateStoryboardParams, partIndex?: number) => Promise<void>;
  splitStartEndFrames: () => Promise<void>;
  importStoryboard: (scenes: Scene[], voicePrompts: VoicePrompt[], characterIdSummary?: CharacterIdSummary[], genre?: string, partIndex?: number) => Promise<void>;
  clearStoryboardGeneration: (partIndex?: number) => Promise<void>;
  clearStoryboardError: () => void;
  cancelStoryboardGeneration: () => Promise<void>;
  updateClipPrompt: (sceneIndex: number, clipIndex: number, field: EditableClipField, value: string) => void;
  updateClipImageRef: (sceneIndex: number, clipIndex: number, imageRef: string) => void;
  getOriginalClipPrompt: (sceneIndex: number, clipIndex: number, field: EditableClipField) => string | null;
  setActiveStoryboardPartIndex: (partIndex: number) => void;
  getScenesForPart: (partIndex: number) => Scene[];
  getGeneratedPartIndices: () => number[];
  /** All story part indices — from StorySplitter result if available, else getGeneratedPartIndices(). Use this for tab rendering so all stages show the same set of parts. */
  getStoryPartIndices: () => number[];

  // BgSheet Generator (Stage 4)
  bgSheetGenerator: BgSheetGeneratorState;
  startBgSheetAnalysis: (text: string, styleKeyword: string, backgroundBasePrompt: string) => Promise<BgSheetBackground[]>;
  cancelBgSheetAnalysis: () => void;
  clearBgSheetAnalysis: () => void;
  setBgSheetResult: (result: BgSheetResultMetadata) => void;
  setActiveBgPartIndex: (index: number) => void;
  pushBgsToAssets: (partIndex: number) => Promise<void>;

  // Character Sheet Generator (Stage 3)
  characterSheetGenerator: CharacterSheetGeneratorState;
  startCharacterSheetAnalysis: (text: string, styleKeyword: string, characterBasePrompt: string) => Promise<Character[]>;
  clearCharacterSheetAnalysis: () => void;
  setCharacterSheetResult: (result: CharacterSheetResultMetadata) => void;

  // Prop Designer Generator (Stage 5)
  propDesignerGenerator: PropDesignerGeneratorState;
  setPropDesignerResult: (result: PropDesignerResultMetadata) => void;
  clearPropDesignerData: () => void;
  pushPropsToAssets: () => Promise<void>;
  renameProp: (propId: string, newName: string) => Promise<void>;
  unpushProp: (propId: string) => Promise<void>;
  unpushBg: (bgId: string, angle?: string) => Promise<void>;

  // Upload Type (novel vs chapter)
  uploadType: UploadType;
  setUploadType: (type: UploadType) => void;
  isStageSkipped: (stage: number) => boolean;

  // Reload data from Firestore
  reloadFromFirestore: () => Promise<void>;

  // Splitter crop event bus: ImageSplitter fires this after saving a re-crop;
  // PanelEditor listens and refreshes the affected workspace panel in-place.
  splitterCropUpdates: Array<{ pageIndex: number; panelIndex: number; s3Url: string; ts: number }>;
  notifySplitterCropSaved: (pageIndex: number, panelIndex: number, s3Url: string) => void;

  // Dataset (D1/D2) — built after each storyboard generation, pending user review
  pendingDataset: PendingDataset | null;
  pendingDatasets: PendingDataset[];
  approveDataset: (partIndex?: number) => Promise<void>;
  rejectDataset: (partIndex?: number) => void;
}

const MithrilContext = createContext<MithrilContextProps | undefined>(undefined);

function sortPendingDatasets(datasets: PendingDataset[]): PendingDataset[] {
  return [...datasets].sort((a, b) => a.partIndex - b.partIndex);
}

export const MithrilProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const { currentProject, currentProjectId } = useProject();
  const router = useRouter();
  const searchParams = useSearchParams();

  // Loading state
  const [isLoading, setIsLoading] = useState(true);

  // Project type state (loaded from project metadata)
  const [projectType, setProjectType] = useState<ProjectType>(getDefaultProjectType());

  // Calculate total stages based on project type
  const totalStages = useMemo(() => getTotalStages(projectType), [projectType]);

  // Helper: normalize a tool-only stage to a pipeline stage (e.g., stage 3 → stage 5)
  // Declared early because it's used by useEffects below.
  const normalizeStageForPipeline = useCallback((stage: number): number => {
    const stageConfig = getStageConfig(projectType, stage);
    // If stage exists but is tool-only, redirect to stage 5 (PropDesigner)
    if (stageConfig && !isPipelineStage(stageConfig)) {
      return 5;
    }
    // If the stage no longer exists (e.g. removed stage), fall back to the last pipeline stage.
    if (!stageConfig) {
      const pipelineStages = getPipelineStages(projectType);
      return pipelineStages[pipelineStages.length - 1]?.id ?? 1;
    }
    return stage;
  }, [projectType]);

  // Navigation state
  const [currentStage, setCurrentStageState] = useState(1);

  // Track if we've initialized from URL to avoid overwriting with Firestore value
  const initializedFromUrl = useRef(false);

  // Track if we're programmatically changing the URL (to avoid infinite loops)
  const isUpdatingUrl = useRef(false);

  // Sync project type from currentProject
  useEffect(() => {
    if (currentProject?.projectType) {
      setProjectType(currentProject.projectType);
    }
  }, [currentProject?.projectType]);

  // Initialize stage from URL on mount
  useEffect(() => {
    const stageParam = searchParams.get('stage');
    if (stageParam) {
      const stage = parseInt(stageParam, 10);
      if (!isNaN(stage) && isValidStage(projectType, stage)) {
        initializedFromUrl.current = true;
        // Normalize tool-only stages to a pipeline stage (e.g., stage 3 → 5)
        const normalized = normalizeStageForPipeline(stage);
        setCurrentStageState(normalized);
      }
    }
  }, [projectType, normalizeStageForPipeline]); // Re-run when projectType changes

  // Sync stage when URL changes (browser back/forward)
  useEffect(() => {
    const stageParam = searchParams.get('stage');
    if (stageParam && !isUpdatingUrl.current) {
      const stage = parseInt(stageParam, 10);
      if (!isNaN(stage) && isValidStage(projectType, stage)) {
        // Normalize tool-only stages to a pipeline stage
        const normalized = normalizeStageForPipeline(stage);
        if (normalized !== currentStage) {
          setCurrentStageState(normalized);
          // Also update Firestore
          if (currentProjectId) {
            updateCurrentStageFirestore(currentProjectId, normalized).catch(error => {
              console.error("Error updating current stage in Firestore:", error);
            });
          }
        }
      }
    }
  }, [searchParams, currentProjectId, projectType, normalizeStageForPipeline]); // Note: currentStage intentionally omitted to avoid loops

  // Custom API Key state
  const [customApiKey, setCustomApiKeyState] = useState<string>("");

  // Video API Key state (separate from image gen)
  const [videoApiKey, setVideoApiKeyState] = useState<string>("");

  // File management state
  const [uploadedFiles, setUploadedFiles] = useState<File[]>([]);

  // Stage results state
  const [stageResults, setStageResults] = useState<Record<number, unknown>>({});

  // Story Splitter state (Stage 2)
  const [storySplitter, setStorySplitter] = useState<StorySplitterState>({
    isLoading: false,
    error: null,
    result: null,
  });
  const [storySplitterJobId, setStorySplitterJobId] = useState<string | null>(null);
  const storySplitterJobIdRef = useRef<string | null>(null);
  const storySplitterPendingTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Story Adaptation state (Stage 4a)
  const [storyAdaptation, setStoryAdaptation] = useState<StoryAdaptationState>({
    isGenerating: false,
    error: null,
    result: null,
    activePartIndex: 0,
    parts: {},
  });

  // Storyboard Generator state (Stage 5)
  const [storyboardGenerator, setStoryboardGenerator] = useState<StoryboardGeneratorState>({
    isGenerating: false,
    error: null,
    scenes: [],
    voicePrompts: [],
    characterIdSummary: [],
    genre: undefined,
    activePartIndex: 0,
    parts: {},
  });
  const [storyboardJobId, setStoryboardJobId] = useState<string | null>(null);
  const [pendingDatasets, setPendingDatasets] = useState<PendingDataset[]>([]);
  const pendingDatasetProjectRef = useRef<string | null>(null);

  // Restore pendingDataset from sessionStorage when project loads
  useEffect(() => {
    if (!currentProjectId) return;
    if (pendingDatasetProjectRef.current === currentProjectId) return;
    pendingDatasetProjectRef.current = currentProjectId;
    try {
      const raw = sessionStorage.getItem(`mithril_pending_dataset_${currentProjectId}`);
      if (!raw) {
        setPendingDatasets([]);
        return;
      }

      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        setPendingDatasets(sortPendingDatasets(parsed as PendingDataset[]));
      } else if (parsed && typeof parsed === "object") {
        setPendingDatasets(sortPendingDatasets([parsed as PendingDataset]));
      } else {
        setPendingDatasets([]);
      }
    } catch {
      // ignore malformed session data
      setPendingDatasets([]);
    }
  }, [currentProjectId]);

  // Persist pendingDatasets to sessionStorage whenever it changes
  useEffect(() => {
    if (!currentProjectId) return;
    const key = `mithril_pending_dataset_${currentProjectId}`;
    if (pendingDatasets.length > 0) {
      try { sessionStorage.setItem(key, JSON.stringify(pendingDatasets)); } catch { /* quota exceeded */ }
    } else {
      sessionStorage.removeItem(key);
    }
  }, [pendingDatasets, currentProjectId]);

  const storyboardJobIdRef = useRef<string | null>(null);
  const storyboardPartIndexRef = useRef<number>(0);
  const storyboardInitialSnapshotRef = useRef(true);
  const storyboardProcessedJobIdsRef = useRef<Set<string>>(new Set());
  const directionAnalysisInitialSnapshotRef = useRef(true);
  const directionAnalysisProcessedJobIdsRef = useRef<Set<string>>(new Set());

  // Original storyboard for reset functionality
  const [originalStoryboard, setOriginalStoryboard] = useState<{ scenes: Scene[]; voicePrompts: VoicePrompt[]; characterIdSummary?: CharacterIdSummary[]; genre?: string } | null>(null);

  // BgSheet Generator state (Stage 4)
  const [bgSheetGenerator, setBgSheetGenerator] = useState<BgSheetGeneratorState>({
    isAnalyzing: false,
    error: null,
    result: null,
    activeBgPartIndex: 0,
  });
  const bgSheetAnalysisAbortRef = useRef<AbortController | null>(null);

  // Character Sheet Generator state (Stage 3)
  const [characterSheetGenerator, setCharacterSheetGenerator] = useState<CharacterSheetGeneratorState>({
    isAnalyzing: false,
    error: null,
    result: null,
  });

  // Prop Designer Generator state (Stage 5)
  const [propDesignerGenerator, setPropDesignerGenerator] = useState<PropDesignerGeneratorState>({
    isAnalyzing: false,
    error: null,
    result: null,
  });

  // Upload Type state (novel vs chapter - determines if Stage 2 is skipped)
  const [uploadType, setUploadTypeState] = useState<UploadType>('novel');

  // Setter for upload type (used by UploadManager when file is processed)
  const setUploadType = useCallback((type: UploadType) => {
    setUploadTypeState(type);
  }, []);

  // Check if a stage should be skipped based on upload type
  const isStageSkipped = useCallback((stage: number): boolean => {
    // Stage 2 (Story Splitter) is skipped when upload type is 'chapter'
    return stage === 2 && uploadType === 'chapter';
  }, [uploadType]);

  // Compute ordered list of pipeline stage IDs (excluding tool-only), respecting skipped stages
  const pipelineStageIds = useMemo(() => {
    return getPipelineStages(projectType)
      .map(s => s.id)
      .filter(id => !isStageSkipped(id));
  }, [projectType, isStageSkipped]);

  // Load data from Firestore when projectId changes
  const loadFromFirestore = useCallback(async () => {
    if (!currentProjectId) {
      setIsLoading(false);
      return;
    }

    setIsLoading(true);

    try {
      // Load project metadata (currentStage, customApiKey)
      const metadata = await getMetadata(currentProjectId);
      if (metadata) {
        // Only set stage from Firestore if URL didn't specify one
        if (!initializedFromUrl.current) {
          // Normalize tool-only stages (e.g., stage 3 → 5)
          const normalized = normalizeStageForPipeline(metadata.currentStage || 1);
          setCurrentStageState(normalized);
        }
        // API keys are intentionally not loaded from Firestore (kept in-memory only)
      }

      // Load chapter data (including uploadType)
      const chapterData = await getChapter(currentProjectId);
      if (chapterData) {
        // Load uploadType from chapter document (defaults to 'novel' for backward compatibility)
        setUploadTypeState(chapterData.uploadType || 'novel');
      }

      // Load story splitter data
      const storySplitsData = await getStorySplits(currentProjectId);
      if (storySplitsData && storySplitsData.parts) {
        // Handle backward compatibility: old format was string[], new format is PartWithAnalysis[]
        // Cast to unknown first to handle both formats
        const rawParts = storySplitsData.parts as unknown as (string | PartWithAnalysis)[];
        const normalizedParts = rawParts.map((part) => {
          // If part is a string (old format), convert to new format
          if (typeof part === 'string') {
            return { text: part, cliffhangers: [] };
          }
          // If part is already in new format, ensure cliffhangers array exists
          return {
            text: part.text || '',
            cliffhangers: part.cliffhangers || [],
          };
        });
        const splitResult = { parts: normalizedParts };
        setStorySplitter(prev => ({
          ...prev,
          result: splitResult,
        }));
        // Also set stageResult for components that read from it
        setStageResults(prev => ({ ...prev, 2: splitResult }));
      } else if (storySplitsData?.jobId) {
        // No results yet but there's an active job - restore tracking state
        storySplitterJobIdRef.current = storySplitsData.jobId;
        setStorySplitterJobId(storySplitsData.jobId);
        setStorySplitter(prev => ({
          ...prev,
          isLoading: true,
          error: null,
        }));

        // Manually fetch job status to handle the race condition where
        // the Firestore subscription fired before we restored the jobId
        try {
          const response = await fetch(`/api/story-splitter/orchestrator/status?jobId=${storySplitsData.jobId}`);

          if (!response.ok) {
            // Job no longer exists in the backend (404, etc.) - clear loading state
            storySplitterJobIdRef.current = null;
            setStorySplitterJobId(null);
            setStorySplitter(prev => ({ ...prev, isLoading: false, error: null }));
          } else {
            const jobStatus = await response.json();

            if (jobStatus.status === "completed" && jobStatus.parts) {
              // Job completed while we were away - update state with results
              storySplitterJobIdRef.current = null;
              setStorySplitterJobId(null);
              setStorySplitter({
                isLoading: false,
                error: null,
                result: { parts: jobStatus.parts },
              });
              setStageResults(prev => ({ ...prev, 2: { parts: jobStatus.parts } }));
            } else if (jobStatus.status === "failed") {
              // Job failed while we were away
              storySplitterJobIdRef.current = null;
              setStorySplitterJobId(null);
              setStorySplitter(prev => ({
                ...prev,
                isLoading: false,
                error: jobStatus.error || "Story splitting failed",
              }));
            } else if (jobStatus.status === "pending") {
              // Still pending — check if it's been sitting in queue too long
              const createdAt = jobStatus.createdAt ? new Date(jobStatus.createdAt).getTime() : 0;
              const ageMs = Date.now() - createdAt;
              if (ageMs > 45_000) {
                // Stale job from a previous session — cancel and clear
                try {
                  await fetch(`/api/story-splitter/orchestrator/cancel?jobId=${storySplitsData.jobId}`, { method: "POST" });
                } catch { /* best effort */ }
                storySplitterJobIdRef.current = null;
                setStorySplitterJobId(null);
                setStorySplitter(prev => ({
                  ...prev,
                  isLoading: false,
                  error: "A previous job timed out in queue. The backend worker may be unavailable. Please try again.",
                }));
              }
              // If fresh, keep loading state — subscription will handle updates
            }
            // If status is generating, keep loading state - subscription will handle updates
          }
        } catch (statusErr) {
          console.error("[MithrilContext] Error fetching story splitter job status:", statusErr);
          // Job might not exist anymore - clear loading state
          storySplitterJobIdRef.current = null;
          setStorySplitterJobId(null);
          setStorySplitter(prev => ({
            ...prev,
            isLoading: false,
            error: null,
          }));
        }
      }

      // Load story adaptation data (Stage 4a)
      const adaptationParts = await getStoryAdaptations(currentProjectId);
      const adaptationPartIndices = Object.keys(adaptationParts)
        .map(Number)
        .sort((a, b) => a - b);
      if (adaptationPartIndices.length > 0) {
        setStoryAdaptation(prev => ({
          ...prev,
          activePartIndex: adaptationParts[prev.activePartIndex] ? prev.activePartIndex : adaptationPartIndices[0],
          parts: adaptationParts,
          result: adaptationParts[adaptationParts[prev.activePartIndex] ? prev.activePartIndex : adaptationPartIndices[0]] ?? null,
        }));
      } else {
        const adaptationData = await getStoryAdaptation(currentProjectId);
        if (adaptationData) {
          const partIndex = adaptationData.partIndex ?? 0;
          const normalized = { ...adaptationData, partIndex };
          setStoryAdaptation(prev => ({
            ...prev,
            activePartIndex: partIndex,
            parts: { [partIndex]: normalized },
            result: normalized,
          }));
        } else {
          setStoryAdaptation(prev => ({
            ...prev,
            result: null,
            parts: {},
          }));
        }
      }

      // Load character sheet data
      const charSettings = await getCharacterSheetSettings(currentProjectId);
      const characters = await getCharacters(currentProjectId);
      if (charSettings || characters.length > 0) {
        const metadata: CharacterSheetResultMetadata = {
          styleKeyword: charSettings?.styleKeyword || "",
          characterBasePrompt: charSettings?.characterBasePrompt || "",
          genre: charSettings?.genre || "fantasy",
          styleSlots: charSettings?.styleSlots?.map(slot => ({
            id: slot.id,
            name: slot.name,
            imageBase64: "",
            imageUrl: slot.imageRef,
          })) || [],
          activeStyleIndex: charSettings?.activeStyleIndex ?? null,
          characters: characters.map(char => ({
            id: char.id,
            name: char.name,
            role: char.role || "unknown",
            isProtagonist: char.isProtagonist || false,
            age: char.age || "",
            gender: char.gender || "",
            traits: char.traits || "",
            appearance: char.appearance,
            clothing: char.clothing,
            personality: char.personality,
            backgroundStory: char.backgroundStory,
            profileImageId: char.profileImageRef || "",
            profileImagePrompt: char.profileImagePrompt || "",
            masterSheetImageId: char.masterSheetImageRef || char.imageRef || "",
            masterSheetImagePrompt: char.masterSheetImagePrompt || char.imagePrompt || "",
            imageId: char.imageRef, // Use imageRef as imageId for compatibility
            imagePrompt: char.imagePrompt,
          })),
        };
        setCharacterSheetGenerator(prev => ({ ...prev, result: metadata }));
        // Also set stageResult for components that read from it (e.g., useReferenceImages)
        setStageResults(prev => ({ ...prev, 3: metadata }));
      }

      // Load background sheet data
      const bgSettings = await getBgSheetSettings(currentProjectId);
      const backgrounds = await getBackgrounds(currentProjectId);
      if (bgSettings || backgrounds.length > 0) {
        const metadata: BgSheetResultMetadata = {
          styleKeyword: bgSettings?.styleKeyword || "",
          backgroundBasePrompt: bgSettings?.backgroundBasePrompt || "",
          backgrounds: backgrounds.map(bg => ({
            id: bg.id,
            name: bg.name,
            description: bg.description,
            partIndex: bg.partIndex,
            referenceImageUrl: bg.referenceImageRef,
            referenceAnalysis: bg.referenceAnalysis,
            plannedPrompts: bg.plannedPrompts,
            pushedToAssets: bg.pushedToAssets,
            pushedAngles: bg.pushedAngles,
            images: bg.angles.map(angle => ({
              angle: angle.angle,
              prompt: angle.prompt,
              imageId: angle.imageRef, // Use imageRef as imageId for compatibility
            })),
          })),
        };
        setBgSheetGenerator(prev => ({ ...prev, result: metadata }));
        // Also set stageResult for components that read from it (e.g., useReferenceImages)
        setStageResults(prev => ({ ...prev, 6: metadata }));
      }

      // Load storyboard data — try per-part path first, fall back to flat path
      const storyboardMeta = await getStoryboardMeta(currentProjectId);
      const availablePartIndices = await getAvailablePartIndices(currentProjectId);

      const normalizeClipsFromFirestore = (clips: Awaited<ReturnType<typeof loadStoryboardPart>>['clips'][number]): Scene['clips'][number][] => {
        return clips.map(clip => ({
          story: clip.story,
          attentionDevice: clip.attentionDevice || "",
          attentionAction: clip.attentionAction || "",
          attentionExpression: clip.attentionExpression || "",
          attentionMood: clip.attentionMood || "",
          imagePromptA: clip.imagePromptA || "",
          imagePromptB: clip.imagePromptB || "",
          imagePromptC: clip.imagePromptC || "",
          imagePromptD: clip.imagePromptD || "",
          imagePrompt: clip.imagePrompt,
          imagePromptEnd: clip.imagePromptEnd,
          videoPrompt: clip.videoPrompt,
          videoPromptA: clip.videoPromptA || "",
          videoPromptB: clip.videoPromptB || "",
          videoPromptC: clip.videoPromptC || "",
          videoPromptD: clip.videoPromptD || "",
          soraVideoPrompt: clip.soraVideoPrompt,
          veoVideoPrompt: clip.veoVideoPrompt || "",
          pixAiPrompt: clip.pixAiPrompt || "",
          backgroundPrompt: clip.backgroundPrompt,
          backgroundId: clip.backgroundId,
          backgroundIdA: clip.backgroundIdA || "",
          backgroundIdB: clip.backgroundIdB || "",
          backgroundIdC: clip.backgroundIdC || "",
          backgroundIdD: clip.backgroundIdD || "",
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
          imageRef: clip.imageRef || "",
          trailerScriptKo: clip.trailerScriptKo || "",
          trailerScriptEn: clip.trailerScriptEn || "",
          directionAnalysis: clip.directionAnalysis || undefined,
        }));
      };

      if (availablePartIndices.length > 0) {
        // Per-part data exists — load all parts into the cache
        const loadedParts: Record<number, StoryboardPartData> = {};
        for (const partIdx of availablePartIndices) {
          const partData = await loadStoryboardPart(currentProjectId, partIdx);
          if (partData.scenes.length > 0) {
            loadedParts[partIdx] = {
              scenes: partData.scenes.map((scene, si) => ({
                sceneTitle: scene.sceneTitle,
                clips: normalizeClipsFromFirestore(partData.clips[si] || []),
              })),
              voicePrompts: partData.voicePrompts.map(vp => ({
                promptKo: vp.promptKo,
                promptEn: vp.promptEn,
              })),
              characterIdSummary: partData.meta?.characterIdSummary || storyboardMeta?.characterIdSummary || [],
              genre: partData.meta?.genre || storyboardMeta?.genre || undefined,
            };
          }
        }

        const firstPartIdx = availablePartIndices[0];
        const firstPart = loadedParts[firstPartIdx];
        if (firstPart) {
          setStoryboardGenerator(prev => ({
            ...prev,
            isGenerating: false,
            error: null,
            scenes: firstPart.scenes,
            voicePrompts: firstPart.voicePrompts,
            characterIdSummary: firstPart.characterIdSummary || [],
            genre: firstPart.genre,
            activePartIndex: firstPartIdx,
            parts: loadedParts,
          }));
          setStageResults(prev => ({ ...prev, 4: { scenes: firstPart.scenes, voicePrompts: firstPart.voicePrompts, characterIdSummary: firstPart.characterIdSummary, genre: firstPart.genre } }));
          setOriginalStoryboard({ scenes: firstPart.scenes, voicePrompts: firstPart.voicePrompts, characterIdSummary: firstPart.characterIdSummary, genre: firstPart.genre });
        }
      } else if (storyboardMeta) {
        const scenes = await getScenes(currentProjectId);
        const voicePrompts = await getVoicePrompts(currentProjectId);

        // Check if there are existing results or an active job
        if (scenes.length > 0) {
          // Load clips for each scene
          const scenesWithClips: Scene[] = await Promise.all(
            scenes.map(async (scene) => {
              const clips = await getClips(currentProjectId, scene.sceneIndex);
              return {
                sceneTitle: scene.sceneTitle,
                clips: clips.map(clip => ({
                  story: clip.story,
                  attentionDevice: clip.attentionDevice || "",
                  attentionAction: clip.attentionAction || "",
                  attentionExpression: clip.attentionExpression || "",
                  attentionMood: clip.attentionMood || "",
                  imagePromptA: clip.imagePromptA || "",
                  imagePromptB: clip.imagePromptB || "",
                  imagePromptC: clip.imagePromptC || "",
                  imagePromptD: clip.imagePromptD || "",
                  imagePrompt: clip.imagePrompt,
                  imagePromptEnd: clip.imagePromptEnd,
                  videoPrompt: clip.videoPrompt,
                  videoPromptA: clip.videoPromptA || "",
                  videoPromptB: clip.videoPromptB || "",
                  videoPromptC: clip.videoPromptC || "",
                  videoPromptD: clip.videoPromptD || "",
                  soraVideoPrompt: clip.soraVideoPrompt,
                  veoVideoPrompt: clip.veoVideoPrompt || "",
                  pixAiPrompt: clip.pixAiPrompt || "",
                  backgroundPrompt: clip.backgroundPrompt,
                  backgroundId: clip.backgroundId,
                  backgroundIdA: clip.backgroundIdA || "",
                  backgroundIdB: clip.backgroundIdB || "",
                  backgroundIdC: clip.backgroundIdC || "",
                  backgroundIdD: clip.backgroundIdD || "",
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
                  imageRef: clip.imageRef, // S3 URL for storyboard image
                  trailerScriptKo: clip.trailerScriptKo || "",
                  trailerScriptEn: clip.trailerScriptEn || "",
                  directionAnalysis: clip.directionAnalysis || undefined,
                })),
              };
            })
          );

          const storyboardData = {
            scenes: scenesWithClips,
            voicePrompts: voicePrompts.map(vp => ({
              promptKo: vp.promptKo,
              promptEn: vp.promptEn,
            })),
          };

          setStoryboardGenerator(prev => ({
            ...prev,
            isGenerating: false,
            error: null,
            scenes: scenesWithClips,
            voicePrompts: storyboardData.voicePrompts,
            characterIdSummary: storyboardMeta.characterIdSummary || [],
            genre: storyboardMeta.genre || undefined,
            // Populate parts[0] so getGeneratedPartIndices() returns [0] for legacy single-part projects
            parts: { ...prev.parts, 0: { scenes: scenesWithClips, voicePrompts: storyboardData.voicePrompts, characterIdSummary: storyboardMeta.characterIdSummary || [], genre: storyboardMeta.genre || undefined } },
          }));

          // Also set stageResult for components that read from it (e.g., SoraVideoGenerator)
          setStageResults(prev => ({ ...prev, 4: { ...storyboardData, characterIdSummary: storyboardMeta.characterIdSummary, genre: storyboardMeta.genre } }));

          // Store original for reset functionality
          setOriginalStoryboard(storyboardData);
        } else if (storyboardMeta.jobId) {
          // No results yet but there's an active job - restore tracking state
          storyboardJobIdRef.current = storyboardMeta.jobId;
          setStoryboardJobId(storyboardMeta.jobId);

          setStoryboardGenerator(prev => ({
            ...prev,
            isGenerating: true,
            error: null,
          }));

          // Manually fetch job status to handle the race condition where
          // the Firestore subscription fired before we restored the jobId
          try {
            const response = await fetch(`/api/storyboard/orchestrator/status?jobId=${storyboardMeta.jobId}`);
            const jobStatus = await response.json();

            if (jobStatus.status === "completed" && jobStatus.scenes) {
              // Job completed while we were away - update state with results
              storyboardJobIdRef.current = null;
              setStoryboardJobId(null);
              await updateStoryboardJobId(currentProjectId, null);

              // Normalize scenes to ensure optional fields have default values
              const normalizedScenes: Scene[] = jobStatus.scenes.map((scene: { sceneTitle: string; clips: Array<{ story: string; attentionDevice?: string; attentionAction?: string; attentionExpression?: string; attentionMood?: string; imagePromptA?: string; imagePromptB?: string; imagePromptC?: string; imagePromptD?: string; imagePrompt: string; imagePromptEnd?: string; videoPrompt: string; videoPromptA?: string; videoPromptB?: string; videoPromptC?: string; videoPromptD?: string; soraVideoPrompt: string; veoVideoPrompt?: string; pixAiPrompt?: string; backgroundPrompt: string; backgroundId: string; backgroundIdA?: string; backgroundIdB?: string; backgroundIdC?: string; backgroundIdD?: string; dialogue: string; dialogueEn: string; narration?: string; narrationEn?: string; sfx: string; sfxEn: string; bgm: string; bgmEn: string; length: string; accumulatedTime: string; trailerScriptKo?: string; trailerScriptEn?: string; directionAnalysis?: { archetypeCategory: string; sceneArchetype: string; styleMood: string; dynamicDescriptionA?: string; dynamicDescriptionB?: string; dynamicDescriptionC?: string; dynamicDescriptionD?: string; dynamicDescription?: string; staticDescription: string; audioNotes?: string; }; }> }) => ({
                sceneTitle: scene.sceneTitle,
                clips: scene.clips.map(clip => ({
                  story: clip.story,
                  attentionDevice: clip.attentionDevice || "",
                  attentionAction: clip.attentionAction || "",
                  attentionExpression: clip.attentionExpression || "",
                  attentionMood: clip.attentionMood || "",
                  imagePromptA: clip.imagePromptA || "",
                  imagePromptB: clip.imagePromptB || "",
                  imagePromptC: clip.imagePromptC || "",
                  imagePromptD: clip.imagePromptD || "",
                  imagePrompt: clip.imagePrompt,
                  imagePromptEnd: clip.imagePromptEnd,
                  videoPrompt: clip.videoPrompt,
                  videoPromptA: clip.videoPromptA || "",
                  videoPromptB: clip.videoPromptB || "",
                  videoPromptC: clip.videoPromptC || "",
                  videoPromptD: clip.videoPromptD || "",
                  soraVideoPrompt: clip.soraVideoPrompt,
                  veoVideoPrompt: clip.veoVideoPrompt || "",
                  pixAiPrompt: clip.pixAiPrompt || "",
                  backgroundPrompt: clip.backgroundPrompt,
                  backgroundId: clip.backgroundId,
                  backgroundIdA: clip.backgroundIdA || "",
                  backgroundIdB: clip.backgroundIdB || "",
                  backgroundIdC: clip.backgroundIdC || "",
                  backgroundIdD: clip.backgroundIdD || "",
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
                  trailerScriptKo: clip.trailerScriptKo || "",
                  trailerScriptEn: clip.trailerScriptEn || "",
                  directionAnalysis: clip.directionAnalysis || undefined,
                })),
              }));

              const normalizedVoicePrompts: VoicePrompt[] = (jobStatus.voicePrompts || []).map((vp: { promptKo: string; promptEn: string }) => ({
                promptKo: vp.promptKo,
                promptEn: vp.promptEn,
              }));

              const restoredCharacterIdSummary = (jobStatus.characterIdSummary || []).map((c: { characterId: string; description: string }) => ({
                characterId: c.characterId,
                description: c.description,
              }));
              const restoredGenre = jobStatus.genre || undefined;

              const result = { scenes: normalizedScenes, voicePrompts: normalizedVoicePrompts, characterIdSummary: restoredCharacterIdSummary, genre: restoredGenre };
              setOriginalStoryboard(result);

              // Use part_index from job status when available; fall back to ref
              const partIdx = (typeof jobStatus.part_index === 'number' ? jobStatus.part_index : null) ?? storyboardPartIndexRef.current;
              setStoryboardGenerator(prev => ({
                isGenerating: false,
                error: null,
                scenes: normalizedScenes,
                voicePrompts: normalizedVoicePrompts,
                characterIdSummary: restoredCharacterIdSummary,
                genre: restoredGenre,
                activePartIndex: partIdx,
                parts: { ...prev.parts, [partIdx]: { scenes: normalizedScenes, voicePrompts: normalizedVoicePrompts, characterIdSummary: restoredCharacterIdSummary, genre: restoredGenre } },
              }));
              setStageResults(prev => ({ ...prev, 4: result }));
            } else if (jobStatus.status === "failed") {
              // Job failed while we were away
              storyboardJobIdRef.current = null;
              setStoryboardJobId(null);
              await updateStoryboardJobId(currentProjectId, null);
              setStoryboardGenerator(prev => ({
                ...prev,
                isGenerating: false,
                error: jobStatus.error || "Storyboard generation failed",
              }));
            }
            // If status is pending/generating, keep loading state - subscription will handle updates
          } catch (statusErr) {
            console.error("[MithrilContext] Error fetching storyboard job status:", statusErr);
            // Job might not exist anymore - clear loading state
            storyboardJobIdRef.current = null;
            setStoryboardJobId(null);
            setStoryboardGenerator(prev => ({
              ...prev,
              isGenerating: false,
              error: null,
            }));
          }
        }
      }

      // Load PropDesigner data (Stage 5)
      const propSettings = await getPropDesignerSettings(currentProjectId);
      const props = await getProps(currentProjectId);
      const detectedIds = await getDetectedIds(currentProjectId);
      if (propSettings || props.length > 0) {
        const propEntries = props.map(prop => ({
          id: prop.id,
          name: prop.name,
          category: prop.category,
          description: prop.description,
          descriptionKo: prop.descriptionKo,
          csvDescription: prop.csvDescription,
          appearingClips: prop.appearingClips,
          contextPrompts: prop.contextPrompts,
          designSheetPrompt: prop.designSheetPrompt,
          designSheetImageRef: prop.designSheetImageRef,
          referenceImageRef: prop.referenceImageRef,
          referenceImageRefs: prop.referenceImageRefs,
          age: prop.age,
          gender: prop.gender,
          hairColor: prop.hairColor,
          hairStyle: prop.hairStyle,
          eyeColor: prop.eyeColor,
          dominantOutfitColor: prop.dominantOutfitColor,
          expression: prop.expression,
          personality: prop.personality,
          role: prop.role,
          isVariant: prop.isVariant,
          variantDetails: prop.variantDetails,
          variantVisuals: prop.variantVisuals,
          pushedToAssets: prop.pushedToAssets,
        }));
        const reconstructedSessions: PropDesignerResultMetadata["sessions"] = [];
        const characterProps = propEntries.filter(prop => prop.category === "character");
        const objectProps = propEntries.filter(prop => prop.category === "object");

        if (characterProps.length > 0) {
          reconstructedSessions.push({
            id: `restored-character-${currentProjectId}`,
            name: "Character Sheet #1",
            type: "character",
            timestamp: Date.now(),
            props: characterProps,
          });
        }

        if (objectProps.length > 0) {
          reconstructedSessions.push({
            id: `restored-object-${currentProjectId}`,
            name: "Object Sheet #1",
            type: "object",
            timestamp: Date.now(),
            props: objectProps,
          });
        }

        const propMetadata: PropDesignerResultMetadata = {
          settings: {
            styleKeyword: propSettings?.styleKeyword || "",
            propBasePrompt: propSettings?.propBasePrompt || "",
            genre: propSettings?.genre || "Modern",
          },
          props: propEntries,
          detectedIds: detectedIds.map(d => ({
            id: d.id,
            category: d.category,
            clipIds: d.clipIds,
            contexts: d.contexts,
            occurrences: d.occurrences,
          })),
          sessions: reconstructedSessions,
        };
        setPropDesignerGenerator(prev => ({ ...prev, result: propMetadata }));
      }

      // Load ImageGen data (Stage 7)
      const imageGenMeta = await getImageGenMeta(currentProjectId);
      const imageGenFrames = await getImageGenFrames(currentProjectId);
      // Load if meta exists OR frames exist (frames can be saved without meta)
      if (imageGenMeta || imageGenFrames.length > 0) {
        const imageGenData = {
          settings: {
            stylePrompt: imageGenMeta?.stylePrompt || "",
            aspectRatio: imageGenMeta?.aspectRatio || "16:9",
          },
          frames: imageGenFrames.map(frame => ({
            id: frame.id,
            sceneIndex: frame.sceneIndex,
            clipIndex: frame.clipIndex,
            frameLabel: frame.frameLabel,
            frameNumber: frame.frameNumber,
            shotGroup: frame.shotGroup,
            prompt: frame.prompt,
            backgroundId: frame.backgroundId,
            refFrame: frame.refFrame,
            imageRef: frame.imageRef,
            status: frame.status,
            remixPrompt: frame.remixPrompt,
            remixImageRef: frame.remixImageRef,
            editedImageRef: frame.editedImageRef,
          })),
          createdAt: imageGenMeta?.generatedAt?.toMillis() || Date.now(),
        };
        setStageResults(prev => ({ ...prev, 7: imageGenData }));
      }

      // Load ImageSplitter data (Image-to-Video Stage 1)
      // This is separate from the Text-to-Video pipeline stages
      const imageSplitterMeta = await getImageSplitterMeta(currentProjectId);
      if (imageSplitterMeta) {
        const firestorePages = await getMangaPages(currentProjectId);
        const loadedPages = [];

        for (const page of firestorePages) {
          const firestorePanels = await getMangaPanels(currentProjectId, page.pageIndex);
          const panels = firestorePanels.map((p) => ({
            id: p.id,
            box_2d: p.box_2d,
            label: p.label,
            imageUrl: p.imageRef || '', // S3 URL
          }));

          loadedPages.push({
            id: page.originalPageId || page.id,
            pageIndex: page.pageIndex,
            previewUrl: page.imageRef,
            fileName: page.fileName,
            panels,
            status: page.status,
            readingDirection: page.readingDirection,
          });
        }

        if (loadedPages.length > 0) {
          // Set stage result for completed pages (for ImageToScriptWriter to consume)
          const completedPages = loadedPages.filter((p) => p.status === 'completed');
          setStageResults(prev => ({ ...prev, 1: { pages: completedPages } }));
        }
      }
    } catch (error) {
      console.error("Error loading data from Firestore:", error);
    } finally {
      setIsLoading(false);
    }
  }, [currentProjectId, normalizeStageForPipeline]);

  // Load data when projectId changes
  useEffect(() => {
    loadFromFirestore();
  }, [loadFromFirestore]);

  // Wrapper for setCurrentStage that also updates Firestore and URL
  const setCurrentStage = useCallback(async (stage: number) => {
    setCurrentStageState(stage);

    // Update URL with new stage (using router.push for browser history)
    const projectId = searchParams.get('project');
    if (projectId) {
      isUpdatingUrl.current = true;
      router.push(`/mithril?project=${projectId}&stage=${stage}`, { scroll: false });
      // Reset flag after a short delay to allow the URL update to complete
      setTimeout(() => {
        isUpdatingUrl.current = false;
      }, 100);
    }

    if (currentProjectId) {
      try {
        await updateCurrentStageFirestore(currentProjectId, stage);
      } catch (error) {
        console.error("Error updating current stage in Firestore:", error);
      }
    }
  }, [currentProjectId, router, searchParams]);

  // API keys are kept in-memory only (not persisted to Firestore)
  const setCustomApiKey = useCallback((key: string) => {
    setCustomApiKeyState(key);
  }, []);

  const setVideoApiKey = useCallback((key: string) => {
    setVideoApiKeyState(key);
  }, []);

  // Helper to clear specific stage results
  const clearStageResult = useCallback((stage: number) => {
    setStageResults(prev => {
      const next = { ...prev };
      delete next[stage];
      return next;
    });
  }, []);

  // Story Splitter job subscription
  useEffect(() => {
    if (!currentProjectId) return;

    const unsubscribe = subscribeToProjectStorySplitterJobs(currentProjectId, (jobs: JobQueueDocument[]) => {
      jobs.forEach((job) => {
        const update = mapStorySplitterJobToUpdate(job);
        const currentJobId = storySplitterJobIdRef.current;

        // Only process updates for the current job
        if (!currentJobId || update.jobId !== currentJobId) {
          return;
        }


        if (update.status === "completed") {
          // Job completed — clear the pending timeout and read results
          if (storySplitterPendingTimeoutRef.current) {
            clearTimeout(storySplitterPendingTimeoutRef.current);
            storySplitterPendingTimeoutRef.current = null;
          }
          storySplitterJobIdRef.current = null;
          setStorySplitterJobId(null);
          getStorySplits(job.project_id).then((storySplitsData) => {
            const parts = storySplitsData?.parts ?? [];
            const result = { parts };
            setStorySplitter({ isLoading: false, error: null, result });
            setStageResults(prev => ({ ...prev, 2: result }));
          }).catch(() => {
            setStorySplitter(prev => ({ ...prev, isLoading: false }));
          });
        } else if (update.status === "failed") {
          // Job failed — clear timeout
          if (storySplitterPendingTimeoutRef.current) {
            clearTimeout(storySplitterPendingTimeoutRef.current);
            storySplitterPendingTimeoutRef.current = null;
          }
          storySplitterJobIdRef.current = null;
          setStorySplitterJobId(null);
          setStorySplitter(prev => ({
            ...prev,
            isLoading: false,
            error: update.errorCode === 'validation_error'
              ? `AI output validation failed (${update.validationStage ?? 'unknown stage'}): ${update.error ?? ''}`
              : update.error ?? 'Story splitting failed',
          }));
        } else if (update.status === "generating") {
          // Job picked up by worker — clear the pending timeout
          if (storySplitterPendingTimeoutRef.current) {
            clearTimeout(storySplitterPendingTimeoutRef.current);
            storySplitterPendingTimeoutRef.current = null;
          }
          setStorySplitter(prev => ({
            ...prev,
            isLoading: true,
            error: null,
          }));
        } else if (update.status === "pending" || update.status === "retrying") {
          // Still waiting in queue — keep loading state
          setStorySplitter(prev => ({ ...prev, isLoading: true, error: null }));
        }
      });
    });

    return () => unsubscribe();
  }, [currentProjectId]);

  // Storyboard job subscription
  useEffect(() => {
    if (!currentProjectId) return;

    // Reset initial snapshot tracking on project change
    storyboardInitialSnapshotRef.current = true;
    storyboardProcessedJobIdsRef.current = new Set();


    const processStoryboardUpdate = (update: ReturnType<typeof mapStoryboardJobToUpdate>, isInitialSnapshot: boolean = false) => {
      // Skip already-processed jobs
      if (storyboardProcessedJobIdsRef.current.has(update.jobId)) return;

      if (update.status === "completed" && update.scenes) {

        storyboardProcessedJobIdsRef.current.add(update.jobId);

        // Job completed - update state with results
        storyboardJobIdRef.current = null;
        setStoryboardJobId(null);
        updateStoryboardJobId(currentProjectId, null).catch(error => {
          console.error("Error clearing storyboard job ID after completion:", error);
        });

        // Normalize scenes to ensure optional fields have default values
        const normalizedScenes: Scene[] = update.scenes.map(scene => ({
          sceneTitle: scene.sceneTitle,
          clips: scene.clips.map(clip => ({
            story: clip.story,
            attentionDevice: clip.attentionDevice || "",
            attentionAction: clip.attentionAction || "",
            attentionExpression: clip.attentionExpression || "",
            attentionMood: clip.attentionMood || "",
            imagePromptA: clip.imagePromptA || "",
            imagePromptB: clip.imagePromptB || "",
            imagePromptC: clip.imagePromptC || "",
            imagePromptD: clip.imagePromptD || "",
            imagePrompt: clip.imagePrompt,
            imagePromptEnd: clip.imagePromptEnd,
            videoPrompt: clip.videoPrompt,
            videoPromptA: clip.videoPromptA || "",
            videoPromptB: clip.videoPromptB || "",
            videoPromptC: clip.videoPromptC || "",
            videoPromptD: clip.videoPromptD || "",
            soraVideoPrompt: clip.soraVideoPrompt,
            veoVideoPrompt: clip.veoVideoPrompt || "",
            pixAiPrompt: clip.pixAiPrompt || "",
            backgroundPrompt: clip.backgroundPrompt,
            backgroundId: clip.backgroundId,
            backgroundIdA: clip.backgroundIdA || "",
            backgroundIdB: clip.backgroundIdB || "",
            backgroundIdC: clip.backgroundIdC || "",
            backgroundIdD: clip.backgroundIdD || "",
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
            trailerScriptKo: clip.trailerScriptKo || "",
            trailerScriptEn: clip.trailerScriptEn || "",
            directionAnalysis: clip.directionAnalysis || undefined,
          })),
        }));

        const normalizedVoicePrompts: VoicePrompt[] = (update.voicePrompts || []).map(vp => ({
          promptKo: vp.promptKo,
          promptEn: vp.promptEn,
        }));

        const normalizedCharacterIdSummary = (update.characterIdSummary || []).map(c => ({
          characterId: c.characterId,
          description: c.description,
        }));
        const normalizedGenre = update.genre || undefined;

        const result = { scenes: normalizedScenes, voicePrompts: normalizedVoicePrompts, characterIdSummary: normalizedCharacterIdSummary, genre: normalizedGenre };

        // Store original for reset functionality
        setOriginalStoryboard(result);

        // Prefer part_index from the job document; fall back to the ref (set when generation starts)
        const partIdx = update.partIndex ?? storyboardPartIndexRef.current;
        setStoryboardGenerator(prev => ({
          isGenerating: false,
          error: null,
          scenes: normalizedScenes,
          voicePrompts: normalizedVoicePrompts,
          characterIdSummary: normalizedCharacterIdSummary,
          genre: normalizedGenre,
          activePartIndex: partIdx,
          parts: { ...prev.parts, [partIdx]: { scenes: normalizedScenes, voicePrompts: normalizedVoicePrompts, characterIdSummary: normalizedCharacterIdSummary, genre: normalizedGenre } },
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
              });
              await savePartVoicePrompts(currentProjectId, partIdx, normalizedVoicePrompts);

              for (let sceneIndex = 0; sceneIndex < normalizedScenes.length; sceneIndex++) {
                const scene = normalizedScenes[sceneIndex];
                await savePartScene(currentProjectId, partIdx, sceneIndex, { sceneTitle: scene.sceneTitle });

                for (let clipIndex = 0; clipIndex < scene.clips.length; clipIndex++) {
                  const clip = scene.clips[clipIndex];
                  await savePartClip(currentProjectId, partIdx, sceneIndex, clipIndex, {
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
                  });
                }
              }

              // Also save to flat path (for backwards compat with ImageGenerator reads)
              await clearStoryboard(currentProjectId);
              await saveStoryboardMeta(currentProjectId, undefined, undefined, normalizedCharacterIdSummary, normalizedGenre);
              await saveVoicePrompts(currentProjectId, normalizedVoicePrompts);
              for (let sceneIndex = 0; sceneIndex < normalizedScenes.length; sceneIndex++) {
                const scene = normalizedScenes[sceneIndex];
                await saveScene(currentProjectId, sceneIndex, { sceneTitle: scene.sceneTitle });
                for (let clipIndex = 0; clipIndex < scene.clips.length; clipIndex++) {
                  const clip = scene.clips[clipIndex];
                  await saveClip(currentProjectId, sceneIndex, clipIndex, {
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
                  });
                }
              }
              // Build D1/D2 dataset for review (non-blocking — does not affect storyboard UI)
              try {
                const projectName = currentProject?.name ?? currentProjectId ?? "unknown";
                const sourceText = storySplitter.result?.parts?.[partIdx]?.text ?? "";
                const adaptedScenes = storyAdaptation.parts[partIdx]?.adaptedScenes ?? [];
                const generationResult = {
                  scenes: normalizedScenes,
                  voicePrompts: normalizedVoicePrompts,
                  characterIdSummary: normalizedCharacterIdSummary,
                  genre: normalizedGenre,
                  adaptation_log: update.adaptation_log,
                } as unknown as import("./StoryboardGenerator/types").GenerationResult;
                const d1 = buildD1(
                  generationResult,
                  (update.adaptation_log ?? []) as import("./StoryboardGenerator/types").AdaptationLogEntry[],
                  projectName,
                  partIdx,
                  {
                    sourceText,
                    adaptedScenes,
                  },
                );
                let finalD1 = d1;
                try {
                  const evaluation = await evaluateD1Semantics(d1, sourceText, adaptedScenes);
                  finalD1 = { ...d1, evaluation };

                  const hasRepairableCharacters = evaluation.perCharacter.some(
                    c => c.wantScore < 2 || c.needScore < 2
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
                setPendingDatasets(prev => sortPendingDatasets([
                  { d1: finalD1, d2, partIndex: partIdx },
                  ...prev.filter(dataset => dataset.partIndex !== partIdx),
                ]));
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
        updateStoryboardJobId(currentProjectId, null).catch(error => {
          console.error("Error clearing storyboard job ID after failure:", error);
        });
        setStoryboardGenerator(prev => ({
          ...prev,
          isGenerating: false,
          error: update.errorCode === 'validation_error'
            ? `AI output validation failed (${update.validationStage ?? 'unknown stage'}): ${update.error ?? ''}`
            : update.error ?? 'Storyboard generation failed',
        }));
      } else if (update.status === "generating") {
        // Job is processing - only update if this is our tracked job
        const currentJobId = storyboardJobIdRef.current;
        if (currentJobId && update.jobId === currentJobId) {
          setStoryboardGenerator(prev => ({
            ...prev,
            isGenerating: true,
            error: null,
          }));
        }
      }
    };

    const unsubscribe = subscribeToProjectStoryboardJobs(currentProjectId, (jobs: JobQueueDocument[]) => {
      const currentJobId = storyboardJobIdRef.current;
      const isInitial = storyboardInitialSnapshotRef.current;
      storyboardInitialSnapshotRef.current = false;


      if (isInitial && !currentJobId) {
        // Initial snapshot fired before loadFromFirestore restored the jobId.
        // Re-track any in-flight jobs and queue completed ones.
        jobs.forEach((job) => {
          const update = mapStoryboardJobToUpdate(job);
          const isInFlight = update.status === "generating" || update.status === "pending";

          if (isInFlight) {
            // Re-track the in-flight job
            storyboardJobIdRef.current = update.jobId;
            setStoryboardJobId(update.jobId);
            setStoryboardGenerator(prev => ({
              ...prev,
              isGenerating: true,
              error: null,
            }));
            // Queue terminal job for processing — loadFromFirestore will handle it
            // via the status API, but process it here too as a fallback
          }
        });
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
    });

    return () => {
      unsubscribe();
    };
  }, [currentProjectId, currentProject?.name, storySplitter.result, storyAdaptation.parts]);

  // Direction analysis job subscription — reloads clip data when the chained job completes
  useEffect(() => {
    if (!currentProjectId) return;

    directionAnalysisInitialSnapshotRef.current = true;
    directionAnalysisProcessedJobIdsRef.current = new Set();

    const unsubscribe = subscribeToProjectDirectionAnalysisJobs(currentProjectId, (jobs: JobQueueDocument[]) => {
      const isInitial = directionAnalysisInitialSnapshotRef.current;
      directionAnalysisInitialSnapshotRef.current = false;

      if (isInitial) {
        // Seed processed set so we don't reload on the first snapshot —
        // loadFromFirestore() already ran on mount and has current data.
        jobs.forEach((job) => {
          const update = mapDirectionAnalysisJobToUpdate(job);
          if (update.status === 'completed' || update.status === 'failed' || update.status === 'cancelled') {
            directionAnalysisProcessedJobIdsRef.current.add(job.id);
          }
        });
        return;
      }

      jobs.forEach((job) => {
        if (!job.id || directionAnalysisProcessedJobIdsRef.current.has(job.id)) return;
        const update = mapDirectionAnalysisJobToUpdate(job);
        if (update.status === 'completed') {
          directionAnalysisProcessedJobIdsRef.current.add(job.id);
          void loadFromFirestore();
        } else if (update.status === 'failed' || update.status === 'cancelled') {
          directionAnalysisProcessedJobIdsRef.current.add(job.id);
        }
      });
    });

    return () => {
      unsubscribe();
    };
  }, [currentProjectId, loadFromFirestore]);

  // Story Splitter methods
  const startStorySplit = useCallback(async (text: string, guidelines: string, numParts: number) => {
    if (!text) {
      setStorySplitter(prev => ({
        ...prev,
        error: "No script found. Please upload a file in Stage 1 first.",
      }));
      return;
    }

    if (!currentProjectId) {
      setStorySplitter(prev => ({
        ...prev,
        error: "No project selected.",
      }));
      return;
    }

    setStorySplitter({
      isLoading: true,
      error: null,
      result: null,
    });

    try {
      // Submit job to orchestrator
      // Special case: if numParts is 1, don't call API - just create a single part
      if (numParts === 1) {
        const singlePart = {
          text,
          cliffhangers: [], // No cliffhangers for single part
        };

        const result = { parts: [singlePart] };

        // Save to Firestore
        if (currentProjectId) {
          await saveStorySplits(currentProjectId, {
            guidelines,
            parts: [singlePart],
          });
        }

        setStorySplitter({
          isLoading: false,
          error: null,
          result,
        });
        return;
      }

      const response = await fetch("/api/story-splitter/orchestrator/submit", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          projectId: currentProjectId,
          text,
          guidelines,
          numParts,
          apiKey: customApiKey,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.error || "Failed to submit story splitter job");
      }

      // Store job ID for tracking (both ref and state)
      storySplitterJobIdRef.current = data.jobId || null;
      setStorySplitterJobId(data.jobId || null);

      // Save jobId to Firestore so it persists across page navigations
      if (data.jobId) {
        await updateStorySplitsJobId(currentProjectId, data.jobId);
      }

      // Start a staleness timeout — if the job stays pending for >45s the worker
      // likely isn't running. Cancel the job and surface a clear error.
      if (storySplitterPendingTimeoutRef.current) {
        clearTimeout(storySplitterPendingTimeoutRef.current);
      }
      storySplitterPendingTimeoutRef.current = setTimeout(async () => {
        storySplitterPendingTimeoutRef.current = null;
        const jobId = storySplitterJobIdRef.current;
        if (!jobId) return; // Already resolved
        try {
          await fetch(`/api/story-splitter/orchestrator/cancel?jobId=${jobId}`, { method: "POST" });
        } catch { /* best effort */ }
        storySplitterJobIdRef.current = null;
        setStorySplitterJobId(null);
        setStorySplitter(prev => ({
          ...prev,
          isLoading: false,
          error: "Job did not start within 45 seconds — the backend worker may be unavailable. Please try again.",
        }));
      }, 45_000);

      // Job is now running in background - UI will update via Firestore subscription
    } catch (err: unknown) {
      const errorMessage =
        err instanceof Error ? err.message : "An unknown error occurred.";
      setStorySplitter(prev => ({
        ...prev,
        isLoading: false,
        error: errorMessage,
      }));
    }
  }, [currentProjectId, customApiKey]);

  const clearStorySplit = useCallback(async () => {
    // Clear job tracking
    storySplitterJobIdRef.current = null;
    setStorySplitterJobId(null);

    setStorySplitter({
      isLoading: false,
      error: null,
      result: null,
    });

    if (currentProjectId) {
      try {
        await deleteStorySplits(currentProjectId);
      } catch (error) {
        console.error("Error deleting story splits from Firestore:", error);
      }
    }

    clearStageResult(2);
  }, [currentProjectId, clearStageResult]);

  // Story Adaptation methods (Stage 4a)
  const saveStoryAdaptationResult = useCallback(async (
    data: Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>
  ) => {
    if (!currentProjectId) return;
    try {
      const partIndex = data.partIndex ?? storyAdaptation.activePartIndex ?? 0;
      const normalizedData = { ...data, partIndex };
      await saveStoryAdaptation(currentProjectId, normalizedData);
      setStoryAdaptation(prev => ({
        ...prev,
        result: prev.activePartIndex === partIndex
          ? { ...normalizedData, projectId: currentProjectId } as StoryAdaptationDocument
          : prev.result,
        parts: {
          ...prev.parts,
          [partIndex]: { ...normalizedData, projectId: currentProjectId } as StoryAdaptationDocument,
        },
        isGenerating: false,
        error: null,
      }));
    } catch (error) {
      console.error("Error saving story adaptation:", error);
    }
  }, [currentProjectId, storyAdaptation.activePartIndex]);

  const clearStoryAdaptation = useCallback(async (partIndex?: number) => {
    const targetPartIndex = partIndex ?? storyAdaptation.activePartIndex;
    setStoryAdaptation(prev => {
      const nextParts = { ...prev.parts };
      delete nextParts[targetPartIndex];
      return {
        ...prev,
        isGenerating: false,
        error: null,
        result: targetPartIndex === prev.activePartIndex ? null : prev.result,
        parts: nextParts,
      };
    });
    if (currentProjectId) {
      try {
        await deleteStoryAdaptation(currentProjectId, targetPartIndex);
      } catch (error) {
        console.error("Error deleting story adaptation from Firestore:", error);
      }
    }
  }, [currentProjectId, storyAdaptation.activePartIndex]);

  const setStoryAdaptationGenerating = useCallback((isGenerating: boolean, error?: string | null) => {
    setStoryAdaptation(prev => ({
      ...prev,
      isGenerating,
      error: error !== undefined ? error ?? null : prev.error,
    }));
  }, []);

  const setStoryAdaptationActivePartIndex = useCallback((partIndex: number) => {
    setStoryAdaptation(prev => ({
      ...prev,
      activePartIndex: partIndex,
      result: prev.parts[partIndex] ?? null,
    }));
  }, []);

  const buildPrevPartContext = useCallback((prevParts: (StoryboardPartData | null | undefined)[]) => {
    const validParts = prevParts.filter((p): p is StoryboardPartData => !!p && p.scenes.length > 0);
    if (validParts.length === 0) return null;

    // Registry merges across ALL previous parts — first seen wins (earliest part takes precedence)
    const registry: Record<string, string> = {};
    let totalSceneCount = 0;
    for (const part of validParts) {
      for (const scene of part.scenes) {
        for (const clip of scene.clips) {
          const locationKey = clip.backgroundId?.split("-", 1)[0]?.trim();
          if (locationKey && clip.backgroundPrompt && !(locationKey in registry)) {
            registry[locationKey] = clip.backgroundPrompt;
          }
        }
      }
      totalSceneCount += part.scenes.length;
    }

    // Continuation state (last_background_id, time, scene title) comes from the most recent part only
    const lastPart = validParts.at(-1)!;
    let lastBgId = "";
    let lastAccTime = "00:00";
    for (const scene of lastPart.scenes) {
      for (const clip of scene.clips) {
        if (clip.backgroundId) lastBgId = clip.backgroundId;
        if (clip.accumulatedTime) lastAccTime = clip.accumulatedTime;
      }
    }

    return {
      background_registry: registry,
      last_background_id: lastBgId,
      last_accumulated_time: lastAccTime,
      last_scene_title: lastPart.scenes.at(-1)?.sceneTitle ?? "",
      scene_count: totalSceneCount,
      character_id_summary: lastPart.characterIdSummary ?? [],
    };
  }, []);

  // Storyboard Generator methods
  const startStoryboardGeneration = useCallback(async (params: GenerateStoryboardParams, partIndex: number = 0) => {

    if (!params.sourceText) {
      setStoryboardGenerator(prev => ({
        ...prev,
        error: "No source text provided. Please select a part from Stage 2.",
      }));
      return;
    }

    if (!currentProjectId) {
      setStoryboardGenerator(prev => ({
        ...prev,
        error: "No project selected.",
      }));
      return;
    }

    storyboardPartIndexRef.current = partIndex;
    setStoryboardGenerator(prev => ({
      ...prev,
      isGenerating: true,
      error: null,
      scenes: [],
      voicePrompts: [],
      characterIdSummary: [],
      genre: undefined,
      activePartIndex: partIndex,
    }));

    // Build cross-part background registry from ALL previous parts
    let prevPartContext: Record<string, unknown> | null = null;
    if (partIndex > 0 && currentProjectId) {
      const allPrevParts: StoryboardPartData[] = [];
      const partsToCache: Record<number, StoryboardPartData> = {};

      for (let i = 0; i < partIndex; i++) {
        let part = storyboardGenerator.parts[i];

        if (!part) {
          try {
            const partData = await loadStoryboardPart(currentProjectId, i);
            if (partData.scenes.length > 0) {
              part = {
                scenes: partData.scenes.map((scene, si) => ({
                  sceneTitle: scene.sceneTitle,
                  clips: (partData.clips[si] || []).map(clip => ({
                    story: clip.story,
                    attentionDevice: clip.attentionDevice || "",
                    attentionAction: clip.attentionAction || "",
                    attentionExpression: clip.attentionExpression || "",
                    attentionMood: clip.attentionMood || "",
                    imagePromptA: clip.imagePromptA || "",
                    imagePromptB: clip.imagePromptB || "",
                    imagePromptC: clip.imagePromptC || "",
                    imagePromptD: clip.imagePromptD || "",
                    imagePrompt: clip.imagePrompt,
                    imagePromptEnd: clip.imagePromptEnd,
                    videoPrompt: clip.videoPrompt,
                    videoPromptA: clip.videoPromptA || "",
                    videoPromptB: clip.videoPromptB || "",
                    videoPromptC: clip.videoPromptC || "",
                    videoPromptD: clip.videoPromptD || "",
                    soraVideoPrompt: clip.soraVideoPrompt,
                    veoVideoPrompt: clip.veoVideoPrompt || "",
                    pixAiPrompt: clip.pixAiPrompt || "",
                    backgroundPrompt: clip.backgroundPrompt,
                    backgroundId: clip.backgroundId,
                    backgroundIdA: clip.backgroundIdA || "",
                    backgroundIdB: clip.backgroundIdB || "",
                    backgroundIdC: clip.backgroundIdC || "",
                    backgroundIdD: clip.backgroundIdD || "",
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
                    imageRef: clip.imageRef || "",
                    trailerScriptKo: clip.trailerScriptKo || "",
                    trailerScriptEn: clip.trailerScriptEn || "",
                    directionAnalysis: clip.directionAnalysis || undefined,
                  })),
                })),
                voicePrompts: partData.voicePrompts.map(vp => ({
                  promptKo: vp.promptKo,
                  promptEn: vp.promptEn,
                })),
                characterIdSummary: partData.meta?.characterIdSummary || [],
                genre: partData.meta?.genre || undefined,
              };
              partsToCache[i] = part;
            }
          } catch (error) {
            console.error(`[StoryboardSubmit] Failed to load part ${i} from Firestore:`, error);
          }
        }

        if (part) allPrevParts.push(part);
      }

      if (Object.keys(partsToCache).length > 0) {
        setStoryboardGenerator(prev => ({
          ...prev,
          parts: { ...prev.parts, ...partsToCache },
        }));
      }

      prevPartContext = buildPrevPartContext(allPrevParts);
    }

    console.log("[StoryboardSubmit] prevPartContext", {
      partIndex,
      availableStoryboardParts: Object.keys(storyboardGenerator.parts),
      hasPrevPartContext: !!prevPartContext,
      prevPartContextKeys: prevPartContext ? Object.keys(prevPartContext) : [],
      backgroundRegistrySize:
        prevPartContext && typeof prevPartContext.background_registry === "object" && prevPartContext.background_registry
          ? Object.keys(prevPartContext.background_registry as Record<string, unknown>).length
          : 0,
    });

    try {
      // Submit job to orchestrator
      const response = await fetch("/api/storyboard/orchestrator/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectId: currentProjectId,
          sourceText: params.sourceText,
          partIndex,
          // Conditions
          storyCondition: params.storyCondition,
          imageCondition: params.imageCondition,
          videoCondition: params.videoCondition,
          soundCondition: params.soundCondition,
          // Guides
          imageGuide: params.imageGuide,
          videoGuide: params.videoGuide,
          // New configuration
          targetTime: params.targetTime,
          customInstruction: params.customInstruction,
          backgroundInstruction: params.backgroundInstruction,
          negativeInstruction: params.negativeInstruction,
          videoInstruction: params.videoInstruction,
          imageInstruction: params.imageInstruction,
          clipCount: params.clipCount,
          // Trailer-specific params
          imagePromptQA: params.imagePromptQA || "",
          selectedTrailerScript: params.selectedTrailerScript || "",
          isTrailerMode: params.isTrailerMode ?? false,
          detectedLocations: params.detectedLocations ?? null,
          adaptedScenes: params.adaptedScenes ?? null,
          genre: params.genre,
          prevPartContext,
          skipRag: params.skipRag ?? false,
          // API key
          apiKey: customApiKey,
        }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "API request failed");


      // Store job ID for tracking (both ref and state)
      storyboardJobIdRef.current = data.jobId || null;
      setStoryboardJobId(data.jobId || null);

      // Save jobId to Firestore so it persists across page navigations
      if (data.jobId) {
        await saveStoryboardMeta(currentProjectId, data.jobId);
      }

      // Job is now running in background - UI will update via Firestore subscription
    } catch (err: unknown) {
      const errorMessage =
        err instanceof Error ? err.message : "An unknown error occurred.";
      setStoryboardGenerator(prev => ({
        ...prev,
        isGenerating: false,
        error: errorMessage,
      }));
    }
  }, [buildPrevPartContext, currentProjectId, customApiKey, storyboardGenerator.parts]);

  const cancelStoryboardGeneration = useCallback(async () => {
    const activeJobId = storyboardJobIdRef.current || storyboardJobId;

    if (!activeJobId) {
      setStoryboardGenerator(prev => ({
        ...prev,
        isGenerating: false,
      }));
      return;
    }

    try {
      const response = await fetch("/api/storyboard/orchestrator/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ jobId: activeJobId }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Failed to cancel storyboard generation.");

      if (currentProjectId) {
        await updateStoryboardJobId(currentProjectId, null);
      }

      setStoryboardGenerator(prev => ({
        ...prev,
        isGenerating: false,
        error: null,
      }));
    } catch (err: unknown) {
      const errorMessage = err instanceof Error ? err.message : "An unknown error occurred.";
      setStoryboardGenerator(prev => ({
        ...prev,
        isGenerating: false,
        error: errorMessage,
      }));
      throw err instanceof Error ? err : new Error(errorMessage);
    } finally {
      storyboardJobIdRef.current = null;
      setStoryboardJobId(null);
    }
  }, [currentProjectId, storyboardJobId]);

  const clearStoryboardError = useCallback(() => {
    setStoryboardGenerator(prev => ({
      ...prev,
      error: null,
    }));
  }, []);

  const pendingDataset = pendingDatasets[0] ?? null;

  const approveDataset = useCallback(async (partIndex?: number) => {
    if (!currentProjectId) return;
    const target = typeof partIndex === "number"
      ? pendingDatasets.find(dataset => dataset.partIndex === partIndex)
      : pendingDatasets[0];
    if (!target) return;

    const { d1, d2 } = target;
    const targetPartIndex = target.partIndex;

    await uploadDataset(currentProjectId, "d1", targetPartIndex, d1);
    await uploadDataset(currentProjectId, "d2", targetPartIndex, d2);
    setPendingDatasets(prev => prev.filter(dataset => dataset.partIndex !== targetPartIndex));

    // Fire-and-forget RAG example upsert — must never block or surface errors
    const examples = extractExamplesFromD1(d1, customApiKey || undefined);
    Promise.allSettled(examples.map(approveExample)).then((results) => {
      const failed = results.filter((r) => r.status === "rejected").length;
      if (failed > 0) {
        console.warn(`[RAG] ${failed}/${examples.length} example upserts failed`);
      }
    });
  }, [pendingDatasets, currentProjectId, customApiKey]);

  const rejectDataset = useCallback((partIndex?: number) => {
    if (typeof partIndex === "number") {
      setPendingDatasets(prev => prev.filter(dataset => dataset.partIndex !== partIndex));
      return;
    }

    setPendingDatasets(prev => prev.slice(1));
  }, []);

  // Split image prompts into Start/End frames for Vidu video AI
  const splitStartEndFrames = useCallback(async () => {
    if (storyboardGenerator.scenes.length === 0) {
      setStoryboardGenerator(prev => ({
        ...prev,
        error: "No storyboard data available. Please generate a storyboard first.",
      }));
      return;
    }

    setStoryboardGenerator(prev => ({
      ...prev,
      isGenerating: true,
      error: null,
    }));

    try {
      const response = await fetch("/api/split_start_end_frames", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scenes: storyboardGenerator.scenes, apiKey: customApiKey }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "API request failed");

      // Update Firestore with new imagePrompt and imagePromptEnd values
      if (currentProjectId) {
        for (let sceneIndex = 0; sceneIndex < data.scenes.length; sceneIndex++) {
          const scene = data.scenes[sceneIndex];
          for (let clipIndex = 0; clipIndex < scene.clips.length; clipIndex++) {
            const clip = scene.clips[clipIndex];
            await updateClipFieldFirestore(currentProjectId, sceneIndex, clipIndex, 'imagePrompt', clip.imagePrompt || "");
            // Always write imagePromptEnd — empty string clears stale values from previous splits
            await updateClipFieldFirestore(currentProjectId, sceneIndex, clipIndex, 'imagePromptEnd', clip.imagePromptEnd || "");
          }
        }
      }

      setStoryboardGenerator(prev => ({
        ...prev,
        isGenerating: false,
        scenes: data.scenes,
      }));
    } catch (err: unknown) {
      const errorMessage =
        err instanceof Error ? err.message : "An unknown error occurred.";
      setStoryboardGenerator(prev => ({
        ...prev,
        isGenerating: false,
        error: errorMessage,
      }));
    }
  }, [storyboardGenerator.scenes, currentProjectId]);

  // Import storyboard from JSON file
  const importStoryboard = useCallback(async (scenes: Scene[], voicePrompts: VoicePrompt[], characterIdSummary?: CharacterIdSummary[], genre?: string, partIndex?: number) => {
    if (!scenes || scenes.length === 0) {
      setStoryboardGenerator(prev => ({
        ...prev,
        error: "Invalid import data: no scenes found.",
      }));
      return;
    }

    // Clear existing storyboard first
    if (currentProjectId) {
      try {
        await clearStoryboard(currentProjectId);
      } catch (error) {
        console.error("Error clearing existing storyboard:", error);
      }
    }

    // Save imported data to Firestore
    if (currentProjectId) {
      try {
        await saveStoryboardMeta(currentProjectId, undefined, undefined, characterIdSummary, genre);
        await saveVoicePrompts(currentProjectId, voicePrompts || []);

        for (let sceneIndex = 0; sceneIndex < scenes.length; sceneIndex++) {
          const scene = scenes[sceneIndex];
          await saveScene(currentProjectId, sceneIndex, { sceneTitle: scene.sceneTitle });

          for (let clipIndex = 0; clipIndex < scene.clips.length; clipIndex++) {
            const clip = scene.clips[clipIndex];
            await saveClip(currentProjectId, sceneIndex, clipIndex, {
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
              characterInfo: clip.characterInfo || "",
              dialogue: clip.dialogue || "",
              dialogueEn: clip.dialogueEn || "",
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
            });
          }
        }
      } catch (error) {
        console.error("Error saving imported storyboard to Firestore:", error);
      }
    }

    // Update state
    setStoryboardGenerator(prev => {
      const targetPartIndex = partIndex ?? prev.activePartIndex;
      return {
        ...prev,
        isGenerating: false,
        error: null,
        scenes,
        voicePrompts,
        characterIdSummary: characterIdSummary || [],
        genre,
        activePartIndex: targetPartIndex,
        parts: { ...prev.parts, [targetPartIndex]: { scenes, voicePrompts, characterIdSummary, genre } },
      };
    });

    // Store as original for reset functionality
    setOriginalStoryboard({ scenes, voicePrompts, characterIdSummary, genre });
  }, [currentProjectId]);

  const clearStoryboardGeneration = useCallback(async (partIndex?: number) => {

    if (partIndex !== undefined) {
      // Clear a specific part only
      setStoryboardGenerator(prev => {
        const nextParts = { ...prev.parts };
        delete nextParts[partIndex];
        const nextActivePartIndex = prev.activePartIndex === partIndex ? 0 : prev.activePartIndex;
        const nextPart = nextParts[nextActivePartIndex];
        return {
          ...prev,
          scenes: nextPart?.scenes || [],
          voicePrompts: nextPart?.voicePrompts || [],
          characterIdSummary: nextPart?.characterIdSummary || [],
          genre: nextPart?.genre,
          activePartIndex: nextActivePartIndex,
          parts: nextParts,
        };
      });
      if (currentProjectId) {
        try {
          await clearStoryboardPart(currentProjectId, partIndex);
        } catch (error) {
          console.error("Error clearing storyboard part from Firestore:", error);
        }
      }
      return;
    }

    // Clear all parts
    storyboardJobIdRef.current = null;
    setStoryboardJobId(null);

    storyboardPartIndexRef.current = 0;
    setStoryboardGenerator({
      isGenerating: false,
      error: null,
      scenes: [],
      voicePrompts: [],
      characterIdSummary: [],
      genre: undefined,
      activePartIndex: 0,
      parts: {},
    });
    setOriginalStoryboard(null);

    if (currentProjectId) {
      try {
        await clearStoryboard(currentProjectId);
      } catch (error) {
        console.error("Error clearing storyboard from Firestore:", error);
      }
    }

    clearStageResult(5);
  }, [currentProjectId, clearStageResult, storyboardGenerator.scenes.length]);

  const setActiveStoryboardPartIndex = useCallback((partIndex: number) => {
    setStoryboardGenerator(prev => {
      const part = prev.parts[partIndex];
      return {
        ...prev,
        activePartIndex: partIndex,
        scenes: part?.scenes ?? [],
        voicePrompts: part?.voicePrompts ?? [],
        characterIdSummary: part?.characterIdSummary ?? [],
        genre: part?.genre,
      };
    });
  }, []);

  const getScenesForPart = useCallback((partIndex: number): Scene[] => {
    return storyboardGenerator.parts[partIndex]?.scenes || [];
  }, [storyboardGenerator.parts]);

  const getGeneratedPartIndices = useCallback((): number[] => {
    return Object.keys(storyboardGenerator.parts)
      .map(Number)
      .sort((a, b) => a - b);
  }, [storyboardGenerator.parts]);

  const getStoryPartIndices = useCallback((): number[] => {
    // Primary: StorySplitter result is the canonical list of all story parts
    if (storySplitter.result?.parts && storySplitter.result.parts.length > 0) {
      return storySplitter.result.parts.map((_, i) => i);
    }
    // Fallback: storyboard parts (covers legacy projects or skipped StorySplitter)
    return getGeneratedPartIndices();
  }, [storySplitter.result, getGeneratedPartIndices]);

  // Update a specific clip's prompt field
  const updateClipPrompt = useCallback((
    sceneIndex: number,
    clipIndex: number,
    field: EditableClipField,
    value: string
  ) => {
    setStoryboardGenerator(prev => {
      const newScenes = [...prev.scenes];
      const scene = { ...newScenes[sceneIndex] };
      const clips = [...scene.clips];
      const clip = { ...clips[clipIndex], [field]: value };

      // Recalculate soraVideoPrompt (combination of imagePrompt, videoPrompt, dialogueEn, sfxEn, bgmEn)
      const soraParts = [
        clip.imagePrompt,
        clip.videoPrompt,
        clip.dialogueEn,
        clip.sfxEn,
        clip.bgmEn,
      ].filter((part) => part && part.trim() !== "");
      clip.soraVideoPrompt = soraParts.join("\n");

      clips[clipIndex] = clip;
      scene.clips = clips;
      newScenes[sceneIndex] = scene;

      // Persist to Firestore (per-part path)
      const activePartIndex = prev.activePartIndex;
      if (currentProjectId) {
        updatePartClipFieldFirestore(currentProjectId, activePartIndex, sceneIndex, clipIndex, field, value)
          .catch(error => console.error("Error updating clip in Firestore:", error));
        updatePartClipFieldFirestore(currentProjectId, activePartIndex, sceneIndex, clipIndex, 'soraVideoPrompt', clip.soraVideoPrompt)
          .catch(error => console.error("Error updating soraVideoPrompt in Firestore:", error));
        // Also update flat path for backwards compat
        updateClipFieldFirestore(currentProjectId, sceneIndex, clipIndex, field, value)
          .catch(() => {/* flat path may not exist for newer projects */});
        updateClipFieldFirestore(currentProjectId, sceneIndex, clipIndex, 'soraVideoPrompt', clip.soraVideoPrompt)
          .catch(() => {/* flat path may not exist for newer projects */});
      }
      const prevPart = prev.parts[activePartIndex] || { scenes: [], voicePrompts: prev.voicePrompts };
      const nextParts = { ...prev.parts, [activePartIndex]: { ...prevPart, scenes: newScenes } };
      return { ...prev, scenes: newScenes, parts: nextParts };
    });
  }, [currentProjectId]);

  // Update a specific clip's imageRef (S3 URL) and sync to stageResults
  const updateClipImageRef = useCallback((
    sceneIndex: number,
    clipIndex: number,
    imageRef: string
  ) => {
    setStoryboardGenerator(prev => {
      const newScenes = [...prev.scenes];
      const scene = { ...newScenes[sceneIndex] };
      const clips = [...scene.clips];
      clips[clipIndex] = { ...clips[clipIndex], imageRef };
      scene.clips = clips;
      newScenes[sceneIndex] = scene;

      // Also update stageResults so Stage 7 can access the images immediately
      setStageResults(prevResults => ({
        ...prevResults,
        4: { scenes: newScenes, voicePrompts: prev.voicePrompts }
      }));

      const activePartIndex = prev.activePartIndex;
      const prevPart = prev.parts[activePartIndex] || { scenes: [], voicePrompts: prev.voicePrompts };
      const nextParts = { ...prev.parts, [activePartIndex]: { ...prevPart, scenes: newScenes } };
      return { ...prev, scenes: newScenes, parts: nextParts };
    });
  }, []);

  // Get the original AI-generated prompt value for reset functionality
  const getOriginalClipPrompt = useCallback((
    sceneIndex: number,
    clipIndex: number,
    field: EditableClipField
  ): string | null => {
    if (!originalStoryboard) return null;

    const scene = originalStoryboard.scenes?.[sceneIndex];
    const clip = scene?.clips?.[clipIndex];
    return clip?.[field] ?? null;
  }, [originalStoryboard]);

  // BgSheet Generator methods
  const startBgSheetAnalysis = useCallback(async (text: string, styleKeyword: string, backgroundBasePrompt: string): Promise<BgSheetBackground[]> => {
    if (!text) {
      setBgSheetGenerator(prev => ({
        ...prev,
        error: "No script found. Please upload a file in Stage 1 first.",
      }));
      return [];
    }

    bgSheetAnalysisAbortRef.current?.abort();
    const abortController = new AbortController();
    bgSheetAnalysisAbortRef.current = abortController;

    setBgSheetGenerator(prev => ({
      ...prev,
      isAnalyzing: true,
      error: null,
      result: null,
    }));

    try {
      const response = await fetch("/api/generate_bg_sheet/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
        signal: abortController.signal,
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "API request failed");

      // Create backgrounds without IDs first
      const backgroundsFromApi = data.backgrounds.map((b: { name: string; description: string }) => ({
        ...b,
        images: BACKGROUND_ANGLES.map((angle) => ({
          angle,
          prompt: "",
          imageBase64: "",
          isGenerating: false,
        })),
      }));

      // Save to Firestore and get back the Firestore document IDs
      // Clear old backgrounds first to avoid stale data persisting
      let backgroundsWithImages: BgSheetBackground[] = [];
      if (currentProjectId) {
        await clearBgSheet(currentProjectId);
        await saveBgSheetSettings(currentProjectId, {
          styleKeyword,
          backgroundBasePrompt,
        });

        // Save each background and capture the Firestore ID
        backgroundsWithImages = await Promise.all(
          backgroundsFromApi.map(async (bg: Omit<BgSheetBackground, 'id'>) => {
            const firestoreId = await saveBackground(currentProjectId, {
              name: bg.name,
              description: bg.description,
              angles: [],
            });
            return { ...bg, id: firestoreId };
          })
        );
      } else {
        // Fallback to client-side UUIDs if no project (shouldn't happen)
        backgroundsWithImages = backgroundsFromApi.map((bg: Omit<BgSheetBackground, 'id'>) => ({
          ...bg,
          id: crypto.randomUUID(),
        }));
      }

      const metadata: BgSheetResultMetadata = {
        backgrounds: backgroundsWithImages.map((bg) => ({
          id: bg.id,
          name: bg.name,
          description: bg.description,
          images: bg.images.map((img) => ({
            angle: img.angle,
            prompt: img.prompt,
            imageId: "",
          })),
        })),
        styleKeyword,
        backgroundBasePrompt,
      };

      setBgSheetGenerator(prev => ({
        ...prev,
        isAnalyzing: false,
        error: null,
        result: metadata,
      }));

      return backgroundsWithImages;
    } catch (err: unknown) {
      if (err instanceof Error && err.name === "AbortError") return [];
      const errorMessage = err instanceof Error ? err.message : "An unknown error occurred.";
      setBgSheetGenerator(prev => ({
        ...prev,
        isAnalyzing: false,
        error: errorMessage,
      }));
      return [];
    }
  }, [currentProjectId]);

  const clearBgSheetAnalysis = useCallback(async () => {
    setBgSheetGenerator(prev => ({
      ...prev,
      isAnalyzing: false,
      error: null,
      result: null,
    }));

    if (currentProjectId) {
      try {
        const backgrounds = await getBackgrounds(currentProjectId);
        await Promise.allSettled(
          backgrounds.map(bg => deleteAllBackgroundImages(currentProjectId, bg.id))
        );
        await clearBgSheet(currentProjectId);
      } catch (error) {
        console.error("Error clearing bg sheet:", error);
      }
    }

    clearStageResult(4);
  }, [currentProjectId, clearStageResult]);

  const cancelBgSheetAnalysis = useCallback(() => {
    bgSheetAnalysisAbortRef.current?.abort();
    bgSheetAnalysisAbortRef.current = null;
    setBgSheetGenerator(prev => ({ ...prev, isAnalyzing: false }));
  }, []);

  const setBgSheetResult = useCallback((result: BgSheetResultMetadata) => {
    setBgSheetGenerator(prev => {
      const existingMap = new Map(
        (prev.result?.backgrounds ?? []).map(bg => [bg.id, { pushedToAssets: bg.pushedToAssets, pushedAngles: bg.pushedAngles }])
      );
      return {
        ...prev,
        result: {
          ...result,
          backgrounds: result.backgrounds.map(bg => ({
            ...bg,
            pushedToAssets: bg.pushedToAssets ?? existingMap.get(bg.id)?.pushedToAssets,
            pushedAngles: bg.pushedAngles ?? existingMap.get(bg.id)?.pushedAngles,
          })),
        },
      };
    });
  }, []);

  // Character Sheet Generator methods
  const startCharacterSheetAnalysis = useCallback(async (text: string, styleKeyword: string, characterBasePrompt: string): Promise<Character[]> => {
    if (!text) {
      setCharacterSheetGenerator(prev => ({
        ...prev,
        error: "No script found. Please upload a file in Stage 1 first.",
      }));
      return [];
    }

    setCharacterSheetGenerator({
      isAnalyzing: true,
      error: null,
      result: null,
    });

    try {
      const response = await fetch("/api/generate_character_sheet/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "API request failed");

      // Create characters without IDs first
      const charactersFromApi = data.characters.map((c: { name: string; appearance: string; clothing: string; personality: string; backgroundStory: string }) => ({
        ...c,
        imagePrompt: "",
        imageBase64: "",
        isGenerating: false,
      }));

      // Save to Firestore and get back the Firestore document IDs
      let charactersWithImages: Character[] = [];
      if (currentProjectId) {
        await saveCharacterSheetSettings(currentProjectId, {
          styleKeyword,
          characterBasePrompt,
        });

        // Save each character and capture the Firestore ID
        charactersWithImages = await Promise.all(
          charactersFromApi.map(async (char: Omit<Character, 'id'>) => {
            const firestoreId = await saveCharacter(currentProjectId, {
              name: char.name,
              // Role & Identity fields
              role: char.role || "unknown",
              isProtagonist: char.isProtagonist || false,
              age: char.age || "",
              gender: char.gender || "",
              traits: char.traits || "",
              // Description fields
              appearance: char.appearance,
              clothing: char.clothing,
              personality: char.personality,
              backgroundStory: char.backgroundStory,
              imageRef: "",
              imagePrompt: "",
            });
            return { ...char, id: firestoreId };
          })
        );
      } else {
        // Fallback to client-side UUIDs if no project (shouldn't happen)
        charactersWithImages = charactersFromApi.map((c: Omit<Character, 'id'>) => ({
          ...c,
          id: crypto.randomUUID(),
        }));
      }

      const metadata: CharacterSheetResultMetadata = {
        characters: charactersWithImages.map((char) => ({
          id: char.id,
          name: char.name,
          role: char.role || "unknown",
          isProtagonist: char.isProtagonist || false,
          age: char.age || "",
          gender: char.gender || "",
          traits: char.traits || "",
          appearance: char.appearance,
          clothing: char.clothing,
          personality: char.personality,
          backgroundStory: char.backgroundStory,
          profileImageId: "",
          profileImagePrompt: "",
          masterSheetImageId: "",
          masterSheetImagePrompt: "",
          imageId: "",
          imagePrompt: "",
        })),
        styleKeyword,
        characterBasePrompt,
        genre: "fantasy",
        styleSlots: [],
        activeStyleIndex: null,
      };

      setCharacterSheetGenerator({
        isAnalyzing: false,
        error: null,
        result: metadata,
      });

      return charactersWithImages;
    } catch (err: unknown) {
      const errorMessage = err instanceof Error ? err.message : "An unknown error occurred.";
      setCharacterSheetGenerator(prev => ({
        ...prev,
        isAnalyzing: false,
        error: errorMessage,
      }));
      return [];
    }
  }, [currentProjectId]);

  const clearCharacterSheetAnalysis = useCallback(async () => {
    setCharacterSheetGenerator({
      isAnalyzing: false,
      error: null,
      result: null,
    });

    if (currentProjectId) {
      try {
        await clearCharacterSheet(currentProjectId);
      } catch (error) {
        console.error("Error clearing character sheet from Firestore:", error);
      }
    }

    clearStageResult(3);
  }, [currentProjectId, clearStageResult]);

  const setCharacterSheetResult = useCallback((result: CharacterSheetResultMetadata) => {
    setCharacterSheetGenerator(prev => ({ ...prev, result }));
  }, []);

  // Prop Designer methods
  const setPropDesignerResult = useCallback((result: PropDesignerResultMetadata) => {
    setPropDesignerGenerator(prev => ({ ...prev, result }));
  }, []);

  const clearPropDesignerData = useCallback(async () => {
    if (process.env.NODE_ENV !== "production") {
      console.log("[PropDesigner][clearPropDesignerData] start", {
        hasProject: !!currentProjectId,
      });
    }
    setPropDesignerGenerator({
      isAnalyzing: false,
      error: null,
      result: null,
    });

    if (currentProjectId) {
      try {
        await clearPropDesigner(currentProjectId);
        if (process.env.NODE_ENV !== "production") {
          console.log("[PropDesigner][clearPropDesignerData] firestore_cleared");
        }
      } catch (error) {
        console.error("Error clearing prop designer from Firestore:", error);
      }
    }
  }, [currentProjectId]);

  const pushPropsToAssets = useCallback(async () => {
    if (!currentProjectId) return;
    await pushPropsToAssetsFirestore(currentProjectId);
    setPropDesignerGenerator(prev => {
      if (!prev.result) return prev;
      if (process.env.NODE_ENV !== "production") {
        const total = prev.result.props.length;
        const withImageRef = prev.result.props.filter(p => !!p.designSheetImageRef).length;
        const charWithRef = prev.result.props.filter(p => p.category === "character" && !!p.designSheetImageRef).length;
        const objWithRef = prev.result.props.filter(p => p.category === "object" && !!p.designSheetImageRef).length;
        console.log("[PropDesigner][pushPropsToAssets]", {
          total,
          withImageRef,
          charWithRef,
          objWithRef,
        });
      }
      return {
        ...prev,
        result: {
          ...prev.result,
          props: prev.result.props.map(p =>
            p.designSheetImageRef ? { ...p, pushedToAssets: true } : p
          ),
        },
      };
    });
  }, [currentProjectId]);

  const setActiveBgPartIndex = useCallback((index: number) => {
    setBgSheetGenerator(prev => ({ ...prev, activeBgPartIndex: index }));
  }, []);

  const pushBgsToAssets = useCallback(async (partIndex: number) => {
    if (!currentProjectId) return;
    await pushBgsToAssetsFirestore(currentProjectId, partIndex);
    setBgSheetGenerator(prev => {
      if (!prev.result) return prev;
      return {
        ...prev,
        result: {
          ...prev.result,
          backgrounds: prev.result.backgrounds.map(bg => {
            if ((bg.partIndex ?? 0) !== partIndex || !bg.images.some(i => i.imageId)) return bg;
            const pushedAngles = bg.images.filter(i => !!i.imageId).map(i => i.angle);
            return { ...bg, pushedToAssets: true, pushedAngles };
          }),
        },
      };
    });
  }, [currentProjectId]);

  const renameProp = useCallback(async (propId: string, newName: string) => {
    if (!currentProjectId) return;
    await updateProp(currentProjectId, propId, { name: newName });
    setPropDesignerGenerator(prev => {
      if (!prev.result) return prev;
      return {
        ...prev,
        result: {
          ...prev.result,
          props: prev.result.props.map(p =>
            p.id === propId ? { ...p, name: newName } : p
          ),
        },
      };
    });
  }, [currentProjectId]);

  const unpushProp = useCallback(async (propId: string) => {
    if (!currentProjectId) return;
    await updateProp(currentProjectId, propId, { pushedToAssets: false });
    setPropDesignerGenerator(prev => {
      if (!prev.result) return prev;
      return {
        ...prev,
        result: {
          ...prev.result,
          props: prev.result.props.map(p =>
            p.id === propId ? { ...p, pushedToAssets: false } : p
          ),
        },
      };
    });
  }, [currentProjectId]);

  const unpushBg = useCallback(async (bgId: string, angle?: string) => {
    if (!currentProjectId) return;
    if (angle) {
      // Remove one specific angle; unpush background entirely if no angles remain
      setBgSheetGenerator(prev => {
        if (!prev.result) return prev;
        const bg = prev.result.backgrounds.find(b => b.id === bgId);
        const newPushedAngles = (bg?.pushedAngles ?? []).filter(a => a !== angle);
        const stillPushed = newPushedAngles.length > 0;
        updateBackground(currentProjectId, bgId, {
          pushedAngles: newPushedAngles,
          pushedToAssets: stillPushed,
        }).catch(console.error);
        return {
          ...prev,
          result: {
            ...prev.result,
            backgrounds: prev.result.backgrounds.map(b =>
              b.id === bgId
                ? { ...b, pushedAngles: newPushedAngles, pushedToAssets: stillPushed }
                : b
            ),
          },
        };
      });
    } else {
      await updateBackground(currentProjectId, bgId, { pushedToAssets: false, pushedAngles: [] });
      setBgSheetGenerator(prev => {
        if (!prev.result) return prev;
        return {
          ...prev,
          result: {
            ...prev.result,
            backgrounds: prev.result.backgrounds.map(bg =>
              bg.id === bgId ? { ...bg, pushedToAssets: false, pushedAngles: [] } : bg
            ),
          },
        };
      });
    }
  }, [currentProjectId]);

  // Navigation methods (follow pipeline order, skipping tool-only and skipped stages)
  const goToNextStage = useCallback(() => {
    const idx = pipelineStageIds.indexOf(currentStage);
    if (idx !== -1 && idx < pipelineStageIds.length - 1) {
      setCurrentStage(pipelineStageIds[idx + 1]);
    }
  }, [currentStage, pipelineStageIds, setCurrentStage]);

  const goToPreviousStage = useCallback(() => {
    const idx = pipelineStageIds.indexOf(currentStage);
    if (idx > 0) {
      setCurrentStage(pipelineStageIds[idx - 1]);
    }
  }, [currentStage, pipelineStageIds, setCurrentStage]);

  // File management methods
  const addFile = (file: File) => {
    setUploadedFiles((prev) => [...prev, file]);
  };

  const removeFile = (index: number) => {
    setUploadedFiles((prev) => prev.filter((_, i) => i !== index));
  };

  // Stage results methods
  const setStageResult = useCallback((stage: number, result: unknown) => {
    setStageResults((prev) => ({ ...prev, [stage]: result }));
  }, []);

  const getStageResult = useCallback((stage: number) => {
    return stageResults[stage];
  }, [stageResults]);

  // Reload data from Firestore
  const reloadFromFirestore = useCallback(async () => {
    await loadFromFirestore();
  }, [loadFromFirestore]);

  // Splitter crop event bus
  const [splitterCropUpdates, setSplitterCropUpdates] = useState<
    Array<{ pageIndex: number; panelIndex: number; s3Url: string; ts: number }>
  >([]);
  const notifySplitterCropSaved = useCallback(
    (pageIndex: number, panelIndex: number, s3Url: string) => {
      setSplitterCropUpdates((prev) => [
        ...prev,
        { pageIndex, panelIndex, s3Url, ts: Date.now() },
      ]);
    },
    []
  );

  return (
    <MithrilContext.Provider
      value={{
        // Loading state
        isLoading,
        // Current project ID
        currentProjectId,
        // Project type
        projectType,
        totalStages,
        // Navigation
        currentStage,
        setCurrentStage,
        goToNextStage,
        goToPreviousStage,
        // File management
        uploadedFiles,
        setUploadedFiles,
        addFile,
        removeFile,
        // Stage results
        stageResults,
        setStageResult,
        getStageResult,
        // Custom API Key (for image generation)
        customApiKey,
        setCustomApiKey,
        // Video API Key (for video generation)
        videoApiKey,
        setVideoApiKey,
        // Story Splitter
        storySplitter,
        startStorySplit,
        clearStorySplit,
        // Story Adaptation (Stage 4a)
        storyAdaptation,
        saveStoryAdaptationResult,
        clearStoryAdaptation,
        setStoryAdaptationGenerating,
        setStoryAdaptationActivePartIndex,
        // Storyboard Generator
        storyboardGenerator,
        startStoryboardGeneration,
        splitStartEndFrames,
        importStoryboard,
        clearStoryboardGeneration,
        clearStoryboardError,
        cancelStoryboardGeneration,
        updateClipPrompt,
        updateClipImageRef,
        getOriginalClipPrompt,
        setActiveStoryboardPartIndex,
        getScenesForPart,
        getGeneratedPartIndices,
        getStoryPartIndices,
        // BgSheet Generator
        bgSheetGenerator,
        startBgSheetAnalysis,
        cancelBgSheetAnalysis,
        clearBgSheetAnalysis,
        setBgSheetResult,
        setActiveBgPartIndex,
        pushBgsToAssets,
        // Character Sheet Generator
        characterSheetGenerator,
        startCharacterSheetAnalysis,
        clearCharacterSheetAnalysis,
        setCharacterSheetResult,
        // Prop Designer Generator
        propDesignerGenerator,
        setPropDesignerResult,
        clearPropDesignerData,
        pushPropsToAssets,
        renameProp,
        unpushProp,
        unpushBg,
        // Upload Type (novel vs chapter)
        uploadType,
        setUploadType,
        isStageSkipped,
        // Reload
        reloadFromFirestore,
        // Splitter crop event bus
        splitterCropUpdates,
        notifySplitterCropSaved,
        // Dataset review
        pendingDataset,
        pendingDatasets,
        approveDataset,
        rejectDataset,
      }}
    >
      {children}
    </MithrilContext.Provider>
  );
};

export const useMithril = () => {
  const context = useContext(MithrilContext);
  if (!context) {
    throw new Error("useMithril must be used within a MithrilProvider");
  }
  return context;
};
