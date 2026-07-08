// Character palette types
export interface CharacterColorEntry {
  id: string;
  role: string;   // "Hair", "Skin", "Outfit", "Eyes", etc.
  hex: string;
}

export interface CharacterPalette {
  id: string;
  name: string;
  description?: string;
  referenceBase64?: string;   // in-memory only, not persisted to Firestore
  referenceS3Url?: string;
  sheetS3Url?: string;        // clean generated sheet; preferred color reference over raw crop
  referenceMimeType?: string;
  colors: CharacterColorEntry[];
}

// Aspect ratio options for output
export enum AspectRatio {
  Original = "original",
  Square = "1:1",
  Landscape = "16:9",
  Portrait = "9:16",
  Standard = "4:3",
  Wide = "3:4"
}

// Processing status for each panel
export enum ProcessingStatus {
  Idle = "idle",
  Pending = "pending",
  Success = "success",
  Error = "error",
}

// Individual panel data structure
export interface PanelData {
  id: string;
  file?: File; // optional — restored panels fetch lazily
  previewUrl: string;
  fileName: string;
  status: ProcessingStatus;
  resultUrl?: string;
  error?: string;
  timeOfDay?: string;
  originalImageRef?: string; // S3 URL for original image (persistence)
  characterIds?: string[]; // opt-in: narrows the cast sent for this panel; empty/undefined = full cast
}

// Reference image for color extraction (character sheets)
export interface ReferenceImage {
  id: string;
  file?: File; // optional — restored refs fetch lazily
  previewUrl: string;
  base64: string;
  mimeType: string;
  s3Url?: string; // S3 URL for persistence
}

// App configuration
export interface PanelColorizerConfig {
  targetAspectRatio: AspectRatio;
  // When false (default), per-character reference images (sheet/crop) are NOT sent
  // to the colorizer — only the hex palette text + color swatch, which are
  // view-invariant and cannot be redrawn into the output. Reference images are
  // perspective-fragile and prone to being hallucinated into the result, so they
  // are opt-in. Solo-character panels always skip the image regardless (no ambiguity).
  includeCharacterReferenceImages?: boolean;
}

// Processing progress tracker
export interface ProcessingProgress {
  current: number;
  total: number;
}

// Complete state shape for the Panel Colorizer
export interface PanelColorizerState {
  fileLibrary: Record<string, File>;
  panels: PanelData[];
  referenceImages: ReferenceImage[];
  characters: CharacterPalette[];
  globalPrompt: string;
  config: PanelColorizerConfig;
  isProcessing: boolean;
  progress: ProcessingProgress;
}

// Action types for reducer
export type PanelColorizerAction =
  | { type: 'ADD_FILES_TO_LIBRARY'; files: File[] }
  | { type: 'ADD_PANELS'; panels: PanelData[] }
  | { type: 'REMOVE_PANEL'; id: string }
  | { type: 'UPDATE_PANEL'; id: string; updates: Partial<PanelData> }
  | { type: 'SET_PANEL_CHARACTERS'; id: string; characterIds: string[] }
  | { type: 'SET_PANELS_CHARACTERS'; ids: string[]; characterIds: string[] }
  | { type: 'SET_REFERENCE_IMAGES'; images: ReferenceImage[] }
  | { type: 'ADD_REFERENCE_IMAGES'; images: ReferenceImage[] }
  | { type: 'REMOVE_REFERENCE_IMAGE'; id: string }
  | { type: 'SET_CHARACTERS'; characters: CharacterPalette[] }
  | { type: 'ADD_CHARACTER'; character: CharacterPalette }
  | { type: 'UPDATE_CHARACTER'; id: string; patch: Partial<CharacterPalette> }
  | { type: 'REMOVE_CHARACTER'; id: string }
  | { type: 'ADD_CHARACTER_COLOR'; characterId: string; color: CharacterColorEntry }
  | { type: 'UPDATE_CHARACTER_COLOR'; characterId: string; colorId: string; patch: Partial<CharacterColorEntry> }
  | { type: 'REMOVE_CHARACTER_COLOR'; characterId: string; colorId: string }
  | { type: 'SET_GLOBAL_PROMPT'; prompt: string }
  | { type: 'SET_CONFIG'; config: Partial<PanelColorizerConfig> }
  | { type: 'SET_PROCESSING'; isProcessing: boolean }
  | { type: 'SET_PROGRESS'; progress: ProcessingProgress }
  | { type: 'CLEAR_PANELS' }
  | { type: 'RESET_STATE' };
