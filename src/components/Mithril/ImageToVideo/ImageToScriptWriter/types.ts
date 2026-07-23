// Structured per-panel camera composition (shared with the analyze-storyboard API route)
export type ShotSize = 'ECU' | 'CU' | 'MCU' | 'MS' | 'MLS' | 'WS' | 'EWS';
export type CameraAngle = 'low' | 'eye-level' | 'high' | 'birds-eye' | 'worms-eye' | 'dutch';
export type SubjectPlacement = 'left' | 'center' | 'right' | 'foreground' | 'background';
export type ImpliedMovement =
  | 'static'
  | 'push-in'
  | 'pull-out'
  | 'pan-left'
  | 'pan-right'
  | 'tilt-up'
  | 'tilt-down'
  | 'handheld'
  | 'whip-pan'
  | 'crane';
export type CutTransition = 'new-setup' | 'match-cut' | 'continuous' | 'reverse' | 'jump-cut';

export interface CameraComposition {
  shotSize: ShotSize;
  angle: CameraAngle;
  framing: string;
  subjectPlacement: SubjectPlacement[];
  confidence: number;
  impliedMovement: ImpliedMovement;
  transitionFromPrev: CutTransition;
}

// Continuity data for each clip in the storyboard
export interface Continuity {
  story: string;
  storyDetailKo?: string;
  /** Per-clip causal narrative emitted by the Pass A action-script pass (#647). */
  clipNarrative?: string;
  storyGroupLabel?: string;
  storyGroupSize?: number;
  imagePrompt: string;
  imagePromptEnd?: string;
  videoPrompt: string;
  videoApi?: string;
  pixAiPrompt?: string;
  soraVideoPrompt: string;
  veoVideoPrompt?: string;
  dialogue: string;
  dialogueEn: string;
  sfx: string;
  sfxEn: string;
  bgm: string;
  bgmEn: string;
  length: string;
  accumulatedTime: string;
  backgroundPrompt: string;
  backgroundId: string;
  referenceImage?: string;
  referenceImageIndex?: number;
  referenceImageUrl?: string; // S3 URL if user uploaded a custom reference image (persisted)
  refFileName?: string;
  facePresent?: boolean;
  panelCoordinates?: number[];
  cameraComposition?: CameraComposition;
}

// Voice prompt for character voice guide
export interface VoicePrompt {
  promptKo: string;
  promptEn: string;
}

// Scene containing multiple clips
export interface Scene {
  sceneTitle: string;
  /** Continuous action-line prose emitted by the Pass A action-script pass (#647). */
  actionScript?: string;
  clips: Continuity[];
}

// Full generation result
export interface GenerationResult {
  scenes: Scene[];
  voicePrompts: VoicePrompt[];
}

// Genre preset configuration
export interface GenrePreset {
  id: string;
  name: string;
  description: string;
  story: string;
  image: string;
  video: string;
  sound: string;
}

// Generation conditions
export interface GenerationConditions {
  story: string;
  image: string;
  video: string;
  sound: string;
}

// Style guide prompts
export interface StyleGuides {
  image: string;
  video: string;
}

// Additional instruction fields (file-uploadable specs)
export interface GenerationInstructions {
  custom: string;      // Story flow instructions
  background: string;  // Background ID spec
  negative: string;    // Negative prompts (absolute prohibitions)
  video: string;       // Video prompt rules spec
}

// Configuration state
export interface ScriptWriterConfig {
  genre: string;
  sourceText: string;
  conditions: GenerationConditions;
  guides: StyleGuides;
  instructions: GenerationInstructions;
}

// UI state
export interface ScriptWriterUI {
  showConditions: boolean;
  showGuides: boolean;
}

// Processing state
export interface ScriptWriterProcessing {
  isGenerating: boolean;
  isSplitting: boolean;
}

// Panel data from ImageSplitter or imported
export interface PanelData {
  id: string;
  imageBase64: string;
  label: string;
  cameraComposition?: CameraComposition;
}

// Panel payload sent to the API (URL or base64, not both)
export interface PanelPayload {
  id: string;
  label: string;
  imageBase64?: string;
  imageUrl?: string;
}

// Complete state shape
export interface ScriptWriterState {
  config: ScriptWriterConfig;
  ui: ScriptWriterUI;
  processing: ScriptWriterProcessing;
  mangaImages: string[]; // Converted base64 images
  mangaImageFiles: (File | string)[]; // Original files/strings before conversion
  result: GenerationResult | null;
}
