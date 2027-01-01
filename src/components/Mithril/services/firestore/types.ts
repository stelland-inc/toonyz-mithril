import { Timestamp } from 'firebase/firestore';
import type { FieldValue } from 'firebase/firestore';
import type { ProjectType, UiMode } from '../../config/projectTypes';
import type { DirectionGoal } from '@/components/Mithril/config/directionGrammar';
import type { CameraComposition } from '@/components/Mithril/ImageToVideo/ImageToScriptWriter/types';
import type { Rc3Timeline } from '@/lib/rc3/rc3World';
import type { Rc3SceneTextEntry } from '@/lib/rc3/sceneText';

// ============================================
// Project Metadata
// ============================================

/**
 * Selections captured in the guided flow's "Type & Genre" step (PR4, §4.2).
 * Persisted on the project doc so they survive reload/navigation and so later
 * guided steps (PR5/PR6) can map them onto adaptation/storyboard params
 * (`targetDuration`/`targetTime`, `genreHint`/`genre`) without re-deriving.
 * Note: adaptation mode itself is NOT stored — it's derived from `projectType`.
 */
export interface GuidedSettings {
  outputType: 'trailer' | 'short-animation';
  durationSeconds: number;
  genre?: string;
  /** Guided "Style & Design" preset key, e.g. "anime-2d" (PR6, §4.4). */
  styleId?: string;
  /** Resolved internal Mithril style-prompt string for the chosen preset (PR6). */
  stylePrompt?: string;
  /** Output aspect ratio (#257). Absent ⇒ treat as '16:9' (backward-compatible). */
  aspectRatio?: '16:9' | '9:16';
}

export interface ProjectMetadata {
  id: string;
  name: string;
  projectType: ProjectType;
  /** User-assigned IP/series scope for shared character master data (#444). */
  seriesId?: string;
  /** The language the AI writes this RC3 project's content in (#1122). Missing = not chosen: Korean. */
  outputLanguage?: 'ko' | 'en';
  /**
   * The language the PD chose to keep for a story in the other one (#1148). While it equals `outputLanguage`, an upload
   * does not ask again. Not carried to a copy.
   */
  outputLanguageKept?: 'ko' | 'en';
  /** #1186: the storyboard, video and final cut steps come from one uploaded video. Not carried to a copy. */
  videoStoryboard?: boolean;
  /** Set by `copyProject` (#978). Missing = an original project. */
  copiedFromProjectId?: string;
  /**
   * A copy's progress (D-4). `'copying'` while it is made, `'ready'` once it is complete, `'failed'` when it
   * could not be finished. Missing = an original project, or a copy made before this field. Only a missing or
   * `'ready'` value is a valid project; the others are hidden and never opened (`isUnfinishedOrArchivedProject`).
   */
  copyStatus?: 'copying' | 'ready' | 'failed';
  /** Set (server time) when the project is archived: today only a failed copy. Archived projects are hidden. */
  archivedAt?: Timestamp;
  /** Why a copy failed, for checking (short). */
  copyError?: string;
  createdAt: Timestamp;
  updatedAt: Timestamp;
  currentStage: number;
  ownerId: string; // User ID who owns this project
  thumbnailRef?: string;      // S3 URL of the selected thumbnail
  thumbnailOptions?: string[]; // S3 URLs of all generated thumbnail candidates
  guidedSettings?: GuidedSettings; // Guided flow Type & Genre selections (PR4)
  /** Directing-style preset id (e.g. "wkw-itmfl") stored at project root so all
   *  stages (Storyboard, ImageGen, VideoGen) can read it regardless of order. */
  styleId?: string;
  /** Order within the series. 1-based (#557). */
  episodeNumber?: number;
  /** Explicit predecessor project id. Survives episode reordering;
   *  preferred over deriving from episodeNumber - 1 (#557). */
  predecessorId?: string;
  /** Continuity behavior for this episode's opening relative to its
   *  predecessor. Absent = independent episode, no anchor (#557). */
  continuity?: 'continues' | 'recap';
  /** S3/CDN URL of the most recently merged single-file export (real ffmpeg
   *  concat, not a client-side preview). Set by the video-gen "Merge (real)"
   *  action and by the Timeline Review's "Export" action; read by the
   *  /mithril/export completion page. */
  finalVideoUrl?: string;
  /** Stage ids the user has ever navigated into, at least once (#next-nav).
   *  Used to decide whether Next from the Character hub should detour through
   *  Item/Background (first time) or skip straight to Image Gen (revisit). */
  visitedStages?: number[];
  /** The prompt typed into the "IP → Video" quick-start tab, for `ip-to-video`
   *  projects only. Persisted on the project doc (not sessionStorage) so the
   *  single-stage generator can prefill/regenerate after reload. */
  ipPrompt?: string;
}

export interface CreateProjectInput {
  name: string;
  projectType: ProjectType;
  ownerId: string; // User ID who is creating the project
  seriesId?: string;
  /** Explicit style. Creation takes no predecessor, so none is inherited (#986). */
  styleId?: string;
  /** See `ProjectMetadata.outputLanguage`. */
  outputLanguage?: 'ko' | 'en';
  /** See `ProjectMetadata.ipPrompt`. */
  ipPrompt?: string;
}

export interface UpdateProjectInput {
  name?: string;
  currentStage?: number;
  thumbnailRef?: string;
  thumbnailOptions?: string[];
  projectType?: ProjectType; // Updated by the guided Type & Genre step (PR4)
  guidedSettings?: GuidedSettings; // Guided flow Type & Genre selections (PR4)
  styleId?: string | null;
  outputLanguage?: 'ko' | 'en';
  /** See `ProjectMetadata.outputLanguageKept`. */
  outputLanguageKept?: 'ko' | 'en';
  /** See `ProjectMetadata.videoStoryboard`. */
  videoStoryboard?: boolean;
  // Series fields are written only by setProjectSeries / createProject (#986)
  finalVideoUrl?: string | null;
}

// ============================================
// Chapter (Stage 1)
// ============================================

export type UploadType = 'novel' | 'chapter';

// Shared pipeline-wide config set at Stage 1 (IdConverter), consumed later by
// StorySplitter (episodeCount -> numParts) and StoryAdaptation as their
// defaults instead of duplicating local-only state. Stored in its own document
// (`projects/{id}/settings/pipeline`), see services/firestore/pipelineSettings.
/** Stage 40's applied brief settings (`PipelineSettings.rc3Brief`). */
export interface Rc3SavedBrief {
  targetDurationSec: number;
  style: string;
  productionConditions: string;
  allowVoiceover: boolean;
  /** The questions about narration and length already answered, per story (Rc3Script/utils/storyQuestions.ts). */
  storyAnswers?: string[];
}

/** One earlier version of those settings, with when it was saved and by whom ('' when nobody chose it). */
export interface Rc3BriefLogEntry {
  brief: Rc3SavedBrief;
  at: string;
  by: string;
}

/** #1200: who draws the project's pictures. Missing: the server's default. */
export type ImageModelChoice = 'seedream' | 'seedream_5_5' | 'nano_banana' | 'openai';

export interface PipelineSettings {
  targetDuration?: string;
  genreHint?: string;
  customInstruction?: string;
  episodeCount?: number;
  /**
   * 총 컷 갯수 — exact storyboard clip count, consumed by the Storyboard stage as
   * its `clipCount` request field. Settable from either Story Adaptation's
   * 생성 구성 (#594) or the Storyboard stage itself; this is the single store
   * both read, so the two screens can't disagree. Absent ⇒ the per-project-type
   * default in `config/clipCount.ts`.
   *
   * The directing style is deliberately NOT here — it lives at the project root
   * as `ProjectMetadata.styleId`, where ImageGen and VideoGen already read it.
   */
  totalCutCount?: number;

  /**
   * Stage 40 (RC3 script) settings the producer applied with [적용]: length, art style, notes and narration. Once
   * saved they start the script page's brief instead of Story setup's length/requests and the part's last run.
   * Booleans and strings only (never `undefined`): the merge-write has no ignoreUndefinedProperties.
   */
  rc3Brief?: Rc3SavedBrief;
  /** Every version of `rc3Brief`, oldest first (Rc3Script/utils/briefHistory.ts). Shown, never sent to the writer. */
  rc3BriefLog?: Rc3BriefLogEntry[];

  /**
   * #1156 — RC3 drawing style, set on the Sheets step. Sheet draws and new storyboards read it first; missing or ""
   * means not set, and the older sources apply.
   */
  rc3ArtStyle?: string;

  imageModel?: ImageModelChoice;

  /**
   * #861 — per-project LLM provider override for the Story Adaptation and
   * Storyboard jobs. Empty string (not `undefined`) means "use the deploy-wide
   * *_LLM_PROVIDER default": savePipelineSettings merge-writes the patch as-is
   * and the Firestore instance has no ignoreUndefinedProperties, so an undefined
   * value would throw. The model is not selectable — the backend picks a fixed
   * preset per provider/stage (app/core/llm_stage_selection.py).
   */
  llmProvider?: '' | 'gemini' | 'openai' | 'anthropic';
  /**
   * Video generation provider id (e.g. "seedance", "veo3" — see
   * VideoGenerator/providers/index.ts's registry). Set from the homepage quick-start
   * model picker; VideoGenerator (Stage 7) reads it as its initial default and falls
   * back to `getDefaultProviderId()` when absent. A provider explicitly picked inside
   * Stage 7 itself is saved separately as `VideoMeta.providerId` and takes precedence
   * once it exists, since that reflects a later, more specific user choice.
   */
  videoProvider?: string;
  /**
   * Output aspect ratio ("16:9" | "9:16"). Set from the homepage quick-start settings
   * popup; the video-gen stage (WebnovelTrailer / VideoGenerator) reads it as its
   * initial default and falls back to "16:9" when absent. A previously saved
   * `VideoMeta.aspectRatio` (an explicit later choice made inside that stage) still
   * takes precedence once it exists — same precedence as `videoProvider` above.
   */
  aspectRatio?: '16:9' | '9:16';
  /**
   * How storyboard and video prompts refer to characters (#978, admin-only A/B switch).
   * Absent means the default format. Read once by the Storyboard job, which stamps it on
   * the scenes it writes; later stages inherit the stamp rather than this setting.
   */
  characterRefFormat?: CharacterRefFormat;
}

export interface ChapterDocument {
  content: string;
  filename: string;
  uploadedAt: Timestamp;
  uploadType?: UploadType; // Optional for backward compatibility
}

// ============================================
// Story Splits (Stage 2)
// ============================================

export interface CliffhangerDocument {
  sentence: string;
  reason: string;
}

export interface PartWithAnalysisDocument {
  text: string;
  cliffhangers: CliffhangerDocument[];
  // Gate 2 episode auto-count (#679). Present only when the split ran in
  // episode mode; undefined on the classic fixed-num_parts path.
  episodeNumber?: number;
  cliffhangerSentence?: string;
  charCount?: number;
}

/**
 * A part's cut record without its text (#763), written by the backend
 * story-splitter handler on completion.
 *
 * Deliberately a sibling of `parts` rather than a subset stored under it: every
 * reader treats a non-empty `parts` as the whole split and reads `text` off it,
 * so text-less entries there would render empty episodes. `text` for a
 * multi-part split lives in S3 under `resultKey`.
 *
 * Absent when the split predates #763, or when it was too large to persist —
 * `cliffhangers` is the first thing dropped, the whole array the second.
 */
export type PartMetadataDocument = Omit<Partial<PartWithAnalysisDocument>, 'text'> & {
  /** QA: narrative events assigned to this part, classic fixed-num_parts path. */
  eventCount?: number;
};

export interface StorySplitsDocument {
  guidelines: string;
  parts: PartWithAnalysisDocument[];
  generatedAt: Timestamp;
  jobId?: string;  // Active/last story splitter job ID
  cancelledJobIds?: string[];  // Jobs the page cancelled; their late results are ignored (#1062)
  resultKey?: string;  // S3 key holding the full split result
  partsMetadata?: PartMetadataDocument[];
}

// ============================================
// Story Adaptation (Stage 4a)
// ============================================

export type ShotType =
  | 'extreme_close_up' | 'close_up' | 'medium_close_up' | 'medium'
  | 'medium_wide' | 'wide' | 'extreme_wide' | 'over_shoulder' | 'pov';

export type CameraMovement =
  | 'static' | 'pan' | 'tilt' | 'zoom_in' | 'zoom_out' | 'dolly' | 'tracking' | 'handheld';

export type TransitionType =
  | 'cut' | 'smash_cut' | 'fade' | 'match_cut' | 'whip_pan' | 'dissolve';

export type MovementSpeed = 'walk_slow' | 'run_fast' | 'static' | 'erratic';

export type LightingStyle = 'dramatic_backlight' | 'soft_ambient' | 'harsh_spotlight';

export type Location = 'indoor' | 'outdoor' | 'vehicle' | 'mixed';

export type TimeOfDay = 'dawn' | 'day' | 'dusk' | 'night';

export type Weather = 'clear' | 'rain' | 'snow' | 'fog' | 'storm' | 'none';

/** Scene-level canonical environment (#643). Clips inherit this unless they override an axis. */
export interface SceneEnvironment {
  location?: Location;
  timeOfDay?: TimeOfDay;
  weather?: Weather;
}

export type DirectionType = 'emotional' | 'action' | 'psychological' | 'default';

export type ScenePurpose =
  | 'betrayal'
  | 'danger'
  | 'regression'
  | 'confession'
  | 'awakening'
  | 'battle'
  | 'romance_tension'
  | 'grief'
  | 'revenge'
  | 'discovery'
  | 'comedic_payoff'
  | 'emotional_turn'
  /** @deprecated scene tags v1.0 — read-only, old docs. Use hookType. */
  | 'reveal'
  /** @deprecated scene tags v1.0 — read-only, old docs. Use hookType. */
  | 'cliffhanger';

/**
 * CANONICAL DEFINITION — shared across the StoryAdaptation-stage specs.
 * The structural role of a narrative unit. Consumed per-scene here
 * (SceneReasoning.narrativeFunction) and per-event by the Story Graph
 * (StoryEvent.function, docs/story-graph-spec.md). Define ONCE here;
 * both features import it. Do not fork this enum.
 */
export type NarrativeFunction =
  | 'foreshadowing'
  | 'conflict_start'
  | 'twist'
  | 'emotional_transition'
  | 'information_delivery'
  | 'setup'
  | 'payoff'
  | 'resolution';

export interface RagReference {
  structureSlot?: string;
  adaptationAction?: string;
  hookStrength?: number;
  keyLine?: string;
  transitionNote?: string;
  mgSceneType?: string;
  mgDirection?: string;
  hookTypeEn?: string;
  hookDefinition?: string;
}

export interface AdaptedClip {
  /**
   * Stable per-clip identity (#806), backfilled by `saveStoryAdaptation` and by both
   * backend adaptation write paths on every write. Survives reorder and delete, unlike
   * the positional `clipIndex` and the `clip_{index}` Firestore path `getClipRef` builds.
   * Absent on documents that have not been saved since this field landed.
   */
  clipUid?: string;
  clipIndex: number;
  // Narrative
  action: string;
  /**
   * Bookend intent (#926): this clip deliberately returns to an earlier one. Lives here, not in
   * `action`, which must describe only what is visible in this clip. The target is addressed by
   * uid only — never by position, which goes stale on any clip delete/reorder and would not match
   * the globally renumbered `clipIndex` anyway. Unresolvable callbacks are dropped by the backend.
   */
  callback?: {
    kind: 'repeat' | 'echo' | 'mirror';
    change?: string;
    targetClipUid: string;
    targetSceneUid: string;
  };
  dialogue?: string;
  /** Glossary ID of who speaks `dialogue` (#937). The thinker of `internalThought` is `focusCharacter`. */
  speaker?: string;
  internalThought?: string;
  /** Glossary IDs left in dialogue / internalThought, per field; absent when clean (#937, warn-only). */
  glossaryIdLeaks?: { dialogue?: string[]; internalThought?: string[] };
  emotionalBeat: string;
  /** Per-clip causal narrative emitted by the stage-05 action-script pass (Epic #610). */
  clipNarrative?: string;
  // Characters
  charactersFeatured: string[];
  characterEmotions: Record<string, string>;
  focusCharacter?: string;
  // Cinematics
  /**
   * Stage 05 stores the placeholder `medium` / `static` on every clip. It is a real, declared
   * decision only on a split clip (`clipSplit`); everywhere else do not show it as the clip's
   * shot (#969). The shot a clip is rendered with is `DirectionAnalysis.finalShot`.
   */
  shotType: ShotType;
  cameraMovement: CameraMovement;
  /** True on a clip made by subject-change splitting (#686/#687), whose `shotType` was declared. */
  clipSplit?: boolean;
  /**
   * `pass_b` when Story Adaptation Pass B planned `shotType` / `cameraMovement` for this clip
   * (STORY_ADAPTATION_SHOT_PLAN_ENABLED, #969). Absent = the Pass A placeholder, or an old doc.
   */
  shotPlanSource?: 'pass_b';
  transitionOut: TransitionType;
  movementSpeed?: MovementSpeed;
  // Visual direction
  colorPalette: string[];
  lightingMood: string;
  lightingStyle?: LightingStyle;
  atmosphere: string;
  /**
   * Environment OVERRIDES (#643). Absent = inherit the scene's `environment`; a value
   * overrides that one axis for this clip only. Effective env = clip axis ?? scene axis.
   * Legacy #641 docs carry these as per-clip values (every clip an override) — still valid.
   */
  location?: Location;
  timeOfDay?: TimeOfDay;
  weather?: Weather;
  /** Story justification when a clip overrides the scene environment (#643). */
  envOverrideReason?: string;
  // Production hints
  estimatedDurationSeconds: number;
  backgroundContext?: string;
  propNotes?: string;
  soundDesignHint?: string;
  patternBeat?: string;
  patternBeatIndex?: number;
}

export interface DirectionValidationMessage {
  ruleId: string;
  severity: 'HARD' | 'WARNING' | 'INFO';
  message: string;
  sceneIndex: number;
}

/**
 * Why this scene exists in the story and what the audience must take from it.
 * Produced in the reasoning pass BEFORE clips are authored, and BEFORE the
 * L1 direction-grammar goal is chosen. Drives importance -> directionGoal.
 */
export interface SceneReasoning {
  /** What should the audience FEEL by the end of this scene. One sentence. */
  sceneGoal: string;

  /** This scene's structural job in the narrative. Distinct axis from `hookType`
   *  (which is beat-position) and `scenePurpose` (which is thematic content). */
  narrativeFunction: NarrativeFunction;

  /** Emotional arc across the scene: where it starts -> where it lands.
   *  Scene-level; per-clip `AdaptedClip.emotionalBeat` remains the granular track. */
  emotionalArc: {
    from: string;
    to: string;
  };

  /** The single audience-question this scene raises or answers. Drives pacing/reveal. */
  audienceQuestion?: string;

  /** What the audience must NOT miss — the change that carries the scene.
   *  Free text; short. e.g. "the moment their eyes change on seeing the photo". */
  audienceMustNotice: string;

  /** When information should land for maximum effect, relative to the scene. */
  revealTiming?: 'immediate' | 'delayed' | 'withheld' | 'gradual';

  /** Confidence of the reasoning pass, 0-1. Low values flag for human review. */
  confidence?: number;
}

/**
 * What the camera/generation should prioritize vs. ignore in this scene.
 * This is the "what to emphasize" ranking that feeds L1 goal selection and,
 * downstream, the storyboard's shot/focus choices.
 */
export interface ImportanceRanking {
  /** The primary subject the audience must see. Prefer a character name that
   *  matches a `charactersFeatured` entry so clips can bind `focusCharacter`. */
  primaryFocus: string;

  /** Supporting information delivered second. Object/prop/detail or character. */
  secondaryFocus?: string;

  /** Elements intentionally de-emphasized this scene (background, props, extras). */
  ignore?: string[];
}

export type DirectionSelectionStep =
  | { stage: 'parse'; action: 'kept' }
  | { stage: 'parse'; action: 'invalid_goal_dropped' | 'invalid_id_dropped'; value: unknown }
  | { stage: 'parse'; action: 'goal_corrected'; from: DirectionGoal; to: DirectionGoal }
  | { stage: 'parse'; action: 'goal_from_purpose'; scenePurpose: string; to: DirectionGoal }
  | { stage: 'parse'; action: 'default_filled'; to: string }
  | {
      stage: 'reasoning_override';
      rule: 'arc_to_shock' | 'conflict_start_rising_arc' | 'emotional_transition';
      revealTiming: string | null;
      fromGoal: DirectionGoal | null;
      toGoal: DirectionGoal;
      from: string | null;
      to: string;
    };

/** Provenance of a scene's direction pattern (backend `select_direction_pattern`). */
export interface DirectionSelectionTrace {
  /** The stage-35 LLM's raw answer, before any validation or fallback. */
  llm: {
    goal: unknown;
    patternId: unknown;
    confidence: unknown;
    triggers: unknown;
  };
  steps: DirectionSelectionStep[];
  final: {
    goal: DirectionGoal | null;
    patternId: string | null;
    source: 'llm' | 'default' | 'reasoning' | null;
  };
}

export interface AdaptedScene {
  /**
   * Stable per-scene identity (#734), backfilled by `saveStoryAdaptation` on every write.
   * Survives reorder and delete, unlike the positional `S01`-style scene id the backend's
   * `scene_id()` derives and `shotPlan[].sceneId` joins on. Absent on documents that have
   * not been saved since this field landed.
   */
  sceneUid?: string;
  sceneTitle: string;
  narrativeBeat: string;
  hookType: 'opening_hook' | 'escalation' | 'cliffhanger' | 'reveal' | 'climax' | 'resolution';
  adaptationAction?: 'keep' | 'reorder' | 'visualize' | 'compress' | 'omit' | 'merge';
  /** Set only when the regen gate reconsidered this scene and kept it as 'keep' — states why
   *  converting to reorder/visualize would break causal chain, character relationships, or
   *  reader comprehension. Absent on scenes never reconsidered or successfully converted. */
  conversionReason?: string;
  /**
   * When the scene happens relative to the story's present (#942). Absent on scenes the model
   * left unmarked and on documents from before this field; never defaulted to 'present'.
   * 'earlier' is the rewind after a moved opening hook, 'future' a flash-forward.
   */
  timeFrame?: 'present' | 'earlier' | 'flashback' | 'dream' | 'future' | 'imagined';
  /** Viewer-facing time wording kept from the source (e.g. "5개월 전"). Absent when unmarked. */
  timeLabel?: string;
  clips: AdaptedClip[];
  charactersFeatured: string[];
  directionArchetype?: 'pursuit' | 'duel' | 'impact' | 'journey' | 'atmosphere' | 'reveal' | 'confrontation' | 'interrogation' | 'negotiation';
  directionStyleMood?: string;
  cinematicApproach?: string;
  followsReferenceIndex?: number;
  scenePurpose?: ScenePurpose;
  /**
   * Which direction-rule set directs this scene (#921), set in code by Story Adaptation, never
   * the model. The work's type (from its genre) unless the scene's purpose leans to another.
   * Absent on documents from before this field.
   */
  directionType?: DirectionType;
  /** True when `directionType` differs from the work's type (a scene borrowing another type). */
  directionTypeBorrowed?: boolean;
  /**
   * Content-density tier used by camera-distribution / Scene Redirection intensity (stage 06).
   * 'core' is derived server-side from hookType/scenePurpose (opening_hook/cliffhanger/reveal/
   * climax or betrayal/danger/discovery, plus legacy reveal) — never model-authored. 'standard'/'filler' come from the
   * model's own judgment when a scene doesn't qualify as core.
   */
  sceneTier?: 'core' | 'standard' | 'filler';
  directionGoal?: DirectionGoal;
  directionPatternId?: string;
  directionPatternConfidence?: number;
  directionMatchedTriggers?: string[];
  /**
   * How `directionGoal`/`directionPatternId` were chosen. Backend-written, read-only here.
   * A `final` that no longer matches the scene's fields means the user edited the pattern
   * after generation. Absent on documents generated before the trace landed.
   */
  directionSelectionTrace?: DirectionSelectionTrace;
  /**
   * Curiosity/spoiler telemetry for the Gate 4 story-break judge (#677 B5a).
   * `openQuestionCount` is how many reader questions are still unanswered after this
   * scene; `spoilerScore` (0-1) is how much of the source's core twist it gives away.
   * Both are observation-only — nothing in the pipeline optimizes for them. Written
   * only when the backend flag is on, so treat absent as "not measured", not zero.
   */
  openQuestionCount?: number;
  spoilerScore?: number;
   /**  EVS new scene fields (#686/#691): free-text, optional. `directingIntent` feeds #687's
   * subject-split decision + storyboard composition; `emotion` is the scene-level emotional
   * flow (e.g. "긴장 → 압박 → 경외"), distinct from clip-level `emotionalBeat`.
   */
  directingIntent?: string;
  emotion?: string;
  reasoning?: SceneReasoning;
  importance?: ImportanceRanking;
  /**
   * Beat-array action-line prose for this scene (character names as subjects,
   * physical beats, dialogue), in the clip's own language. Written by the
   * backend Pass A (#704: array of beats, was a single string pre-#704 — tolerate
   * both on legacy documents).
   */
  actionScript?: string[] | string;
  /**
   * Canonical scene environment (#643). Clips inherit each axis unless they override it.
   * Absent on legacy documents — the assembler then falls back to clip-level values.
   */
  environment?: SceneEnvironment;
  /**
   * Episode Video Script scene-tier promotion (#686/#690). All optional, all inherited by
   * clips via the #643 pattern: the clip's own field wins if present, else the scene's.
   */
  /** Scene-wide default camera movement. Clip's own `cameraMovement` overrides it. */
  movement?: 'static' | 'pan' | 'tilt' | 'zoom_in' | 'zoom_out' | 'dolly' | 'tracking' | 'handheld';
  /** Scene-wide default transition. Clip's own `transitionOut` overrides it. */
  shotTransition?: 'cut' | 'smash_cut' | 'fade' | 'match_cut' | 'whip_pan' | 'dissolve';
  /** Scene-wide sound/BGM hint. Clip's own `soundDesignHint` overrides it. */
  soundCue?: string;
  /** Authored editing rhythm. Falls back to `derive_pacing()` server-side when absent. */
  rhythm?: 'climax_explosive' | 'slow_burn' | 'fast_paced' | 'steady';
  /**
   * Source-provenance fields (#759, A4 sheet). All optional — absent on documents
   * written before this landed. Populated by stage 05 from the source text it
   * already consumes; not new work, just reporting what was used/dropped.
   */
  /** The source passage this scene was adapted from. Web novel: verbatim sentences
   *  (2-3). Webtoon/manga: prose description of the cut contents, dialogue in quotes. */
  sourceExcerpt?: string;
  /** What was removed, one line. Web novel: which narration was dropped. Webtoon/manga:
   *  how many cuts became how many cuts (e.g. "12컷 → 3컷"). */
  compressionNote?: string;
  /** Provenance id into the source. Format branches by source type: web novel
   *  `seg_{episode}_{paragraph}`, webtoon `ep{episode}_c{cut}`, manga `v{volume}_p{page}_c{cut}`. */
  sourceSegmentId?: string;
  /** The location glossary ID this scene is set in (#970). Present only on drafts generated with
   *  place continuity on; a director's pick from the part's places overwrites it. */
  placeId?: string | null;
  /** Where `placeId` came from (#970). Recomputed in the browser from `placeId` and the part's
   *  `placeContext`, so this is only the backend's stamp; absent on older drafts. */
  placeSource?: ScenePlaceSource | null;
}

/** Where a scene's `placeId` comes from (#970): named in this part's text, carried from the end of
 *  the previous part, an ID the source does not support, or no place at all. */
export type ScenePlaceSource = 'text' | 'carried' | 'outside' | 'none';

/** The place a part starts in, derived from the split text (#970). `carriedPlaceId` is the last
 *  location ID of the previous part, or null when there is none (the first part, or an untagged
 *  previous part). `placeNames` holds names only for the IDs the part can use. */
export interface AdaptationPlaceContext {
  carriedPlaceId: string | null;
  /** 0-based index of the part the place was carried from. */
  carriedFromPart: number | null;
  partPlaceIds: string[];
  placeNames: Record<string, string>;
}

/** Episode Video Script (#704, spec Part B §5) — a projection over `adaptedScenes`,
 *  not a separately-generated document. Rebuilt server-side on every write; never
 *  edit it directly. */
export interface EpisodeVideoScriptScene {
  /** `S01`-style, keyed on position in adaptedScenes — the same id `shotPlan[].sceneId`
   *  uses, so the two join by it. Absent on docs written before this field landed. */
  sceneId?: string;
  sceneTitle?: string;
  /** §5.2 — Pass A's optional scenePurpose enum tag (betrayal/danger/discovery/...). */
  purpose?: string | null;
  directingIntent?: string;
  emotion?: string;
  rhythm?: string;
  movement?: string;
  shotTransition?: string;
  soundCue?: string;
  directionArchetype?: string;
  /** Alias of AdaptedScene.cinematicApproach — projection-only rename (§5.2). */
  cameraStrategy?: string;
  actionScript: string[];
  dialogue: { character: string; line: string; timing: number }[];
}

/** Series Video Guide (#702, spec Part A.1) — the series' directing identity,
 *  judged once from the source material and frozen as a constraint every episode
 *  inherits. Lives at series scope (Firestore `seriesVideoGuides/{seriesId}`), NOT
 *  on the project document, and is read through `/api/series-video-guide/[seriesId]`.
 *  `characterDirectingNotes` is keyed by glossary characterId, not by name. */
export interface SeriesVideoGuide {
  seriesId: string;
  seriesTitle?: string;
  genre?: string;
  directingPhilosophy?: string;
  worldTone?: string;
  recurringVisualMotifs?: string[];
  characterDirectingNotes?: Record<string, string>;
  prohibitions?: string[];
  version: number;
}

export interface EpisodeVideoScript {
  episodeId: string;
  episodeGoal?: string | null;
  emotionCurve?: string | null;
  scenes: EpisodeVideoScriptScene[];
}

/** #704: `AdaptedScene.actionScript` is now a beat array; legacy docs may still hold
 *  a bare string. Joins either shape into display prose. */
export function joinActionScript(actionScript: AdaptedScene['actionScript']): string {
  if (Array.isArray(actionScript)) {
    return actionScript.join(' ');
  }
  return actionScript ?? '';
}

/** Source-coverage report written by the backend (#909, epic #906). Advisory only.
 *  `gaps` are stretches of the source with no scene; ratios are 0-1 over the NFKC-normalized
 *  source. `unverified` means too few scene excerpts could be located to judge. */
export interface AdaptationCoverageGap {
  startRatio: number;
  endRatio: number;
  startChar: number;
  endChar: number;
  preview: string;
}

export interface AdaptationCoverage {
  status: 'full' | 'partial' | 'unverified';
  coveredRatio: number;
  gaps: AdaptationCoverageGap[];
  unlocatedSceneCount: number;
  locatedSceneCount: number;
}

/** Structural-reference lint over clip `action` (#927, epic #925). Warn-only, never shown as
 *  an error. A flagged clip's `action` points at another part of the video ("from the opening
 *  hook", "클립 3", "첫 장면의 …") instead of describing what is on screen. Sample
 *  `sceneIndex`/`clipIndex` are positions in `adaptedScenes`, not the clip's own `clipIndex`. */
export interface AdaptationActionLint {
  flaggedCount: number;
  clipCount: number;
  samples: { sceneIndex: number; clipIndex: number; match: string; action: string }[];
}

/** Source-order lint over the scenes after the opening hook (#944, epic #941). Warn-only.
 *  `scenes` carries each scene's position in the source (0-1, null = could not be located),
 *  keyed by `sceneUid`, so the flag can be recomputed after a manual move without a backend
 *  call — see `findDisplacedSceneUids`. `displacedSceneUids` is the backend's answer for the
 *  order the model produced. */
export interface AdaptationOrderLint {
  scenes: {
    sceneUid?: string | null;
    sourceStartRatio: number | null;
    /** Set when the scene's excerpt is not in this part but in another (#951). 0-based part index. */
    outOfPart?: { partIndex: number; sourceStartRatio: number };
  }[];
  displacedSceneUids: string[];
  /** Scenes whose excerpt is found in another part of the split (#951). Absent on older docs. */
  outOfPartSceneUids?: string[];
  /** Scenes 2..N skipped by the order check because they carry a time marker (#947). Absent on older docs. */
  markedSceneUids?: string[];
  inversions: number;
  backwardJumps: { fromSceneUid?: string | null; toSceneUid?: string | null; dropRatio: number }[];
}

/** Opening-hook check (#943, #948, #950), as the backend `HookReport.to_dict()` writes it. Warn-only.
 *  Keys added by later issues are absent on documents written before them; `hookCallback` in
 *  particular is present only from prompt v16 on, which is what the hook-callback badge gates on. */
export interface AdaptationHookCheck {
  hookMoved: boolean;
  hookClipCount: number | null;
  hookRatio: number | null;
  hookPayoff: boolean | null;
  /** #950: a later clip calls back to the hook with a non-empty `change`; null = hook not moved. */
  hookCallback?: boolean | null;
  openingHookCount?: number;
  openingHookFirst?: boolean | null;
  openingHookMisplaced?: number;
}

export interface StoryAdaptationDocument {
  projectId: string;
  /** Set on documents made by `copyProject` (#978). Cross-project adaptation reads skip them
   *  by default so a copy is not counted as a second case. */
  copiedFromProjectId?: string;
  partIndex?: number;
  adaptedScenes: AdaptedScene[];
  genre: string;
  techLevel?: 'low_tech' | 'modern' | 'sci_fi_advanced';
  visualTheme?: 'neon_dark' | 'pastel_bright' | 'monochrome' | 'vintage';
  adaptationNotes: string;
  estimatedTotalDuration: string;
  characterSummary: string[];
  totalClipCount?: number;
  ragReferences?: RagReference[];
  ragSkipped?: boolean;
  directionValidation?: DirectionValidationMessage[];
  /** #705 (epic #686): the scene's shot structure, one entry per scene, joined by
   *  positional `sceneId`. #808 made it dense — one shot per clip on every scene with
   *  clips, not only scenes whose clips split on subject change. Documents adapted
   *  before #808 still hold the sparse (split-only) form; consumers must tolerate a
   *  scene having no entry. */
  shotPlan?: { sceneId: string; shots: { shotId: string; size: string | null; durationSec: number | null; content: string | null; transitionOut: string | null }[] }[];
  /** #708: target_duration is advisory — split clips are pinned and excluded from
   * rebalancing, so the sequence can land over target with no lever left to pull. */
  targetDurationSeconds?: number | null;
  totalDurationSeconds?: number | null;
  budgetOvershoot?: number | null;
  /** Source-coverage report (#909). Absent on documents generated before it landed; `null`
   *  when the backend check itself failed. Tied to the draft that produced it — see
   *  `resolveCoverage`. */
  coverage?: AdaptationCoverage | null;
  /** Action lint (#927). Same lifecycle as `coverage`: absent on older documents, `null` when
   *  the backend lint itself failed, tied to the draft that produced it — see
   *  `resolveActionLint`. */
  actionLint?: AdaptationActionLint | null;
  /** Source-order lint (#944). Same lifecycle as `actionLint`; `null` for trailer mode. */
  orderLint?: AdaptationOrderLint | null;
  /** Opening-hook check (#943). Same lifecycle as `orderLint`; `null` for trailer mode or when
   *  the backend check itself failed. */
  hookCheck?: AdaptationHookCheck | null;
  /** The place this part starts in (#970). Same lifecycle as `hookCheck`; absent on older
   *  documents, `null` when the backend could not build it. */
  placeContext?: AdaptationPlaceContext | null;
  /** Episode Video Script §5.1 (#704) — top-level, since Pass A produces scenes. */
  episodeGoal?: string | null;
  emotionCurve?: string | null;
  /** Server-computed projection (#704 B.1) — present whenever the backend last wrote
   *  this doc post-#704; absent on untouched legacy docs. */
  episodeVideoScript?: EpisodeVideoScript;
  /**
   * Frozen AI draft (#734) — the adaptation exactly as the last generation job produced it,
   * before any director edit. Written once per job by `saveStoryAdaptation`; never by callers.
   * `adaptedScenes` diverges from this as the director edits, and the difference is the
   * adaptation pair. Absent after a JSON import (no AI draft to compare against) and on
   * documents not saved since this field landed.
   */
  originalScenes?: AdaptedScene[];
  /** Job that produced `originalScenes`. Drives the write-once/re-seed decision. */
  originalJobId?: string;
  originalCapturedAt?: Timestamp;
  /**
   * Explicit director sign-off on this draft (epic #733).
   *
   * The first-pass rate counts scenes a director passed through untouched, which is only
   * meaningful if a director looked. Without this field "no edit recorded" is
   * indistinguishable from "nobody opened the stage", and the two were pooled — 153 of 157
   * cases scored 100% because they had never been reviewed.
   *
   * Set by `markAdaptationReviewed`, never by a generation path. Cleared automatically when
   * a new AI draft arrives: `reviewedJobId` pins the sign-off to the draft it was given for,
   * so a regenerated adaptation starts unreviewed rather than inheriting approval of text
   * nobody has seen.
   */
  reviewedAt?: Timestamp;
  reviewedBy?: { id: string; name: string };
  /** The `jobId` whose draft was signed off. A mismatch with the current `jobId` means the
   *  sign-off is stale and the case counts as unreviewed. */
  reviewedJobId?: string;
  /**
   * The story split this adaptation was made from (#764). Without it the only link is
   * positional — `storySplits.parts[partIndex]` against `parts/part_{partIndex}` — and a
   * re-split with a different episode count (routine under `EPISODE_AUTO_SPLIT_ENABLED`)
   * silently repoints every split-derived column in the workbook.
   *
   * Frozen alongside `originalScenes`: seeded when a generation job seeds the original,
   * carried across director edits, dropped on JSON import. Absent on documents predating
   * this and on projects whose split was never persisted.
   */
  sourceSplitJobId?: string;
  /**
   * `StorySplitsDocument.generatedAt` when this adaptation was generated. The load-bearing
   * half of the pair: it catches a re-split that reused the same job id, which
   * `sourceSplitJobId` alone cannot.
   */
  sourceSplitGeneratedAt?: Timestamp;
  /** Which LLM produced this adaptation (#865). Frozen: seeded when a generation job
   *  seeds the original, carried forward across director edits, absent on JSON import
   *  and on documents predating this field. */
  llmProvider?: 'gemini' | 'openai' | 'anthropic';
  llmModel?: string;
  createdAt: Timestamp;
  updatedAt: Timestamp;
  jobId?: string;
}

// ============================================
// Adaptation Pairs (#736, epic #733)
// ============================================

/**
 * Why the director overrode the AI draft. Eight codes from the dataset-workflow doc,
 * section 9 — expect the first ~20 pairs to revise this taxonomy rather than confirm it.
 */
export type ReasonCode =
  | 'CUT-01'
  | 'HOOK-01'
  | 'ORDER-01'
  | 'EMO-01'
  | 'CHAR-01'
  | 'SRC-01'
  | 'END-01'
  | 'LEN-01';

export type AdaptationPairOp = 'delete' | 'reorder' | 'patch';

/**
 * One director correction at Stage 05: the frozen AI draft of a scene against the
 * director's latest version of that same scene.
 *
 * Lives in a **top-level** `adaptationPairs` collection rather than under the project,
 * because the whole point is cross-project aggregation — counting reason codes across
 * ~20 pairs spanning several projects.
 *
 * The document id is `${projectId}_${partIndex}_${sceneUid}`, so repeated edits to one
 * scene upsert into a single pair. `original` is always re-derived from
 * `StoryAdaptationDocument.originalScenes`, never from the previous edit.
 */
export interface AdaptationPairDocument {
  pairId: string;
  projectId: string;
  partIndex: number;
  sceneUid: string;
  op: AdaptationPairOp;
  /** The AI draft, from `originalScenes` matched by `sceneUid`. */
  original: AdaptedScene;
  /** The director's latest version. `null` when the scene was deleted. */
  edited: AdaptedScene | null;
  /**
   * Where the scene moved, for `op: 'reorder'` — `null` on every other op.
   *
   * Carried because a pure reorder leaves `original` and `edited` identical: without
   * these the pair records *that* a scene moved and never *where*, which is exactly the
   * question an `ORDER-01` count is asked to answer. Positions are indices into
   * `adaptedScenes` at the time of the move, so they are only meaningful against
   * `originalJobId`'s scene list.
   */
  fromIndex: number | null;
  toIndex: number | null;
  /** Null until the director picks one — the prompt is skippable by design. */
  reasonCode: ReasonCode | null;
  /** One free-text sentence. The code gives the count; this says whether that count
   *  is one pattern or several unrelated calls landing in the same bucket. */
  reasonNote: string;
  /** Required, not cosmetic: pooling directors destroys the aggregate, since one may
   *  cut mood scenes while another keeps them. */
  directorId: string;
  directorName: string;
  /** Aggregation scoping. */
  genre: string;
  targetDurationSeconds: number | null;
  /**
   * Language `original`'s action/dialogue text is written in, derived at capture time
   * (#886/#733). Korean and English pairs are not comparable — IdConverter's tag-only gate
   * (#884) means a pair captured pre-flip carries the old translated-English text, and one
   * captured post-flip carries the Korean original. Absent on pairs captured before this
   * field existed; those predate the gate and are effectively `'en'`.
   */
  sourceLanguage?: 'ko' | 'en';
  /** Job that produced `original`. */
  originalJobId: string | null;
  /**
   * From A5's 채택 column (#761). A correction the team later rejected is not evidence the
   * AI was wrong, and must not count toward a reason-code share — `aggregatePairs` excludes
   * `adopted === false`. `undefined` means "not reviewed yet", not "rejected", so it still
   * counts; only an explicit `false` is excluded.
   */
  adopted?: boolean;
  createdAt: Timestamp;
  updatedAt: Timestamp;
}

// ============================================
// Character Sheet (Stage 3)
// ============================================

export interface StyleSlotDocument {
  id: string;
  name: string;
  imageRef: string; // S3 URL
}

export interface CharacterSheetDocument {
  styleKeyword: string;
  characterBasePrompt: string;
  genre: string;
  styleSlots: StyleSlotDocument[];
  activeStyleIndex: number | null;
  generatedAt: Timestamp;
  /** Hidden style-lock rules derived from the story text (never shown in the UI). */
  styleLock?: string;
  /** hashSourceText() of the text the lock was derived from; a mismatch invalidates the cache. */
  styleLockSourceHash?: string;
}

export interface ModeDocument {
  id: string;
  characterId: string;
  name: string;
  description: string;
  prompt: string;
  imageRef: string; // S3 URL
}

export interface CharacterDocument {
  id: string;
  name: string;

  // Role & Identity (v1.6 fields)
  role: string;
  isProtagonist: boolean;
  age: string;
  gender: string;
  traits: string;

  // Description fields
  appearance: string;
  clothing: string;
  personality: string;
  backgroundStory: string;

  // Profile Image (1:1 headshot)
  profileImageRef: string;
  profileImagePrompt: string;

  // Master Sheet (16:9, 4 views)
  masterSheetImageRef: string;
  masterSheetImagePrompt: string;

  // Legacy fields for backward compatibility
  imageRef: string; // S3 URL - maps to masterSheetImageRef
  imagePrompt: string; // maps to masterSheetImagePrompt

  // Canonical IDs from IDConverter glossary (e.g. ["C_HANYEOREUM_ORIGINAL_YOUNG"]).
  // Used by collectCharacterRefs to match storyboard imagePrompts that reference
  // the ID form instead of the human name.
  canonicalIds?: string[];

  // Reference stack for master sheet generation — S3/CloudFront URLs only
  // (base64 uploads are session-local, same rule as PropDesigner).
  referenceImageRefs?: string[];
  // Mannequin template paths picked in the Template Images dialog.
  templateImages?: string[];

  // Series linking (#551) — id into characterMasters/{seriesId}/characters/{id}
  masterCharacterId?: string;
  // Where the current masterSheetImageRef came from: the series master's
  // identitySheetRef, or generated locally in this project.
  identitySheetSource?: 'series' | 'local';

  // ElevenLabs voice ID, manually picked in the character card. Absent/empty
  // means "auto" — dialogue audio falls back to the hash-based assignment in
  // src/utils/voiceAssignment.ts.
  voiceId?: string;
}

// ============================================
// Character Master (Series-scoped, #444)
// ============================================

export interface SeriesDocument {
  id: string;
  name: string;
  ipCode?: string;
  /** Exact project type the series belongs to (#986). Missing = legacy doc, never listed in a picker. */
  projectType?: ProjectType;
  /** Creator of the series (#986). Missing = legacy doc. */
  ownerId?: string;
  createdAt?: Timestamp;
  updatedAt?: Timestamp;
}

export interface UpsertSeriesInput {
  name: string;
  ipCode?: string;
}

export interface CreateSeriesInput {
  name: string;
  ipCode?: string;
  projectType: ProjectType;
  ownerId: string;
}

/**
 * The project fields `setProjectSeries` writes (#986). `null` clears. An absent
 * `predecessorId`/`continuity` is left as is, unless the series changes: then it clears.
 * `episodeNumber` is never written (legacy values stay readable).
 */
export interface ProjectSeriesAssignment {
  seriesId: string | null;
  predecessorId?: string | null;
  continuity?: 'continues' | 'recap' | null;
}

export interface MasterCharacterAttribute {
  category: string;              // 카테고리
  attributeName: string;         // 속성명
  value: string;                 // 값
  evidenceStatus: string;        // 근거상태
  quote?: string | null;         // 원문인용
  location?: string | null;      // 위치
  creativeSupplement?: string | null; // 창작보완
  creativeRationale?: string | null;  // 창작근거
  registeredBatch?: string | null;    // 등록배치
  status?: string | null;             // 상태
}

export interface MasterCharacterItem {
  itemName: string;              // 아이템명
  category: string;              // 분류
  description: string;           // 설명
  evidenceStatus: string;        // 근거상태
  quote?: string | null;         // 원문인용
  location?: string | null;      // 위치
  creativeSupplement?: string | null; // 창작보완
  registeredBatch?: string | null;    // 등록배치
}

export interface MasterCharacterRelationship {
  targetName: string;            // 관계대상
  targetCharacterId?: string | null;
  relationshipType: string;      // 관계유형
  description: string;           // 설명
  evidenceStatus: string;        // 근거상태
  quote?: string | null;         // 원문인용
  location?: string | null;      // 위치
  creativeSupplement?: string | null; // 창작보완
  registeredBatch?: string | null;    // 등록배치
}

export interface MasterCharacterPromptAssembly {
  episodeLabel: string;          // 화
  batch: string;                 // 배치
  prompt: string;                // 조립된 프롬프트
  actionEmotionLabel?: string | null; // 행동/감정 라벨(직접 입력)
  referenceImagePath?: string | null; // 레퍼런스 이미지 경로
  evidenceMemo?: string | null;       // 근거 메모
}

export interface MasterCharacterDocument {
  id: string;                    // 고유ID
  name: string;                  // 캐릭터명
  aliases: string[];             // 별칭
  // IdConverter/PropDesigner canonical ID tokens (e.g. "ELISA_BEFORE_30") that
  // refer to this character. Populated by explicit human linking in PropDesigner
  // (never inferred by fuzzy name matching), so prompt-text matching also
  // recognizes the ID-token form storyboard prompts actually use.
  canonicalIds?: string[];
  role: string;                  // 역할
  firstAppearance: string;       // 첫 등장
  summary: string;               // 요약
  latestBatch?: string | null;   // 최근 갱신 배치
  referenceImagePath?: string | null; // 레퍼런스 이미지 경로
  fixedAttributes: MasterCharacterAttribute[]; // 속성_고정
  items: MasterCharacterItem[];  // 아이템
  relationships: MasterCharacterRelationship[]; // 인물관계
  promptAssemblies?: MasterCharacterPromptAssembly[]; // 프롬프트조립
  identitySheetRef?: string | null;      // S3 URL — canonical identity sheet for the series
  identitySheetPrompt?: string | null;
  // #842 — per-variant promoted sheets, keyed by the variant's exact canonical
  // ID token (e.g. "C_ELISA_YOUNG"). Base characters never write here; a
  // variant never writes identitySheetRef.
  variantIdentitySheets?: Record<string, { ref: string; prompt?: string }>;
  // ElevenLabs voice ID shared across every project linked to this series
  // master, so switching stories/episodes keeps the same character voice —
  // see CharacterDocument.voiceId for the per-project override.
  voiceId?: string | null;
  importedAt?: Timestamp;
  updatedAt?: Timestamp;
}

export interface EpisodeOverrideAttribute {
  episodeLabel: string;          // 화
  batch: string;                 // 배치
  category: string;              // 카테고리
  attributeName: string;         // 속성명
  value: string;                 // 값
  evidenceStatus: string;        // 근거상태
  quote?: string | null;         // 원문인용
  creativeSupplement?: string | null; // 창작보완
  creativeRationale?: string | null;  // 창작근거
}

export interface EpisodeOverrideDocument {
  id: string;                    // projectId
  projectId: string;
  characterId: string;
  characterName: string;
  attributes: EpisodeOverrideAttribute[]; // 속성_화별변동 subset
  importedAt?: Timestamp;
  updatedAt?: Timestamp;
}

export interface CharacterMasterImportDataset {
  series?: UpsertSeriesInput;
  characters: MasterCharacterDocument[];
  episodeOverrides?: EpisodeOverrideDocument[];
}

export type UpsertMasterCharacterInput = Omit<
  MasterCharacterDocument,
  'importedAt' | 'updatedAt'
>;

export type UpsertEpisodeOverrideInput = Omit<
  EpisodeOverrideDocument,
  'id' | 'projectId' | 'characterId' | 'importedAt' | 'updatedAt'
>;

// ============================================
// Background Sheet (Stage 6 - was Stage 5)
// ============================================

export const BACKGROUND_ANGLES = [
  'Front View',
  'Side View (Left)',
  'Side View (Right)',
  'Rear View',
  'Low Angle',
  'High Angle',
  'Wide Shot',
  'Close-up Detail',
] as const;

export type BackgroundAngle = (typeof BACKGROUND_ANGLES)[number];

export interface BgSheetDocument {
  styleKeyword: string;
  backgroundBasePrompt: string;
  generatedAt: Timestamp;
}

export interface BackgroundAngleImage {
  angle: string; // Can be standard angle name or storyboard ID like "1-3"
  imageRef: string; // S3 URL
  prompt: string; // Canonical English — submitted to the provider as-is (#803)
  promptSourceKo?: string; // Korean the director typed, for redisplay only
  /**
   * RC3 sheets step (#1000): the description this prompt was edited against.
   * Present = the PD edited the prompt; ≠ the current description = the prompt
   * is older than the description. Absent = default prompt. Read only on the
   * `medium` angle.
   */
  promptBasis?: string;
  /** Epoch ms of the last RC3 draw of this angle (#1000). `medium` angle only. */
  sheetDrawnAt?: number;
}

/**
 * RC3 sheets step (#1020): the record of one drawn sheet image, the same shape
 * for character, item and background sheets. `sheetDraw` describes the
 * current image; `sheetHistory` holds earlier ones. Pipeline A never reads or
 * writes these.
 */
export interface Rc3SheetDraw {
  /** The sheet image URL. */
  imageRef: string;
  /** Prompt sent (prop: the job's submitted prompt; background: the text used after the person strip). */
  prompt: string | null;
  /** Korean source of `prompt` (#1000 / #803). */
  promptSourceKo: string | null;
  /** Description an edited prompt was written against (#1000 D3); null = default prompt. */
  promptBasis: string | null;
  /** Epoch ms the image landed; null for an image drawn before history was kept (D6). */
  drawnAt: number | null;
  /** PD reference uploads sent with the draw; always `[]` for backgrounds and D6 entries. */
  references: string[];
  /** #1209: the comic crops sent with the draw; absent when none went. `null` only in a patch, as `fromRecord`. */
  panels?: string[] | null;
  /** #1209: the style image sent with a webtoon place drawn without panels; `null` only in a patch, as `fromRecord`. */
  styleImage?: string | null;
  /** Description the draw started from; null only if unknown. */
  description: string | null;
  /** #1097 D12: the English copy the prompt used (made from `description`); absent when the prompt used the description. */
  descriptionEn?: string | null;
  /**
   * C-12 (S3-202): present only when the draw was made with sheets from records on (see `Rc3SheetFromRecord`). `null`
   * only in a patch that replaces a picture which had one with a picture that has none (review C12-R-M2): the writer
   * removes the stored key then; a document never holds `null`.
   */
  fromRecord?: Rc3SheetFromRecord | null;
  /** #1200: the model id that drew it; absent on pictures drawn before it was kept. `null` only in a patch, as `fromRecord`. */
  imageModel?: string | null;
}

/**
 * C-12 (S3-202): what a character draw made with sheets from records on drew from: the approved Step 3 record version
 * (`source`), or why it was drawn as today (`fallback`: the server's reason, or the page's when it had no answer).
 * Exactly one of the two is set. Never written with the switch off.
 */
export interface Rc3SheetFromRecord {
  schema: string;
  source: {
    recordKey: string;
    stateKey: string | null;
    version: number | null;
    digest: string | null;
    faceHiddenBy: string[];
  } | null;
  fallback: string | null;
}

/** What an RC3 character/item draw started from, written right after submit (#1020 S3). */
export interface Rc3SheetDrawPending {
  jobId: string;
  description: string;
  /** #1097 D12: see `Rc3SheetDraw.descriptionEn`; written only when there is one. */
  descriptionEn?: string;
  references: string[];
  /** #1209: see `Rc3SheetDraw.panels` and `styleImage`. */
  panels?: string[];
  styleImage?: string;
  /** C-12 (S3-202): written only with sheets from records on. */
  fromRecord?: Rc3SheetFromRecord;
  /** #1161: a place's pending record also holds the prompt that was sent (a person-free retry changes it). */
  prompt?: string;
}

export interface BackgroundReferenceAnalysis {
  floorType: string;
  rightObject: string;
  leftObject: string;
  rearObject: string;
  ceilingObject: string;
  topLeftObject: string;
  topRightObject: string;
}

/** A comic panel picked for a character or place: its own stored crop, and where it was cut from (#1209). */
export interface ComicPick {
  pageId: string;
  box: number[];
  url: string;
}

export interface BackgroundDocument {
  /** #1209: missing means not decided yet; an empty list means none. */
  comicPanels?: ComicPick[];
  /** The script IDs of the places this one opens onto (see `UpdateBackgroundInput.connectedTo`). */
  connectedTo?: string[];
  id: string;
  name: string;
  /** Batch 12: earlier script IDs this background also stands for (linked by the PD). */
  rc3Aliases?: string[];
  description: string;
  /** #1097: English copy of `description`; current only while `descriptionEnBasis === description`. */
  descriptionEn?: string;
  descriptionEnBasis?: string;
  /** #1121: how `descriptionEn` was made: a set-only rewrite (`set:v1`) or today's literal copy. Absent on older docs. */
  descriptionEnMode?: 'set:v1' | 'literal';
  /** #1121: Korean rendering of the set rewrite, for the card; written only with `descriptionEnMode: 'set:v1'`. */
  descriptionSetKo?: string;
  angles: BackgroundAngleImage[];
  // Master reference image and related data
  referenceImageRef?: string; // S3 URL for reference image
  referenceAnalysis?: BackgroundReferenceAnalysis; // Spatial analysis
  plannedPrompts?: string[]; // Array of 9 prompts
  partIndex?: number; // Which storyboard part this background belongs to (0-based)
  pushedToAssets?: boolean;
  pushedAngles?: string[]; // Individual angles pushed to assets
  matchedLocationId?: string | null; // L_ id from IdConverter glossary, if matched
  // Storyboard location number — the leading "N" of a clip's "N-M" backgroundId.
  // The only stable key linking a frame slot to this sheet; `id` is a random
  // Firestore doc id and `name` is user-renameable (#768 / B5-b).
  locationNumber?: string;
  // Set by the B5-d backfill when `locationNumber` predates the series
  // registry (#769) and can't be resolved to a slug — flagged, not guessed.
  matchedLocationUnresolved?: boolean;
  // Glossary version at the time this background was generated (#771 B2-c).
  glossaryVersion?: number;
  // Korean source text for the translate-on-save visual description field
  // (#803). English (`description`) stays canonical.
  descriptionSourceKo?: string;
  /** RC3 sheets step (#1020): record of the current medium-angle image. */
  sheetDraw?: Rc3SheetDraw | null;
  /** RC3 sheets step (#1020): earlier medium-angle images. */
  sheetHistory?: Rc3SheetDraw[];
  /** #1161: what the running place draw started from (as a prop's); cleared when it lands. */
  sheetDrawPending?: Rc3SheetDrawPending | null;
}

// ============================================
// Prop Designer (Stage 5)
// ============================================

export interface StyleProfile {
  anchors: string[];       // 2–4 S3 URLs — project-level style exemplars
  styleRules: string;      // e.g. "flat fills, thick outlines, no gradients"
  styleKeyword: string;    // synced from PropDesignerDocument.styleKeyword
  version: number;         // increments on every save
  updatedAt: Timestamp;
}

export interface PropDesignerDocument {
  /** #1209 E10: the webtoon's style was saved, or deliberately not, once; it is never done again by itself. */
  comicStyleSet?: boolean;
  styleKeyword: string;
  propBasePrompt: string;
  genre: string;
  generatedAt: Timestamp;
  styleProfile?: StyleProfile;
  /** #1033: the PD's RC3 voice picks, variant ID -> ElevenLabs voice ID. Absent = all automatic. */
  rc3Voices?: Record<string, string>;
}

export interface PropContextDocument {
  clipId: string;
  text: string;
  refFileName?: string;
}

export interface PropDocument {
  /** #1209: see `BackgroundDocument.comicPanels`. */
  comicPanels?: ComicPick[];
  /** #1209: the comic roster entry a person chose for this character; '' means not in the comic. */
  comicRosterId?: string;
  id: string;
  name: string;
  /** Batch 12: earlier script IDs this sheet also stands for (linked by the PD). */
  rc3Aliases?: string[];
  category: 'character' | 'object';
  description: string;
  /** #1097: English copy of `description`; current only while `descriptionEnBasis === description`. */
  descriptionEn?: string;
  descriptionEnBasis?: string;
  descriptionKo: string;
  csvDescription?: string;
  appearingClips: string[];
  contextPrompts: PropContextDocument[];
  designSheetPrompt: string;
  /**
   * The Korean the director typed, when `designSheetPrompt` is a translation of
   * it (#803). Empty/absent means the prompt was authored in English (or built
   * from a template) and has no Korean source. Its presence also marks the
   * prompt as director-authored, which suppresses the identity-sheet rebuild.
   */
  designSheetPromptSourceKo?: string;
  /**
   * RC3 sheets step (#1000): the description `designSheetPrompt` was edited
   * against. Present = PD-edited prompt; ≠ `description` = prompt older than
   * the description. Absent = default prompt.
   */
  designSheetPromptBasis?: string;
  /**
   * Step 3 M0 (S3-004b CP4.2): the description the PD chose Keep for on the prompt guard's suggestion; nothing is
   * suggested again while the description is exactly this. Absent = never chosen.
   */
  rc3LookSuggestionKept?: string;
  /** Epoch ms of the last RC3 draw of this sheet (#1000). */
  sheetDrawnAt?: number;
  designSheetImageRef: string; // S3 URL
  headlessSheetImageRef?: string; // S3 URL — head-cropped variant from the opt-in backend pass
  referenceImageRef?: string; // S3 URL (legacy single reference)
  referenceImageRefs?: string[]; // S3 URLs (multiple references)

  // Character metadata (for Easy Mode)
  age?: string;
  gender?: string;
  /** #968: 'source' when the gender came from the novel via the glossary; 'unset' when it did not. Absent on older props. */
  genderSource?: 'source' | 'unset';
  /** #968: verbatim source quote (≤ 40 chars) behind a source gender. */
  genderEvidence?: string;
  hairColor?: string; // e.g., 'Silver', 'Dark brown'
  hairStyle?: string; // e.g., 'Long straight', 'Short spiky'
  eyeColor?: string; // e.g., 'Golden', 'Blue'
  dominantOutfitColor?: string; // e.g., 'Navy blue', 'Crimson red'
  expression?: string; // e.g., 'Gentle smile', 'Cold stare'
  personality?: string;
  role?: string; // Relationship to protagonist (Partner, Rival, Enemy, etc.)

  // Variant detection
  isVariant?: boolean;
  variantDetails?: string; // e.g., "Future version", "Dark mode"
  variantVisuals?: string; // e.g., "Longer hair, darker outfit"

  // Asset approval
  pushedToAssets?: boolean;

  // Explicit human-confirmed link to a series-scoped character master (#443).
  masterCharacterId?: string;

  // Whether the current design sheet came from the series master ("series")
  // or was generated locally in this project ("local") — #837. Empty string
  // clears the provenance when the master link changes.
  identitySheetSource?: 'series' | 'local' | '';

  // Original description saved before a master replaced it; restored on unlink.
  descriptionBeforeMaster?: string;

  /** RC3 sheets step (#1020): record of the current design sheet image. */
  sheetDraw?: Rc3SheetDraw | null;
  /** RC3 sheets step (#1020): earlier design sheet images. */
  sheetHistory?: Rc3SheetDraw[];
  /** RC3 sheets step (#1020 S3): what the running draw started from; cleared when it lands. */
  sheetDrawPending?: Rc3SheetDrawPending | null;
}

export interface DetectedIdDocument {
  id: string;
  category: 'character' | 'object';
  clipIds: string[];
  contexts: PropContextDocument[];
  occurrences: number;
}

export interface SavePropDesignerSettingsInput {
  styleKeyword: string;
  propBasePrompt: string;
  genre?: string;
}

export interface SavePropInput {
  id?: string; // Optional: use this ID instead of auto-generating
  name: string;
  category: 'character' | 'object';
  description: string;
  descriptionKo: string;
  csvDescription?: string;
  appearingClips: string[];
  contextPrompts?: PropContextDocument[];
  designSheetPrompt?: string;
  /**
   * The Korean the director typed, when `designSheetPrompt` is a translation of
   * it (#803). Empty/absent means the prompt was authored in English (or built
   * from a template) and has no Korean source. Its presence also marks the
   * prompt as director-authored, which suppresses the identity-sheet rebuild.
   */
  designSheetPromptSourceKo?: string;
  designSheetImageRef?: string;
  headlessSheetImageRef?: string; // S3 URL — head-cropped variant from the opt-in backend pass
  referenceImageRef?: string; // Legacy single reference
  referenceImageRefs?: string[]; // Multiple references

  // Character metadata (for Easy Mode)
  age?: string;
  gender?: string;
  /** #968: 'source' when the gender came from the novel via the glossary; 'unset' when it did not. Absent on older props. */
  genderSource?: 'source' | 'unset';
  /** #968: verbatim source quote (≤ 40 chars) behind a source gender. */
  genderEvidence?: string;
  hairColor?: string;
  hairStyle?: string;
  eyeColor?: string;
  dominantOutfitColor?: string;
  expression?: string;
  personality?: string;
  role?: string;

  // Variant detection
  isVariant?: boolean;
  variantDetails?: string;
  variantVisuals?: string;

  // Explicit human-confirmed link to a series-scoped character master (#443).
  masterCharacterId?: string;

  // Whether the current design sheet came from the series master ("series")
  // or was generated locally in this project ("local") — #837. Empty string
  // clears the provenance when the master link changes.
  identitySheetSource?: 'series' | 'local' | '';

  // Original description saved before a master replaced it; restored on unlink.
  descriptionBeforeMaster?: string;
}

export interface UpdatePropInput {
  comicPanels?: ComicPick[] | FieldValue; // `deleteField()` puts it back to not decided
  comicRosterId?: string;
  name?: string;
  category?: 'character' | 'object';
  description?: string;
  /** #1097: English copy of `description`, and the exact `description` it was made from. */
  descriptionEn?: string;
  descriptionEnBasis?: string;
  descriptionKo?: string;
  csvDescription?: string;
  appearingClips?: string[];
  contextPrompts?: PropContextDocument[];
  /** See `PropDocument.designSheetPromptBasis` (#1000). Write `''` to clear: `updateProp` merges and drops `undefined`. */
  designSheetPromptBasis?: string;
  /** See `PropDocument.rc3LookSuggestionKept` (S3-004b CP4.2). */
  rc3LookSuggestionKept?: string;
  /** Epoch ms of the last RC3 draw (#1000). */
  sheetDrawnAt?: number;
  designSheetPrompt?: string;
  /**
   * The Korean the director typed, when `designSheetPrompt` is a translation of
   * it (#803). Empty/absent means the prompt was authored in English (or built
   * from a template) and has no Korean source. Its presence also marks the
   * prompt as director-authored, which suppresses the identity-sheet rebuild.
   */
  designSheetPromptSourceKo?: string;
  designSheetImageRef?: string;
  headlessSheetImageRef?: string; // S3 URL — head-cropped variant from the opt-in backend pass
  referenceImageRef?: string; // Legacy single reference
  referenceImageRefs?: string[]; // Multiple references

  // Character metadata (for Easy Mode)
  age?: string;
  gender?: string;
  /** #968: 'source' when the gender came from the novel via the glossary; 'unset' when it did not. Absent on older props. */
  genderSource?: 'source' | 'unset';
  /** #968: verbatim source quote (≤ 40 chars) behind a source gender. */
  genderEvidence?: string;
  hairColor?: string;
  hairStyle?: string;
  eyeColor?: string;
  personality?: string;
  role?: string;

  // Variant detection
  isVariant?: boolean;
  variantDetails?: string;
  variantVisuals?: string;

  // Asset approval
  pushedToAssets?: boolean;

  // Explicit human-confirmed link to a series-scoped character master (#443).
  masterCharacterId?: string;

  // Whether the current design sheet came from the series master ("series")
  // or was generated locally in this project ("local") — #837. Empty string
  // clears the provenance when the master link changes.
  identitySheetSource?: 'series' | 'local' | '';

  // Original description saved before a master replaced it; restored on unlink.
  descriptionBeforeMaster?: string;
}

// ============================================
// Direction Analysis (Stage 4c)
// ============================================

export type SceneArchetype =
  | 'pursuit' | 'duel' | 'impact'
  | 'journey' | 'atmosphere' | 'reveal'
  | 'confrontation' | 'interrogation' | 'negotiation';

export interface DirectionBeat {
  t: number;
  action: string;
}

/**
 * The one shot a clip is actually rendered with (#969), read by the backend from the text that
 * reaches the models. Every field is null when that text never names it. Cleared (set to null on
 * `DirectionAnalysis.finalShot`) when the prompt it was read from is edited.
 */
export interface FinalShot {
  openingShot: ShotType | null;
  /** Null when the clip holds one framing. */
  closingShot: ShotType | null;
  primaryMove: CameraMovement | null;
  /** `start_frame`: read from imagePrompt (beat clips). `video_prompt`: multi-shot and legacy clips. */
  framingSource: 'start_frame' | 'video_prompt' | null;
  moveSource: 'camera_line' | 'video_prompt' | null;
}

/** Risk codes the tagger can return. D is never tagged: it needs a location path a clip does not have (#971). */
export type HardSceneCode = 'A1' | 'A2' | 'B' | 'C' | 'E' | 'F';

export type HardSceneWithheldReason =
  | 'no_text'
  | 'call_failed'
  | 'invalid_response'
  | 'blocked'
  | 'unbacked_evidence'
  | 'needs_review'
  | 'code_conflict'
  | 'no_location_path';

export interface HardSceneEntry {
  status: 'assessed' | 'withheld';
  /** 0 no risk found, 1 caution, 2 priority review. Null when withheld. */
  level: 0 | 1 | 2 | null;
  codes: HardSceneCode[];
  /** One exact quote per code, taken from the setting and beat lines. */
  evidence: Array<{ code: HardSceneCode; quote: string }>;
  reviewReasons: string[];
  withheldReason?: HardSceneWithheldReason;
}

/** `directionAnalysis.hardScene` (#971). `byText` keys are SHA-256 hashes of the normalized effective prompt. */
export interface HardSceneAssessment {
  policyVersion: string;
  promptVersion: string;
  model: string;
  assessedAt: string;
  daJobId: string;
  dChecked: boolean;
  byText: Record<string, HardSceneEntry>;
}

/** How prompts refer to characters (#978). Absent means the default format. */
export type CharacterRefFormat = 'id_only' | 'id_appearance';

/** Where a video prompt came from, sent with the job as `prompt_source` (#987). Tracing only. */
export type VideoPromptOrigin = 'manual' | 'csv';

export interface VideoPromptSource {
  kind: 'direction_analysis' | 'manual' | 'csv' | 'override_unknown' | 'provider_field' | 'storyboard_fallback';
  /** kind === 'direction_analysis' */
  format?: 'beat' | 'legacy' | 'multi_shot';
  /** `directionAnalysis.videoPromptVersion`; null on docs from before #987. */
  daPromptVersion?: string | null;
  daJobId?: string | null;
  translatedFromKo?: boolean;
  visualStyleId?: string;
  projectStyle?: boolean;
  movementStyleId?: string;
}

export interface DirectionAnalysis {
  /** The prompt text sent to the video model, per variant, from the backend's one assembler (#987). Absent on docs from before it. */
  videoPrompts?: { format: 'beat' | 'legacy' | 'multi_shot'; A: string; B: string; C: string; D: string };
  /** The `direction_analysis_video` version that wrote `videoPrompts`; absent after a backfill. */
  videoPromptVersion?: string;
  /** The Direction Analysis job that wrote this doc. */
  jobId?: string;
  /** The format this analysis was made with; only written when it took effect (#978). Absent means default. */
  characterRefFormat?: CharacterRefFormat;
  archetypeCategory: 'action' | 'general' | 'dialogue';
  sceneArchetype: SceneArchetype;
  styleMood: string;
  /** Sanitized present-tense physical motion derived from clipNarrative (#633). Empty for clips without a clipNarrative — legacy prompt shape unchanged. */
  narrativeAction?: string;
  dynamicDescriptionA: string;
  dynamicDescriptionB: string;
  dynamicDescriptionC: string;
  dynamicDescriptionD: string;
  staticDescription: string;
  lightingNotes: string;
  negativeConstraints: string;
  audioNotes?: string;
  /** Clamped two-shot arrays of a multi-shot clip (#988); `[]` or absent otherwise. Non-empty means the `multi_shot` prompt format. */
  shotsA?: { action: string; camera: string }[];
  shotsB?: { action: string; camera: string }[];
  shotsC?: { action: string; camera: string }[];
  shotsD?: { action: string; camera: string }[];
  /** Reason set by direction-analysis when it deviates from the stage-05 adaptation_style_seed (archetype/style/shot-sequence). Empty when the seed was inherited as-is. */
  seedOverrideReason?: string;
  /**
   * Timed beats inside one continuous clip (#923). `t` is seconds from clip start. Non-empty means the
   * clip uses the beat prompt format; absent or empty keeps the legacy format (old clips, multi-shot clips).
   */
  beats?: DirectionBeat[];
  /** True when the doc was generated with beat timestamps on, so the prompt renders `[Ns]` before each beat (#918 gate). */
  beatTimestamps?: boolean;
  /** The clip's one camera move, with optional lens / aperture text (e.g. "slow push-in, 35mm anamorphic, f/2.0"). */
  cameraMove?: string;
  /** Standard camera vocabulary value for `cameraMove` (push_in, slow_orbit, crane_up, ...). */
  cameraTechnique?: string;
  /** Final Avoid list, always starting with "cuts". */
  avoid?: string[];
  /** The scene's direction type and whether it borrowed another type from the work's. */
  directionType?: DirectionType;
  directionTypeBorrowed?: boolean;
  /** Absent on docs from before #969 or with the backend gate off; null after a prompt edit. Both mean "not decided". */
  finalShot?: FinalShot | null;
  /** Warn-only hard-scene check of the text the video model receives (#971). Keyed by text hash; absent until the backend gate has run. */
  hardScene?: HardSceneAssessment;
  /** @deprecated use dynamicDescriptionA */
  dynamicDescription?: string;
}

// ============================================
// Storyboard (Stage 4)
// ============================================

export interface StoryboardDocument {
  generatedAt: Timestamp;
  aspectRatio?: string;
  jobId?: string | null;
  characterIdSummary?: Array<{ characterId: string; description: string }>;
  genre?: string;
  /** Which LLM produced this storyboard (#865). Doc-level provenance, mirrors
   *  StoryAdaptationDocument.llmProvider/llmModel. */
  llmProvider?: 'gemini' | 'openai' | 'anthropic';
  llmModel?: string;
}

export interface StoryboardPartDocument {
  partIndex: number;
  generatedAt: Timestamp;
  jobId?: string | null;
  characterIdSummary?: Array<{ characterId: string; description: string }>;
  genre?: string;
  /** Which LLM produced this part's storyboard (#865). Lives here rather than only on
   *  `StoryboardDocument`: the per-part doc is the primary storage, while the
   *  project-level one is a single shared doc that every part's generation merges into —
   *  so generating part 1 on Gemini and part 2 on OpenAI leaves the doc-level label
   *  describing only whichever ran last. Absent on parts generated before this field. */
  llmProvider?: 'gemini' | 'openai' | 'anthropic';
  llmModel?: string;
}

export interface VoicePromptDocument {
  promptKo: string;
  promptEn: string;
}

export interface SceneDocument {
  sceneIndex: number;
  sceneTitle: string;
  partIndex?: number;
  styleId?: string;
  /**
   * Stage-05 provenance (#807): which `AdaptedScene` specified this document. Attached by
   * the storyboard handler by position, then carried through the save path. Mirrors the
   * per-clip `sceneUid` on `ClipDocument`, which is what downstream provenance joins on.
   * Absent on scenes written before this landed.
   */
  sceneUid?: string;
}

/**
 * Generation provenance (#809): what produced one artifact, stamped by the producer.
 *
 * `promptProvenance` records which prompt version a *job* ran; it cannot say which clip is
 * poisoned when a model version rolls mid-batch. These fields are the per-artifact half —
 * written where the asset is produced, not where it is requested, because only the producer
 * knows what answered.
 */
export interface ClipGenerationParams {
  /** Which of the storyboard handler's generation paths produced the clip. */
  mode?: 'template' | 'batched' | 'single' | 'trailer' | string;
  /** Declared version of the prompt template that path rendered. */
  promptVersion?: string;
  /** Which variant of that template rendered. The variant swaps a block *inside* one
   *  template, so `promptVersion` is identical across both arms of the A/B and this is the
   *  only field that separates them. Absent means the path has no variant lever — not the
   *  same as `'default'`. */
  promptVariant?: 'default' | 'reference' | string;
  /** The two-stage derive call (#613), present only when it actually ran — it authors
   *  `imagePromptA-D` / `backgroundIdA-D`, so it has its own blast radius, and its own
   *  prompt version: a bad derive prompt can ship while the derive model stays put. */
  deriveProvider?: string;
  deriveModelVersion?: string;
  derivePromptVersion?: string;
}

/** Glossary IDs left in a storyboard clip's TTS-read text, per field (#938, warn-only). */
export interface StoryboardGlossaryIdLeaks {
  dialogue?: string[];
  dialogueEn?: string[];
  narration?: string[];
  narrationEn?: string[];
}

export interface ClipDocument {
  clipIndex: number;
  partIndex?: number;
  /**
   * Stage-05 provenance (#807): which `AdaptedClip` (and its scene) specified this
   * document. Attached by the storyboard handler by position, then carried through the
   * save path. Document paths stay positional — these ride along as fields, so a
   * stage-05 reorder or delete is detectable instead of silently repointing the path.
   * Absent on clips written before this landed, and on any scene whose adapted/result
   * clip counts diverged.
   */
  clipUid?: string;
  sceneUid?: string;
  // Story content
  story: string;
  attentionDevice?: string;
  attentionAction?: string;
  attentionExpression?: string;
  attentionMood?: string;
  imagePromptA?: string;
  imagePromptB?: string;
  imagePromptC?: string;
  imagePromptD?: string;
  // Prompts
  imagePrompt: string;
  imagePromptEnd?: string;
  videoPrompt: string;
  soraVideoPrompt: string;
  veoVideoPrompt: string;
  videoPromptA?: string;
  videoPromptB?: string;
  videoPromptC?: string;
  videoPromptD?: string;
  pixAiPrompt?: string;
  backgroundPrompt: string;
  backgroundId: string;
  backgroundIdA?: string;
  backgroundIdB?: string;
  backgroundIdC?: string;
  backgroundIdD?: string;
  characterInfo?: string;
  // Dialogue
  dialogue: string;
  dialogueEn: string;
  /** Glossary ID of who speaks `dialogue` (#938). */
  speaker?: string;
  /** Glossary IDs left in the fields TTS reads; absent when clean (#938, warn-only). */
  glossaryIdLeaks?: StoryboardGlossaryIdLeaks;
  // Narration (for clips without dialogue)
  narration?: string;
  narrationEn?: string;
  // Sound
  sfx: string;
  sfxEn: string;
  bgm: string;
  bgmEn: string;
  // Trailer script (optional — only present for trailer storyboards)
  trailerScriptKo?: string;
  trailerScriptEn?: string;
  // Timing
  length: string;
  accumulatedTime: string;
  // Image reference (S3 URL)
  imageRef: string;
  selectedBgId: string | null;
  // Direction analysis (Stage 4c — optional, filled after direction analysis job completes)
  directionAnalysis?: DirectionAnalysis;
  // Korean source text for translate-on-save prompt fields, keyed by field
  // name (#803). English stays canonical; this holds what the director typed.
  promptSourceKo?: Record<string, string>;
  // Direction grammar Layer 1 (#813 3/3) — beat tag from the storyboard model, joined
  // by position to the scene's directionPatternId, plus the rule trace itself. Nullable
  // (not just optional) to match how the write path stores an absent tag.
  patternBeat?: string | null;
  patternBeatIndex?: number | null;
  directionRuleIds?: string[] | null;
  /**
   * Generation provenance (#809): which provider, model version and parameters produced
   * this clip. Stamped by the storyboard handler onto the result before it is written, so
   * a model version that rolled mid-batch is findable by query rather than by eye. Absent
   * on clips written before this landed, and on any writer that is not the producer.
   */
  provider?: string;
  providerModelVersion?: string;
  generationParams?: ClipGenerationParams;
}

// ============================================
// ImageGen (Stage 7 - was Stage 6)
// ============================================

export type ImageGenAspectRatio = '1:1' | '16:9' | '9:16';
export type ImageGenFrameStatus = 'pending' | 'generating' | 'completed' | 'failed' | 'retrying';

export interface ImageGenDocument {
  stylePrompt: string;
  aspectRatio: ImageGenAspectRatio;
  generatedAt: Timestamp;
  frameSource?: 'storyboard' | 'csv'; // Where frames originated from
  localAssets?: Array<{
    id: string;
    name: string;
    imageUrl: string; // S3 URL instead of base64
    category: 'character' | 'background';
    isRemoved?: boolean;
  }>;
  charNameOverrides?: Record<string, string>;
  styleId?: string; // Directing style preset id (e.g. "wkw-itmfl")
  // Korean source text for the translate-on-save style prompt field (#803).
  // `stylePrompt` stays canonical (English).
  stylePromptSourceKo?: string;
}

/**
 * #967: one reference image as the backend actually received it for a frame's latest image job.
 * Snapshotted onto the frame doc on completion so the card still shows it after job-doc cleanup.
 * `role` is absent on jobs from before roles; `loaded` is absent until the backend's fetch stage ran.
 */
export interface FrameReferenceSnapshot {
  url: string;
  label: string;
  role?: string;
  loaded?: boolean;
}

export interface ImageGenFrameDocument {
  id: string;
  sceneIndex: number;
  clipIndex: number;
  partIndex?: number;
  frameLabel: string;
  frameNumber: string;
  shotGroup: number;
  prompt: string;
  /**
   * #804: the director's own Korean for `prompt`, when they edited this frame
   * in Korean. `prompt` stays the canonical English that reaches the provider;
   * this is kept only so reopening the editor shows what they actually wrote
   * instead of a fresh machine round-trip.
   */
  promptSourceKo?: string | null;
  /** #597: narration/story text carried from the storyboard clip, shown in the card's 스토리 box */
  story?: string;
  backgroundId: string;
  refFrame: string;
  attentionLabel?: string;
  imageRef: string; // S3 URL
  imageUpdatedAt?: number; // Timestamp for cache busting
  status: ImageGenFrameStatus;
  remixPrompt: string;
  remixImageRef: string | null;
  editedImageRef: string | null;
  inpaintImageRef?: string | null;
  // NSFW variant fields
  promptVariant?: 'A' | 'B' | 'C';
  clipNumber?: number;
  isFinalized?: boolean;
  /** Stable identity of the storyboard clip this frame was generated from (survives part/index moves). */
  clipUid?: string;
  sceneUid?: string;
  /** What the frame is for in Stage 8: single / start / end (webnovel generator) or a directing variant. */
  frameRole?: 'single' | 'start' | 'end' | 'variant';
  /** Directing variant letter when frameRole is 'variant'. */
  variant?: 'A' | 'B' | 'C' | 'D';
  /** #967: references of the latest completed image job. Missing = a frame from before this was recorded. */
  references?: FrameReferenceSnapshot[];
}

export interface SaveImageGenFrameInput {
  sceneIndex: number;
  clipIndex: number;
  partIndex?: number;
  frameLabel: string;
  frameNumber: string;
  shotGroup: number;
  prompt: string;
  /** #804 — see `ImageGenFrameDocument.promptSourceKo`. */
  promptSourceKo?: string | null;
  story?: string;
  backgroundId: string;
  refFrame: string;
  attentionLabel?: string;
  imageRef?: string;
  imageUpdatedAt?: number; // Timestamp for cache busting
  status?: ImageGenFrameStatus;
  remixPrompt?: string;
  remixImageRef?: string | null;
  editedImageRef?: string | null;
  inpaintImageRef?: string | null;
  // NSFW variant fields
  promptVariant?: 'A' | 'B' | 'C';
  clipNumber?: number;
  isFinalized?: boolean;
  /** Stable identity of the storyboard clip this frame was generated from (survives part/index moves). */
  clipUid?: string;
  sceneUid?: string;
  /** What the frame is for in Stage 8: single / start / end (webnovel generator) or a directing variant. */
  frameRole?: 'single' | 'start' | 'end' | 'variant';
  /** Directing variant letter when frameRole is 'variant'. */
  variant?: 'A' | 'B' | 'C' | 'D';
  /** #967: omit to leave the stored snapshot alone (merge write). */
  references?: FrameReferenceSnapshot[];
}

export interface UpdateImageGenFrameInput {
  prompt?: string;
  /** #804 — see `ImageGenFrameDocument.promptSourceKo`. */
  promptSourceKo?: string | null;
  story?: string;
  backgroundId?: string;
  refFrame?: string;
  imageRef?: string;
  imageUpdatedAt?: number; // Timestamp for cache busting
  status?: ImageGenFrameStatus;
  remixPrompt?: string;
  remixImageRef?: string | null;
  editedImageRef?: string | null;
  inpaintImageRef?: string | null;
  isFinalized?: boolean;
}

// ============================================
// Video (Stage 8 - was Stage 7)
// ============================================

export type AspectRatio = '16:9' | '9:16';
export type VideoStatus = 'pending' | 'generating' | 'completed' | 'failed' | 'retrying';

export interface VideoDocument {
  aspectRatio: AspectRatio;
  providerId?: string; // Video provider used (e.g., 'sora')
  createdAt: Timestamp;
}

export interface VideoClipDocument {
  clipIndex: number;
  sceneIndex: number;
  partIndex?: number; // Part segment within the episode; absent = part 0
  sceneTitle: string;
  videoPrompt: string;
  length: string;
  videoRef: string | null; // S3 URL
  jobId: string | null;
  s3FileName: string | null;
  status: VideoStatus;
  error?: string;
  providerId?: string; // Video provider used for this clip
  audioS3FileName?: string | null; // TTS audio file for this clip
  muxedVideoS3FileName?: string | null; // Muxed video+audio file for this clip
}

// ============================================
// Helper types for service functions
// ============================================

export interface SaveChapterInput {
  content: string;
  filename: string;
  uploadType: UploadType;
}

export interface SaveStorySplitsInput {
  guidelines: string;
  parts: PartWithAnalysisDocument[];
  jobId?: string;
}

export interface SaveCharacterSheetSettingsInput {
  styleKeyword: string;
  characterBasePrompt: string;
  genre?: string;
  styleSlots?: StyleSlotDocument[];
  activeStyleIndex?: number | null;
}

export interface SaveCharacterInput {
  name: string;

  // Role & Identity
  role?: string;
  isProtagonist?: boolean;
  age?: string;
  gender?: string;
  traits?: string;

  // Description fields
  appearance: string;
  clothing: string;
  personality: string;
  backgroundStory: string;

  // Profile image
  profileImageRef?: string;
  profileImagePrompt?: string;

  // Master sheet image
  masterSheetImageRef?: string;
  masterSheetImagePrompt?: string;

  // Legacy fields
  imageRef?: string;
  imagePrompt?: string;

  // Reference stack (URLs only) + picked mannequin template paths
  referenceImageRefs?: string[];
  templateImages?: string[];

  // Series linking (#551)
  masterCharacterId?: string;
  identitySheetSource?: 'series' | 'local';

  // ElevenLabs voice ID — see CharacterDocument.voiceId.
  voiceId?: string;
}

export interface UpdateCharacterInput {
  name?: string;

  // Role & Identity
  role?: string;
  isProtagonist?: boolean;
  age?: string;
  gender?: string;
  traits?: string;

  // Description fields
  appearance?: string;
  clothing?: string;
  personality?: string;
  backgroundStory?: string;

  // Profile image
  profileImageRef?: string;
  profileImagePrompt?: string;

  // Master sheet image
  masterSheetImageRef?: string;
  masterSheetImagePrompt?: string;

  // Legacy fields
  imageRef?: string;
  imagePrompt?: string;

  // Guided-flow: canonical IDs from IDConverter glossary variants
  canonicalIds?: string[];

  // Reference stack (URLs only) + picked mannequin template paths
  referenceImageRefs?: string[];
  templateImages?: string[];

  // Series linking (#551)
  masterCharacterId?: string;
  identitySheetSource?: 'series' | 'local';

  // ElevenLabs voice ID — see CharacterDocument.voiceId.
  voiceId?: string;
}

export interface SaveModeInput {
  id?: string; // Optional: use this ID instead of auto-generating
  characterId: string;
  name: string;
  description: string;
  prompt: string;
  imageRef?: string;
}

export interface UpdateModeInput {
  name?: string;
  description?: string;
  prompt?: string;
  imageRef?: string;
}

export interface SaveBgSheetSettingsInput {
  styleKeyword: string;
  backgroundBasePrompt: string;
}

export interface SaveBackgroundInput {
  name: string;
  description: string;
  angles?: BackgroundAngleImage[];
  referenceImageRef?: string;
  referenceAnalysis?: BackgroundReferenceAnalysis;
  plannedPrompts?: string[];
  partIndex?: number;
  matchedLocationId?: string;
  locationNumber?: string;
  glossaryVersion?: number;
}

export interface UpdateBackgroundInput {
  comicPanels?: ComicPick[];
  name?: string;
  /** The script IDs of the places this one opens onto, as the producer left them (absent: read from the script IDs). */
  connectedTo?: string[];
  description?: string;
  /** #1097: see `UpdatePropInput.descriptionEn`. */
  descriptionEn?: string;
  descriptionEnBasis?: string;
  referenceImageRef?: string;
  referenceAnalysis?: BackgroundReferenceAnalysis;
  plannedPrompts?: string[];
  pushedToAssets?: boolean;
  pushedAngles?: string[];
  matchedLocationId?: string;
  locationNumber?: string;
  glossaryVersion?: number;
  descriptionSourceKo?: string | null;
}

export interface SaveSceneInput {
  sceneTitle: string;
  styleId?: string | null;
  /**
   * Stage-05 provenance (#807). Both scene writers are `setDoc` *without* merge, so every
   * caller must pass it or the write clears an id the storyboard handler already stamped.
   */
  sceneUid?: string;
}

export interface SaveClipInput {
  partIndex?: number;
  /**
   * Stage-05 provenance (#807): which `AdaptedClip` (and its scene) specified this
   * document. Attached by the storyboard handler by position, then carried through the
   * save path. Document paths stay positional — these ride along as fields, so a
   * stage-05 reorder or delete is detectable instead of silently repointing the path.
   * Absent on clips written before this landed, and on any scene whose adapted/result
   * clip counts diverged.
   */
  clipUid?: string;
  sceneUid?: string;
  story: string;
  attentionDevice?: string;
  attentionAction?: string;
  attentionExpression?: string;
  attentionMood?: string;
  imagePromptA?: string;
  imagePromptB?: string;
  imagePromptC?: string;
  imagePromptD?: string;
  imagePrompt: string;
  imagePromptEnd?: string;
  videoPrompt: string;
  soraVideoPrompt: string;
  veoVideoPrompt: string;
  videoPromptA?: string;
  videoPromptB?: string;
  videoPromptC?: string;
  videoPromptD?: string;
  pixAiPrompt?: string;
  backgroundPrompt: string;
  backgroundId: string;
  backgroundIdA?: string;
  backgroundIdB?: string;
  backgroundIdC?: string;
  backgroundIdD?: string;
  characterInfo?: string;
  dialogue: string;
  dialogueEn: string;
  /** #938: written only when present — both clip writers are setDoc without merge. */
  speaker?: string;
  glossaryIdLeaks?: StoryboardGlossaryIdLeaks;
  narration?: string;
  narrationEn?: string;
  sfx: string;
  sfxEn: string;
  bgm: string;
  bgmEn: string;
  length: string;
  accumulatedTime: string;
  trailerScriptKo?: string;
  trailerScriptEn?: string;
  imageRef?: string;
  selectedBgId?: string | null;
  directionAnalysis?: DirectionAnalysis;
  promptSourceKo?: Record<string, string>;
  patternBeat?: string | null;
  patternBeatIndex?: number | null;
  directionRuleIds?: string[] | null;
  /**
   * Generation provenance (#809): which provider, model version and parameters produced
   * this clip. Stamped by the storyboard handler onto the result before it is written, so
   * a model version that rolled mid-batch is findable by query rather than by eye. Absent
   * on clips written before this landed, and on any writer that is not the producer.
   */
  provider?: string;
  providerModelVersion?: string;
  generationParams?: ClipGenerationParams;
}

export interface UpdateClipInput {
  partIndex?: number;
  story?: string;
  attentionDevice?: string;
  attentionAction?: string;
  attentionExpression?: string;
  attentionMood?: string;
  imagePromptA?: string;
  imagePromptB?: string;
  imagePromptC?: string;
  imagePromptD?: string;
  imagePrompt?: string;
  imagePromptEnd?: string;
  videoPrompt?: string;
  soraVideoPrompt?: string;
  veoVideoPrompt?: string;
  videoPromptA?: string;
  videoPromptB?: string;
  videoPromptC?: string;
  videoPromptD?: string;
  pixAiPrompt?: string;
  backgroundPrompt?: string;
  backgroundId?: string;
  backgroundIdA?: string;
  backgroundIdB?: string;
  backgroundIdC?: string;
  backgroundIdD?: string;
  characterInfo?: string;
  dialogue?: string;
  dialogueEn?: string;
  narration?: string;
  narrationEn?: string;
  sfx?: string;
  sfxEn?: string;
  bgm?: string;
  bgmEn?: string;
  length?: string;
  accumulatedTime?: string;
  trailerScriptKo?: string;
  trailerScriptEn?: string;
  imageRef?: string;
  selectedBgId?: string | null;
  directionAnalysis?: DirectionAnalysis;
  promptSourceKo?: Record<string, string>;
}

export interface SaveVideoClipInput {
  clipIndex: number;
  sceneIndex: number;
  sceneTitle: string;
  videoPrompt: string;
  length: string;
  partIndex?: number;
}

export interface UpdateVideoClipInput {
  sceneIndex?: number;
  clipIndex?: number;
  partIndex?: number;
  videoRef?: string | null;
  jobId?: string | null;
  s3FileName?: string | null;
  status?: VideoStatus;
  error?: string | null;
  providerId?: string;
}

// ============================================
// Mithril User Authentication
// ============================================

export type MithrilUserRole = 'admin' | 'user';

export type MithrilApprovalStatus = 'pending' | 'approved' | 'rejected';

export interface MithrilUserPreferences {
  uiMode?: UiMode;
}

export interface MithrilUser {
  id: string;
  email: string;
  passwordHash: string;
  role: MithrilUserRole;
  displayName: string;
  createdAt: Timestamp;
  createdBy: string;
  lastLoginAt: Timestamp | null;
  isActive: boolean;
  approvalStatus: MithrilApprovalStatus;
  preferences?: MithrilUserPreferences;
}

export interface MithrilSession {
  id: string;
  userId: string;
  email: string;
  role: MithrilUserRole;
  displayName: string;
  expiresAt: Timestamp;
  createdAt: Timestamp;
}

export interface MithrilUserPublic {
  id: string;
  email: string;
  role: MithrilUserRole;
  displayName: string;
  preferences?: MithrilUserPreferences;
}

export interface MithrilUserAdmin extends MithrilUserPublic {
  isActive: boolean;
  approvalStatus: MithrilApprovalStatus;
  createdAt: string | null;
  lastLoginAt: string | null;
}

export interface CreateMithrilUserInput {
  email: string;
  password: string;
  role: MithrilUserRole;
  displayName: string;
  createdBy: string;
}

// ============================================
// Image-to-Video: Image Splitter (I2V Stage 1)
// ============================================

export type MangaPanelStatus = 'pending' | 'processing' | 'completed' | 'error';
export type ReadingDirection = 'rtl' | 'ltr';

export interface MangaPanelDocument {
  id: string;
  panelIndex: number;
  box_2d: number[]; // [ymin, xmin, ymax, xmax] in 0-1000 scale
  label: string;
  imageRef?: string; // S3 URL for cropped panel image
  storyboard?: { text: string; cameraComposition?: CameraComposition }; // Auto-generated script/transcription
  characterIds?: string[]; // Roster IDs of characters appearing in this panel
}

export interface MangaPageDocument {
  id: string;
  pageIndex: number;
  fileName: string;
  imageRef: string; // S3 URL for full page image
  readingDirection: ReadingDirection;
  status: MangaPanelStatus;
  panelCount: number;
  createdAt: Timestamp;
  originalPageId?: string; // Original page ID from local state (for matching with job queue)
  width?: number; // Image width in pixels
  height?: number; // Image height in pixels
}

export interface ImageSplitterDocument {
  readingDirection: ReadingDirection;
  totalPages: number;
  totalPanels: number;
  generatedAt: Timestamp;
}

export interface SaveMangaPageInput {
  fileName: string;
  imageRef: string;
  readingDirection: ReadingDirection;
  status?: MangaPanelStatus;
  originalPageId?: string; // Original page ID from local state (for matching with job queue)
  width?: number; // Image width in pixels
  height?: number; // Image height in pixels
}

export interface SaveMangaPanelInput {
  box_2d: number[];
  label: string;
  imageRef?: string;
  storyboard?: { text: string; cameraComposition?: CameraComposition }; // Auto-generated script/transcription
  characterIds?: string[]; // Roster IDs of characters appearing in this panel
}

// ============================================
// Image-to-Video: Script Writer (I2V Stage 2)
// ============================================

export interface I2VScriptDocument {
  targetDuration: string;
  sourceText?: string;
  storyCondition: string;
  imageCondition: string;
  videoCondition: string;
  soundCondition: string;
  customInstruction?: string;
  backgroundInstruction?: string;
  negativeInstruction?: string;
  videoInstruction?: string;
  generatedAt: Timestamp;
}

export interface I2VSceneDocument {
  sceneIndex: number;
  sceneTitle: string;
  /** Continuous action-line prose emitted by the Pass A action-script pass (#647). */
  actionScript?: string;
}

export interface I2VClipDocument {
  clipIndex: number;
  referenceImageIndex: number; // Reference to source panel
  referenceImageUrl?: string; // S3 URL if user uploaded a custom reference image
  refFileName?: string;
  pixAiPrompt?: string;
  facePresent?: boolean;
  // Story content
  story: string;
  storyDetailKo?: string;
  storyGroupLabel?: string;
  storyGroupSize?: number;
  /** Per-clip causal narrative emitted by the Pass A action-script pass (#647). */
  clipNarrative?: string;
  // Prompts
  imagePrompt: string;
  imagePromptEnd?: string; // Optional end frame prompt for split frames
  videoPrompt: string;
  videoApi?: string;
  soraVideoPrompt: string;
  backgroundPrompt: string;
  backgroundId: string;
  // Dialogue
  dialogue: string;
  dialogueEn: string;
  // Sound
  sfx: string;
  sfxEn: string;
  bgm: string;
  bgmEn: string;
  // Timing
  length: string;
  accumulatedTime: string;
  // Structured per-panel camera composition (#483)
  cameraComposition?: CameraComposition;
}

export interface I2VVoicePromptDocument {
  promptKo: string;
  promptEn: string;
}

export interface SaveI2VScriptInput {
  targetDuration: string;
  sourceText?: string;
  storyCondition: string;
  imageCondition: string;
  videoCondition: string;
  soundCondition: string;
  customInstruction?: string;
  backgroundInstruction?: string;
  negativeInstruction?: string;
  videoInstruction?: string;
}

export interface SaveI2VSceneInput {
  sceneTitle: string;
  /** Continuous action-line prose emitted by the Pass A action-script pass (#647). */
  actionScript?: string;
}

export interface SaveI2VClipInput {
  referenceImageIndex: number;
  referenceImageUrl?: string; // S3 URL if user uploaded a custom reference image
  refFileName?: string;
  pixAiPrompt?: string;
  facePresent?: boolean;
  story: string;
  storyDetailKo?: string;
  storyGroupLabel?: string;
  storyGroupSize?: number;
  /** Per-clip causal narrative emitted by the Pass A action-script pass (#647). */
  clipNarrative?: string;
  imagePrompt: string;
  imagePromptEnd?: string; // Optional end frame prompt for split frames
  videoPrompt: string;
  videoApi?: string;
  soraVideoPrompt: string;
  backgroundPrompt: string;
  backgroundId: string;
  dialogue: string;
  dialogueEn: string;
  sfx: string;
  sfxEn: string;
  bgm: string;
  bgmEn: string;
  length: string;
  accumulatedTime: string;
  // Structured per-panel camera composition (#483)
  cameraComposition?: CameraComposition;
}

// ============================================
// ID Converter (Stage 1 - replaces Upload)
// ============================================

export type IdConverterEntityType = 'CHARACTER' | 'ITEM' | 'LOCATION';
export type IdConverterEntityRole = 'main' | 'supporting' | 'extra';
export type IdConverterStep = 'upload' | 'analysis' | 'processing' | 'completed';
export type IdConverterChunkStatus = 'pending' | 'processing' | 'completed' | 'error';

export type AgeCategory =
  | 'young_child'   // 0–6
  | 'pre_teen'      // 7–11
  | 'teenager'      // 12–17
  | 'young_adult'   // 18–29
  | 'middle_aged'   // 30–55
  | 'elderly';      // 56+

export interface IdConverterVariant {
  id: string;           // e.g., "ELISA_BEFORE_30"
  description: string;  // Korean description
  tags: string[];
  ageCategory?: AgeCategory;
  /** #968: from source cues (그녀/그, titles, kinship); absent on pre-#968 glossaries. */
  gender?: 'female' | 'male' | 'unknown';
  /** #968: verbatim source quote (≤ 40 chars) behind `gender`; empty when unknown. */
  genderEvidence?: string;
}

export interface IdConverterEntity {
  name: string;
  type: IdConverterEntityType;
  role?: IdConverterEntityRole; // only relevant for CHARACTER entities
  variants: IdConverterVariant[];
}

export interface IdConverterChunk {
  originalIndex: number;
  originalText: string;
  translatedText: string;
  status: IdConverterChunkStatus;
}

/**
 * LOCATION-only variant-id churn between two glossary versions (#771 B2-b).
 * `renamed` pairs an old id with the new id that replaced it; ids that could
 * not be paired stay in `added` / `removed`.
 */
export interface LocationGlossaryDiff {
  added: string[];
  removed: string[];
  renamed: { from: string; to: string }[];
}

/** One Single Chapter file (#1035). Stored in row order; empty rows are UI-only and never stored. */
export interface ChapterFile {
  id: string;        // nanoid per upload; names the S3 object and the backend chapter_sources id
  fileName: string;
  key: string;       // S3 key of the chapter text (id-converter/chapters/<id>.txt)
  url: string;
  charCount: number;
}

/** A chapter's tagged output written by the batch job (#1035). */
export interface ConvertedChapter {
  id: string;
  key: string;
  url: string;
}

export interface IdConverterDocument {
  fileName: string;
  originalFullText?: string;  // Deprecated: now stored in S3 (for backward compat)
  textFileUrl?: string;       // S3 URL for source text
  fileUri?: string;           // Gemini File API URI
  glossary: IdConverterEntity[];
  chunks: IdConverterChunk[]; // Legacy inline chunks; absent/empty once convertedTextUrl is set (#895)
  convertedTextUrl?: string | null; // S3 URL of the joined converted text (#895)
  convertedTextKey?: string | null; // S3 key of the joined converted text (#895)
  currentStep: IdConverterStep;
  uploadType?: UploadType;    // Upload type (novel or chapter) - optional for backward compat
  generatedAt: Timestamp;
  glossaryJobId?: string;     // Active/last glossary job ID
  batchJobId?: string;        // Active/last batch job ID
  // How many times a dead batch job has been auto-resubmitted on load. Caps the
  // silent recovery so a chunk that always fails stops burning credits.
  batchRetryCount?: number;
  // Monotonic counter bumped on every glossary write (#771 B2-b). Downstream
  // artifacts stamp the version they were generated against so a later glossary
  // change can be detected.
  glossaryVersion?: number;
  glossaryUpdatedAt?: Timestamp;
  glossaryPrevious?: IdConverterEntity[]; // one level of history, not a full log
  glossaryDiff?: LocationGlossaryDiff;
  /** SHA-256 of the applied story text (Story setup "applied source"). Absent on older docs. */
  sourceRevision?: string;
  /** The revision this story replaced, or null for the first story. */
  previousSourceRevision?: string | null;
  sourceAppliedAt?: Timestamp;
  // Single Chapter (#1035). All optional: old projects have none and load as one row from fileName/textFileUrl.
  chapters?: ChapterFile[];               // the PD's ordered files
  analyzedChapterIds?: string[];          // order 작품분석 last ran with; staleness is measured against it
  analyzedUploadType?: UploadType;        // mode of the last analysis; a mismatch with the current mode is stale
  convertedChapters?: ConvertedChapter[]; // written by the batch job, in chapter order
}

export interface SaveIdConverterInput {
  fileName: string;
  textFileUrl?: string;        // S3 URL for source text
  fileUri?: string;
  glossary?: IdConverterEntity[];
  chunks?: IdConverterChunk[];
  currentStep?: IdConverterStep;
  uploadType?: UploadType;     // Upload type (novel or chapter)
  glossaryJobId?: string;
  batchJobId?: string;
  sourceRevision?: string;
  previousSourceRevision?: string | null;
  /** Carried over from the replaced doc so the glossary version counter keeps rising (#771). */
  glossaryVersion?: number;
  /** #1035 D12: the replaced doc's Single Chapter files, written with the doc so they are never dropped (#1063). */
  chapters?: ChapterFile[];
  /** Audit N6: the prepared text of a story loaded from a project file (S3), as the worker records it (#895). */
  convertedTextUrl?: string | null;
  convertedTextKey?: string | null;
}

export interface UpdateIdConverterInput {
  fileName?: string;
  textFileUrl?: string;         // S3 URL for source text
  fileUri?: string;
  glossary?: IdConverterEntity[];
  chunks?: IdConverterChunk[];
  convertedTextUrl?: string | null;
  convertedTextKey?: string | null;
  currentStep?: IdConverterStep;
  uploadType?: UploadType;      // Upload type (novel or chapter)
  glossaryJobId?: string;
  batchJobId?: string;
  batchRetryCount?: number;
  glossaryVersion?: number;
  glossaryUpdatedAt?: Timestamp;
  glossaryPrevious?: IdConverterEntity[];
  glossaryDiff?: LocationGlossaryDiff;
  chapters?: ChapterFile[];
  analyzedChapterIds?: string[];
  analyzedUploadType?: UploadType;
  convertedChapters?: ConvertedChapter[] | null; // null clears it when a new conversion starts
  /** Story setup revision (as `saveIdConverter` writes it); also stamps `sourceAppliedAt`. Single Chapter 작품분석. */
  sourceRevision?: string;
  previousSourceRevision?: string | null;
}

// ============================================
// I2V Storyboard Editor (Stage 4)
// ============================================

export type I2VStoryboardAspectRatio = '16:9' | '9:16' | '1:1';

export interface I2VStoryboardDocument {
  targetDuration: string;
  aspectRatio: I2VStoryboardAspectRatio;
  generatedAt: Timestamp;
}

export interface I2VStoryboardSceneDocument {
  sceneIndex: number;
  sceneTitle: string;
}

export interface I2VStoryboardClipDocument {
  clipIndex: number;
  // Story content
  story: string;
  // Prompts
  imagePrompt: string;
  imagePromptEnd?: string;
  videoPrompt: string;
  soraVideoPrompt: string;
  veoVideoPrompt?: string;
  backgroundPrompt: string;
  backgroundId: string;
  // Dialogue
  dialogue: string;
  dialogueEn: string;
  // Sound
  sfx: string;
  sfxEn: string;
  bgm: string;
  bgmEn: string;
  // Timing
  length: string;
  accumulatedTime: string;
  // Reference
  referenceImageIndex?: number;
  referenceImageUrl?: string; // S3 URL for reference image
  // Generated images (S3 URLs)
  generatedImageUrl?: string;
  generatedImageEndUrl?: string;
  // Structured per-panel camera composition (#483)
  cameraComposition?: CameraComposition;
}

export interface I2VStoryboardAssetDocument {
  id: string;
  tags: string;
  imageUrl: string; // S3 URL
  type: 'character' | 'background';
}

export interface SaveI2VStoryboardInput {
  targetDuration: string;
  aspectRatio: I2VStoryboardAspectRatio;
}

export interface SaveI2VStoryboardSceneInput {
  sceneTitle: string;
}

export interface SaveI2VStoryboardClipInput {
  story: string;
  imagePrompt: string;
  imagePromptEnd?: string;
  videoPrompt: string;
  soraVideoPrompt: string;
  backgroundPrompt: string;
  backgroundId: string;
  dialogue: string;
  dialogueEn: string;
  sfx: string;
  sfxEn: string;
  bgm: string;
  bgmEn: string;
  length: string;
  accumulatedTime: string;
  referenceImageIndex?: number;
  referenceImageUrl?: string; // S3 URL
  generatedImageUrl?: string; // S3 URL
  generatedImageEndUrl?: string; // S3 URL
  // Structured per-panel camera composition (#483)
  cameraComposition?: CameraComposition;
}

export interface SaveI2VStoryboardAssetInput {
  id: string;
  tags: string;
  imageUrl: string; // S3 URL
  type: 'character' | 'background';
}

// ============================================
// Audio / Voice Config (#256)
// ============================================

export interface CharacterVoiceAssignment {
  characterId: string;
  characterName: string;
  voiceId: string; // ElevenLabs voice ID
}

/**
 * Which dialogue column to synthesize. ClipDocument stores the authored Korean
 * in `dialogue` and its translation in `dialogueEn` (same pattern as sfx/sfxEn).
 */
export type DialogueLanguage = 'en' | 'ko';

export interface ProjectVoiceConfig {
  voiceAssignments: CharacterVoiceAssignment[];
  narratorVoiceId: string;
  ttsProvider: 'elevenlabs';
  /**
   * Project-level language choice, set from the ExportStep/AudioExportPanel
   * picker. Persisted so the manual ZIP export and the #801 auto-embed speak
   * the same language for the same clip instead of each guessing. Absent on
   * projects saved before this existed — treat as 'en', the old hardcoded value.
   */
  dialogueLanguage?: DialogueLanguage;
  updatedAt: Timestamp;
}

export interface SfxEntry {
  id: string;
  label: string;
  tags: string[];
  s3Key: string;
  durationSeconds: number;
}

export interface EvalScoreSchemaDoc {
  check: 'schema_validation';
  passed: boolean;
  error_count: number;
  errors: string[];
  evaluated_at: string;
  job_type: string;
}

export interface EvalScoreJudgeDoc {
  check: 'llm_judge';
  winner: 'rag_on' | 'control' | 'tie' | null;
  win_rate: number | null;
  evidence: Array<{ order: number; labels: string; evidence: string }>;
  position_flip: boolean;
  judge_model: string;
  calibrated: boolean;
  skipped: boolean;
  skip_reason: string | null;
  evaluated_at: string;
  job_type: string;
}

export type EvalScoreDoc = EvalScoreSchemaDoc | EvalScoreJudgeDoc;

// ============================================
// QA Loop Human Review (#682)
// ============================================

/**
 * A sampled Path B judge verdict (#672-677), written by the backend to
 * job_queue/{job_id}/eval_scores/judge_{gate}. Matches
 * `app/workers/handlers/judge_qa.py`'s `verdict_doc` shape exactly.
 */
export interface JudgeVerdictDoc {
  gate: QaGateId | string;
  sampled: boolean;
  verdict: 'pass' | 'fail' | 'needs_human_review' | 'not_applicable' | 'error' | null;
  reason: string | null;
  model: string | null;
  details: Record<string, unknown> | null;
  evaluated_at: string;
}

export type HumanReviewDecision = 'released' | 'regenerate_requested' | 'acknowledged';

/**
 * A human reviewer's decision, written to job_queue/{job_id}/human_review/{gate}
 * by `POST /api/v1/qa-review/submit`. Matches `HumanReviewSubmitRequest`/
 * the `review_doc` shape in `app/api/routes/qa_review.py`.
 */
export interface HumanReviewDoc {
  gate: string;
  decision: HumanReviewDecision;
  reviewer_user_id: string;
  reviewer_note: string | null;
  reviewed_at: string;
  // Regeneration bookkeeping (#696), merged onto this doc by
  // `POST /api/v1/qa-review/regenerate`. Absent until a regen has been
  // requested at least once for this (job, gate).
  regeneration_job_id?: string;
  regeneration_attempt_count?: number;
  regeneration_requested_at?: string;
  regeneration_requested_by?: string;
  // Promote bookkeeping (#696, gate4 only), merged by
  // `POST /api/v1/qa-review/regenerate/promote`.
  promoted_job_id?: string;
  promoted_at?: string;
  promoted_by?: string;
}

/** Response of `POST /api/v1/qa-review/regenerate/preview` (#696). Read-only. */
export interface RegeneratePreviewResult {
  job_id: string;
  gate: string;
  eligible: boolean;
  reason: string | null;
  estimated_cost_usd: number;
  cost_is_estimate: boolean;
  attempt_number: number;
  max_attempts: number;
}

/** Response of `POST /api/v1/qa-review/regenerate` (#696). */
export interface RegenerateResult {
  job_id: string;
  gate: string;
  regeneration_job_id: string;
  regeneration_job_type: string;
  attempt_number: number;
  requested_at: string;
}

/** Response of `POST /api/v1/qa-review/regenerate/promote` (#696, gate4 only). */
export interface PromoteRegenerationResult {
  job_id: string;
  gate: string;
  regeneration_job_id: string;
  part_index: number;
  promoted_at: string;
}

export type QaGateId =
  | 'gate3_character_labeling_role'
  | 'gate4_story_adaptation_break'
  | 'gate7_prop_style_identity'
  | 'gate10_webnovel_trailer_camera'
  // GPU eval lane (#877). The gate id is the evaluator name — `gpu_eval_generation.py`
  // writes `gate: evaluator_name` to eval_scores/judge_{evaluator}.
  | 'intent'
  | 'identity';

/** The GPU `intent` evaluator's `details` shape — see `intent_verdict.py::to_dict()`. */
export interface IntentJudgeDetails extends Record<string, unknown> {
  scored_fields: number;
  // `expected_closing` is set for a two-stage clip (#893): the answer was scored against
  // the span `expected` → `expected_closing`, not the opening framing alone.
  disagreements: Array<{
    field: string;
    expected: string | number | null;
    expected_closing?: string | null;
    predicted: string | number | null;
    raw: string;
  }>;
  near_misses: Array<{
    field: string;
    expected: string | number | null;
    expected_closing?: string | null;
    predicted: string | number | null;
  }>;
  unparseable: Array<{ field: string; raw: string }>;
  unlabelled_fields: string[];
}

/** Gate 4's `details` shape — see `story_adaptation_judge.py::combine()`. */
export interface Gate4JudgeDetails extends Record<string, unknown> {
  model_a: {
    model: string | null;
    verdict: string | null;
    reason: string | null;
    answers: Array<{
      question: string;
      verdict: 'pass' | 'fail';
      scene_indexes: number[];
      reason: string;
    }>;
    usage: Record<string, unknown>;
  };
  model_b: {
    model: string | null;
    verdict: string | null;
    reason: string | null;
    answers: Array<{
      question: string;
      verdict: 'pass' | 'fail';
      scene_indexes: number[];
      reason: string;
    }>;
    usage: Record<string, unknown>;
  };
  total_tokens: number;
  disagreement_questions?: string[];
}

/** Gate 10's `details` shape — see `webnovel_trailer_judge.py::_judge_fn()`. */
export interface Gate10JudgeDetails extends Record<string, unknown> {
  instructed_technique: string | null;
  camera_checked: boolean;
  actual_duration: number;
  requested_duration: number | null | undefined;
}

/** Gate 7's `details` shape — see `prop_design_judge.py::_judge_fn()`. */
export interface Gate7JudgeDetails extends Record<string, unknown> {
  prop_category: string | null | undefined;
  style_score: number | null | undefined;
  style_pass: boolean | null | undefined;
  style_drift: string | null | undefined;
  style_retry_count: number | null | undefined;
  style_attempt: number | null | undefined;
  style_retry_fired: boolean;
  style_attempts: unknown;
  identity_score: number | null;
  identity_threshold: number;
  identity_breakdown: unknown;
}

/** Per-rule aggregate from `GET /api/v1/monitoring/qa-report` (`app/core/qa_rollup.py`). */
export interface QaReportRuleRollup {
  job_type: string;
  item: string;
  label: string;
  pass: number;
  warn: number;
  fail: number;
  not_applicable: number;
  total: number;
  fail_rate: number;
}

export interface QaReportRollup {
  window: { start: string; end: string };
  jobs_scanned: number;
  jobs_with_report: number;
  repaired_total: number;
  rules: QaReportRuleRollup[];
}

/**
 * Per (job_type, gate) aggregate from `GET /api/v1/monitoring/judge-report`
 * (`app/core/judge_rollup.py`). `false_positive_rate` and `review_coverage`
 * are `null` (not `0.0`) when nothing has been reviewed / flagged yet — a
 * zero rate would otherwise read as "the judge is never wrong" (#695).
 */
export interface JudgeReportGateRollup {
  job_type: string;
  gate: string;
  pass: number;
  fail: number;
  needs_human_review: number;
  not_applicable: number;
  error: number;
  skipped: number;
  unknown: number;
  sample_size: number;
  fire_rate: number;
  reviewed: number;
  released: number;
  acknowledged: number;
  regenerate_requested: number;
  false_positive_rate: number | null;
  review_coverage: number | null;
}

export interface JudgeReportRollup {
  window: { start: string; end: string };
  verdicts_scanned: number;
  gates: JudgeReportGateRollup[];
}

// ============================================
// RC3 test lane (#979 / #980)
// ============================================

export type Rc3RunStatus = 'running' | 'blocked' | 'failed' | 'ready';

/** An issue from an RC3 reply (`issues[]` in story/adaptation schemas). */
export interface Rc3Issue {
  code: string;
  path: string;
  message: string;
  repair_owner: string;
}

export interface Rc3Call {
  stage: 'rc3_story_understanding' | 'rc3_adaptation_script';
  /** Request + reply JSON in S3; read through the S3 proxy. */
  s3Key: string;
  promptVersion: string;
  usage: { inputTokens: number; outputTokens: number; totalTokens: number } | null;
  latencyMs: number;
  status: 'ok' | 'failed';
}

export interface Rc3Views {
  story: string;
  screenplay: string;
  /** Digest of the script the views were rendered from. */
  scriptDigest: string;
}

/** What started a doc by itself: the approval that triggered it (#1023). */
export interface Rc3AutoStart {
  trigger: 'script_approval' | 'direction_approval' | 'storyboard_approval';
  approvedBy: { id: string; name: string } | null;
  approvedAt: Timestamp | null;
}

export interface Rc3Approval {
  /** The script digest the approver saw. */
  scriptDigest: string;
  approvedBy: { id: string; name: string };
  approvedAt: Timestamp;
}

/**
 * One PD edit to a script beat (#995). The backend appends one record per changed field
 * (text, speaker) or reset, so a text+speaker save is two records.
 */
export interface Rc3ScriptEdit {
  kind: 'edit' | 'reset_beat' | 'reset_all';
  /** Null for `reset_all`. */
  beatId: string | null;
  /** `text` or `speaker` on an edit; null on a reset. */
  field: 'text' | 'speaker' | null;
  before: string | null;
  after: string | null;
  reason?: string | null;
  /** #1072: the PD's correction category, when they chose one (see `RC3_CORRECTION_CATEGORIES`). */
  category?: string | null;
  baseDigest: string;
  newDigest: string;
  by: { id: string; name: string };
  at: Timestamp | null;
}

// --- Direction (#981) ---

/** The 03 call recorded on a direction; same shape as a run's calls. */
export type Rc3DirectionCall = Omit<Rc3Call, 'stage'> & { stage: 'rc3_direction' };

export type Rc3DirectionStatus = 'running' | 'blocked' | 'review' | 'failed' | 'ready';

/** One RC3 asset (`assets.schema.json`), built from the project's sheets. */
export interface Rc3Asset {
  asset_id: string;
  entity_ref: string;
  state_ref: string;
  kind: 'character' | 'prop' | 'background';
  description: string;
  design_origin: 'source' | 'test_design';
  source_refs: string[];
}

/** Where an asset's sheet lives, for the thumbnail and for the next child. */
export interface Rc3AssetSource {
  sheetType: 'prop' | 'background';
  docId: string;
  name: string;
  imageRef: string;
}

export interface Rc3Acting {
  actor_ref: string;
  beat_id: string;
  instruction: string;
}

/** One shot of the 03 payload (`direction.schema.json`); `asset_ids` are server-linked. */
export interface Rc3Shot {
  shot_id: string;
  scene_id: string;
  primary_beat_ids: string[];
  purpose: string;
  entry_state: string;
  exit_state: string;
  camera_movement: string;
  focus: string;
  composition: string;
  acting: Rc3Acting[];
  audio_intent: string;
  asset_ids: string[];
}

export interface Rc3DirectionApproval {
  /** The direction digest the approver saw. */
  directionDigest: string;
  approvedBy: { id: string; name: string };
  approvedAt: Timestamp;
  /** Slice 3: the camera sides (viewpoints) approved with it, when the direction had any. */
  viewpointsDigest?: string | null;
  /** Stage 2F: the Staging (who stands where) approved with it. */
  stagingDigest?: string | null;
  /** Stage 4A: what had been decided about the positions, when anything had. */
  positionsDigest?: string | null;
  /** Audit P0.3: the check errors the PD approved it with, and why. */
  override?: { reason?: string; codes?: string[] } | null;
}

export type Rc3ShotTextField =
  | 'purpose'
  | 'entry_state'
  | 'exit_state'
  | 'camera_movement'
  | 'focus'
  | 'composition'
  | 'audio_intent';

/**
 * One PD edit to a direction shot (#996). One record per changed text field, per changed
 * `acting` entry and for `asset_ids`; a reset is one record.
 */
export interface Rc3DirectionEdit {
  kind: 'edit' | 'keep' | 'reset_shot' | 'reset_all';
  /** Null for `reset_all`. */
  shotId: string | null;
  /** Null on a reset. */
  field: Rc3ShotTextField | 'acting' | 'asset_ids' | null;
  /** For `acting`: the `beat_id|actor_ref` key of the entry. */
  actingKey: string | null;
  before: string | string[] | null;
  after: string | string[] | null;
  reason?: string | null;
  baseDigest: string;
  newDigest: string;
  by: { id: string; name: string };
  at: Timestamp | null;
}

/**
 * One RC3 03 run: `projects/{projectId}/rc3Runs/{runId}/directions/{directionId}`
 * (directionId = backend job id). Written by the backend except `approval`.
 */
/** The PD continued a document the model marked "review" (batch 1, intent rc3-review-is-a-dead-end). */
export interface Rc3ReviewOverride {
  by: { id: string; name: string | null };
  at: string;
  reason: string;
  /** The model's issues the PD accepted. */
  issues: Rc3Issue[];
}

/** Batch 3: one continuity rule broken by a scene's staging (spec S2). */
export interface Rc3StagingViolation {
  level: 'error' | 'warning';
  code: string;
  shot_id: string | null;
  message: string;
}

/** Batch 4: how one character in frame performs in a shot. */
/** Audio V6 (audit §7.3): the episode's lines, who speaks to whom, and how each clip plays them. */
/** Audit P3.1: the PD's direction for one spoken line. Empty fields leave the compiled value. */
export interface Rc3LineDirection {
  tag?: string;
  loudness?: "" | "whisper" | "soft" | "loud" | "shout";
  pace?: "" | "slow" | "fast";
}

export interface Rc3DialogueRecord {
  lines: {
    lineId: string;
    beatIds: string[];
    shotId: string;
    clipShotId: string;
    jobId: string;
    order: number;
    speaker: string | null;
    delivery: string;
    text: string;
    onScreen: boolean | null;
    interrupts: string | null;
    pauses: number;
    role: 'lipsync' | 'offscreen' | 'layer' | 'narration' | 'unvoiced';
    language: string | null;
    addressee: string | null;
    listeners: string[];
    reactions: { entityId: string; nuance: string; intensity: number; reactsTo: string | null }[];
    issues: string[];
  }[];
  issues: number;
}

/** Audio V5 (audit §7.5): a measured audio record; warn-only until calibrated. */
export interface Rc3AudioQa {
  checks: {
    kind: string;
    level: 'ok' | 'warn' | 'fail';
    value?: number | string | null;
    target?: number | string | null;
    message: string;
    action?: string | null;
  }[];
  level: 'ok' | 'warn' | 'fail';
  measuredAt: string;
  tool: string;
  calibrated: boolean;
  error?: string | null;
}

export interface Rc3StagingPerformance {
  entity_id: string;
  role: string;
  intent: string;
  nuance: string;
  start_nuance: string;
  end_nuance: string;
  intensity: number;
  gaze: string;
  reacts_to: string | null;
  /** Audio V2: how a speaker says the line in this shot; null for everyone else. */
  line?: {
    addressee: string;
    conceal: string | null;
    pace: 'slow' | 'normal' | 'fast';
    loudness: 'whisper' | 'soft' | 'normal' | 'loud' | 'shout';
  } | null;
}

export interface Rc3StagingEvent {
  /** Batch 4: low, mid or high. */
  salience?: 'low' | 'mid' | 'high';
  verb: string;
  actor: string;
  target: string | null;
  to: string | null;
  outfit: string | null;
  source_refs: string[];
}

/** Batch 3: the staging pass's reply for one scene (spec S1). */
export interface Rc3StagingReply {
  status: 'ready' | 'review';
  issues: { code: string; message: string }[];
  /** RC4: present on v4 scenes; `reader.release` says how the scene starts (U-E4-8). */
  stamp?: { stateModel?: string; reader?: { release?: string } };
  scene: {
    scene_id: string;
    look: { time_of_day: string; light: string };
    geography: {
      zones: { zone_id: string; description: string }[];
      openings: { opening_id: string; between: string[]; description: string }[];
    };
    entry: {
      characters: {
        entity_id: string;
        name?: string;
        present: boolean;
        zone: string | null;
        posture: string;
        facing: string;
        holding: string[];
        outfit: string;
        condition: string;
      }[];
      props: { prop_id: string; description: string; holder: string | null; zone: string | null; condition: string }[];
      openings: { opening_id: string; state: string }[];
    };
    shots: {
      shot_id: string;
      camera: { size: string; angle: string; move: string; toward: string };
      in_frame: { entity_id: string; screen: string; depth: string }[];
      events: Rc3StagingEvent[];
      /** Batch 4: present when the performance gate was on. */
      performances?: Rc3StagingPerformance[];
      /** Batch 5: how this shot follows the one before; present when the transitions gate was on. */
      transition_in?: { kind: string; reason: string };
    }[];
  };
}

/** RC4 E4a: one of the owner's answers to a review item (OD-1's answer record, as the engine stores it). */
export interface Rc3StateAnswer {
  answerId: string;
  answer: Rc3StateAnswerKind;
  reason: string;
  at: string;
  by?: { uid: string; role?: string };
  supersedes?: string | null;
  /** The item's values changed since this answer: it no longer applies. */
  stale?: boolean;
}

export type Rc3StateAnswerKind = 'keep_inherited' | 'restage' | 'accept_staged';

/** RC4 E4a: a change the engine holds for the owner (a v4 scene's review item). */
export interface Rc3StateReviewItem {
  id: string;
  scene: string;
  /** `departure` (the starting state), `event`, `prop`, `finding`, `engine`. */
  kind: string;
  entity?: string | null;
  attribute?: string | null;
  rules: string[];
  inherited?: unknown;
  staged?: unknown;
  evidence?: Record<string, unknown>;
  shot?: string | null;
  eventIndex?: number | null;
  verb?: string | null;
  message?: string | null;
  /** The answers the engine offers for this item (`answerable`). */
  answers: Rc3StateAnswerKind[];
  /** The latest answer: the owner's, or a demotion's (with `demoted`). */
  answer?: Rc3StateAnswer | null;
  open: boolean;
  /** P4-E: staging's value was applied because these rules are at S1 (a note, not a gate). */
  demoted?: { stage: string; rules: string[]; answerId: string } | null;
}

/** RC4 E4a: the engine's verdict on a v4 (stamped) scene. */
export interface Rc3StateValidation {
  status: 'accepted' | 'review' | string;
  reviewItems: Rc3StateReviewItem[];
  findings?: { rule: string; level: string; shot?: string | null; message?: string | null }[];
}

export interface Rc3SceneGraphEntry {
  graph: Rc3StagingReply | null;
  violations: Rc3StagingViolation[];
  repaired: boolean;
  error: string | null;
  repairError?: string;
  model?: { provider: string; model: string } | null;
  /** RC4 E4a: present on v4 scenes only. */
  stateValidation?: Rc3StateValidation;
}

/** RC4 E4a: the direction-level summary of the v4 scenes (P4-C-7b B6). */
export interface Rc3StateValidationSummary {
  status: 'accepted' | 'review' | 'empty' | string;
  reviewScenes: string[];
  unstagedScenes?: string[];
  rejectedRepairs?: string[];
  staleAnswers?: unknown[];
}

export interface Rc3ShotBudget {
  targetSec: number;
  low: number;
  high: number;
  shots: number;
  over: boolean;
  under: boolean;
}

/**
 * 12-18 (story severity, `RC4_QA_STORY_SEVERITY_ENABLED`): how much a finding breaks the story (`dimension` "story")
 * or the picture itself (`dimension` "picture"), and where it most likely comes from. A frame's `storySeverity` is its
 * worst story finding; `unverified` when only a critical question could not be confirmed.
 */
export type Rc3Impact = 'critical' | 'major' | 'minor' | 'acceptable';
/** `unchecked`: the check could not run; never shown as OK. */
export type Rc3StorySeverity = Rc3Impact | 'unverified' | 'unchecked';
export type Rc3LikelySource = 'direction' | 'storyboard' | 'reference_delivery' | 'prompt' | 'image';

export interface Rc3StoryGrade {
  impact?: Rc3Impact;
  dimension?: 'story' | 'picture';
  likelySource?: Rc3LikelySource;
  /** A critical question answered unsure or not at all: never a pass. */
  unverified?: boolean;
}

export interface Rc3PictureNote {
  id: string;
  kind: string;
  impact?: Rc3Impact;
  seen?: string;
  correction?: string;
  likelySource?: Rc3LikelySource;
}

export interface Rc3StoryVerdict {
  storySeverity?: Rc3StorySeverity;
  /** The owner must look: a critical story finding, or a critical question that could not be confirmed. */
  storyReview?: boolean;
  storyUnverified?: string[];
  pictureNotes?: Rc3PictureNote[];
}

/** Batch 6: one mismatch between the plan and what the vision model saw. */
export interface Rc3VisualQaFinding extends Rc3StoryGrade {
  id: string;
  kind: string;
  severity: 'hard' | 'soft';
  question: string;
  expected: 'yes' | 'no';
  seen: string;
  correction: string;
}

/**
 * Batch 6 (warn-only): a keyframe or clip checked against the plan by a vision model.
 * `level` is null when the check could not run (`error`).
 */
export interface Rc3VisualQa extends Rc3StoryVerdict {
  media: 'keyframe' | 'clip';
  model: string;
  level: 'ok' | 'soft' | 'hard' | null;
  findings?: Rc3VisualQaFinding[];
  /** Every answer of the check; `seconds` on the ones that say when something happens. */
  answers?: { id: string; answer: string; seconds?: number | null }[];
  asked?: number;
  passed?: number;
  unsure?: number;
  unanswered?: number;
  error?: string | null;
  checkedAt?: string;
  costUsd?: number | null;
}

/** Fact authority, Slice 5: one approved fact the keyframe was found to contradict (door swing, hinge, hair, ...). */
export interface Rc3VisualFactsFinding extends Rc3StoryGrade {
  id: string;
  kind: string;
  severity?: 'hard' | 'soft';
  question?: string;
  expected?: string | string[];
  seen?: string;
  correction?: string;
  subject?: string | null;
}

/**
 * Fact authority, Slice 5: the keyframe checked against the approved facts. `owner_review` and `unchecked` hold the
 * video until the picture is drawn again or the owner accepts it as it is (`ownerAccepted`, tied to that picture).
 */
export interface Rc3VisualFacts extends Rc3StoryVerdict {
  status: 'passed' | 'redraw' | 'owner_review' | 'unchecked';
  findings?: Rc3VisualFactsFinding[];
  error?: string | null;
  ownerAccepted?: { imageKey: string; reason: string; by?: string; at?: string } | null;
}

export interface Rc3ClipChecks {
  /** Seconds of scene changes inside the clip. */
  cuts: number[];
  /** [start, end] seconds of black frames. */
  blackSegments: number[][];
  /** SSIM of the clip's first frame against the approved frame (0-1), or null when not measured. */
  openingSimilarity: number | null;
  /** [start, end, share] of each sudden flicker of the light (rc4_light_check_enabled); absent when not measured. */
  lightJumps?: number[][];
  flags: string[];
}

/** What changed between the last picture of the clip before and the first picture of this one. */
export interface Rc3JoinCheck {
  previousShot: string;
  /** The last picture it was compared with; another one there now means this answer is about an older clip. */
  previousFrameKey?: string | null;
  changed: ('person' | 'hands' | 'side' | 'door' | 'things' | 'light')[];
  error?: string | null;
}

/** W1: a scene's timeline as code derived it: from the script's time words, a waking transition, or the default. */
export interface Rc3SceneTimeline {
  timeline: Rc3Timeline;
  source: 'text' | 'transition' | 'default' | 'pd';
  /** The words or transition that decided it. */
  cue: string | null;
}

/** Audit P2.2 (PERF-20): what a running job is doing, and when it should end (null without history). */
export interface Rc3JobProgress {
  phase: string;
  phaseStartedAt: string;
  etaAt: string | null;
}

/** Step 4 direction reading: the one move a shot's camera makes (an enum the model picks). */
export type Rc3TakePath =
  | 'static'
  | 'push_in'
  | 'pull_out'
  | 'pan'
  | 'tilt'
  | 'track'
  | 'follow_handheld'
  | 'arc'
  | 'crane'
  | 'pov_move'
  | 'rack_focus';

/** Step 4 direction reading: a moment that must land (as written; read-only). */
export interface Rc3MustLand {
  beat_id: string;
  effect: string;
  withhold: string;
  one_take: string;
}

/** Step 4 direction reading: what changes in one script scene. */
export interface Rc3ReadingScene {
  scene_id: string;
  turn: string;
  contrast: string;
  /** 1 (calm) to 5 (extreme tension). */
  tension: number;
}

/** Step 4 direction reading: one shot's take: the camera's path, why, and whose faces it sees. */
export interface Rc3ReadingShot {
  shot_id: string;
  take: { path: Rc3TakePath; reason: string; faces_seen: string[] };
}

/**
 * Step 4 direction reading (`reading`, version 3): written before the shots. Not part of the approved direction or its
 * digest. All but `shots` are absent when the model's reading was invalid.
 */
export interface Rc3DirectionReading {
  version: number;
  viewer_question?: string;
  last_image?: string;
  must_land?: Rc3MustLand[];
  scenes?: Rc3ReadingScene[];
  shots: Rc3ReadingShot[];
}

/** Step 4 editor pass: what the second call did to the draft (`review` only when its edit was kept). */
export interface Rc3EditorPass {
  version: number;
  outcome: 'edited' | 'kept_draft' | 'failed';
  reason: string | null;
  review: Array<{ shot_id: string; problem: string; fix: string }>;
}

/** Step 4 direction reading: what code checked in the reading and the shots (never blocks approval). */
export interface Rc3DirectionAdvice {
  code: string;
  ref: string | null;
  detail?: unknown;
}

/** Slice 3: one side of a door where the camera could stand (a proposal; the owner chooses). */
export interface Rc3ViewpointCandidate {
  zone: string;
  label: string | null;
  people: string[];
  entities: string[];
  /** Each person on that side with their own ID (review M2: never paired by position). */
  members?: Array<{ entityId: string; name: string }>;
}

/** Slice 3: one finding of a direction's fact check that stops its approval. */
export interface Rc3DirectionFactFinding {
  shotId: string;
  code: string;
  step: string;
  subject: string;
  message: string;
  path?: string;
  candidates?: Rc3ViewpointCandidate[];
}

/** Slice 3: the direction's fact check (backend `rc4_direction_facts.summary`). */
export interface Rc3DirectionFactCheck {
  schema: string;
  directionDigest: string | null;
  status: 'pass' | 'hold';
  blocking: Rc3DirectionFactFinding[];
  failed?: boolean;
  stagingStale?: boolean;
}

/**
 * Stream C: one story flow note (backend `rc4_continuity`, `continuity.warnings`). Advice only, never blocks approval.
 * Stored loosely: read it through `readStoryFlow` (`Rc3Script/utils/storyFlow.ts`), never directly.
 */
export interface Rc3StoryFlowWarning {
  code: string;
  level?: 'warning';
  /** A script beat id, a shot id, a plan beat id or a scene id, by code. */
  ref?: string | null;
  detail?: Record<string, unknown>;
  /** The backend's own sentence, in Korean and English. */
  message?: { ko?: string; en?: string };
}

/** Stream C: the direction's story flow record (`rc4_continuity_checks_enabled` only). */
export interface Rc3StoryFlow {
  version?: string;
  warnings?: Rc3StoryFlowWarning[];
  emotions?: Array<{ beatId?: string; sceneIds?: string[] }>;
  [key: string]: unknown;
}

/** Stream C: one planned shot of the beat-weighted allocation. */
export interface Rc3BeatAllocationShot {
  slot: string;
  sceneId: string;
  seconds: number;
  beatIds?: string[];
  now?: string;
  why?: string;
  climax?: boolean;
}

/**
 * Stream C: time per shot from the story plan (`rc4_beat_shot_allocation_enabled` only). `skipped` is set, and the rest
 * absent, when the script has more scenes than the target can hold. Read through `readBeatAllocation`.
 */
export interface Rc3BeatAllocation {
  version?: string;
  skipped?: string;
  targetSec?: number;
  totalSec?: number;
  toleranceSec?: number;
  verdict?: 'fits' | 'over' | 'under';
  sceneCount?: number;
  neededSec?: number;
  shots?: Rc3BeatAllocationShot[];
  beats?: Array<{ beatId: string; role?: string; importance?: string; event?: string; sceneIds?: string[] }>;
  climax?: { beatId?: string; sceneIds?: string[] } | null;
  [key: string]: unknown;
}

/** #1186 spec section 4. Piece i runs from cut i−1 (or 0) to cut i (or the end). */
export interface Rc3FinishedVideo {
  videoUrl: string;
  durationSec: number;
  cuts: number[];
  /** The times in `cuts` that were not detected. */
  guessedCuts: number[];
  detectedCount: number;
  directionDigest: string;
  /** Chosen frames: shot id → position from 0 to 1. */
  picks?: Record<string, number>;
  jobId: string;
  uploadedBy?: string;
  uploadedAt?: string;
  editedAt?: string;
}

export interface Rc3Direction {
  id: string;
  /** #1186: the uploaded video and its cuts, written by the backend only. */
  finishedVideo?: Rc3FinishedVideo | null;
  /** Audit P2.2: the running direction job's phase and ETA. */
  progress?: Rc3JobProgress | null;
  /**
   * E-04c (E04B-D3): the server's copy of what the character approval check said when this direction started
   * (`{status, auto, override: {at, reason, ids} | null}`), written only while the Step 3 planning switch is on. Read
   * through `parseStep3DirectionMark` only.
   */
  step3Gate?: unknown;
  /** Step 4 direction reading: set (to the reading version) when the direction was made with the reading on. */
  directionReading?: number;
  /** Step 4 direction reading: the AI's reading; null when nothing valid came back. */
  reading?: Rc3DirectionReading | null;
  /** Step 4 direction reading: checked observations about the reading and the shots. */
  directionAdvice?: Rc3DirectionAdvice[];
  /** Step 4 editor pass: set when the direction was made with the editor on. */
  editorPass?: Rc3EditorPass | null;
  /** Batch 1 (warn-only): shots whose text still describes a cut or a second framing. */
  framingWarnings?: string[];
  /** Batch 2 (warn-only): the shot count against the target's budget (target / 5 shots, ±15 %). */
  shotBudget?: Rc3ShotBudget | null;
  /** Batch 3: the staging pass's scene graphs, by scene id. */
  sceneGraphs?: Record<string, Rc3SceneGraphEntry>;
  /** The direction digest the graphs were made for; stale when it differs from directionDigest. */
  sceneGraphDigest?: string | null;
  /**
   * Stage 2F: which Staging the direction has now (backend `rc4_staging_versions`, its switch only). An approval sends the
   * `digest` back, so positions that changed after they were shown are not approved unseen.
   */
  stagingRecord?: { schema?: string; digest?: string; changedAt?: string; shots?: Record<string, string>; changed?: Record<string, string> } | null;
  /** Stage 4A: the answers to the position questions (backend `rc4_position_review`); `digest` names all that was decided. */
  positionReview?: { schema?: string; digest?: string | null } | null;
  /** Stage 4B: the latest scene staged again (backend `rc4_scene_restage`); the review says the rest. */
  sceneRestaging?: { id: string; sceneId: string; status: string; startedAt?: string } | null;
  /** Slice 3: the direction checked against the approved Step 3 facts (rc4_fact_gate_enabled only). */
  factCheck?: Rc3DirectionFactCheck | null;
  /** One truth per shot (backend `rc4_shot_agreement`): what is still open, as its `AGREE:` check errors say. */
  shotAgreement?: { open?: Array<{ code: string; shotId: string; who?: string; what?: string; shots?: string[] }> } | null;
  /** Production overhaul (12-18): the Story Reasoning review of the whole plan (advice only; read through `readStoryReasoning`). */
  storyReasoning?: unknown;
  /** Stream C: story flow notes from the story plan (advice only; read through `readStoryFlow`). */
  continuity?: Rc3StoryFlow | null;
  /** Stream C: time per shot from the story plan (read through `readBeatAllocation`). */
  beatAllocation?: Rc3BeatAllocation | null;
  /** Slice 3: where the camera stands in a shot, as the owner chose it (shot id → zone or person id). */
  viewpoints?: Record<string, { stand: string; by?: string; at?: string }> | null;
  /** Slice 3: the digest of `viewpoints`; an approval made with other camera sides no longer counts. */
  viewpointsDigest?: string | null;
  /** Batch 7: the sound the final cut lays under each scene, from the scene graphs. */
  soundPlan?: Rc3SoundPlan | null;
  /** Batch 16: approved series facts this staging disagrees with (warnings for the PD). */
  ledgerConflicts?: {
    level: 'warning';
    code: 'LEDGER_POSSESSION' | 'LEDGER_CONDITION';
    entryId: string | null;
    projectId: string | null;
    sceneId: string;
    message: string;
  }[];
  /** W8: each shot's active identity states, by character (for the persona's voice). */
  identityStates?: Record<string, Record<string, { stateId: string; label: string; voiceId: string | null }>>;
  /** W8: lines that call someone by a kinship word their relationship rules out (warn-only). */
  relationshipChecks?: {
    level: 'warning';
    code: 'WRONG_ADDRESS';
    sceneId: string;
    shotId: string | null;
    entityId: string | null;
    message: string;
  }[];
  /** W7: which shots use which ability (with the look at staging). */
  abilityUses?: Record<string, { abilityId: string | null; name: string; look: string; actor: string; known: boolean }[]>;
  /** W7: abilities used while unavailable, or not among the character's approved ones (warn-only). */
  abilityChecks?: {
    level: 'warning';
    code: 'ABILITY_UNAVAILABLE' | 'ABILITY_UNKNOWN';
    sceneId: string;
    shotId: string | null;
    entityId: string | null;
    message: string;
  }[];
  /** W6: flashbacks with no anchor and present-day variants in a flashback (warn-only). */
  timelineChecks?: {
    level: 'warning';
    code: 'FLASHBACK_UNANCHORED' | 'FLASHBACK_PRESENT_VARIANT';
    sceneId: string;
    entityId: string | null;
    message: string;
  }[];
  /** W5: continuity findings on every scene (warn-only, with RC3_WORLD_CHECKS_ENABLED). */
  worldChecks?: {
    level: 'warning';
    code:
      | 'ENTRY_CONTRADICTS_STATE'
      | 'ITEM_DESTROYED'
      | 'ACTS_AGAINST_CONDITION'
      | 'SCRIPT_SEES_WHILE_BLIND'
      | 'EXPRESSION_AGAINST_LINE';
    sceneId: string;
    shotId: string | null;
    entityId: string | null;
    message: string;
  }[];
  /** W4: each shot's visible lasting states, by shot id (with RC3_STATE_REFS_ENABLED). */
  shotStates?: Record<string, { assetId: string; stateKey: string; stateText: string; destroyed: boolean }[]>;
  /** W2 shadow mode: the same check by series identity, stored for comparison only. */
  ledgerConflictsShadow?: Rc3Direction['ledgerConflicts'];
  /** W1: each scene's derived timeline; the PD's overrides are on the run (`sceneTimelineOverrides`). */
  sceneTimelines?: Record<string, Rc3SceneTimeline>;
  /** Set when the PD continued past the model's review. */
  reviewOverride?: Rc3ReviewOverride | null;
  runId: string;
  status: Rc3DirectionStatus;
  /** The approved script's digest at submit. */
  scriptDigest: string;
  model: { provider: 'gemini' | 'anthropic'; model: string } | null;
  assets: Rc3Asset[];
  assetSources: Record<string, Rc3AssetSource>;
  /** Backgrounds that lost to another background for the same place. */
  unused: { docId: string; name: string; locationId: string }[];
  /** Backgrounds with an image but no `matchedLocationId`. */
  unlinked: { docId: string; name: string }[];
  missing: { characters: string[]; locations: string[]; items?: string[] };
  direction: { shots: Rc3Shot[] } | null;
  issues: Rc3Issue[];
  checkErrors: string[];
  /** RC4 E4a: the v4 scenes' review summary; absent on v1 directions. */
  stateValidationSummary?: Rc3StateValidationSummary;
  directionDigest: string | null;
  /**
   * What each sheet looked like when this direction read it (#1000 D8), keyed by
   * asset id. A pinned sheet that later changes makes the direction stale. Absent
   * on directions made before #1000: they read as current.
   */
  sheetPin?: Record<string, { description: string; drawnAt: number | null }>;
  /**
   * The beat text each shot read when the direction was made, `{[shotId]: text}` (#1027 S1).
   * Absent on a direction made before it: that direction keeps the whole `scriptDigest` rule.
   * With it, a script beat edit leaves the direction current and a shot whose text moved shows a
   * note; an edit, reset or keep of that shot refreshes its entry.
   */
  shotBeats?: Record<string, string> | null;
  /**
   * Step 3 M0 (S3-007, owner decision O-8, forward only): written `true` when the direction was made with sheet image
   * pinning enforced (both switches on). Only a marked direction is ever stale because of its pinned image. Absent on
   * every direction made before, or while either switch was off.
   */
  sheetPinImage?: boolean;
  approval: Rc3DirectionApproval | null;
  /** The linked 03 output before the first PD edit, frozen (#996 D6). Null until edited. */
  modelDirection?: { shots: Rc3Shot[] } | null;
  edited?: boolean;
  edits?: Rc3DirectionEdit[];
  calls: Rc3DirectionCall[];
  error: { stage: string | null; message: string } | null;
  jobId: string;
  createdBy: string;
  /** Set only when the page auto-started this doc right after an approval (#1023). */
  autoStart?: Rc3AutoStart | null;
  createdAt: Timestamp | null;
}

// --- Storyboard (#982) ---

/** The 05 call recorded on a storyboard; same shape as a run's calls. */
export type Rc3StoryboardCall = Omit<Rc3Call, 'stage'> & { stage: 'rc3_storyboard' };

export type Rc3StoryboardStatus = 'running' | 'blocked' | 'review' | 'failed' | 'ready';

/** Where the image style / aspect used for the frames came from (D7). */
export interface Rc3ImageSettings {
  stylePrompt: string;
  stylePromptSource: 'project' | 'imageGen' | 'brief';
  aspectRatio: string;
  aspectSource: 'imageGen' | 'project' | 'default';
}

/** One frame of the 05 payload (`storyboard.schema.json`). */
export interface Rc3StoryboardFrame {
  shot_id: string;
  asset_ids: string[];
  start_state: string;
  visual_instruction: string;
}

/** The two frame text fields the PD may edit (#997 D2). */
export type Rc3FrameTextField = 'start_state' | 'visual_instruction';

/** What happens after the first picture, edited on the same card where the frames carry the Direction's own words. */
export type Rc3MovementField = 'acting' | 'exit_state' | 'camera_movement';

/** A person's words (`now`) in place of the Direction's (`of`). `acting` has one text per acting entry of the shot. */
export interface Rc3FrameMovement {
  acting?: { of: string[]; now: string[] };
  exit_state?: { of: string; now: string };
  camera_movement?: { of: string; now: string };
}

/** One PD edit to a storyboard frame (#997). One record per changed field; a reset is one record. */
export interface Rc3StoryboardEdit {
  kind: 'edit' | 'reset_shot' | 'reset_all';
  /** Null for `reset_all`. */
  shotId: string | null;
  /** Null on a reset. */
  field: Rc3FrameTextField | Rc3MovementField | null;
  before: string | null;
  after: string | null;
  reason: string | null;
  baseDigest: string;
  newDigest: string;
  by: { id: string; name: string };
  at: Timestamp | null;
}

/**
 * One RC3 05 run: `projects/{projectId}/rc3Runs/{runId}/directions/{directionId}/storyboards/{storyboardId}`
 * (storyboardId = backend job id). Written by the backend; the page never writes it.
 */
/** Fact authority: one thing to fix before a shot can be drawn, and the step that owns it (`factGate.tasks`). */
export interface Rc3FactGateTask {
  step: 'step2' | 'step3' | 'step4' | 'step5' | string;
  stepName?: string;
  code: string;
  level: 'hold' | 'note';
  subject: string;
  message: string;
  shots: string[];
  /** Review M6: the plain name of what the task is about (a place, a doorway, a person, an item), when known. */
  name?: string;
}

/** Fact authority: the storyboard's (or a frame's, a plan's, a clip's) fact check record. Read only. */
export interface Rc3FactGate {
  status: 'pass' | 'hold' | string;
  held?: string[];
  tasks?: Rc3FactGateTask[];
}

/** One CD-109 finding (`rc3_step45_consistency`): the shot and the words that differ from the staged start. */
export interface Rc3ConsistencyFinding {
  code: string;
  level: 'error' | 'warning';
  shot_id: string;
  explanation?: string;
  fields?: { source: string; path: string; value: string }[];
}

export interface Rc3Storyboard {
  id: string;
  /** Fact authority: what must be fixed, at which step, before its shots can be drawn. */
  factGate?: Rc3FactGate | null;
  /**
   * E-04 / E-04c: what the storyboard job read of the Step 3 records, written only while the Step 3 planning switch is
   * on; E-04c's `directionPackage` says whether its direction was planned from the same approved characters. Read
   * through `parseStep3PackageMark` only.
   */
  step3Planning?: unknown;
  /** Set when the PD continued past the model's review. */
  reviewOverride?: Rc3ReviewOverride | null;
  runId: string;
  directionId: string;
  status: Rc3StoryboardStatus;
  /** The approved direction's digest at submit. */
  directionDigest: string;
  /**
   * The direction text each shot's frame read, `{[shotId]: text}` (#1027 S4). Absent on a
   * storyboard made before it: that storyboard keeps the `directionDigest` rule.
   */
  shotDirections?: Record<string, string> | null;
  model: { provider: 'gemini' | 'anthropic'; model: string } | null;
  providerProfile: Record<string, unknown> | null;
  imageSettings: Rc3ImageSettings | null;
  storyboard: { frames: Rc3StoryboardFrame[] } | null;
  issues: Rc3Issue[];
  checkErrors: string[];
  /** CD-109: where Direction's or the storyboard's words differ from the staged start; `level` "error" stops the work. */
  consistency?: { before?: Rc3ConsistencyFinding[]; after?: Rc3ConsistencyFinding[] } | null;
  /** R0.3: per shot, a frame whose background is not its scene's own (always recorded; an error with the check on). */
  checkDetails?: Rc3BindingDetail[];
  /** R0.3 (D4): shots the PD marked as having no background, with the reason. */
  bindingExceptions?: Record<string, { kind: 'no_background'; reason: string; by?: { id: string; name: string }; at?: string }>;
  storyboardDigest: string | null;
  /** The 05 output before the first PD edit, frozen (#997 D5). Null until edited. */
  modelStoryboard?: { frames: Rc3StoryboardFrame[] } | null;
  edited?: boolean;
  edits?: Rc3StoryboardEdit[];
  /**
   * The PD's Korean original of an edited frame field, kept as a reading copy (#1010 D6).
   * `{[shotId]: {start_state?, visual_instruction?}}`. Outside the digested `storyboard`, so it
   * never marks a shot stale. Missing on old docs and on frames the PD never edited in Korean.
   */
  /** `direction`: the frames carry the approved Direction's own words, which are what the pictures are asked for. */
  frameWords?: 'direction' | null;
  /** `{[shotId]: …}`: what a person wrote of what happens during a shot. Outside `storyboard`, inside its digest. */
  frameMovement?: Record<string, Rc3FrameMovement> | null;
  textSourceKo?: Record<string, { start_state?: string; visual_instruction?: string }>;
  calls: Rc3StoryboardCall[];
  error: { stage: string | null; message: string } | null;
  /** Phase B review M-4: `step3_changed` when CC-3 refused the job in the worker (shown in the page's words). */
  errorCode?: string | null;
  jobId: string;
  createdBy: string;
  /** Set only when the page auto-started this doc right after an approval (#1023). */
  autoStart?: Rc3AutoStart | null;
  createdAt: Timestamp | null;
}

export type Rc3FrameStatus = 'queued' | 'drawing' | 'done' | 'failed';

/** A sheet image sent with the frame's prompt. */
export interface Rc3FrameReference {
  assetId: string;
  name: string;
  role: string;
  imageRef: string;
}

/**
 * Hangul share of the text sent to a provider (#1010 D5). Warn-only: `flagged` means more than
 * 5% of the letters were Hangul after quoted text and names were removed. Missing on old docs.
 */
export interface Rc3ProviderTextCheck {
  hangulShare: number;
  flagged: boolean;
}

export interface Rc3FrameApproval {
  /** The image the approver saw. */
  imageKey: string;
  /** The storyboard digest the frame belonged to. */
  storyboardDigest: string;
  approvedBy: { id: string; name: string };
  approvedAt: Timestamp;
}

/** #1120: one reason the server gives for keeping a frame from the video plan until it is redrawn or accepted. */
export interface Rc3FrameReason {
  code: string;
  /** The raw text behind the reason, in English; shown only under "Details". */
  detail: string;
  source: string;
  /** A visual-check finding's kind (`crowd`, ...). */
  kind?: string;
}

/** #1120: one shot a video plan or clip was refused for. */
export interface Rc3NotReadyShot {
  shotId: string;
  acceptance: Rc3ShotReasons['status'] | null;
  reasons: Rc3FrameReason[];
}

/** #1120: what keeps one shot's frame from the video plan, as `/rc3-approvals/frames/reasons` reads it. */
export interface Rc3ShotReasons {
  shotId: string;
  /** The picture the reasons are about. */
  imageKey: string | null;
  status: 'passed' | 'review' | 'failed';
  /** The facts that block, then the review reasons the current approval has not accepted. */
  reasons: Rc3FrameReason[];
  acknowledged: string[];
}

/**
 * One shot's first frame: `.../storyboards/{storyboardId}/frames/{shotId}`. Written by the
 * backend except `approval`, which only the page writes.
 */
/** An earlier first frame. `prompt` and `costUsd` are missing on entries written before #1019. */
export interface Rc3FrameHistoryEntry {
  imageKey: string;
  imageUrl: string | null;
  drawnAt: string | null;
  prompt?: string | null;
  costUsd?: number | null;
  imageModel?: string | null;
}

/** R0.3: one shot whose frame or shot background is not its scene's own. */
export interface Rc3BindingDetail {
  shotId: string;
  code: string;
  expected: string | null;
  found: string[];
  place: string | null;
}

/** R0: the record of what a keyframe or clip draw actually used (backend `rc3_env_trace`). */
export interface Rc3EnvTrace {
  schema: number;
  staging?: { status: 'off' | 'sent' | 'dropped' | 'current'; reason: string | null } | null;
  backgrounds?: Array<{
    assetId: string;
    picture?: { source: string; view?: string | null; peopleCheck?: string | null; stale?: boolean } | null;
  }>;
  references?: {
    max: number;
    budget: number;
    applied: boolean;
    sent: Array<{ assetId?: string | null; kind: string; role?: string | null }>;
    omitted: Array<{ assetId?: string | null; kind: string; reason?: string }>;
  } | null;
  warnings?: string[];
  error?: string;
}

/** Slice 4: one sentence of the storyboard text the render contract left out of the request, and the fact it broke. */
export interface Rc3ContractRemoval {
  code: string;
  sentence: string;
  fact: string;
  field?: string;
}

/** Slice 4: the render contract a keyframe was drawn from (approved facts and shot instructions, kept apart). */
export interface Rc3RenderContract {
  schema?: string;
  contractId?: string;
  factsDigest?: string;
  imageKey?: string;
  validation?: { removed?: Rc3ContractRemoval[]; dropped?: string[] } | null;
}

/** One thing of a first picture that differs, or would differ, from the positions approved in Step 4. */
export interface Rc3ApprovedPictureFinding {
  code: string;
  /** True: the picture is not drawn like this. */
  hold: boolean;
  whoName?: string;
  doorName?: string;
  thingName?: string;
  approved?: string;
  planned?: string;
}

/** Stage 5: whether a first picture was asked for as approved in Step 4. */
export interface Rc3ApprovedPicture {
  status?: 'as_approved' | 'held' | 'not_used';
  /** Why it was drawn the earlier way (`not_used`). */
  why?: string;
  found?: Rc3ApprovedPictureFinding[];
  imageKey?: string | null;
}

/** One thing a clip's text says otherwise than the positions approved in Step 4. */
export interface Rc3ApprovedClipFinding {
  code: string;
  /** True: the clip is not made like this. */
  hold?: boolean;
  whoName?: string;
  doorName?: string | null;
  approved?: string | null;
  told?: string | null;
}

/** Stage 6: what a clip was told from the positions approved in Step 4 (backend `rc4_approved_clip.record`). */
export interface Rc3ApprovedClip {
  later?: { id: string; name: string; by?: string }[];
  ending?: string | null;
  found?: Rc3ApprovedClipFinding[];
  /** What the instruction sent with it says otherwise; held nothing. */
  instruction?: Rc3ApprovedClipFinding[];
}

export interface Rc3Frame {
  /** Stage 2F: what the shot took from the scene blocking when this picture was drawn (backend `rc4_staging_versions`). */
  stagingShot?: { schema?: string; digest?: string; imageKey?: string | null } | null;
  /** Stage 5: this picture against the positions approved in Step 4. */
  approvedPicture?: Rc3ApprovedPicture | null;
  /** Fact authority: the keyframe's fact check (its tasks when it is held before anything is paid). */
  factGate?: Rc3FactGate | null;
  /** Slice 4: the render contract this picture was drawn from. */
  renderContract?: Rc3RenderContract | null;
  /** Audit P2.2: the drawing job's phase and ETA. */
  progress?: Rc3JobProgress | null;
  /**
   * Batch 3: queued until the previous shot of its scene is drawn (sequential keyframes). `facts`: held by the fact
   * check when the keyframes were started; on no job until its facts are settled and it is started again.
   */
  waitingFor?: 'previous_shot' | 'facts' | null;
  /** Batch 3: the previous shot's frame this one was drawn with, as a continuity reference. */
  previousShot?: { shotId: string; imageKey: string | null } | null;
  /** Batch 3: the STAGING block sent with this frame's image prompt. */
  stagingBlock?: string | null;
  /** R0: what this draw actually used (staging, room, background picture, references). Absent before R0. */
  envTrace?: Rc3EnvTrace | null;
  /** Batch 6 (warn-only): the drawn keyframe checked against the plan. */
  visualQa?: Rc3VisualQa | null;
  /** Slice 5: the drawn keyframe checked against the approved facts. */
  visualFacts?: Rc3VisualFacts | null;
  /** Batch 15: the corrections this draw was made with, when the plan check redrew it. */
  redrawnFor?: string[] | null;
  /** The shot id (doc id). */
  id: string;
  shotId: string;
  /** Index of the shot in the direction. */
  order: number;
  status: Rc3FrameStatus;
  /** Entity IDs in the shot's beats with no sheet. */
  missing: string[];
  prompt: string;
  /** Language check of `prompt` as drawn (#1010 D5). Missing on frames drawn before it shipped. */
  providerTextCheck?: Rc3ProviderTextCheck;
  stylePrompt: string;
  aspectRatio: string;
  references: Rc3FrameReference[];
  /**
   * #1037: the on-screen texts (`{itemId: text}`) this image was drawn with. Written only with the
   * backend gate ON; absent reads as `{}`. The text card is never in `references`.
   */
  sceneText?: Record<string, string>;
  /** #1037: the text cards sent with the draw (`name` is the label the image model saw). */
  sceneTextRefs?: { itemId: string; text: string; imageRef: string; name?: string }[];
  /** #1037: the card did not fit the image model's reference limit, so none was sent. */
  sceneTextNoRoom?: boolean;
  /** Set when this frame was copied from an earlier storyboard of the run, not drawn (#1027 S14). */
  carriedFrom?: { storyboardId: string } | null;
  imageKey: string | null;
  imageUrl: string | null;
  drawnAt: string | null;
  /**
   * The text the current image was drawn from (#1019). `prompt` is the text being drawn once a
   * draw starts, so only this field says what the image on screen came from. Missing on frames
   * drawn before it shipped.
   */
  imagePrompt?: string | null;
  /** The model id that drew the current image. */
  imageModel?: string | null;
  history: Rc3FrameHistoryEntry[];
  costUsd: number | null;
  latencyMs: number | null;
  approval: Rc3FrameApproval | null;
  jobId: string | null;
  error: string | null;
  /** Phase B review M-4: `step3_changed` when CC-3 refused the draw in the worker (shown in the page's words). */
  errorCode?: string | null;
}

// --- Video (#983): .../storyboards/{storyboardId}/videoPlans/{planId}[/clips/{shotId}] ---

export type Rc3VideoPlanStatus = 'running' | 'blocked' | 'review' | 'failed' | 'ready';

export type Rc3VideoCall = Omit<Rc3Call, 'stage'> & { stage: 'rc3_video_request' };

/** One shot's job in the server-built generation plan (`generation_plan.jobs[]`). */
export interface Rc3VideoPlanJob {
  job_id: string;
  shot_ids: string[];
  request_duration_sec: number;
  reference_ids: string[];
}

export interface Rc3VideoGenerationJob {
  job_id: string;
  shot_ids: string[];
  provider_prompt: string;
}

/** One PD edit to a shot's video prompt (#998). One record per changed shot. */
export interface Rc3PromptEdit {
  kind: 'edit' | 'reset_shot' | 'reset_all' | 'keep';
  shotId: string;
  jobId: string;
  before: string;
  after: string;
  reason: string | null;
  baseRevision: number;
  newRevision: number;
  by: { id: string; name: string };
  at: Timestamp | null;
}

/**
 * One RC3 06 run: `.../storyboards/{storyboardId}/videoPlans/{planId}` (planId = backend job id).
 * Written by the backend; the page never writes it.
 */
/** Audit P1.5 (architecture §3.11): the speech-first duration plan. */
export interface Rc3DurationPlan {
  targetSec: number | null;
  toleranceSec: number | null;
  solver: string;
  speech: { measuredLines: number; estimatedLines: number; totalSec: number; missing?: string[] };
  shots: Array<{
    shotId: string;
    kind: 'dialogue' | 'action';
    lines: string[];
    speechSec: number;
    speechSource: 'measured' | 'estimate' | null;
    needSec: number;
    desiredSec: number;
    renderSec: number;
    onScreenSec: number;
    truncation: boolean;
  }>;
  plannedTotalSec: number;
  verdict: 'fits' | 'over_infeasible' | 'under';
  lineTooLong: string[];
  remedies: Array<{
    kind: 'split_shot' | 'drop_shot' | 'merge_shots' | 'shorten_line' | 'raise_target' | 'add_shots' | string;
    shots?: string[];
    savesSec?: number | null;
    toSec?: number;
    missingSec?: number;
  }>;
}

export interface Rc3VideoPlan {
  id: string;
  /** Which shot goes straight on from which, `{[shotId]: shot before}`; absent on a plan made without it. */
  goingOn?: Record<string, string | null> | null;
  /** Stage 6: what an edited instruction says otherwise than the approved positions, with the picture it was compared for. Told, never a refusal. */
  promptWarnings?: Record<string, { imageKey?: string | null; found?: Rc3ApprovedClipFinding[] }> | null;
  /** Set when the PD continued past the model's review. */
  reviewOverride?: Rc3ReviewOverride | null;
  /** Audit P0.1: "silent_draft" when the PD chose to render without voice (provider not ready). */
  audioMode?: 'voiced' | 'silent_draft';
  audioModeBy?: string;
  audioModeAt?: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  status: Rc3VideoPlanStatus;
  model: { provider: 'gemini' | 'anthropic'; model: string } | null;
  /** The admin's hard cost cap, USD. */
  budgetUsd: number;
  aspectRatio: string;
  frameAspectRatio: string | null;
  /** Pinned: for a plan with no `framePrompts` (made before #1026) a different digest makes it stale. */
  storyboardDigest: string | null;
  /**
   * Every shot's frame text when the plan was made, `{[shotId]: text}` (#1026 S1). Null on a
   * plan made before this existed. With it the plan stays current after a frame text edit and
   * a shot whose text moved shows a note; an edit, reset or keep of that shot's prompt refreshes it.
   */
  framePrompts: Record<string, string> | null;
  /**
   * What prompt 06 read for each plan job, `{[firstShotId]: text}` (#1027 S6): the job's shots,
   * beats, neighbour states and brief policy. Absent on a plan made before it.
   */
  shotContexts?: Record<string, string> | null;
  directionDigest: string | null;
  plan: { script_hash: string; direction_hash: string; jobs: Rc3VideoPlanJob[] } | null;
  /** The brief copy with the video profile and cap overlaid; the stored brief is unchanged. */
  brief: Record<string, unknown> | null;
  /** `check_plan` result after the waiver, plus ASPECT_MISMATCH. */
  planChecks: string[];
  /** Batch 2 (warn-only): "OVER_TARGET" when the plan runs more than 15 % over the target. */
  planWarnings?: string[];
  /** Batch 10: each dialogue shot's measured line, and its length before it was fitted to it. */
  speechTiming?: Record<string, { lineSec: number; lengthenedFrom: number | null }>;
  /** Batch 10: shots whose line fits no allowed length (warning SPEECH_DOES_NOT_FIT). */
  speechTooLong?: string[];
  /** Audit P1.5: the speech-first solve (dp-v1), with the planner on. */
  duration?: Rc3DurationPlan | null;
  /** Audit P1.6: who speaks, and the speakers with no approved or acknowledged voice. */
  voiceGate?: {
    speakers: string[];
    blocked: Array<{
      speaker: string;
      status: 'draft' | 'missing';
      characterKey: string | null;
      docId: string | null;
      version: number | null;
      voiceId: string | null;
      /** CD-103 fix pass: the profile's name ("" for an unnamed draft); absent on older plans and with no profile. */
      name?: string | null;
    }>;
  } | null;
  /** Audio V6: the episode dialogue record, with the dialogue director gate. */
  dialogueRecord?: Rc3DialogueRecord | null;
  waived: string[];
  totalSec: number | null;
  targetSec: number | null;
  /**
   * #1030 R7: per dialogue shot, what its dialogue measured and the length it got. Only shots
   * with a spoken line appear. Null on a plan made before this, or with RC3 dialogue off.
   */
  dialogueFit: Record<string, Rc3DialogueFit> | null;
  /** #1030 D5: set only when the plan stopped with `DIALOGUE_TOO_LONG`, one row per shot. */
  dialogueTooLong: Rc3DialogueTooLong[] | null;
  generation: { jobs: Rc3VideoGenerationJob[] } | null;
  /** Optimistic lock for prompt edits (#998 D4). Missing on old docs; loads as 0. */
  promptRevision?: number;
  /** The 06 output before the first PD edit, frozen (#998 D5). Null until edited. */
  modelGeneration?: { jobs: Rc3VideoGenerationJob[] } | null;
  edited?: boolean;
  edits?: Rc3PromptEdit[];
  /**
   * The PD's Korean original of an edited video prompt, `{[shotId]: korean}` (#1010 D6). A
   * reading copy outside the digested `generation`; `promptRevision` is unaffected by it.
   */
  promptSourceKo?: Record<string, string>;
  /**
   * The PD's delivery tag for a job's spoken line, `{[jobId]: "[angry]"}` (#1009 D6). The one
   * plan-doc key the page writes (merge), like the approvals; the backend reads it at render time.
   */
  dialogueDelivery?: Record<string, string>;
  /**
   * Audit P3.1: the PD's direction per spoken line, `{[beatId]: {tag, loudness, pace}}`. It steers
   * the compiled delivery (after the job's tag). Written by the page (merge), read at render time.
   */
  lineDirection?: Record<string, Rc3LineDirection>;
  /**
   * The PD's music bed settings (#1044 D7). The page writes it (merge, no job); missing = off, so
   * a plan made before #1044 loads and exports as before.
   */
  music?: Rc3PlanMusic;
  /**
   * The PD's Step 7 timeline (order, trims, fades, volume, speed, splits, copies, deletions). The page writes it
   * (whole field, no job); missing = the plan's own order with every ready clip whole, as before.
   */
  timelineEdit?: Rc3TimelineEdit;
  /** Handoff open item: false = the export burns no captions; absent = on (as before). Saved by the backend. */
  captionsEnabled?: boolean;
  issues: Rc3Issue[];
  calls: Rc3VideoCall[];
  error: { stage: string | null; message: string } | null;
  /** Phase B review M-4: `step3_changed` when CC-3 refused the job in the worker (shown in the page's words). */
  errorCode?: string | null;
  jobId: string;
  createdBy: string;
  /** Set only when the page auto-started this doc right after an approval (#1023). */
  autoStart?: Rc3AutoStart | null;
  createdAt: Timestamp | null;
}

/** One entry of the saved Step 7 timeline, in timeline order. */
export interface Rc3TimelineEditEntry {
  /** The entry's id on the timeline: the shot id, or with `#a`/`#b` (a split half) or `#copy…` (a copy). */
  id: string;
  shotId: string;
  /** The draw the entry was edited on (its S3 key). When the shot's clip now uses another draw, the entry is dropped. */
  videoKey: string;
  /** Source seconds. */
  trimIn: number;
  trimOut: number;
  playbackRate?: number;
  volume?: number;
  fadeIn?: number;
  fadeOut?: number;
  musicMuted?: boolean;
}

/**
 * The PD's Step 7 timeline on the video plan doc. `shots` is every ready clip of the timeline the edit was made on,
 * with its draw: a shot listed there and missing from `entries` was deleted by the PD; a shot not listed there is new
 * (it became ready after the edit) and is added in plan order.
 */
export interface Rc3TimelineEdit {
  version: 1;
  entries: Rc3TimelineEditEntry[];
  shots: { shotId: string; videoKey: string }[];
}

/** The music settings on a video plan doc (#1044 D7). */
export interface Rc3PlanMusic {
  enabled: boolean;
  /** The picked track (`Rc3MusicTrack.id`); null until one is picked. */
  trackId: string | null;
  /** Shots whose clip has the bed muted (D9). */
  mutedShotIds: string[];
}

export type Rc3MusicTrackStatus = 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';

/**
 * One generated music track of a plan (#1044 D6): `.../videoPlans/{planId}/musicTracks/{jobId}`.
 * Written by the backend; the page only reads it. Never deleted: every try stays listed.
 */
export interface Rc3MusicTrack {
  /** The `rc3_music` job id. */
  id: string;
  status: Rc3MusicTrackStatus;
  jobId: string;
  prompt: string | null;
  mood: string[] | string | null;
  model: string | null;
  /** The track's real length in seconds; null until it lands. */
  lengthSec: number | null;
  /** The timeline length it was asked for. */
  requestedSec: number | null;
  audioKey: string | null;
  audioUrl: string | null;
  costUsd: number | null;
  error: { code: string; message: string } | null;
  createdBy: string;
  createdAt: Timestamp | null;
}

/** One dialogue shot of a plan (#1030 R7). Seconds throughout. */
export interface Rc3DialogueFit {
  /** `lipsync`: one known speaker. `mux`: several speakers or an unknown one, not lip-synced. */
  mode: 'lipsync' | 'mux';
  /** The dialogue's length: the longer synthesis (lipsync), or all lines + gaps (mux). */
  lineSec: number;
  /** The shot's length from the scene estimate, before dialogue. */
  plannedSec: number;
  /** The shortest length the dialogue fits. Lengthened for dialogue when above `plannedSec`. */
  minSec: number;
  /** The length the plan used (can be above `minSec` when the target fill lengthened it too). */
  lengthSec: number;
}

/** A shot whose dialogue fits no clip length (#1030 D5). */
export interface Rc3DialogueTooLong {
  shotId: string;
  /** The dialogue beats the shot speaks, script order. */
  beatIds: string[];
  lineSec: number;
  limitSec: number;
}

/** Lip-sync outcome of a dialogue clip (#1009 R3, R11). Absent when the clip has no dialogue. */
export type Rc3LipsyncStatus = 'applied' | 'fallback' | 'skipped';

/** #1041: whose soundtrack a clip ships, and why it is not Seedance's own. */
export type Rc3AudioSource = 'native' | 'warp' | 'mux' | 'silent';
export type Rc3NativeReason = 'check_failed' | 'invented_speech' | 'refused';

/** Measured start/end of a dialogue beat in the shipped clip, seconds (#1009 R20). */
export interface Rc3DialogueTiming {
  beatId: string;
  startSec: number;
  endSec: number;
}

export interface Rc3LipsyncVoice {
  speaker: string | null;
  voiceId: string;
}

/**
 * The one voice a clip was spoken with, or null for a muxed clip with several lines (#1030 D7, a list), which has no
 * Voice Bible record to compare (owner decision R3).
 */
export function singleClipVoice(voice: Rc3ClipVoice | Rc3LipsyncVoice[] | null | undefined): Rc3ClipVoice | null {
  return Array.isArray(voice) ? null : voice ?? null;
}

/** Audit P2.1: ``queued_for_provider`` waits for an account-wide Seedance slot. */
export type Rc3ClipStatus = 'queued' | 'submitting' | 'queued_for_provider' | 'generating' | 'done' | 'failed';

export interface Rc3ClipReference {
  assetId: string;
  name: string;
  imageRef: string;
}

/** One line of the roster put before a clip's prompt (#1005). `n` is the Seedance "Image N". */
export interface Rc3ClipRosterEntry {
  n: number;
  role: 'start' | 'sheet' | 'first_frame';
  assetId: string | null;
  name: string | null;
  kind: 'character' | 'item' | 'background' | null;
}

/**
 * One shot's silent clip: `.../videoPlans/{planId}/clips/{shotId}`. Written by the backend.
 */
/**
 * #1009 R13, owner decision R3: the voice a clip's line was spoken with. `profile` is the Voice Bible profile at
 * that moment (`rc3_voices.profile_ref`); absent without the Voice Bible.
 */
export interface Rc3ClipVoice {
  speaker?: string | null;
  voiceId?: string | null;
  profile?: {
    key?: string | null;
    docId?: string | null;
    version?: number | null;
    status?: string | null;
    model?: string | null;
    expressiveness?: string | null;
  } | null;
}

export interface Rc3Clip {
  /** Stage 6: null or absent for a clip whose picture was not drawn from the approved positions. */
  approvedClip?: Rc3ApprovedClip | null;
  /** Audit P2.2: the clip job's phase and ETA. */
  progress?: Rc3JobProgress | null;
  /** The shot id (doc id). */
  id: string;
  shotId: string;
  /** Index of the shot in the plan. */
  order: number;
  /** The plan's `job_id` for the shot. */
  jobKey: string;
  status: Rc3ClipStatus;
  /** The model's prompt, as the plan held it. Never rewritten; the clip-current rule compares it. */
  providerPrompt: string;
  /** The exact text sent to Seedance: roster + rewritten tags (#1005). Missing on older clips. */
  sentPrompt?: string;
  /** R0: what this clip actually used (staging, background picture, the images Seedance got). Absent before R0. */
  envTrace?: Rc3EnvTrace | null;
  /** Language check of `sentPrompt` as submitted (#1010 D5). Missing on older clips. */
  providerTextCheck?: Rc3ProviderTextCheck;
  imageRoster?: Rc3ClipRosterEntry[];
  /**
   * Batch 2: how the approved frame reached Seedance; absent with the gate off.
   * Batch 5: `chain` starts a continuous shot from the previous clip's last frame.
   */
  frameMode?: 'first_frame' | 'omni_reference' | 'chain';
  /** Batch 5: the shot whose last frame this clip started from (frameMode `chain`). */
  chainedFrom?: string;
  /** Which last frame of that clip it opened on; another one there now means that clip was made again. */
  chainedFromFrameKey?: string | null;
  /** Batch 13: the earlier clip with the same inputs this one reused at no cost. */
  reusedFrom?: { runId: string; planId: string; shotId: string; jobId: string } | null;
  /** Why a clip fell back to the reference mode: no_frame, reference_audio, character_not_in_frame. */
  frameModeReason?: string | null;
  /** Batch 2: the clip's last frame, kept next to it (S3 key and URL). */
  lastFrameKey?: string;
  lastFrameUrl?: string;
  /** Batch 2 (warn-only): ffmpeg measurements of the shipped clip. */
  clipChecks?: Rc3ClipChecks | null;
  /** Batch 6 (warn-only): the shipped clip checked against the plan. */
  visualQa?: Rc3VisualQa | null;
  /** Step 6 story audit (warn-only): the two pictures at the cut from the clip before; null when there was none to compare. */
  joinCheck?: Rc3JoinCheck | null;
  /** Batch 15: a calibrated check failed hard here; the Generate chain stopped at this clip. */
  redoSuggested?: { kinds: string[]; corrections: string[] } | null;
  /** Asset tags found in the prompt and removed because no image was sent for them. */
  unboundTags?: string[];
  /** True on clips made after image binding shipped. */
  imageBinding?: boolean;
  durationSec: number | null;
  aspectRatio: string;
  model: string | null;
  generateAudio: boolean;
  /** #1009: written only for clips with a spoken line while lip-sync is on. */
  lipsyncStatus?: Rc3LipsyncStatus;
  /** Failed renders before the end: `{attempt, reason}`. */
  lipsyncAttempts?: { attempt: number; reason: string }[];
  /** Why the shipped clip is not lip-synced (`fallback` / `skipped`). */
  lipsyncReason?: string | null;
  /** `line_too_long` only: the measured v3 line and the limit it missed, in seconds. */
  lipsyncFit?: { lineSec: number; limitSec: number };
  /** Whether the shipped clip carries the spoken line ("none": no line laid, or the mux failed). */
  dialogueAudio?: "voice" | "none";
  /**
   * #1030 D6: how much faster the muxed dialogue was played to fit the clip (> 1). Null or
   * missing: not sped up, or a clip made before this.
   */
  lipsyncSpeedup?: number | null;
  /**
   * Who spoke. One voice for a lip-synced or single-line clip (#1009 R13, owner decision R3: with its
   * Voice Bible profile and version); a list in script order for a muxed clip with several lines
   * (#1030 D7). `speaker: null` = the narrator voice.
   */
  lipsyncVoice?: Rc3ClipVoice | Rc3LipsyncVoice[] | null;
  /**
   * #1033: set (`rc3-v1`) when `lipsyncVoice` came from the RC3 voice list. Such a clip is
   * compared against every speaker's voice now; an older clip only against a speaker the PD has
   * picked a voice for.
   */
  voiceList?: string | null;
  /**
   * #1041: whose soundtrack the clip ships. `native` = Seedance's own (dialogue, effects),
   * `warp` = the ElevenLabs line warped onto Seedance's timing, `mux` = the plain mux,
   * `silent` = no sound. Missing on a clip made before native audio: read as before.
   */
  audioSource?: Rc3AudioSource | null;
  /** #1041: why the clip is not on Seedance's own audio. */
  nativeReason?: Rc3NativeReason | null;
  /** #1041: the voice reference sent to Seedance per speaker (native single / multi). */
  referenceAudio?: { speaker: string; voiceId: string; url: string }[] | null;
  rawVideoKey?: string;
  lipsyncReportKey?: string | null;
  dialogueTiming?: Rc3DialogueTiming[];
  /** Audio V0/V3: the line's language; V3 flags Latin words that look like romanised Korean. */
  lipsyncLanguage?: {
    primary: string | null;
    secondary: string[];
    flags?: { romanisedKorean?: string[] };
  } | null;
  /** Audio V4: where the word times came from, the alignment loss and the measured onset error. */
  lipsyncTiming?: {
    source: 'alignment' | 'stt' | 'placed-alignment' | 'placed-stt';
    alignmentLoss?: number | null;
    onsetErrorMs?: { medianMs: number; p95Ms: number; words: number } | null;
    /** A line laid outside the checks: its start and end after its mouth's (below 0: before). */
    offMouth?: { startMs: number; pastEndMs: number } | null;
  } | null;
  /** Audio V6: the job's other lines laid in the clip (off-screen), and those that did not fit. */
  dialogueLayers?: {
    mode: 'after_lipsync' | 'closed_mouth';
    placed: { lineId: string; speaker: string; voiceId: string; startSec: number; endSec: number; delivery?: string; directed?: { spoken?: string } | null }[];
    overflow: { lineId: string; speaker: string; reason: string }[];
    error?: string | null;
  } | null;
  /** Audio V5: the shipped clip's audio, measured (warn-only). */
  audioQa?: Rc3AudioQa | null;
  /** Audio V5: the last re-voice of this clip's line (the clip stays done meanwhile). */
  revoice?: {
    status: 'queued' | 'running' | 'done' | 'failed';
    jobId?: string;
    reason?: string | null;
    at?: string;
    error?: { code: string; message: string } | null;
    /** Audit P3.1: the new take was the same audio as before (nothing about the voice changed). */
    unchanged?: boolean;
  } | null;
  /**
   * CC-13: a clip that opens on its keyframe and gets its approved voice afterwards. `needed`: still waiting for it
   * (kept out of the final cut); `failed`: the new voice could not be laid (held from the cut until a re-voice works);
   * `unavailable`: it keeps the voice made with the video (a person should listen before the cut); `done`: voiced.
   * `videoKey` is the render the mark is about.
   */
  voiceAfter?: {
    status: 'needed' | 'failed' | 'unavailable' | 'done';
    videoKey?: string;
    /** False when the re-voice could not be started: the person starts it with Re-voice. */
    queued?: boolean;
    why?: string;
    error?: { code: string; message: string } | null;
  } | null;
  /**
   * CC-13 (owner 2026-12-16): the project's owner (or an admin) listened to the render named here, which needs a listen,
   * and marked its voice checked; written by the server only, cleared by a re-voice or a new draw.
   */
  voiceChecked?: { videoKey: string; by: { id: string; name: string }; at: string } | null;
  /** Audio V4: which fallback shipped when the line could not be synced. */
  lipsyncFallback?: 'talking' | 'closed_mouth' | null;
  /** Audio V2: how the line was voiced: the tagged text, settings and seed (null with a PD tag). */
  /** A shot said by two mouths or more (`rc4_mouth_voice_enabled`): each speaker's voice, and how the ones after the first were directed. */
  lipsyncVoices?: { speaker: string; voiceId: string; directed?: { spoken?: string } | null }[];
  lipsyncDelivery?: {
    spoken: string;
    voiceSettings?: Record<string, number> | null;
    seed?: number;
  } | null;
  startImage: { imageKey: string | null; imageUrl: string | null } | null;
  references: Rc3ClipReference[];
  /**
   * What the shot said when the clip rendered (#1027 S12): one `speaker<TAB>text` line per
   * dialogue beat, `null` for a silent shot. Absent on a clip rendered before it, which is then
   * not compared (`null` is a recorded "no line", so absent and `null` differ).
   */
  spokenLine?: string | null;
  /** Set when this clip was copied from an earlier plan of the run, not rendered (#1027 S15). */
  carriedFrom?: { planId: string } | null;
  /** #1037: the on-screen texts this clip was rendered with; absent reads as `{}`. */
  sceneText?: Record<string, string>;
  /** #1037: the text cards sent with the render. */
  sceneTextRefs?: { itemId: string; text: string; imageRef: string }[];
  /** #1037: the card did not fit the reference limit, so none was sent (shown as a warning). */
  sceneTextNoRoom?: boolean;
  /**
   * #1037 D8: what three frames of the stored clip showed. `ok: true` exact, `false` missing or
   * other writing, `null` could not be read. Absent: no check ran.
   */
  sceneTextCheck?: {
    expected: string[];
    frames: { at: number; seen: string[] }[];
    ok: boolean | null;
  };
  /** Asset IDs with no sheet image, left out of the request. */
  skipped: string[];
  /** The frame and storyboard this clip was made from (staleness pin). */
  frameImageKey: string | null;
  storyboardDigest: string | null;
  seedanceTaskId: string | null;
  submitKey: string | null;
  videoKey: string | null;
  videoUrl: string | null;
  drawnAt: string | null;
  /**
   * #1017: the draw the PD chose for the final cut. Written by the page (merge) and cleared to
   * null by every new draw. Null or missing = the current draw. Valid only when it equals
   * `videoKey` or a `history[].videoKey` (see `rc3ChosenDraw`).
   */
  chosenVideoKey?: string | null;
  history: {
    /** Null for a render that kept no file (a regeneration inside one job). */
    videoKey: string | null;
    videoUrl: string | null;
    taskId: string | null;
    costUsd: number | null;
    drawnAt: string | null;
    /** #1017: this draw's own line data. Missing on entries made before it. */
    lipsyncStatus?: Rc3LipsyncStatus | null;
    dialogueTiming?: Rc3DialogueTiming[] | null;
    /** Owner decision R3: this draw's voice. Missing on entries made before it. */
    lipsyncVoice?: Rc3ClipVoice | null;
  }[];
  jobId: string | null;
  costUsd: number | null;
  totalTokens: number | null;
  latencyMs: number | null;
  error: string | { code?: string; message: string } | null;
}

export type Rc3CutStatus = 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';

/**
 * One export of an RC3 plan (#1017): `.../videoPlans/{planId}/cuts/{jobId}` (the id is the
 * `rc3_cut` job id). Written by the backend; the page only reads it. `leftOut` names the plan's
 * shots that were not in the cut.
 */
/** Batch 7: one scene's sound: an ambience bed, a music cue from the main arc, Foley cues (timed in the cut with the Foley gate, batch 17). */
export interface Rc3SoundScene {
  scene_id: string;
  shot_ids: string[];
  ambience: { key: string; place: string; time: string; prompt: string };
  music: { from: string | null; to: string | null; mood: string; prompt: string } | null;
  foley: { shot_id: string; verb: string; prompt: string }[];
  /** Audio V7: vocal cues (pain, gasps, sobs, breath) from events, reactions and conditions. */
  vocal?: { shot_id: string; entity_id: string; kind: string; event: string | null; delay: number; pan: number }[];
}

export interface Rc3SoundPlan {
  version: number;
  scenes: Rc3SoundScene[];
}

/** Batch 7: what the final cut laid under the picture, or why it shipped unmixed. */
export interface Rc3CutSoundBed {
  mixed: boolean;
  beds?: number;
  music?: number;
  /** Batch 17: Foley cues laid at the moments the clip checks timed. */
  foley?: number;
  rendered?: number;
  reused?: number;
  costUsd?: number;
  error: string | null;
}

/** Audit P0.4: one dialogue beat of the script, as the export carries it. */
export interface Rc3ExportLine {
  beatId: string;
  shotId: string | null;
  inCut: boolean;
  placed: boolean;
  startSec: number | null;
  endSec: number | null;
  truncated: boolean;
  meanVolumeDb: number | null;
  audible: boolean;
  clipAudio: string | null;
}

/** Audit P0.4: the export manifest, from the measured cut and the package's check_final. */
export interface Rc3ExportManifest {
  version: number;
  measured: { durationSec: number | null; fps?: number | null; hasAudio?: boolean };
  length: { measuredSec: number | null; targetSec: number | null; deltaSec?: number; toleranceSec?: number };
  audioMode: 'voiced' | 'silent_draft';
  lines: Rc3ExportLine[];
  silentLines: string[];
  leftOutLines: string[];
  checkFinal: string[];
  codes: string[];
  blocking: string[];
  verdict: 'pass' | 'blocked' | 'draft';
  override: { by: string; reason: string; at: string; codes: string[] } | null;
}

export type Rc3ViewerLevel = 'yes' | 'partly' | 'no';

/**
 * Step 6 story audit, part 4: what a viewer who was told nothing of the story understood of a finished cut, beside the
 * approved story (`mithril-backend/app/core/rc4_first_viewer.py`). It only informs.
 */
export interface Rc3FirstViewerResult {
  version: string;
  inShort: string;
  questionLeft: string;
  happened: { fromSec: number; toSec: number; what: string; why: string; felt: string }[];
  lost: { atSec: number; shotId: string | null; what: string }[];
  scenes: { sceneId: string; fromSec: number; toSec: number; understood: Rc3ViewerLevel; missing: string }[];
  moments: { beatId: string; fromSec: number; shotId: string | null; effect: string; landed: Rc3ViewerLevel; felt: string }[];
  question: { approved?: string | null; left: Rc3ViewerLevel | 'none' };
  breaks: { atSec: number; shotId: string | null; what: string; why: string; cause: 'action' | 'join' | 'words' | 'sound' | 'order' }[];
}

export interface Rc3FirstViewer {
  id: string;
  status: 'running' | 'done' | 'failed';
  startedAt: string;
  finishedAt?: string;
  error: string | null;
  result?: Rc3FirstViewerResult;
}

export interface Rc3Cut {
  id: string;
  status: Rc3CutStatus;
  /** Part 4: the last look of a first viewer at this cut. */
  firstViewer?: Rc3FirstViewer | null;
  /** Audit P0.4: present when the export contract was on; decides whether the cut is final. */
  manifest?: Rc3ExportManifest | null;
  /** 0..1 while rendering. */
  progress: number;
  clipCount: number;
  videoKey: string | null;
  videoUrl: string | null;
  downloadFileName: string | null;
  durationSec: number | null;
  leftOut: string[];
  /** The track and muted shots this export used (#1044 R11); absent on a cut without music. */
  music?: { trackId: string; mutedShotIds: string[] } | null;
  latencyMs: number | null;
  renderSec: number | null;
  error: { code: string; message: string } | null;
  /** Batch 7: present when the sound bed gate was on. */
  soundBed?: Rc3CutSoundBed;
  /** Audio V7: the vocal cues the cut laid, those it could not voice, and whether it mixed. */
  vocalLayer?: {
    cues: number;
    laid: { entityId: string; kind: string; event: string | null; startSec: number; pan: number }[];
    errors: { entityId: string; kind: string; error: string }[];
    mixed: boolean;
    error: string | null;
  } | null;
  /** Audio V6 (test 7): each line of the record against what its clip voiced. */
  dialogueCheck?: { lines: number; issues: { lineId: string; code: string; message: string }[] } | null;
  /** Audio V5: the exported cut's audio, measured (warn-only). */
  audioQa?: Rc3AudioQa | null;
  /** Audio V0: the cut's measured loudness after the master pass, or why it was not set. */
  loudness?: {
    lufs?: number | null;
    truePeak?: number | null;
    lra?: number | null;
    target?: { lufs: number; truePeak: number; lra: number };
    before?: { lufs: number | null; truePeak: number | null };
    mode?: string | null;
    error: string | null;
  };
  /** Batch 18: the J and L cuts made at dialogue boundaries. */
  jlCuts?: {
    /** `captionCarried`: the caption of the part laid across went with it. */
    overlaps: { after: string; before: string; kind: 'J' | 'L'; sec: number; captionCarried?: boolean }[];
    mixed: boolean;
    error: string | null;
  };
  /** Where a shot goes straight on from the one before: how alike the two pictures at the cut are (warn only). */
  seams?: { after: string; before: string; kind: string; similarity: number | null; weak: boolean }[];
  /** Steps 6-7 audit: the dips between two scenes, and the level each clip's sound was brought to. */
  sceneJoins?: { after: string; before: string; dipSec: number }[];
  /** `lines` (the last mix): each line as it was measured and what it was turned up or down by. */
  audioLevels?: {
    shotId: string; lufs: number | null; gainDb: number;
    lines?: { startSec: number; endSec: number; lufs: number | null; gainDb: number }[];
  }[];
  createdBy: string;
  createdAt: Timestamp | null;
}

/** One finding of the RC3 source checks (`mithril-backend/app/core/rc3_source_checks.py`). */
export interface Rc3SourceFinding {
  code: string;
  severity: 'warn' | 'info';
  /** Audit P2: `integrity` = references, IDs and the script writer's declared changes; `evidence` = what the text supports. */
  layer?: 'integrity' | 'evidence';
  /** `story` = about the story reading (01); `script` = about the script (02). */
  stage: 'story' | 'script';
  /** The entry, scene or event the finding is about. */
  subject: string;
  beats: string[];
  paragraphs: string[];
  /** Display names and facts for the message (`name`, `place`, `otherPlaces`, `glossaryName`, `declared`, …). */
  detail: Record<string, unknown>;
}

export interface Rc3SourceChecks {
  version: number;
  purpose: string;
  findings: Rc3SourceFinding[];
  counts: { warn: number; info: number; candidate?: number };
  coverage: { contentParagraphs: number; citedByBeats: number; declaredOnly: number; neither: number } | null;
  /** Audit P2: per beat, what supports it (place status, dialogue class, a step back in the story, unsupported actors). */
  evidence?: Record<string, Rc3BeatEvidence>;
  /** Audit P2: weaker signals for a later semantic check; not shown to the producer. */
  candidates?: Rc3SourceFinding[];
  /** Audit P2: the rule set that made them (`RULES` in the backend module). */
  rules?: string;
  /** Audit P2: the script they were made for (`views.scriptDigest`); null when 02 stopped. A different digest on the run
   * means an edit came after them and they are out of date. Older results have none. */
  scriptDigest?: string | null;
  /** Audit P2: the glossary they were made with; the edit route rechecks only with the same one. */
  glossaryDigest?: string;
  /** Audit P2: checks that could not run on this input (each runs on its own). */
  failed?: string[];
}

export interface Rc3BeatEvidence {
  refs: string[];
  place: 'named' | 'elsewhere' | 'speech' | 'silent' | null;
  dialogue: 'kept' | 'narration' | 'changed' | 'new' | 'other' | 'unquoted' | null;
  orderBack: boolean;
  actorsUnevidenced: string[];
}

export type Rc3SemanticReviewStatus = 'running' | 'done' | 'failed' | 'not_run' | 'superseded';
export type Rc3ReviewSeverity = 'critical' | 'major' | 'minor';
export type Rc3ReviewRepairStage = 'story' | 'script' | 'direction' | 'assets' | 'storyboard' | 'generation' | 'edit';

/** One finding as the model wrote it. `location` is free text. */
export interface Rc3SemanticFinding {
  artifact_id: string;
  location: string;
  observation: string;
  severity: Rc3ReviewSeverity;
  repair_stage: Rc3ReviewRepairStage;
  suggested_fix: string;
}

/**
 * #1059: one meaning review of a run's script: `rc3Runs/{runId}/semanticReviews/{jobId}`. Written by the backend only.
 * Advisory: never part of `checkErrors`, never blocks approval.
 */
export interface Rc3SemanticReview {
  id: string;
  status: Rc3SemanticReviewStatus;
  /** The script it reviewed; another digest on the run means it is out of date. */
  scriptDigest: string;
  trigger: 'auto' | 'manual';
  requestedBy: string;
  provider: string | null;
  model: string | null;
  promptVersion: string | null;
  /** The reply's own status, never the run's. `blocked`: it reviewed nothing. */
  replyStatus: 'ready' | 'review' | 'blocked' | null;
  findings: Rc3SemanticFinding[];
  unverifiedItems: string[];
  issues: Rc3Issue[];
  error: { stage: string | null; code?: string; message: string } | null;
  /** `not_run`: why no review was started (`balance_too_low`, `no_credits`). */
  refusalCode: string | null;
  createdAt: Timestamp | null;
  finishedAt: Timestamp | null;
}

/** Stream B: the five parts of the story a plan gives time to. */
export type Rc3NarrativePart = 'setup' | 'inciting_incident' | 'rising_action' | 'climax' | 'resolution';

/**
 * Stream B: the run doc's `narrativePlan` (backend `rc4_narrative/prompt_view.summary` plus the stage's status). With
 * `status` `fallback` or `skipped` only `status` and `reason` are set: the script was written as without a plan.
 */
export interface Rc3NarrativePlanSummary {
  status: 'ready' | 'repaired' | 'fallback' | 'skipped';
  reason?: string | null;
  targetDurationSec?: number;
  premise?: string;
  centralConflict?: string;
  climax?: { beatId: string; kind: string; event: string; reason: string };
  strategy?: string;
  beatCount?: number;
  onScreenCount?: number;
  compressed?: { events: string[]; into: string }[];
  dropped?: { event: string; reason: string; carriedBy: string | null }[];
  parts?: { part: Rc3NarrativePart; seconds: number }[];
  tradeoffs?: string[];
  /** False when the plan was made but the script used a test prompt without it. */
  sentToScript?: boolean;
}

/** Stream B: the run doc's `narrativeCheck` (backend `rc4_narrative/post_check.check`). */
export interface Rc3NarrativeCheck {
  version: number;
  scriptDigest: string | null;
  warnings: { code: string; beatId?: string; event?: string; carrierEvent?: string; totalSec?: number; targetSec?: number }[];
  beatScenes?: Record<string, string[]>;
  totalSec?: number;
  targetSec?: number | null;
}

/**
 * One RC3 01 -> 02 run: `projects/{projectId}/rc3Runs/{runId}` (runId = backend job id).
 * Written by the backend except `approval`, which only the page writes. `storyPack` and
 * `script` are the package schemas' payloads; the page treats them as opaque JSON.
 */
export interface Rc3Run {
  id: string;
  status: Rc3RunStatus;
  /** Audit P2.2: the script job's phase and ETA. */
  progress?: Rc3JobProgress | null;
  source: {
    partIndex: number | null;
    textDigest: string;
    paragraphCount: number | null;
    s3Key?: string;
    /** How the source was cut into paragraphs; absent on runs made before it was recorded (blank). */
    paragraphSplit?: 'blank' | 'line';
    /** Audit RC3-03: the applied story's revision when the run was submitted; absent on older runs. */
    sourceRevision?: string | null;
  };
  /** Batch 8: the predecessor project whose end state 01 received as previous_state. */
  previousStateFrom?: string;
  /** W1: the PD's timeline per scene, over the derived one (written by the backend). */
  sceneTimelineOverrides?: Record<string, Rc3Timeline>;
  /** W6: each flashback's "as of", set by the PD. */
  sceneTimelineAnchors?: Record<string, { start?: boolean; projectId?: string; sceneId?: string | null }>;
  brief: Record<string, unknown>;
  model: { provider: 'gemini' | 'anthropic'; model: string } | null;
  /** RLM PoC: the analyzer that read the episodes so far for this script (backend `source_analyzer`). Absent when off. */
  sourceAnalyzer?: { analyzer: 'rag' | 'rlm'; status: 'OK' | 'STOPPED' | 'FAILED'; facts: unknown[] };
  storyPack: Record<string, unknown> | null;
  storyIssues: Rc3Issue[];
  script: Record<string, unknown> | null;
  /** Item IDs (`I_…`) each source paragraph tags, by paragraph id. Absent on runs before #999. */
  sourceItemRefs?: Record<string, string[]>;
  /**
   * #1037: written lines found in the script and kept for the PD to correct. Written by the
   * backend only with the gate ON (`[]` when none); absent = the feature never ran on this run.
   */
  sceneText?: Rc3SceneTextEntry[];
  scriptIssues: Rc3Issue[];
  checkErrors: string[];
  /**
   * Where each `checkErrors` code sits: code → scene/beat ids (e.g. `DIALOGUE_SPEAKER_COUNT` →
   * `['S04_B06']`). Codes with no single location are absent. Absent on runs saved before it.
   */
  checkErrorRefs?: Record<string, string[]>;
  /**
   * Dialogue beats the backend turned into quoted narration because no speaker was known; each
   * holds the beat's original values. `[]` when none. Absent on runs saved before it.
   */
  unnamedSpeakerRepairs?: { beatId: string; kind: string; delivery: string; text: string }[];
  /**
   * Audit RC3-06 / RC3-13: the story reading (01) and the script (02) compared with the source paragraphs and the
   * glossary. Warn-only: never part of `checkErrors`, never blocks approval. Absent unless the backend switch
   * `rc3_source_checks_enabled` is on, and on runs made before it.
   */
  sourceChecks?: Rc3SourceChecks | null;
  /**
   * Stream B: how the whole story was read and planned for the chosen length before the script was written (backend
   * `rc4_narrative_plan_enabled`). Absent with the switch off and on older runs.
   */
  narrativePlan?: Rc3NarrativePlanSummary | null;
  /** Stream B: the script compared with that plan. Warn-only; never blocks approval. Absent without a plan. */
  narrativeCheck?: Rc3NarrativeCheck | null;
  views: Rc3Views | null;
  approval: Rc3Approval | null;
  /** The script as the model wrote it. Set by the backend on the first PD edit only (#995). */
  modelScript?: Record<string, unknown> | null;
  /** True once the PD has edited the script. */
  edited?: boolean;
  /** Edit log, oldest first. */
  edits?: Rc3ScriptEdit[];
  calls: Rc3Call[];
  /**
   * #1100 D14: the handler writes `{stage, message}`; the reaper (lost worker) and a job refused at the worker write a
   * plain string (`fail_stage_doc`). Read it through `runErrorText` / `runErrorStage` (`Rc3Script/utils/runDisplay`).
   */
  error: { stage: string | null; message: string } | string | null;
  jobId: string;
  createdBy: string;
  /** The cost cap of the last video plan submitted on this run; pre-fills and auto-starts the next (#1023). */
  lastBudgetUsd?: number | null;
  createdAt: Timestamp | null;
}

// ---------------------------------------------------------------------------
// Account balance and spend limit (#1053)
// The backend works in USD; field names match mithril-backend/app/services/credits.py.
// ---------------------------------------------------------------------------

/** `user_credits/{uid}`. A missing doc, or a missing `granted_usd`, means no grant (S3). */
export interface UserCredits {
  user_id: string;
  total_used_usd: number;
  transaction_count?: number;
  last_updated?: string;
  /** Sum of every grant row (negative grants reduce it). Absent = never granted. */
  granted_usd?: number;
  /** `total_used_usd` at the first grant; spend before it is not counted (S2). */
  baseline_used_usd?: number;
  first_grant_at?: string;
}

/** `user_credits/{uid}/projects/{projectId}` (S5). Missing = 0. */
export interface ProjectSpend {
  project_id: string;
  used_usd: number;
  transaction_count?: number;
  last_updated?: string;
}

/** `credit_transactions/{id}`. Rows written before #1053 have no balance fields. */
export interface CreditTransaction {
  id: string;
  user_id: string;
  project_id: string;
  job_id: string;
  job_type: string;
  provider_id: string;
  cost_usd: number;
  created_at: string;
  estimated?: boolean;
  used_after_usd?: number;
  /** `null` when the account has no grant; absent on old rows and on the batch fallback. */
  balance_after_usd?: number | null;
}

/** `credit_grants/{id}` (S1). `amount_usd` may be negative. */
export interface CreditGrant {
  id: string;
  user_id: string;
  amount_usd: number;
  note: string;
  granted_by: string;
  created_at: string;
}

/** One entry of `GET /api/v1/credits/balances`. */
export interface AccountBalance {
  user_id: string;
  granted_usd: number | null;
  total_used_usd: number;
  baseline_used_usd: number | null;
  balance_usd: number | null;
}

/** Spend refusal body (HTTP 402) from `rc3_spend.enforce_spend`. */
export type SpendRefusalCode = 'balance_too_low' | 'no_credits';
export interface SpendRefusal {
  code: SpendRefusalCode;
  message: string;
  balanceUsd: number | null;
  estimateUsd: number;
}

/** One charge in the panel: every ledger row of a job, summed (S6). */
export interface GroupedCharge {
  jobId: string;
  projectId: string;
  jobType: string;
  deductedUsd: number;
  /** Balance before the job's charges; `null` when the rows carry no balance. */
  beforeUsd: number | null;
  /** Balance after the job's latest charge; `null` when the rows carry no balance. */
  afterUsd: number | null;
  estimated: boolean;
  createdAt: string;
}

// --- RC3 final approval (#1105) ----------------------------------------------------------------

export type Rc3FinalApprovalPinKind = 'script' | 'direction' | 'storyboard' | 'frame' | 'draw';

/** One thing a final approval was made from, and its pinned state. */
export interface Rc3FinalApprovalPin {
  kind: Rc3FinalApprovalPinKind;
  id: string;
  pin: string;
}

/** A PD's approval of one finished cut as its story part's final video. Written only by the server. */
export interface Rc3FinalApproval {
  kind: 'approve';
  partIndex: number;
  cut: {
    runId: string;
    directionId: string;
    storyboardId: string;
    planId: string;
    cutId: string;
    videoKey: string;
    videoUrl: string;
    durationSec: number | null;
  };
  /** The cut doc's `createdAt`. */
  cutMadeAt: Timestamp;
  pins: Rc3FinalApprovalPin[];
  pinsHash: string;
  approvedBy: { id: string; name: string };
  approvedAt: Timestamp;
  /** Export-check codes present at approval (`shots_left_out`, `clips_stale`). */
  codes: string[];
  reason: string | null;
  reasonFrom: 'approval' | 'accept' | null;
  /** The record it replaced. */
  supersedes: string | null;
}

/** `projects/{p}/rc3FinalApprovals/part_{n}`: the current approval of one story part. */
export interface Rc3FinalApprovalHead {
  /** Doc ID, `part_{n}`. */
  id: string;
  partIndex: number;
  currentRecordId: string | null;
  /** Copy of the current approve record; `null` after a withdrawal. */
  current: Rc3FinalApproval | null;
  updatedAt: Timestamp | null;
}

/** What the page shows of a final approval that no longer holds (`{kind, id?}`, spec section 5). */
export interface Rc3FinalApprovalChange {
  kind: string;
  id?: string;
}
