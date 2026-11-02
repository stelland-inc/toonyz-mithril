// ============================================
// ImageGenerator Types (Stage 6)
// ============================================

import type { PromptReadingTranslation } from '../hooks/usePromptReadingTranslation';
import type { FrameReferenceSnapshot } from '../services/firestore/types';

export type ImageGenAspectRatio = '1:1' | '16:9' | '9:16';
export type ImageGenFrameStatus = 'pending' | 'generating' | 'completed' | 'failed' | 'retrying';

/**
 * Regenerate mode picked from the 재생성 dropdown (#597).
 * - 'full'    — rebuild the whole image from the (possibly edited) prompt
 * - 'partial' — inpaint: mask a region and rewrite only that region
 */
export type RegenerateMode = 'full' | 'partial';

/**
 * Image variant for storing multiple generated versions
 */
export interface ImageVariant {
  id: string;
  imageRef: string; // S3 URL
  prompt: string;
  createdAt: number;
}

/**
 * A single frame in the ImageGenerator storyboard
 */
export interface ImageGenFrame {
  id: string; // UUID for React key and state matching
  sceneIndex: number; // From storyboard scene
  clipIndex: number; // From storyboard clip
  partIndex?: number; // Which storyboard part this frame belongs to (0-based)
  /** #967: stable identity of the storyboard clip; joins the frame to its adaptation clip's character roster. */
  clipUid?: string;
  /** #967: the references of the latest image job for this frame; undefined on frames from before it was recorded. */
  references?: FrameReferenceSnapshot[];
  frameLabel: string; // e.g., "1A", "1B", "2"
  frameNumber: string; // e.g., "001", "001A", "002"
  shotGroup: number; // Grouping for UI display

  // Generation prompts
  prompt: string; // Main image prompt (canonical English — what the provider gets)
  /**
   * #804: the director's own Korean for `prompt`, set when they edit this
   * frame while the UI language is Korean. Display/redisplay only — it is
   * never sent to a provider and never replaces `prompt`.
   */
  promptSourceKo?: string | null;
  /** #597: narration/story text from the storyboard clip, shown in the card's 스토리 box */
  story: string;
  backgroundId: string; // Reference to BgSheet background
  refFrame: string; // Reference to another frame's label
  attentionLabel?: string; // "Device" | "Action" | "Expression" | "Mood"

  // Generated image
  imageUrl: string | null; // S3 URL of generated image
  imageBase64: string | null; // Temp base64 before S3 upload
  imageUpdatedAt?: number; // Timestamp for cache busting
  status: ImageGenFrameStatus;
  isLoading: boolean;
  error?: string;

  // Remix features
  remixPrompt: string;
  remixImageUrl: string | null;
  remixImageBase64: string | null;

  // Drawing edits
  hasDrawingEdits: boolean;
  editedImageUrl: string | null;

  // Inpaint
  inpaintedImageUrl: string | null;
}

/**
 * Settings for ImageGenerator
 */
export interface ImageGenSettings {
  stylePrompt: string;
  aspectRatio: ImageGenAspectRatio;
  styleId?: string; // Directing style preset id (e.g. "wkw-itmfl")
  // Korean source text for the translate-on-save style prompt field (#803).
  // `stylePrompt` stays canonical (English).
  stylePromptSourceKo?: string;
}

/**
 * Character asset reference (from Prop Designer)
 */
export interface CharacterAssetRef {
  id: string;
  name: string;
  imageUrl: string; // Design sheet or reference image URL
  modes?: {
    id: string;
    name: string;
    imageUrl: string;
  }[];
}

/**
 * Spatial analysis of a background reference image (mirrors BgSheetGenerator/types.ts)
 */
export interface BackgroundReferenceAnalysis {
  floorType: string;
  rightObject: string;
  leftObject: string;
  rearObject: string;
  ceilingObject: string;
  topLeftObject: string;
  topRightObject: string;
}

/**
 * Background asset reference (from Stage 6)
 */
export interface BackgroundAssetRef {
  id: string;
  name: string;
  description?: string;
  referenceAnalysis?: BackgroundReferenceAnalysis;
  partIndex?: number;
  locationNumber?: string; // Storyboard "N" of an "N-M" backgroundId slot (#768)
  masterImageRef?: string; // Location master image; fallback when an angle view was never generated
  angles: {
    angle: string;
    imageRef: string;
  }[];
}

/**
 * Locally uploaded asset (supports lazy loading - base64 loaded on-demand)
 */
export interface LocalAssetRef {
  id: string;
  name: string;
  base64?: string; // Loaded on-demand, not at page load
  mimeType: string;
  category: "character" | "background";
  imageUrl?: string; // S3 URL for lazy loading
  isRemoved?: boolean; // Marks original asset as intentionally removed/hidden
}

/**
 * Result metadata for Stage 6 (saved to context and Firestore)
 */
export interface ImageGenResultMetadata {
  frames: ImageGenFrameMetadata[];
  settings: ImageGenSettings;
  createdAt: number;
}

/**
 * Frame metadata (without base64 data)
 */
export interface ImageGenFrameMetadata {
  id: string;
  sceneIndex: number;
  clipIndex: number;
  partIndex?: number;
  frameLabel: string;
  frameNumber: string;
  shotGroup: number;
  prompt: string;
  /** #804 — see `ImageGenFrame.promptSourceKo`. */
  promptSourceKo?: string | null;
  story?: string;
  backgroundId: string;
  refFrame: string;
  attentionLabel?: string;
  imageRef: string; // S3 URL
  status: ImageGenFrameStatus;
  remixPrompt: string;
  remixImageRef: string | null;
  editedImageRef: string | null;
  inpaintImageRef: string | null;
}

/**
 * Props for FrameCard component
 */
export interface FrameCardProps {
  frame: ImageGenFrame;
  onPromptChange: (id: string, value: string) => void;
  onBgChange: (id: string, value: string) => void;
  onRefChange: (id: string, value: string) => void;
  onGenerate: (id: string) => void;
  /** Use a user-picked image file as the frame's image instead of generating one.
   *  The upload button is hidden when omitted. */
  onUpload?: (id: string, file: File) => void;
  onEdit: (id: string) => void;
  /** #597: omit to hide 부분 재생성 — the legacy direct-API path has no inpaint job queue */
  onInpaint?: (id: string) => void;
  onUseInpaint?: (id: string) => void;
  onDownload: (id: string, isRemix?: boolean) => void;
  onOpenModal: (url: string) => void;
  /** Opens the focused single-cut editor (image + chat-style remix panel). */
  onOpenEditor?: (id: string) => void;
  isBatchRunning: boolean;
  isInpainting?: boolean;
  globalIdx: number;
  characterAssets: CharacterAssetRef[];
  /**
   * #804 reading layer. Instantiated once by the parent for the whole frames
   * grid so the IntersectionObserver and request batching are shared across
   * cards. Omit to keep the editor in English.
   */
  readTranslation?: PromptReadingTranslation;
  /** Persists the Korean the director actually typed, or clears it with null. */
  onPromptSourceKoChange?: (id: string, value: string | null) => void;
  /** Needed to translate a Korean edit back to English on save. */
  projectId?: string;
  /** #967: character tokens in the prompt or clip roster that have no sheet; shown as a warning under the references. */
  missingSheets?: string[];
}

/**
 * Props for DrawingModal component
 */
export interface DrawingModalProps {
  isOpen: boolean;
  onClose: () => void;
  imageUrl: string;
  onSave: (editedImageBase64: string) => void;
}

/**
 * Props for ImageModal component
 */
export interface ImageModalProps {
  isOpen: boolean;
  imageUrl: string;
  onClose: () => void;
}

/**
 * Image generation request payload
 */
export interface GenerateImageRequest {
  prompt: string;
  stylePrompt: string;
  aspectRatio: ImageGenAspectRatio;
  backgroundId?: string;
  characterRefs?: string[]; // Character IDs detected in prompt
  refFrameImageUrl?: string; // Reference frame image URL
  customApiKey?: string;
}

/**
 * Image generation response
 */
export interface GenerateImageResponse {
  success: boolean;
  imageBase64?: string;
  mimeType?: string;
  error?: string;
}
