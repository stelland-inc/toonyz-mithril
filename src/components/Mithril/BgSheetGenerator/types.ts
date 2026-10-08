// In-memory types (used during session)
export interface GeneratedImage {
  angle: string;
  /**
   * Canonical English prompt — this is the text submitted to the image
   * provider, so it must never hold Korean (#803).
   */
  prompt: string;
  /** Korean the director typed, kept for redisplay. `prompt` stays canonical. */
  promptSourceKo?: string;
  imageBase64: string;  // For newly generated images (before S3 upload)
  imageUrl?: string;    // For S3 URLs (after upload or when loaded)
  isGenerating: boolean;
  isPromptOpen?: boolean;      // Whether prompt editor is expanded
  isActive?: boolean;          // Whether frame is active (default true)
  csvContext?: string;         // Context from CSV import
}

// Spatial analysis of a reference image
export interface ReferenceAnalysis {
  floorType: string;
  rightObject: string;
  leftObject: string;
  rearObject: string;
  ceilingObject: string;
  topLeftObject: string;
  topRightObject: string;
}

export interface Background {
  id: string;
  name: string;
  description: string;
  images: GeneratedImage[];
  referenceImageBase64?: string;       // Master reference image (in-memory before S3 upload)
  referenceImageUrl?: string;          // Master reference image S3 URL (after upload or when loaded)
  referenceAnalysis?: ReferenceAnalysis; // Spatial analysis of reference
  plannedPrompts?: string[];           // Array of 9 prompts (N-1 to N-9)
  isSequentiallyGenerating?: boolean;  // Whether batch generation is running
  partIndex?: number;                  // Which storyboard part this background belongs to (0-based)
  matchedLocationId?: string;          // L_ id from IdConverter glossary, if matched
  isReusable?: boolean;                // Loaded from an existing sheet for this L_ id — skip regeneration
  locationNumber?: string;             // Storyboard "N" of an "N-M" backgroundId slot (#768)
  descriptionSourceKo?: string;        // Korean source for translate-on-save description (#803)
  isFavorite?: boolean;                // Starred: pinned to the top of the list
}

// Legacy type - kept for backward compatibility
export interface BgSheetResult {
  backgrounds: Background[];
  styleKeyword: string;
  backgroundBasePrompt: string;
}

// Metadata types for Firestore (without base64 data - images stored in S3)
export interface GeneratedImageMetadata {
  angle: string;
  prompt: string;
  promptSourceKo?: string;   // Korean source for the translate-on-save view prompt (#803)
  imageId: string; // Reference to S3 image
}

export interface BackgroundMetadata {
  id: string;
  name: string;
  description: string;
  partIndex?: number;                  // Which storyboard part this background belongs to (0-based)
  images: GeneratedImageMetadata[];
  referenceImageUrl?: string;          // S3 URL for master reference image
  referenceAnalysis?: ReferenceAnalysis; // Spatial analysis of reference
  plannedPrompts?: string[];           // Array of 9 prompts
  pushedToAssets?: boolean;
  pushedAngles?: string[];             // Individual angles pushed to assets
  locationNumber?: string;             // Storyboard "N" of an "N-M" backgroundId slot (#768)
}

export interface BgSheetResultMetadata {
  backgrounds: BackgroundMetadata[];
  styleKeyword: string;
  backgroundBasePrompt: string;
}

export interface AnalysisResult {
  backgrounds: Omit<Background, "id" | "images">[];
}
