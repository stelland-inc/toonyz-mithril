"use client";

import { createContext, useContext, useState, useCallback, useEffect, useMemo, ReactNode, useRef, Dispatch, SetStateAction } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import type { Scene, VoicePrompt, CharacterIdSummary } from "./StoryboardGenerator/types";
import type { BgSheetResultMetadata } from "./BgSheetGenerator/types";
import type { CharacterSheetResultMetadata, Character } from "./CharacterSheetGenerator/types";
import type { PropDesignerResultMetadata, Prop, DetectedId, PropDesignerSettings } from "./PropDesigner/types";
import { useProject } from "@/contexts/ProjectContext";
import { ProjectType, UiMode, getTotalStages, isValidStage, getDefaultProjectType, getPipelineStages, getModeStages, isPipelineStage, getStageConfig, CHARACTER_HUB_PROJECT_TYPES, isRc3ProjectType, isRc3ComicProjectType, panelStageId } from "./config/projectTypes";
import { isMockPipelineEnabled, mockDelay, MOCK_CHARACTER_NAMES, MOCK_IMAGE_URL } from "./Studio/mockPipeline";
import { useUiMode } from "./hooks/useUiMode";
import {
  storySetupBlock as computeStorySetupBlock,
  isStageLockedBySetup,
  type StorySetupBlock,
  type StorySetupSaveState,
} from "./storySetup/gate";
import { newSettingsWriteCounter, writePipelineSettings } from "./storySetup/settingsWrite";
import { rc3StepKeyOf, type Rc3Prerequisite, type Rc3StepOverview } from "./storySetup/stepStatus";
import { useRc3StepOverview } from "./storySetup/useRc3StepOverview";
import { useVideoStoryboardProject } from "@/lib/rc3/rc3VideoStoryboard";
import { isRc3Enabled } from "@/lib/rc3/rc3Enabled";
import { followsSavedSettingsLive, settingsFromServer } from "./storySetup/settingsLive";
import { subscribeStorySetupStatus, type StorySetupStatus } from "./services/firestore/storyDraft";
import { addComicPartDigests } from "./services/firestore/comic";
import { useConversionOutputsRebuild } from "./storySetup/useConversionOutputsRebuild";
import { canonicalJson, type SourceState } from "./Rc3Script/utils/sourceVersion";
import { sha256Hex } from "@/lib/digest";
import { useRc3Selection, type Rc3Selection } from "./hooks/useRc3Selection";


// Story Adaptation Firestore service
import {
  saveStoryAdaptation,
  deleteStoryAdaptation,
  type AdaptedScene,
} from "./services/firestore/storyAdaptation";

// Firestore services
import {
  getMetadata,
  updateCurrentStage as updateCurrentStageFirestore,
  markStageVisited as markStageVisitedFirestore,
  getChapter,
  getPipelineSettings as getPipelineSettingsFirestore,
  savePipelineSettings as savePipelineSettingsFirestore,
  subscribeToPipelineSettings,
  getStorySplits,
  saveStorySplits,
  updateStorySplitsJobId,
  recordPromptProvenance,
  saveCharacterSheetSettings,
  saveCharacter,
  clearCharacterSheet,
  getBackgrounds,
  saveBgSheetSettings,
  saveBackground,
  clearBgSheet,
  deleteBackground,
  getIdConverter,
  getStoryboardMeta,
  getScenes,
  getClips,
  getVoicePrompts,
  saveStoryboardMeta,
  saveScene,
  savePartScene,
  saveClip,
  saveVoicePrompts,
  updateStoryboardJobId,
  updateClipField as updateClipFieldFirestore,
  updateClipFields as updateClipFieldsFirestore,
  updateClipPromptSourceKo as updateClipPromptSourceKoFirestore,
  clearStoryboard,
  // Part-namespaced storyboard functions
  getAvailablePartIndices,
  loadStoryboardPart,
  updatePartClipField as updatePartClipFieldFirestore,
  updatePartClipFields as updatePartClipFieldsFirestore,
  updatePartClipPromptSourceKo as updatePartClipPromptSourceKoFirestore,
  clearStoryboardPart,
  // PropDesigner (Stage 5)
  savePropDesignerSettings,
  saveProp,
  updateProp,
  updateBackground,
  saveDetectedIds,
  clearPropDesigner,
  pushPropsToAssets as pushPropsToAssetsFirestore,
  pushBgsToAssets as pushBgsToAssetsFirestore,
  type BackgroundDocument,
} from "./services/firestore";
import type { UploadType, StoryAdaptationDocument, PipelineSettings, ImageModelChoice } from "./services/firestore/types";
import { planGenreMigration } from "./config/workGenres";
import { deleteAllBackgroundImages, uploadDataset } from "./services/s3";
import type { PendingDataset } from "./services/datasets/types";
import { extractExamplesFromD1, approveExample } from "./services/examples";
import {
  loadCharacterSheet,
  loadBgSheet,
  loadStoryAdaptation,
  loadPropDesigner,
  loadImageGen,
  loadImageSplitter,
  loadStoryboard,
} from "./loaders/stageLoaders";
import type { StoryboardPartData } from "./loaders/types";
import { normalizeClip } from "./utils/normalizeClip";
import type { RawClip } from "./utils/normalizeClip";
import { sortPendingDatasets } from "./utils/sortPendingDatasets";
import { FINAL_SHOT_FIELD_PATH, applyClipFieldEdit, applySourceKoEdit, buildSoraVideoPrompt, invalidatesFinalShot, patchPartClip, planClipWrites } from "./utils/clipPromptPatch";
import { useDirectionAnalysisSubscription } from "./hooks/useDirectionAnalysisSubscription";
import { useStorySplitterSubscription } from "./hooks/useStorySplitterSubscription";
import {
  abandonStorySplitJob,
  restoreStorySplitJob,
  useStorySplitJobControl,
} from "./hooks/useStorySplitJobControl";
import { useStoryboardSubscription } from "./hooks/useStoryboardSubscription";
import { buildCharacterSourceFacts, type CharacterSourceFacts } from "./shared/characterSourceFacts";

const TOTAL_STAGES = 8;

// Editable clip field type (shared across components)
export type EditableClipField = 'imagePrompt' | 'imagePromptEnd' | 'imagePromptA' | 'imagePromptB' | 'imagePromptC' | 'imagePromptD' | 'attentionDevice' | 'attentionAction' | 'attentionExpression' | 'attentionMood' | 'videoPrompt' | 'videoPromptA' | 'videoPromptB' | 'videoPromptC' | 'videoPromptD' | 'dialogue' | 'dialogueEn' | 'sfx' | 'sfxEn' | 'bgm' | 'bgmEn' | 'story' | 'soraVideoPrompt' | 'veoVideoPrompt' | 'pixAiPrompt' | 'narration' | 'narrationEn' | 'trailerScriptKo' | 'trailerScriptEn' | 'backgroundId' | 'backgroundPrompt' | 'backgroundIdA' | 'backgroundIdB' | 'backgroundIdC' | 'backgroundIdD';

/** Array positions inside `parts[partIndex]`. */
export interface ClipPosition { scene: number; clip: number }
/** Firestore `scene_{sceneIndex}/clip_{clipIndex}` ids. */
export interface ClipDocIndex { sceneIndex: number; clipIndex: number }

// Types for Story Splitter
export interface Cliffhanger {
  sentence: string;
  reason: string;
}

export interface PartWithAnalysis {
  text: string;
  cliffhangers: Cliffhanger[];
  // Gate 2 episode auto-count (#679). Present only when the split ran in
  // episode mode; undefined on the classic fixed-num_parts path.
  episodeNumber?: number;
  cliffhangerSentence?: string;
  charCount?: number;
}

/**
 * Saved split parts as the context holds them. Keeps the episode number, cliffhanger sentence and
 * character count the live job path keeps too, so a refreshed page shows the same part cards.
 */
function normalizeSplitParts(raw: unknown): PartWithAnalysis[] {
  const parts = (Array.isArray(raw) ? raw : []) as (string | Partial<PartWithAnalysis>)[];
  return parts.map((part) => {
    if (typeof part === "string") return { text: part, cliffhangers: [] };
    return {
      text: part.text || "",
      cliffhangers: part.cliffhangers || [],
      ...(part.episodeNumber !== undefined ? { episodeNumber: part.episodeNumber } : {}),
      ...(part.cliffhangerSentence ? { cliffhangerSentence: part.cliffhangerSentence } : {}),
      ...(part.charCount !== undefined ? { charCount: part.charCount } : {}),
    };
  });
}

/**
 * Gate 2 (#679) options for a story split.
 *
 * When `autoEpisodes` is true the backend decides the episode count itself and
 * `numParts` is ignored. `seriesId` makes episode numbers continue across jobs
 * for an ongoing serialization instead of restarting at 1.
 *
 * Mode is normally selected by the backend's EPISODE_AUTO_SPLIT_ENABLED flag, not
 * here — StorySplitter reads it from the config endpoint and mirrors it. Setting
 * `autoEpisodes` explicitly is an override that works even when the flag is off,
 * kept for probe / eval callers; the backend ORs the two.
 */
export interface StorySplitOptions {
  autoEpisodes?: boolean;
  seriesId?: string;
  episodeMinChars?: number;
  episodeMaxChars?: number;
}

export interface SplitResult {
  parts: PartWithAnalysis[];
}

export interface StorySplitterState {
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

export interface StoryboardGeneratorState {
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
  matchedLocationId?: string;
  isReusable?: boolean;
  // Storyboard "N" of an "N-M" backgroundId slot (#768). Analysis-derived
  // sheets have none — they are named after the place, not "Background N".
  locationNumber?: string;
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
  // Whether detectedLocations came from a populated glossary, an empty one, or
  // a failed read — telemetry for how often the glossary read fails (#768 / B3-c)
  locationsSource?: 'glossary' | 'empty' | 'unavailable';
  // Story Adaptation (Stage 4a) output
  adaptedScenes?: AdaptedScene[];
  // Genre (from Stage 4a adaptation) — drives production-template selection on the backend
  genre?: string;
  skipRag?: boolean;
  // Adaptation version — 'v2' when clip-level specs are present (Story Adaptation V2)
  adaptationVersion?: 'v2';
  characterAppearances?: Record<string, string>;
  styleHint?: string;  // directing-style storyboard cue (e.g. "In the Mood for Love (16:9)")
  // #861: per-job override of the deploy-wide STORYBOARD_LLM_PROVIDER default.
  llmProvider?: "gemini" | "openai" | "anthropic";
}

// Types for shared state
interface MithrilContextProps {
  // Loading state
  isLoading: boolean;

  // Current project ID
  currentProjectId: string | null;

  // RC3 steps (#991 D6): the approved run / direction / storyboard the user picked; reset on project change
  rc3Selection: Rc3Selection;
  setRc3Selection: (patch: Partial<Rc3Selection>) => void;

  // Project type
  projectType: ProjectType;
  totalStages: number;

  // UI mode (simple guided flow vs expert pipeline stepper)
  uiMode: UiMode;
  setUiMode: (mode: UiMode) => void;
  /** False until uiMode has been read from localStorage. Gate any
   *  uiMode-driven routing/redirects on this to avoid pre-hydration flicker. */
  uiModeHydrated: boolean;

  // Navigation
  currentStage: number;
  setCurrentStage: (stage: number) => void;
  /** The stage the user was on before the most recent setCurrentStage jump.
   *  Null until a navigation has occurred (e.g. a fresh load). Lets tool stages
   *  (like Character Labeling) offer a "back to where I came from" action. */
  previousStage: number | null;
  goToNextStage: () => void;
  goToPreviousStage: () => void;
  /** Reason the current stage is not ready to advance, or null when it is.
   *  Set by the active stage component; cleared automatically on stage change so
   *  an unmounted stage can never leave the Next button stuck. */
  nextStageBlockedReason: string | null;
  setNextStageBlockedReason: (reason: string | null) => void;
  /** Why the project cannot leave Story setup yet (null = it can). Computed from saved data only;
   *  the stage rail, Next and Story setup itself all read this one value. */
  storySetupBlock: StorySetupBlock | null;
  /** True when Story setup is not finished enough to open this stage. Rail and Next both ask this. */
  isStageLocked: (stageId: number) => boolean;
  /**
   * The step bar's done rule: RC3 steps are done only by their own status (storySetup/stepStatus.ts), never by
   * position or a visit. Undefined for the old workflow, which keeps its position rule.
   */
  isStageComplete: ((stageId: number) => boolean | undefined) | undefined;
  /** #1070: the project has an approved RC3 script that is not outdated; the Script step holds Next without it. */
  rc3ScriptDone: boolean;
  /** RC3: the real state of every step and what each one needs first (null for the old workflow). */
  rc3StepOverview: Rc3StepOverview | null;
  /** #1186: the storyboard, video and final cut steps show the uploaded-video pages. */
  videoStoryboardProject: boolean;
  /**
   * What a stage needs from the steps before it. The rail shows a lock with the reason when it is missing (the stage
   * still opens as a preview), and Next is held by the same rule. Always met for the old workflow.
   */
  stagePrerequisite: (stageId: number) => Rc3Prerequisite;
  /** Audit F8 (RC3): RC3 Story setup reports whether a settings change is saving or failed; the gate reads it. */
  setStorySetupSaveState: (state: StorySetupSaveState) => void;
  /** Live status of the applied story (`idConverter/data`), or null when there is none. */
  storySetupStatus: StorySetupStatus | null;
  /** SHA-256 of each current story part's text (same digest RC3 runs record), or null while unknown. */
  storySourceDigests: string[] | null;
  /** Audit RC3-03: the part digests plus the applied story's revision and time, for `runSourceMatch`. */
  storySourceState: SourceState;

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
  startStorySplit: (text: string, guidelines: string, numParts: number, options?: StorySplitOptions) => Promise<void>;
  clearStorySplit: () => void;
  /** Stop the split in progress; nothing it produces is kept (#1062). */
  cancelStorySplit: () => Promise<void>;
  /** Re-read the saved split into context (after Story setup changed the split doc directly). */
  refreshStorySplit: () => Promise<void>;

  // Story Adaptation (Stage 4a)
  storyAdaptation: StoryAdaptationState;
  /** Resolves to the document as written (backfilled `sceneUid`s, frozen `originalScenes`),
   *  or null when the save was skipped or failed. */
  saveStoryAdaptationResult: (data: Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>) => Promise<StoryAdaptationDocument | null>;
  /** Put an already-persisted part document into state without writing it back. Used when
   *  a completed job turns out to be the one Firestore already holds. */
  adoptStoryAdaptationPart: (partIndex: number, doc: StoryAdaptationDocument) => void;
  clearStoryAdaptation: (partIndex?: number) => Promise<void>;
  setStoryAdaptationGenerating: (isGenerating: boolean, error?: string | null) => void;
  setStoryAdaptationActivePartIndex: (partIndex: number) => void;

  // Storyboard Generator (Stage 5)
  storyboardGenerator: StoryboardGeneratorState;
  /** A direction analysis job is in flight; it overwrites clip video prompts. */
  isDirectionAnalysisRunning: boolean;
  setStoryboardGenerator: Dispatch<SetStateAction<StoryboardGeneratorState>>;
  startStoryboardGeneration: (params: GenerateStoryboardParams, partIndex?: number) => Promise<void>;
  splitStartEndFrames: () => Promise<void>;
  importStoryboard: (scenes: Scene[], voicePrompts: VoicePrompt[], characterIdSummary?: CharacterIdSummary[], genre?: string, partIndex?: number) => Promise<void>;
  clearStoryboardGeneration: (partIndex?: number) => Promise<void>;
  clearStoryboardError: () => void;
  cancelStoryboardGeneration: () => Promise<void>;
  updateClipPrompt: (sceneIndex: number, clipIndex: number, field: EditableClipField, value: string) => void;
  updateClipPromptSourceKo: (sceneIndex: number, clipIndex: number, field: EditableClipField, value: string | null) => void;
  /** Part-explicit edit (#932): `pos` indexes the context arrays, `doc` the Firestore ids. Rejects on write failure. */
  updatePartClipPrompt: (partIndex: number, pos: ClipPosition, doc: ClipDocIndex, field: EditableClipField, value: string) => Promise<void>;
  updatePartClipPromptSourceKo: (partIndex: number, pos: ClipPosition, doc: ClipDocIndex, field: EditableClipField, value: string | null) => Promise<void>;
  updateClipImageRef: (sceneIndex: number, clipIndex: number, imageRef: string) => void;
  getOriginalClipPrompt: (sceneIndex: number, clipIndex: number, field: EditableClipField) => string | null;
  updateSceneStyle: (sceneIndex: number, styleId: string | null) => void;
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

  // Pipeline-wide settings (target duration/genre/instructions/episode count),
  // set at Stage 1 (IdConverter), consumed later by StorySplitter
  // (episodeCount -> numParts) and StoryAdaptation as defaults. The setter takes
  // a partial patch and merges it.
  pipelineSettings: PipelineSettings;
  /** True once the project's saved pipeline settings have been read. */
  pipelineSettingsLoaded: boolean;
  setPipelineSettings: (patch: PipelineSettings) => Promise<void>;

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

  // Last completed job IDs — persist after job clears so eval scores can be fetched
  lastStorySplitterJobId: string | null;
  lastStoryboardJobId: string | null;
}

const MithrilContext = createContext<MithrilContextProps | undefined>(undefined);

export const MithrilProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const { currentProject, currentProjectId } = useProject();
  const currentProjectRef = useRef(currentProject);
  currentProjectRef.current = currentProject;
  const router = useRouter();
  const searchParams = useSearchParams();

  // Loading state
  const [isLoading, setIsLoading] = useState(true);

  // Project type state (loaded from project metadata)
  const [projectType, setProjectType] = useState<ProjectType>(getDefaultProjectType());

  // UI mode (simple guided flow vs expert pipeline stepper).
  // Authoritative client persistence lives in localStorage (see useUiMode);
  // Firestore user prefs are a best-effort cross-device fallback written below.
  const { uiMode, setUiMode: setUiModeLocal, hydrated: uiModeHydrated } = useUiMode();
  const setUiMode = useCallback((mode: UiMode) => {
    setUiModeLocal(mode);
    // Fire-and-forget Firestore write-through. Must never block UI or throw.
    void fetch("/api/mithril/user/preferences", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uiMode: mode }),
    }).catch(() => {
      // ignore — localStorage already persisted the change
    });
  }, [setUiModeLocal]);

  // Calculate total stages based on project type
  const totalStages = useMemo(() => getTotalStages(projectType, uiMode), [projectType, uiMode]);

  // Helper: normalize a tool-only stage to a pipeline stage (e.g., stage 3 → stage 5)
  // Declared early because it's used by useEffects below.
  const normalizeStageForPipeline = useCallback((stage: number): number => {
    const pipelineStages = getPipelineStages(projectType, uiMode);
    const stageConfig = getStageConfig(projectType, stage, uiMode);

    // If the stage no longer exists (e.g. removed stage), fall back to the last pipeline stage.
    if (!stageConfig) {
      return pipelineStages[pipelineStages.length - 1]?.id ?? 1;
    }

    if (isPipelineStage(stageConfig)) return stage;

    // The character stage (3) is tool-only, but for the character-hub project types it is a real page (the 캐릭터
    // tab). A link or reload on ?stage=3 must land there, not on the nearest earlier step (the ID converter).
    if (stage === 3 && (CHARACTER_HUB_PROJECT_TYPES as readonly string[]).includes(projectType)) return stage;

    // Tool-only: land on the nearest *visible* step at or before it in stage order.
    // Resolved positionally rather than as a hardcoded ID because which stages are
    // tool-only now depends on uiMode — simple mode demotes prop-designer (5), so
    // the old `return 5` would have normalized one tool stage onto another.
    const allStages = getModeStages(projectType, uiMode);
    const position = allStages.findIndex(s => s.id === stage);
    for (let i = position - 1; i >= 0; i--) {
      if (isPipelineStage(allStages[i])) return allStages[i].id;
    }
    return pipelineStages[0]?.id ?? 1;
  }, [projectType, uiMode]);

  // Navigation state
  const [currentStage, setCurrentStageState] = useState(1);
  // The stage we last navigated away from (for "back" from tool stages).
  const [previousStage, setPreviousStage] = useState<number | null>(null);
  // Mirror of currentStage for reading the outgoing stage inside setCurrentStage
  // without adding currentStage to its dependency array.
  const currentStageRef = useRef(currentStage);
  useEffect(() => {
    currentStageRef.current = currentStage;
  }, [currentStage]);

  // Stages the user has navigated into at least once for the current project
  // (Firestore-backed via markStageVisitedFirestore below). A ref, not state,
  // so goToNextStage can read it synchronously on the very next click without
  // waiting on a Firestore round-trip. Reset on project switch; hydrated (and
  // re-hydrated on every snapshot, union-only so it never loses an optimistic
  // add) from currentProject.visitedStages.
  const { rc3Selection, setRc3Selection } = useRc3Selection(currentProjectId);
  const visitedStagesRef = useRef<Set<number>>(new Set());
  useEffect(() => {
    visitedStagesRef.current = new Set();
  }, [currentProjectId]);
  useEffect(() => {
    for (const stage of currentProject?.visitedStages ?? []) {
      visitedStagesRef.current.add(stage);
    }
  }, [currentProject?.visitedStages]);

  // Track if we've initialized from URL to avoid overwriting with Firestore value
  const initializedFromUrl = useRef(false);

  // Track if we're programmatically changing the URL (to avoid infinite loops)
  const isUpdatingUrl = useRef(false);
  // The stage this context last pushed to the URL itself (#709). `isUpdatingUrl` alone
  // is a 100ms timeout and loses the race under a slow render, at which point the
  // URL-sync effect below re-normalizes our own push — bouncing an in-app jump to a
  // tool stage onto stage 5 (PropDesigner). This records the intent, so our own
  // navigation is identifiable regardless of timing.
  const lastPushedStage = useRef<number | null>(null);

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
        // #709: this stage came from our own setCurrentStage() push, which already set
        // state to exactly it. Normalizing here would undo a deliberate in-app jump —
        // tool stages (video-script, direction-analysis, character-sheet/labeling) would
        // land on stage 5 instead. Normalization is for restoring a stale URL, not for
        // second-guessing navigation the app just performed.
        if (stage === lastPushedStage.current) return;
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

  // Stage-advance gate. Owned by whichever stage is mounted; reset on every
  // stage change so a stale block can't outlive the component that set it.
  const [nextStageBlockedReason, setNextStageBlockedReason] = useState<string | null>(null);
  useEffect(() => {
    setNextStageBlockedReason(null);
  }, [currentStage]);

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
  const [lastStorySplitterJobId, setLastStorySplitterJobId] = useState<string | null>(null);
  const storySplitterPendingTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const { beginStorySplitRun, trackStorySplitJob, cancelStorySplit, discardStorySplit } = useStorySplitJobControl({
    currentProjectId,
    storySplitterJobIdRef,
    storySplitterPendingTimeoutRef,
    setStorySplitter,
    setStorySplitterJobId,
  });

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
  // Latest state for async updaters that must read a clip before awaiting a write (#932).
  const storyboardGeneratorRef = useRef(storyboardGenerator);
  storyboardGeneratorRef.current = storyboardGenerator;
  const [storyboardJobId, setStoryboardJobId] = useState<string | null>(null);
  const [lastStoryboardJobId, setLastStoryboardJobId] = useState<string | null>(null);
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

  // Pipeline-wide settings state (target duration/genre/instructions/episode count)
  const [pipelineSettings, setPipelineSettingsState] = useState<PipelineSettings>({});
  const [pipelineSettingsLoaded, setPipelineSettingsLoaded] = useState(false);

  // Merge-write a partial patch so saving one field never drops the others. Audit F8: for RC3 the value is shown
  // only once it is saved, so the gate, Next and the Script brief never use a value that is not stored. The old
  // workflow shows it at once, as before (storySetup/settingsWrite.ts).
  const settingsWriteCounterRef = useRef(newSettingsWriteCounter());
  const setPipelineSettings = useCallback(
    (patch: PipelineSettings) =>
      writePipelineSettings(patch, {
        savedFirst: isRc3ProjectType(projectType),
        counter: settingsWriteCounterRef.current,
        save: async (p) => {
          if (currentProjectId) await savePipelineSettingsFirestore(currentProjectId, p);
        },
        apply: (p) => setPipelineSettingsState((prev) => ({ ...prev, ...p })),
      }),
    [currentProjectId, projectType]
  );

  // Audit F8: RC3 Story setup's save state, reported by IdConverter. Another project starts idle.
  const [storySetupSaveState, setStorySetupSaveStateValue] = useState<StorySetupSaveState>("idle");
  const setStorySetupSaveState = useCallback((state: StorySetupSaveState) => setStorySetupSaveStateValue(state), []);
  useEffect(() => {
    setStorySetupSaveStateValue("idle");
  }, [currentProjectId]);

  // Check if a stage should be skipped based on upload type
  const isStageSkipped = useCallback((stage: number): boolean => {
    // Stage 2 (Story Splitter) is skipped when upload type is 'chapter'
    return stage === 2 && uploadType === 'chapter';
  }, [uploadType]);

  // Compute ordered list of pipeline stage IDs (excluding tool-only), respecting skipped stages
  const pipelineStageIds = useMemo(() => {
    const ids = getPipelineStages(projectType, uiMode)
      .map(s => s.id)
      .filter(id => !isStageSkipped(id));

    // Timeline Review (39) is tool-only — folded into the "video generation"
    // step (8) instead of getting its own numbered step — but Next/Prev still
    // need to chain through it right after video-gen. Data-driven off the stage
    // config (not a hardcoded project-type list) so any project type wired to
    // stage 39 gets this for free.
    if (ids.includes(8) && !ids.includes(39) && getStageConfig(projectType, 39, uiMode)) {
      ids.splice(ids.indexOf(8) + 1, 0, 39);
    }

    return ids;
  }, [projectType, uiMode, isStageSkipped]);

  // Load data from Firestore when projectId changes
  const loadFromFirestore = useCallback(async () => {
    if (!currentProjectId) {
      setIsLoading(false);
      return;
    }

    setIsLoading(true);

    try {
      // Sequential: metadata + chapter + story splitter (order-dependent)
      const metadata = await getMetadata(currentProjectId);
      if (metadata) {
        if (!initializedFromUrl.current) {
          const normalized = normalizeStageForPipeline(metadata.currentStage || 1);
          setCurrentStageState(normalized);
        }
      }

      const chapterData = await getChapter(currentProjectId);
      if (chapterData) {
        setUploadTypeState(chapterData.uploadType || 'novel');
      }

      // Pipeline-wide settings live in their own doc — written at Stage 1 before
      // any chapter exists, so this must not be nested in the chapter block.
      const loadedPipelineSettings = await getPipelineSettingsFirestore(currentProjectId);
      // #920: an old genre spelling ("Sci-Fi", "Romance") becomes the current id on open.
      // "Fantasy" is left alone — LegacyFantasyGenrePrompt asks which one it is.
      const genreMigration = planGenreMigration(loadedPipelineSettings.genreHint);
      if (genreMigration.kind === "rewrite") {
        loadedPipelineSettings.genreHint = genreMigration.id;
        savePipelineSettingsFirestore(currentProjectId, { genreHint: genreMigration.id }).catch((err) =>
          console.error("[MithrilContext] Failed to migrate genreHint:", err),
        );
      }
      setPipelineSettingsState(loadedPipelineSettings);
      setPipelineSettingsLoaded(true);

      // Story splitter data + active-job restoration (stays inline — touches refs)
      const storySplitsData = await getStorySplits(currentProjectId);
      if (storySplitsData && storySplitsData.parts) {
        const splitResult = { parts: normalizeSplitParts(storySplitsData.parts) };
        setStorySplitter(prev => ({ ...prev, result: splitResult }));
        setStageResults(prev => ({ ...prev, 2: splitResult }));
        if (storySplitsData.jobId) setLastStorySplitterJobId(storySplitsData.jobId);
      } else if (storySplitsData?.jobId) {
        setLastStorySplitterJobId(storySplitsData.jobId);
        await restoreStorySplitJob({
          projectId: currentProjectId,
          jobId: storySplitsData.jobId,
          storySplitterJobIdRef,
          trackStorySplitJob,
          setStorySplitter,
          setStageResults,
        });
      }

      // Parallel: all independent stage loaders
      const [charResult, bgResult, adaptResult, propResult, imageGenResult, imageSplitterResult, storyboardResult] =
        await Promise.all([
          loadCharacterSheet(currentProjectId),
          loadBgSheet(currentProjectId),
          loadStoryAdaptation(currentProjectId),
          loadPropDesigner(currentProjectId),
          loadImageGen(currentProjectId),
          loadImageSplitter(currentProjectId),
          loadStoryboard(currentProjectId),
        ]);

      // Apply character sheet result
      if (charResult) {
        setCharacterSheetGenerator(prev => ({ ...prev, result: charResult }));
        setStageResults(prev => ({ ...prev, 3: charResult }));
      }

      // Apply background sheet result
      if (bgResult) {
        setBgSheetGenerator(prev => ({ ...prev, result: bgResult }));
        setStageResults(prev => ({ ...prev, 6: bgResult }));
      }

      // Apply story adaptation result
      if (adaptResult) {
        const { parts: adaptParts, activePartIndex: adaptActiveIdx } = adaptResult;
        setStoryAdaptation(prev => ({
          ...prev,
          activePartIndex: adaptParts[prev.activePartIndex] ? prev.activePartIndex : adaptActiveIdx,
          parts: adaptParts,
          result: adaptParts[adaptParts[prev.activePartIndex] ? prev.activePartIndex : adaptActiveIdx] ?? null,
        }));
      } else {
        setStoryAdaptation(prev => ({ ...prev, result: null, parts: {} }));
      }

      // Apply prop designer result
      if (propResult) {
        setPropDesignerGenerator(prev => ({ ...prev, result: propResult }));
      }

      // Apply image gen result
      if (imageGenResult) {
        setStageResults(prev => ({ ...prev, 7: imageGenResult }));
      }

      // Apply image splitter result
      if (imageSplitterResult) {
        const completedPages = imageSplitterResult.pages.filter((p) => p.status === 'completed');
        const stage = panelStageId(currentProjectRef.current?.projectType);
        setStageResults(prev => ({ ...prev, [stage]: { pages: completedPages } }));
      }

      // Apply storyboard result — with inline active-job restoration for both paths
      if (storyboardResult) {
        const { parts: loadedParts, firstPartIdx, storyboardMeta } = storyboardResult;

        if (firstPartIdx !== null && loadedParts[firstPartIdx]) {
          // Per-part data loaded successfully
          const firstPart = loadedParts[firstPartIdx];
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
          if (storyboardMeta?.jobId) setLastStoryboardJobId(storyboardMeta.jobId);
        } else if (storyboardMeta) {
          // Flat-path: load scenes/clips inline
          const scenes = await getScenes(currentProjectId);
          const voicePrompts = await getVoicePrompts(currentProjectId);

          if (scenes.length > 0) {
            const scenesWithClips: Scene[] = await Promise.all(
              scenes.map(async (scene) => {
                const clips = await getClips(currentProjectId, scene.sceneIndex);
                return {
                  sceneTitle: scene.sceneTitle,
                  sceneUid: scene.sceneUid, // #807
                  clips: clips.map(clip => normalizeClip(clip)),
                };
              })
            );

            const storyboardData = {
              scenes: scenesWithClips,
              voicePrompts: voicePrompts.map(vp => ({ promptKo: vp.promptKo, promptEn: vp.promptEn })),
            };

            setStoryboardGenerator(prev => ({
              ...prev,
              isGenerating: false,
              error: null,
              scenes: scenesWithClips,
              voicePrompts: storyboardData.voicePrompts,
              characterIdSummary: storyboardMeta.characterIdSummary || [],
              genre: storyboardMeta.genre || undefined,
              parts: { ...prev.parts, 0: { scenes: scenesWithClips, voicePrompts: storyboardData.voicePrompts, characterIdSummary: storyboardMeta.characterIdSummary || [], genre: storyboardMeta.genre || undefined } },
            }));
            setStageResults(prev => ({ ...prev, 4: { ...storyboardData, characterIdSummary: storyboardMeta.characterIdSummary, genre: storyboardMeta.genre } }));
            setOriginalStoryboard(storyboardData);
            if (storyboardMeta?.jobId) setLastStoryboardJobId(storyboardMeta.jobId);
          } else if (storyboardMeta.jobId) {
            // Active job restoration (storyboard)
            storyboardJobIdRef.current = storyboardMeta.jobId;
            setStoryboardJobId(storyboardMeta.jobId);
            setLastStoryboardJobId(storyboardMeta.jobId);
            setStoryboardGenerator(prev => ({ ...prev, isGenerating: true, error: null }));

            try {
              const response = await fetch(`/api/storyboard/orchestrator/status?jobId=${storyboardMeta.jobId}`);
              const jobStatus = await response.json();

              if (jobStatus.status === "completed" && jobStatus.scenes) {
                storyboardJobIdRef.current = null;
                setStoryboardJobId(null);
                await updateStoryboardJobId(currentProjectId, null);

                const normalizedScenes: Scene[] = jobStatus.scenes.map((scene: { sceneTitle: string; sceneUid?: string; clips: RawClip[] }) => ({
                  sceneTitle: scene.sceneTitle,
                  sceneUid: scene.sceneUid, // #807
                  clips: scene.clips.map((clip: RawClip) => normalizeClip(clip)),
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
                storyboardJobIdRef.current = null;
                setStoryboardJobId(null);
                await updateStoryboardJobId(currentProjectId, null);
                setStoryboardGenerator(prev => ({ ...prev, isGenerating: false, error: jobStatus.error || "Storyboard generation failed" }));
              }
            } catch (statusErr) {
              console.error("[MithrilContext] Error fetching storyboard job status:", statusErr);
              storyboardJobIdRef.current = null;
              setStoryboardJobId(null);
              setStoryboardGenerator(prev => ({ ...prev, isGenerating: false, error: null }));
            }
          }
        }
      }
    } catch (error) {
      console.error("Error loading data from Firestore:", error);
    } finally {
      setIsLoading(false);
    }
  }, [currentProjectId, normalizeStageForPipeline, trackStorySplitJob]);

  // Load data when projectId changes
  useEffect(() => {
    loadFromFirestore();
  }, [loadFromFirestore]);

  // Another project: its settings are not known until its own load finishes.
  useEffect(() => {
    setPipelineSettingsLoaded(false);
  }, [currentProjectId]);

  // UX follow-up to the final E2E (21 Nov): an RC3 project follows its saved settings live after the first read, so a
  // Script page open in another tab sees a Story setup change without a reload. Saved values only (audit F8). The old
  // workflow keeps its single read on open.
  const followSettingsLive = followsSavedSettingsLive(projectType);
  useEffect(() => {
    if (!followSettingsLive || !currentProjectId || !pipelineSettingsLoaded) return;
    return subscribeToPipelineSettings(currentProjectId, (saved) => {
      const next = settingsFromServer(saved);
      setPipelineSettingsState((prev) => (canonicalJson(prev) === canonicalJson(next) ? prev : next));
    });
  }, [followSettingsLive, currentProjectId, pipelineSettingsLoaded]);

  // Story setup status: one live listener on idConverter/data for the whole studio. It is also the
  // single owner of the upload type (the chapter doc and component copies used to race for it).
  const [storySetupSnapshot, setStorySetupSnapshot] = useState<{ loaded: boolean; status: StorySetupStatus | null }>({
    loaded: false,
    status: null,
  });
  const storySetupStageId = useMemo(
    () => (getStageConfig(projectType, 1)?.component === "IdConverter" && pipelineStageIds.includes(1) ? 1 : null),
    [projectType, pipelineStageIds]
  );
  const watchesStorySetup = storySetupStageId !== null;
  useEffect(() => {
    setStorySetupSnapshot({ loaded: false, status: null });
    if (!currentProjectId || !watchesStorySetup) return;
    return subscribeStorySetupStatus(
      currentProjectId,
      (status) => {
        setStorySetupSnapshot({ loaded: true, status });
        if (status?.uploadType) setUploadTypeState(status.uploadType);
      },
      (error) => {
        console.error("[MithrilContext] Story setup status listener failed:", error);
        setStorySetupSnapshot((prev) => ({ ...prev, loaded: true }));
      }
    );
  }, [currentProjectId, watchesStorySetup]);

  // Wrapper for setCurrentStage that also updates Firestore and URL
  const setCurrentStage = useCallback(async (stage: number) => {
    // Remember the stage we're leaving so tool stages can navigate back to it.
    if (currentStageRef.current !== stage) {
      setPreviousStage(currentStageRef.current);
    }
    setCurrentStageState(stage);

    // Update URL with new stage (using router.push for browser history)
    const projectId = searchParams.get('project');
    if (projectId) {
      isUpdatingUrl.current = true;
      // Set synchronously before the push so the URL-sync effect can identify this
      // navigation as ours no matter how long the router takes (#709).
      lastPushedStage.current = stage;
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

      // Record Item (5) / Background (6) visits — goToNextStage reads this
      // (via visitedStagesRef, updated synchronously below) to decide whether
      // leaving the Character hub should detour through them or skip straight
      // to Image Gen. Synchronous local update first so the very next click
      // sees it even before the Firestore write resolves; the write itself is
      // fire-and-forget (arrayUnion, so never races or duplicates).
      if (stage === 5 || stage === 6) {
        visitedStagesRef.current.add(stage);
        markStageVisitedFirestore(currentProjectId, stage).catch((error) => {
          console.error("Error recording stage visit in Firestore:", error);
        });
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
  useStorySplitterSubscription({
    currentProjectId,
    storySplitterJobIdRef,
    storySplitterPendingTimeoutRef,
    setStorySplitter,
    setStorySplitterJobId,
    setLastStorySplitterJobId,
    setStageResults,
  });

  // Storyboard job subscription — extracted to hook
  useStoryboardSubscription({
    currentProjectId,
    projectName: currentProject?.name,
    storySplitterResult: storySplitter.result,
    storyAdaptationParts: storyAdaptation.parts,
    storyboardJobIdRef,
    storyboardPartIndexRef,
    setStoryboardJobId,
    setLastStoryboardJobId,
    setStoryboardGenerator,
    setOriginalStoryboard,
    setPendingDatasets,
  });

  // Direction analysis job subscription — reloads clip data when the chained job completes
  const isDirectionAnalysisRunning = useDirectionAnalysisSubscription(currentProjectId, loadFromFirestore);

  // Story Splitter methods
  const startStorySplit = useCallback(async (text: string, guidelines: string, numParts: number, options?: StorySplitOptions) => {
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

    const isOvertaken = beginStorySplitRun();
    setStorySplitter({
      isLoading: true,
      error: null,
      result: null,
    });

    try {
      // Submit job to orchestrator
      // Special case: if numParts is 1, don't call API - just create a single part.
      // Skipped in auto-episode mode, where numParts carries no meaning at all —
      // the backend decides the count, and it may well be more than one.
      if (numParts === 1 && !options?.autoEpisodes) {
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
        if (isOvertaken()) return;

        setStorySplitter({
          isLoading: false,
          error: null,
          result,
        });
        return;
      }

      if (isMockPipelineEnabled()) {
        await mockDelay(600);
        if (isOvertaken()) return;
        const partCount = options?.autoEpisodes ? 3 : Math.max(1, numParts);
        const chunkSize = Math.max(1, Math.ceil(text.length / partCount));
        const parts = Array.from({ length: partCount }, (_, i) => ({
          text: text.slice(i * chunkSize, (i + 1) * chunkSize) || text,
          cliffhangers: [],
        }));
        const result = { parts };

        await saveStorySplits(currentProjectId, { guidelines, parts });
        if (isOvertaken()) return;
        setStorySplitter({ isLoading: false, error: null, result });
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
          // Gate 2 (#679); omitted fields keep the classic fixed-parts behaviour.
          autoEpisodes: options?.autoEpisodes ?? false,
          seriesId: options?.seriesId,
          episodeMinChars: options?.episodeMinChars,
          episodeMaxChars: options?.episodeMaxChars,
        }),
      });

      const data = await response.json();

      // Cancelled or cleared while the submit was in flight: stop the job it just created.
      if (isOvertaken()) {
        if (response.ok && data.jobId) {
          await abandonStorySplitJob(currentProjectId, data.jobId, { clearJobId: false });
        }
        return;
      }

      if (!response.ok) {
        throw new Error(data.error || "Failed to submit story splitter job");
      }

      // Store job ID for tracking (both ref and state)
      trackStorySplitJob(currentProjectId, data.jobId || null);

      // Save jobId to Firestore so it persists across page navigations
      if (data.jobId) {
        await updateStorySplitsJobId(currentProjectId, data.jobId);
      }
      if (isOvertaken()) return;

      // Start a staleness timeout — if the job stays pending for >45s the worker
      // likely isn't running. Cancel the job and surface a clear error.
      if (storySplitterPendingTimeoutRef.current) {
        clearTimeout(storySplitterPendingTimeoutRef.current);
      }
      storySplitterPendingTimeoutRef.current = setTimeout(async () => {
        storySplitterPendingTimeoutRef.current = null;
        const jobId = storySplitterJobIdRef.current;
        if (!jobId) return; // Already resolved
        // The Firestore snapshot that clears this timer can lag or be missed.
        // Ask the backend before giving up: only a job still `pending` means
        // the worker never picked it up.
        try {
          const statusRes = await fetch(`/api/story-splitter/orchestrator/status?jobId=${jobId}`);
          if (statusRes.ok) {
            const { status } = await statusRes.json();
            if (status && status !== "pending") return; // worker has it; subscription will resolve
          }
        } catch { /* status check failed — fall through to the stale path */ }
        if (storySplitterJobIdRef.current !== jobId) return; // resolved while checking
        storySplitterJobIdRef.current = null;
        setStorySplitterJobId(null);
        setStorySplitter(prev => ({
          ...prev,
          isLoading: false,
          error: "Job did not start within 45 seconds — the backend worker may be unavailable. Please try again.",
        }));
        await abandonStorySplitJob(currentProjectId, jobId);
      }, 45_000);

      // Job is now running in background - UI will update via Firestore subscription
    } catch (err: unknown) {
      if (isOvertaken()) return;
      const errorMessage =
        err instanceof Error ? err.message : "An unknown error occurred.";
      setStorySplitter(prev => ({
        ...prev,
        isLoading: false,
        error: errorMessage,
      }));
    }
  }, [currentProjectId, customApiKey, beginStorySplitRun, trackStorySplitJob]);

  const clearStorySplit = useCallback(async () => {
    await discardStorySplit();
    clearStageResult(2);
  }, [discardStorySplit, clearStageResult]);

  const refreshStorySplit = useCallback(async () => {
    if (!currentProjectId) return;
    try {
      const data = await getStorySplits(currentProjectId);
      const parts = data?.parts ? normalizeSplitParts(data.parts) : [];
      if (parts.length > 0) {
        const splitResult = { parts };
        setStorySplitter((prev) => ({ ...prev, result: splitResult }));
        setStageResults((prev) => ({ ...prev, 2: splitResult }));
      } else {
        setStorySplitter((prev) => ({ ...prev, result: null }));
        clearStageResult(2);
      }
    } catch (error) {
      console.error("Error reloading story splits:", error);
    }
  }, [currentProjectId, clearStageResult]);

  // Audit N2 (RC3): the chapter text and a one-chapter story's part are rebuilt from the prepared story on every step,
  // so a story prepared while Story setup is closed still reaches the Script step.
  useConversionOutputsRebuild({
    projectId: currentProjectId,
    enabled: watchesStorySetup && isRc3ProjectType(projectType),
    loaded: storySetupSnapshot.loaded,
    step: storySetupSnapshot.status?.step ?? null,
    onRebuilt: refreshStorySplit,
    savePartDigests: isRc3ComicProjectType(projectType) ? addComicPartDigests : undefined,
  });

  // The digest RC3 records for a run's source (sha256 of the part text), for every current part.
  // Later steps use it so a script written from an earlier story is never picked up silently.
  const [storySourceDigests, setStorySourceDigests] = useState<string[] | null>(null);
  useEffect(() => {
    const parts = storySplitter.result?.parts;
    if (!parts || parts.length === 0) {
      setStorySourceDigests(null);
      return;
    }
    let cancelled = false;
    Promise.all(parts.map((part) => sha256Hex(part.text)))
      .then((digests) => {
        if (!cancelled) setStorySourceDigests(digests);
      })
      .catch(() => {
        if (!cancelled) setStorySourceDigests(null);
      });
    return () => {
      cancelled = true;
    };
  }, [storySplitter.result]);

  const storySourceRevision = storySetupSnapshot.status?.sourceRevision ?? null;
  const storySourceAppliedAt = storySetupSnapshot.status?.sourceAppliedAt ?? null;
  // Audit F5 (RC3 only): the current glossary's digest, so a script made with another glossary shows as outdated.
  const storyGlossaryJson = storySetupSnapshot.status?.glossaryJson ?? null;
  const [storyGlossaryDigest, setStoryGlossaryDigest] = useState<string | null>(null);
  useEffect(() => {
    if (storyGlossaryJson === null) {
      setStoryGlossaryDigest(null);
      return;
    }
    let cancelled = false;
    sha256Hex(storyGlossaryJson)
      .then((digest) => {
        if (!cancelled) setStoryGlossaryDigest(digest);
      })
      .catch(() => {
        if (!cancelled) setStoryGlossaryDigest(null);
      });
    return () => {
      cancelled = true;
    };
  }, [storyGlossaryJson]);
  const storySetupLoaded = storySetupSnapshot.loaded;
  const storySourceState = useMemo<SourceState>(
    () => ({
      digests: storySourceDigests,
      revision: storySourceRevision,
      appliedAt: storySourceAppliedAt,
      glossaryDigest: storyGlossaryDigest,
      loaded: storySetupLoaded,
    }),
    [storySourceDigests, storySourceRevision, storySourceAppliedAt, storyGlossaryDigest, storySetupLoaded]
  );

  // Story Adaptation methods (Stage 4a)
  const saveStoryAdaptationResult = useCallback(async (
    data: Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>
  ) => {
    if (!currentProjectId) return null;
    try {
      const partIndex = data.partIndex ?? storyAdaptation.activePartIndex ?? 0;
      const normalizedData = { ...data, partIndex };
      // The written doc, not the input: it carries the backfilled `sceneUid`s and the
      // frozen `originalScenes` that pair capture (#736) joins on. Keeping the input in
      // state instead would drop both until the next page load.
      const saved = await saveStoryAdaptation(currentProjectId, normalizedData);
      setStoryAdaptation(prev => ({
        ...prev,
        result: prev.activePartIndex === partIndex ? saved : prev.result,
        parts: {
          ...prev.parts,
          [partIndex]: saved,
        },
        isGenerating: false,
        error: null,
      }));
      return saved;
    } catch (error) {
      console.error("Error saving story adaptation:", error);
      return null;
    }
  }, [currentProjectId, storyAdaptation.activePartIndex]);

  /** State-only counterpart to `saveStoryAdaptationResult`: adopt a document Firestore
   *  already holds. The backend handler writes the part doc before flipping the job to
   *  `completed`, so the frontend has nothing to write on that path — but it still has to
   *  leave the generating state and show the result. */
  const adoptStoryAdaptationPart = useCallback((partIndex: number, doc: StoryAdaptationDocument) => {
    setStoryAdaptation(prev => ({
      ...prev,
      result: prev.activePartIndex === partIndex ? doc : prev.result,
      parts: { ...prev.parts, [partIndex]: doc },
      isGenerating: false,
      error: null,
    }));
  }, []);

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
                  sceneUid: scene.sceneUid, // #807
                  clips: (partData.clips[si] || []).map(clip => normalizeClip(clip)),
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
          // Series comes from the project, never from the stage UI
          seriesId: currentProject?.seriesId,
          // Conditions
          storyCondition: params.storyCondition,
          imageCondition: params.imageCondition,
          videoCondition: params.videoCondition,
          soundCondition: params.soundCondition,
          // Guides
          imageGuide: params.imageGuide,
          // New configuration
          targetTime: params.targetTime,
          customInstruction: [
            params.customInstruction,
            params.styleHint ? `Visual directing style: ${params.styleHint}` : "",
          ].filter(Boolean).join("\n").trim() || undefined,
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
          locationsSource: params.locationsSource ?? null,
          adaptedScenes: params.adaptedScenes ?? null,
          genre: params.genre,
          prevPartContext,
          skipRag: params.skipRag ?? false,
          adaptationVersion: params.adaptationVersion,
          characterAppearances: params.characterAppearances ?? null,
          // API key
          apiKey: customApiKey,
          llmProvider: params.llmProvider,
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
  }, [buildPrevPartContext, currentProjectId, currentProject?.seriesId, customApiKey, storyboardGenerator.parts]);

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

      // #712 — direct routes are the pipeline's only unversioned edge
      // (logAICall is a prod no-op). Best-effort inside the helper.
      if (currentProjectId) {
        await recordPromptProvenance(currentProjectId, data.promptProvenance);
      }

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
          await saveScene(currentProjectId, sceneIndex, {
            sceneTitle: scene.sceneTitle,
            sceneUid: scene.sceneUid,
          });

          for (let clipIndex = 0; clipIndex < scene.clips.length; clipIndex++) {
            const clip = scene.clips[clipIndex];
            await saveClip(currentProjectId, sceneIndex, clipIndex, {
              // #807: preserved when the imported JSON carries them; absent otherwise.
              clipUid: clip.clipUid,
              sceneUid: clip.sceneUid ?? scene.sceneUid,
              // #809: same — an import carries the producer identity when it has one.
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
              characterInfo: clip.characterInfo || "",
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
      clip.soraVideoPrompt = buildSoraVideoPrompt(clip);
      // #969: the saved final shot was read from the prompt being replaced.
      const staleFinalShot = invalidatesFinalShot(field, clips[clipIndex]);
      if (staleFinalShot) clip.directionAnalysis = { ...clip.directionAnalysis!, finalShot: null };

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
        if (staleFinalShot) {
          updatePartClipFieldFirestore(currentProjectId, activePartIndex, sceneIndex, clipIndex, FINAL_SHOT_FIELD_PATH, null)
            .catch(error => console.error("Error clearing finalShot in Firestore:", error));
          updateClipFieldFirestore(currentProjectId, sceneIndex, clipIndex, FINAL_SHOT_FIELD_PATH, null)
            .catch(() => {/* flat path may not exist for newer projects */});
        }
      }
      const prevPart = prev.parts[activePartIndex] || { scenes: [], voicePrompts: prev.voicePrompts };
      const nextParts = { ...prev.parts, [activePartIndex]: { ...prevPart, scenes: newScenes } };
      return { ...prev, scenes: newScenes, parts: nextParts };
    });
  }, [currentProjectId]);

  // Set or clear the Korean source text for one clip prompt field (#803).
  // `value === null` clears the field (e.g. on reset or "keep Korean").
  const updateClipPromptSourceKo = useCallback((
    sceneIndex: number,
    clipIndex: number,
    field: EditableClipField,
    value: string | null
  ) => {
    setStoryboardGenerator(prev => {
      const newScenes = [...prev.scenes];
      const scene = { ...newScenes[sceneIndex] };
      const clips = [...scene.clips];
      const clip = { ...clips[clipIndex] };
      const nextSourceKo = { ...(clip.promptSourceKo || {}) };
      if (value === null) {
        delete nextSourceKo[field];
      } else {
        nextSourceKo[field] = value;
      }
      clip.promptSourceKo = nextSourceKo;
      clips[clipIndex] = clip;
      scene.clips = clips;
      newScenes[sceneIndex] = scene;

      const activePartIndex = prev.activePartIndex;
      if (currentProjectId) {
        updatePartClipPromptSourceKoFirestore(currentProjectId, activePartIndex, sceneIndex, clipIndex, field, value)
          .catch(error => console.error("Error updating promptSourceKo in Firestore:", error));
        updateClipPromptSourceKoFirestore(currentProjectId, sceneIndex, clipIndex, field, value)
          .catch(() => {/* flat path may not exist for newer projects */});
      }
      const prevPart = prev.parts[activePartIndex] || { scenes: [], voicePrompts: prev.voicePrompts };
      const nextParts = { ...prev.parts, [activePartIndex]: { ...prevPart, scenes: newScenes } };
      return { ...prev, scenes: newScenes, parts: nextParts };
    });
  }, [currentProjectId]);

  // Part-explicit clip prompt edit (#932). Unlike `updateClipPrompt` it targets the
  // given part, not the active one, awaits the write, and rethrows so the caller can revert.
  const updatePartClipPrompt = useCallback(async (
    partIndex: number,
    pos: ClipPosition,
    doc: ClipDocIndex,
    field: EditableClipField,
    value: string
  ): Promise<void> => {
    if (!currentProjectId) throw new Error("No project loaded");
    const before = storyboardGeneratorRef.current.parts[partIndex]?.scenes[pos.scene]?.clips[pos.clip];
    if (!before) throw new Error(`Storyboard part ${partIndex} clip ${pos.scene}/${pos.clip} is not loaded`);
    const edited = applyClipFieldEdit(before, field, value);

    const apply = (clip: Scene["clips"][number]) => applyClipFieldEdit(clip, field, value);
    storyboardGeneratorRef.current = patchPartClip(storyboardGeneratorRef.current, partIndex, pos, apply);
    setStoryboardGenerator(prev => patchPartClip(prev, partIndex, pos, apply));

    const { fields, writeFlat } = planClipWrites(partIndex, field, edited, before);
    try {
      await updatePartClipFieldsFirestore(currentProjectId, partIndex, doc.sceneIndex, doc.clipIndex, fields);
    } catch (error) {
      // Put back only the fields this edit touched, so a concurrent edit to another field survives.
      const revert = (clip: Scene["clips"][number]) =>
        ({ ...clip, [field]: before[field], soraVideoPrompt: before.soraVideoPrompt, directionAnalysis: invalidatesFinalShot(field, before) ? before.directionAnalysis : clip.directionAnalysis });
      storyboardGeneratorRef.current = patchPartClip(storyboardGeneratorRef.current, partIndex, pos, revert);
      setStoryboardGenerator(prev => patchPartClip(prev, partIndex, pos, revert));
      throw error;
    }
    if (writeFlat) {
      updateClipFieldsFirestore(currentProjectId, doc.sceneIndex, doc.clipIndex, fields)
        .catch(() => {/* flat path may not exist for newer projects */});
    }
  }, [currentProjectId]);

  const updatePartClipPromptSourceKo = useCallback(async (
    partIndex: number,
    pos: ClipPosition,
    doc: ClipDocIndex,
    field: EditableClipField,
    value: string | null
  ): Promise<void> => {
    if (!currentProjectId) throw new Error("No project loaded");
    const before = storyboardGeneratorRef.current.parts[partIndex]?.scenes[pos.scene]?.clips[pos.clip];
    if (!before) throw new Error(`Storyboard part ${partIndex} clip ${pos.scene}/${pos.clip} is not loaded`);

    const apply = (clip: Scene["clips"][number]) => applySourceKoEdit(clip, field, value);
    storyboardGeneratorRef.current = patchPartClip(storyboardGeneratorRef.current, partIndex, pos, apply);
    setStoryboardGenerator(prev => patchPartClip(prev, partIndex, pos, apply));

    try {
      await updatePartClipPromptSourceKoFirestore(currentProjectId, partIndex, doc.sceneIndex, doc.clipIndex, field, value);
    } catch (error) {
      const revert = (clip: Scene["clips"][number]) => applySourceKoEdit(clip, field, before.promptSourceKo?.[field] ?? null);
      storyboardGeneratorRef.current = patchPartClip(storyboardGeneratorRef.current, partIndex, pos, revert);
      setStoryboardGenerator(prev => patchPartClip(prev, partIndex, pos, revert));
      throw error;
    }
    // Flat legacy path is part 0 only; writing it for later parts clobbers part 0 (#935).
    if (partIndex === 0) {
      updateClipPromptSourceKoFirestore(currentProjectId, doc.sceneIndex, doc.clipIndex, field, value)
        .catch(() => {/* flat path may not exist for newer projects */});
    }
  }, [currentProjectId]);

  // Update a scene's per-scene directing style override
  const updateSceneStyle = useCallback((sceneIndex: number, styleId: string | null) => {
    setStoryboardGenerator(prev => {
      const newScenes = [...prev.scenes];
      newScenes[sceneIndex] = { ...newScenes[sceneIndex], styleId: styleId ?? undefined };
      const activePartIndex = prev.activePartIndex;
      if (currentProjectId) {
        // #807: both writers are setDoc without merge, so the uid has to be re-passed
        // here or a style change silently clears the identity the handler stamped.
        const sceneInput = {
          sceneTitle: newScenes[sceneIndex].sceneTitle,
          styleId,
          sceneUid: newScenes[sceneIndex].sceneUid,
        };
        // Dual-write: parts path (primary for multi-part projects) + flat path (backward compat)
        savePartScene(currentProjectId, activePartIndex, sceneIndex, sceneInput)
          .catch(err => console.error("Error saving scene styleId (parts path):", err));
        saveScene(currentProjectId, sceneIndex, sceneInput)
          .catch(err => console.error("Error saving scene styleId (flat path):", err));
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
      // Ground-truth location glossary from Stage 01 (IdConverter) — lets the
      // analyze route match against known locations instead of re-extracting blind.
      let locationGlossary: { id: string; name: string; description: string }[] = [];
      if (currentProjectId) {
        const idConverter = await getIdConverter(currentProjectId);
        locationGlossary = (idConverter?.glossary || [])
          .filter((entity) => entity.type === 'LOCATION')
          .flatMap((entity) =>
            entity.variants.map((variant) => ({
              id: variant.id,
              name: entity.name,
              description: variant.description,
            }))
          );
      }

      const response = await fetch("/api/generate_bg_sheet/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, locationGlossary }),
        signal: abortController.signal,
      });

      const data = await response.json();
      // #712 — direct routes are the pipeline's only unversioned edge
      // (logAICall is a prod no-op). Best-effort inside the helper.
      if (currentProjectId) {
        await recordPromptProvenance(currentProjectId, data.promptProvenance);
      }

      if (!response.ok) throw new Error(data.error || "API request failed");

      const analyzedBackgrounds: {
        name: string;
        description: string;
        isNewLocation: boolean;
        matchedLocationId: string;
      }[] = data.backgrounds;

      // No unconditional clearBgSheet — existing sheets must survive a re-run.
      // Load every existing background once so we can dedup creation (by L_ id
      // when matched, by name otherwise) instead of piling up duplicates.
      let existingBackgrounds: BackgroundDocument[] = [];
      if (currentProjectId) {
        existingBackgrounds = await getBackgrounds(currentProjectId);
        await saveBgSheetSettings(currentProjectId, {
          styleKeyword,
          backgroundBasePrompt,
        });
      }

      // A master-only sheet (no angle images, just the master reference) is
      // user work too, so it counts as filled.
      const hasFilledAngle = (bg: BackgroundDocument) =>
        !!bg.referenceImageRef || (bg.angles || []).some((a) => a.imageRef);

      // Find the existing doc this analyzed background maps to, if any.
      // Matched → by L_ id. Unmatched → by name among other unmatched docs.
      const findExisting = (b: { name: string; matchedLocationId: string }) => {
        if (b.matchedLocationId) {
          return existingBackgrounds.find(
            (e) => e.matchedLocationId === b.matchedLocationId
          );
        }
        return existingBackgrounds.find(
          (e) => !e.matchedLocationId && e.name === b.name
        );
      };

      const backgroundsWithImages: BgSheetBackground[] = await Promise.all(
        analyzedBackgrounds.map(async (b) => {
          const existing = findExisting(b);

          if (existing) {
            // Reuse only when the saved sheet actually has images — a doc that
            // was analyzed but never generated must stay generatable.
            const reusable = hasFilledAngle(existing);
            return {
              id: existing.id,
              name: existing.name,
              description: existing.description,
              partIndex: existing.partIndex,
              matchedLocationId: existing.matchedLocationId ?? (b.matchedLocationId || undefined),
              // Keep the slot key a re-analysis would otherwise drop (#768).
              locationNumber: existing.locationNumber,
              isReusable: reusable,
              images: BACKGROUND_ANGLES.map((angle) => {
                const savedAngle = existing.angles.find((a) => a.angle === angle);
                return {
                  angle,
                  prompt: savedAngle?.prompt || "",
                  imageBase64: "",
                  imageUrl: savedAngle?.imageRef,
                  isGenerating: false,
                };
              }),
            };
          }

          const images = BACKGROUND_ANGLES.map((angle) => ({
            angle,
            prompt: "",
            imageBase64: "",
            isGenerating: false,
          }));

          if (currentProjectId) {
            const firestoreId = await saveBackground(currentProjectId, {
              name: b.name,
              description: b.description,
              angles: [],
              matchedLocationId: b.matchedLocationId || undefined,
            });
            return {
              id: firestoreId,
              name: b.name,
              description: b.description,
              matchedLocationId: b.matchedLocationId || undefined,
              images,
            };
          }

          // Fallback to client-side UUID if no project (shouldn't happen)
          return {
            id: crypto.randomUUID(),
            name: b.name,
            description: b.description,
            matchedLocationId: b.matchedLocationId || undefined,
            images,
          };
        })
      );

      // Prune orphaned stubs: existing docs no longer produced by this analysis
      // AND with no generated images. Image-bearing sheets are user work and are
      // kept even when they drop out of the current text.
      if (currentProjectId) {
        const resultIds = new Set(backgroundsWithImages.map((bg) => bg.id));
        const orphans = existingBackgrounds.filter(
          (e) => !resultIds.has(e.id) && !hasFilledAngle(e)
        );
        if (orphans.length > 0) {
          await Promise.allSettled(
            orphans.map((o) => deleteBackground(currentProjectId, o.id))
          );
        }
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
      // Dev-only escape hatch (see mockPipeline.ts): skip the real analysis
      // call and hand the rest of this function plausible placeholder
      // characters instead, via the exact same Firestore save path below.
      let data: any;
      if (isMockPipelineEnabled()) {
        await mockDelay(600);
        data = {
          characters: MOCK_CHARACTER_NAMES.map((name, idx) => ({
            name,
            role: idx === 0 ? "protagonist" : "supporting",
            isProtagonist: idx === 0,
            age: "20",
            gender: idx === 0 ? "female" : "male",
            traits: "determined, resourceful",
            appearance: "Mock preview appearance — no real analysis ran.",
            clothing: "Mock preview outfit.",
            personality: "Mock preview personality.",
            backgroundStory: "Mock preview background story.",
          })),
        };
      } else {
        // #968: the converted chapter has almost no 그녀/그 left (IdConverter tagged them), so
        // the gender the glossary read from the raw source goes along with the text.
        let characterSourceFacts: CharacterSourceFacts = {};
        if (currentProjectId) {
          try {
            characterSourceFacts = buildCharacterSourceFacts((await getIdConverter(currentProjectId))?.glossary);
          } catch {
            // Non-fatal: analysis falls back to the text alone.
          }
        }
        const response = await fetch("/api/generate_character_sheet/analyze", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text,
            characterSourceFacts: Object.keys(characterSourceFacts).length > 0 ? characterSourceFacts : undefined,
          }),
        });

        data = await response.json();
        if (!response.ok) throw new Error(data.error || "API request failed");

        // #712 — direct routes are the only unversioned edge of the pipeline
        // (logAICall is a prod no-op), so record which prompt produced this.
        // Best-effort inside the helper; never throws.
        if (currentProjectId) {
          await recordPromptProvenance(currentProjectId, data.promptProvenance);
        }
      }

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
            const hasAngleImages = bg.images.some(i => i.imageId);
            if ((bg.partIndex ?? 0) !== partIndex || (!hasAngleImages && !bg.referenceImageUrl)) return bg;
            // Master-only background: the master is pushed as a single asset ("master").
            const pushedAngles = hasAngleImages
              ? bg.images.filter(i => !!i.imageId).map(i => i.angle)
              : ["master"];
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

  // The Story setup gate (see storySetup/gate.ts). Saved data only, so every reader agrees.
  const storySetupBlock = useMemo<StorySetupBlock | null>(() => {
    if (storySetupStageId === null) return null;
    return computeStorySetupBlock({
      loaded: storySetupSnapshot.loaded && pipelineSettingsLoaded,
      hasStory: !!storySetupSnapshot.status?.hasStory,
      step: storySetupSnapshot.status?.step ?? null,
      chaptersStale: !!storySetupSnapshot.status?.chaptersStale,
      uploadType,
      splitPartCount: storySplitter.result?.parts?.length ?? 0,
      splitRunning: storySplitter.isLoading,
      targetDuration: pipelineSettings.targetDuration,
      genreHint: pipelineSettings.genreHint,
      // Audit F8: only RC3 Story setup reports a save state; the old workflow's gate is unchanged.
      saveState: isRc3ProjectType(projectType) ? storySetupSaveState : undefined,
    });
  }, [
    storySetupStageId,
    storySetupSnapshot,
    pipelineSettingsLoaded,
    uploadType,
    storySplitter.result,
    storySplitter.isLoading,
    pipelineSettings.targetDuration,
    pipelineSettings.genreHint,
    projectType,
    storySetupSaveState,
  ]);

  const isStageLocked = useCallback(
    (stageId: number) =>
      isStageLockedBySetup({
        stageIds: pipelineStageIds,
        setupStageId: storySetupStageId,
        currentStage,
        targetStage: stageId,
        block: storySetupBlock,
      }),
    [pipelineStageIds, storySetupStageId, currentStage, storySetupBlock]
  );

  // The real state of every RC3 step, read once here for the rail, Next and Finish (one set of subscriptions).
  const isRc3Project = isRc3ProjectType(projectType);
  const videoStoryboardProject = useVideoStoryboardProject(currentProject);
  const rc3StepOverview = useRc3StepOverview({
    comic: isRc3ComicProjectType(projectType),
    videoStoryboard: videoStoryboardProject,
    projectId: currentProjectId,
    enabled: isRc3Project && isRc3Enabled(),
    selection: rc3Selection,
    story: storySourceState,
    setupBlock: storySetupBlock,
  });
  // Audit F9: false while loading, as before.
  const rc3ScriptDone = rc3StepOverview?.status.script?.state === "complete";
  const isStageComplete = useMemo(() => {
    if (!isRc3Project) return undefined;
    // Done only by the step's own status; a step without one (still loading) is not done.
    return (stageId: number) => {
      const key = rc3StepKeyOf(stageId);
      // Characters & Places has no "complete" of its own: it is done once a direction was approved on what it holds now.
      if (key === "sheets" && rc3StepOverview?.status.sheets?.state === "ready") {
        return rc3StepOverview.status.direction?.state === "complete";
      }
      return key ? rc3StepOverview?.status[key]?.state === "complete" : undefined;
    };
  }, [isRc3Project, rc3StepOverview]);
  const stagePrerequisite = useCallback(
    (stageId: number): Rc3Prerequisite => {
      const key = rc3StepKeyOf(stageId);
      if (!isRc3Project || !key || !rc3StepOverview) return { kind: "met" };
      return rc3StepOverview.prerequisite[key] ?? { kind: "met" };
    },
    [isRc3Project, rc3StepOverview]
  );

  // Navigation methods (follow pipeline order, skipping tool-only and skipped stages)
  const goToNextStage = useCallback(() => {
    // Leaving Story setup follows the same gate as the rail: no way around it.
    if (currentStage === storySetupStageId && storySetupBlock !== null) return;
    // #1070: the Script step is left only with an approved script.
    if (getStageConfig(projectType, currentStage, uiMode)?.component === "Rc3ScriptStep" && !rc3ScriptDone) return;
    // RC3: Next never moves to a step whose prerequisite is missing (the rail shows the same lock and reason).
    const nextIdx = pipelineStageIds.indexOf(currentStage);
    if (nextIdx !== -1 && nextIdx < pipelineStageIds.length - 1 && stagePrerequisite(pipelineStageIds[nextIdx + 1]).kind === "missing") return;
    // Character (3, tool-only — see CHARACTER_HUB_PROJECT_TYPES) gets a
    // dedicated Next behavior instead of the generic raw-array-walk fallback
    // below: first visit, detour through Item (5) then Background (6) before
    // Image Gen; once both have been visited at least once, skip straight to
    // Image Gen (7) so a returning worker doesn't retread them every time.
    if (currentStage === 3 && (CHARACTER_HUB_PROJECT_TYPES as readonly string[]).includes(projectType)) {
      if (!visitedStagesRef.current.has(5)) {
        setCurrentStage(5);
      } else if (!visitedStagesRef.current.has(6)) {
        setCurrentStage(6);
      } else {
        setCurrentStage(7);
      }
      return;
    }

    const idx = pipelineStageIds.indexOf(currentStage);
    if (idx !== -1) {
      if (idx < pipelineStageIds.length - 1) {
        setCurrentStage(pipelineStageIds[idx + 1]);
      }
      return;
    }
    // currentStage is a tool-only stage (e.g. Prop Designer / Bg Sheet, reached
    // via an internal tab inside the Image Generation hub) — it never appears
    // in pipelineStageIds, so the lookup above always misses and Next silently
    // no-ops. Walk the project type's full stage list (tool stages included)
    // forward from here to the next stage that IS in the visible pipeline.
    // Mode-resolved (identity in expert) so simple mode follows its own order
    // (e.g. the demoted ID Converter -> Story Adaptation first, not Character).
    const allStages = getModeStages(projectType, uiMode);
    const rawIdx = allStages.findIndex(s => s.id === currentStage);
    if (rawIdx === -1) return;
    const next = allStages.slice(rawIdx + 1).find(s => pipelineStageIds.includes(s.id));
    if (next) setCurrentStage(next.id);
  }, [currentStage, pipelineStageIds, setCurrentStage, projectType, uiMode, storySetupStageId, storySetupBlock, rc3ScriptDone, stagePrerequisite]);

  const goToPreviousStage = useCallback(() => {
    const idx = pipelineStageIds.indexOf(currentStage);
    if (idx > 0) {
      setCurrentStage(pipelineStageIds[idx - 1]);
      return;
    }
    // Simple mode only: a demoted tool stage (e.g. the full ID Converter opened
    // from Story Adaptation) has no pipeline predecessor — Back returns to the
    // nearest visible step instead of silently doing nothing.
    if (idx === -1 && uiMode === 'simple') {
      const target = normalizeStageForPipeline(currentStage);
      if (target !== currentStage) setCurrentStage(target);
    }
  }, [currentStage, pipelineStageIds, setCurrentStage, uiMode, normalizeStageForPipeline]);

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
        rc3Selection,
        setRc3Selection,
        // Project type
        projectType,
        totalStages,
        // UI mode
        uiMode,
        setUiMode,
        uiModeHydrated,
        // Navigation
        currentStage,
        setCurrentStage,
        previousStage,
        goToNextStage,
        nextStageBlockedReason,
        setNextStageBlockedReason,
        storySetupBlock,
        isStageLocked,
        isStageComplete,
        rc3ScriptDone,
        rc3StepOverview,
        videoStoryboardProject,
        stagePrerequisite,
        setStorySetupSaveState,
        storySetupStatus: storySetupSnapshot.status,
        storySourceDigests,
        storySourceState,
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
        cancelStorySplit,
        refreshStorySplit,
        // Story Adaptation (Stage 4a)
        storyAdaptation,
        saveStoryAdaptationResult,
        adoptStoryAdaptationPart,
        clearStoryAdaptation,
        setStoryAdaptationGenerating,
        setStoryAdaptationActivePartIndex,
        // Storyboard Generator
        storyboardGenerator,
        setStoryboardGenerator,
        startStoryboardGeneration,
        splitStartEndFrames,
        importStoryboard,
        clearStoryboardGeneration,
        clearStoryboardError,
        cancelStoryboardGeneration,
        updateClipPrompt,
        updateClipPromptSourceKo,
        isDirectionAnalysisRunning,
        updatePartClipPrompt,
        updatePartClipPromptSourceKo,
        updateClipImageRef,
        getOriginalClipPrompt,
        updateSceneStyle,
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
        // Pipeline-wide settings (Stage 1 -> StoryAdaptation defaults)
        pipelineSettings,
        pipelineSettingsLoaded,
        setPipelineSettings,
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
        // Last completed job IDs (persist after job clears, for eval score subscription)
        lastStorySplitterJobId,
        lastStoryboardJobId,
      }}
    >
      {children}
    </MithrilContext.Provider>
  );
};

/** #1200: the project's picture model and its save, for a section that also renders outside the provider (its tests). */
export const useImageModelSetting = () => {
  const context = useContext(MithrilContext);
  return {
    imageModel: context?.pipelineSettings?.imageModel,
    saveImageModel: async (imageModel: ImageModelChoice) => context?.setPipelineSettings({ imageModel }),
  };
};

export const useMithril = () => {
  const context = useContext(MithrilContext);
  if (!context) {
    throw new Error("useMithril must be used within a MithrilProvider");
  }
  return context;
};
