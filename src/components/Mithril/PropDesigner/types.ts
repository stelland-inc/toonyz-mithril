/**
 * PropDesigner Types
 *
 * Types for the Prop Designer stage (Stage 5) which detects and manages
 * recurring props/objects from storyboard data.
 */

// Category for detected IDs
export type PropCategory = 'character' | 'object';

// Context where a prop appears in the storyboard
export interface PropContext {
  clipId: string; // e.g., "1-1", "2-3"
  text: string; // The text snippet where the ID appears
  refFileName?: string; // Reference image filename from CSV column Q
}

// Detected ID from storyboard text (before full prop analysis)
export interface DetectedId {
  id: string; // The UPPERCASE_ID (e.g., "GOLDEN_SWORD", "MAGIC_AMULET")
  category: PropCategory;
  clipIds: string[]; // Where it appears (e.g., ["1-1", "2-3"])
  contexts: PropContext[];
  occurrences: number; // Total count across all clips
}

// Full prop definition after AI analysis
export interface Prop {
  id: string;
  name: string; // Display name (e.g., "Golden Sword")
  category: PropCategory;

  // Descriptions
  description: string; // English visual description
  descriptionKo: string; // Korean purpose/context description
  csvDescription?: string; // Description from CSV Character ID List

  // Appearance tracking
  appearingClips: string[]; // Clip IDs where prop appears
  contextPrompts: PropContext[]; // Context snippets from storyboard

  // Design sheet generation
  designSheetPrompt: string;
  designSheetImageBase64?: string; // For newly generated images
  designSheetImageUrl?: string; // S3 URL for persisted images
  isGenerating: boolean;

  // Animation sheet generation (#547, characters only). Per-project mouth/motion/
  // lighting sheet anchored on the identity (design) sheet image.
  animationSheetPrompt?: string;
  animationSheetImageBase64?: string;
  animationSheetImageUrl?: string;
  animationSheetIsGenerating?: boolean;

  // Reference image support (user can upload) - supports multiple images
  referenceImageBase64?: string; // Legacy: single image
  referenceImageUrl?: string; // Legacy: single URL
  referenceImages?: string[]; // NEW: Array of base64 or URLs for multiple references

  // Character metadata (for Easy Mode)
  age?: string;
  gender?: string;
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

  // The prop's own `description` as it was just before being linked to a master.
  // While linked, `description` is replaced by the master's canonical appearance
  // seed (master = single source of truth); this preserves the original so
  // unlinking can restore it. Undefined when not (and never) linked.
  descriptionBeforeMaster?: string;

  // Style consistency — runtime-only (from job doc, not written to PropDocument)
  runId?: string;
  styleScore?: number;
  stylePass?: boolean;
  styleDrift?: string;
  styleReason?: string;
  styleAttempt?: number;
  styleAnchorsUsed?: string[];
  styleAttempts?: Array<{
    attempt_number: number;
    prompt: string;
    output_url: string;
    style_score: number;
    style_pass: boolean;
    drift_description: string;
  }>;
}

// Detection session - each detection creates a new session
export interface DetectionSession {
  id: string;
  name: string; // e.g. "Character Sheet #1", "Object Sheet #2"
  type: PropCategory;
  props: Prop[];
  timestamp: number;
  isMinimized: boolean;
}

// Metadata stored in context for navigation persistence
export interface PropMetadata {
  id: string;
  name: string;
  category: PropCategory;
  description: string;
  descriptionKo: string;
  csvDescription?: string;
  appearingClips: string[];
  contextPrompts?: PropContext[];
  designSheetPrompt: string;
  designSheetImageRef: string; // S3 URL
  animationSheetPrompt?: string;
  animationSheetImageRef?: string; // S3 URL (#547)
  referenceImageRef?: string; // S3 URL (legacy single)
  referenceImageRefs?: string[]; // S3 URLs (multiple references)

  // Character metadata
  age?: string;
  gender?: string;
  hairColor?: string;
  hairStyle?: string;
  eyeColor?: string;
  dominantOutfitColor?: string;
  expression?: string;
  personality?: string;
  role?: string;

  // Variant info
  isVariant?: boolean;
  variantDetails?: string;
  variantVisuals?: string;

  // Asset approval
  pushedToAssets?: boolean;

  // Explicit human-confirmed link to a series-scoped character master (#443).
  masterCharacterId?: string;

  // Original description saved before a master replaced it; restored on unlink.
  descriptionBeforeMaster?: string;
}

// Settings for the PropDesigner stage
export interface PropDesignerSettings {
  styleKeyword: string;
  propBasePrompt: string;
  genre: string;
}

// Session metadata for persistence
export interface DetectionSessionMetadata {
  id: string;
  name: string;
  type: PropCategory;
  props: PropMetadata[];
  timestamp: number;
}

// Complete result metadata for context
export interface PropDesignerResultMetadata {
  props: PropMetadata[];
  settings: PropDesignerSettings;
  detectedIds: DetectedId[];
  manualIds?: Array<{id: string; category: PropCategory}>;
  sessions?: DetectionSessionMetadata[];
}

// State managed in MithrilContext
export interface PropDesignerState {
  isAnalyzing: boolean;
  error: string | null;
  props: Prop[];
  detectedIds: DetectedId[];
  settings: PropDesignerSettings;
}

// Character keywords for auto-categorization
export const CHARACTER_KEYWORDS = [
  'AREL',
  'DAMAN',
  'KANIA',
  'MIRA',
  'ELARA',
  'THORIN',
  'SOLDIER',
  'GUARD',
  'KING',
  'QUEEN',
  'PRINCE',
  'PRINCESS',
  'VILLAGER',
  'HORSE',
  'DOG',
  'CAT',
  'BIRD',
  'ANIMAL',
  'MONSTER',
  'CREATURE',
  'BOY',
  'GIRL',
  'MAN',
  'WOMAN',
  'HERO',
  'VILLAIN',
  'PROTAGONIST',
  'ANTAGONIST',
] as const;

// ID detection regex pattern
export const ID_PATTERN = /\b[A-Z][A-Z0-9_]{2,}\b/g;

// Helper function to categorize an ID based on keywords
export function categorizeId(id: string, characterKeywords: string[] = CHARACTER_KEYWORDS as unknown as string[]): PropCategory {
  const isCharacter = characterKeywords.some((kw) => id.includes(kw));
  return isCharacter ? 'character' : 'object';
}

// Design sheet prompt templates
export function getObjectDesignSheetPrompt(
  prop: { name: string; description: string },
  genre: string,
  styleKeyword: string
): string {
  return `anime 2d style white background. 2d anime white product sheet of ${prop.name} in ${genre} setting, ${prop.description}, front view, side view, top view, high quality, character design sheet style, shading detail, no text. Style: ${styleKeyword}. No vfx or visual effects, no dust particles`;
}

/**
 * Shared complete-design-sheet layout for character sheets (#547).
 *
 * The series-wide visual anchor, now a single self-contained sheet (23 panels,
 * verified one-shot on gemini-3-pro-image-preview): a 5-view turnaround, 5
 * expressions, 5 mouth shapes, 4 motion poses, and 3 lighting variants, plus a
 * [DO NOT CHANGE] stamp and bilingual (KO/EN) panel labels. This replaces the
 * old separate identity + animation sheets. Written as flattened prose rather
 * than a rigid multi-section block to avoid the gemini-3-pro-image-preview
 * image-to-image 400 that triggers on long/over-structured prompts.
 */
export function buildCharacterIdentitySheetPrompt(args: {
  name: string;
  description: string;
  genre: string;
  lockedAttrs?: string;
}): string {
  const { name, description, genre } = args;
  const desc = description.trim();
  const lockList = args.lockedAttrs?.trim()
    ? args.lockedAttrs.trim()
    : "hair color, eye color, and core costume design (ornaments, patterns, signature colors)";
  return `2d anime character complete design sheet on a clean white background for "${name}", using the reference image as the exact visual anchor — do not invent a new outfit or design. Arrange all panels on a strict, evenly-spaced grid; each panel in its own separate cell, no overlaps, no insets on top of other panels. Row one, a turnaround of the same character in one consistent outfit and proportions: front, left side, right side, back, and a solid black silhouette. Row two, five face close-ups with these expressions: smile, surprise, angry, sad, and worried. Row three, five face close-ups showing mouth shapes A, E, I, O, and U. Row four, four full-body motion poses — walking, running, sitting, jumping — followed by the same standing pose under three lighting conditions: daylight, backlit, and night. The three lighting panels are full body only, identical pose, differing only in light. Label every panel in both Korean and English. Stamp a small "[DO NOT CHANGE / 변경 금지]" note into a corner listing what is locked: ${lockList}. Keep hair, eye color, facial features, outfit, and proportions identical across every panel. Do not add any props, bags, accessories, or objects that are not in the reference image or description.${desc ? ` ${desc}` : ""} ${genre}.`;
}

/**
 * True when a character prompt is already the #547 identity sheet (it instructs a
 * "full turnaround"). Anything else — a legacy 3-view prompt from the detect route,
 * a raw master-appearance seed on a linked character, or an empty value — is NOT an
 * identity sheet and should be upgraded at creation and generate time, so the sheet
 * is consistent no matter which path (detection, master link, easy mode) seeded it.
 */
export function isIdentitySheetPrompt(prompt: string | undefined | null): boolean {
  return Boolean(prompt && prompt.toLowerCase().includes("full turnaround"));
}

/**
 * Animation sheet layout (#547, per-project). Anchored on the identity sheet image,
 * so it inherits the locked look. Kept concise — this path is always image-to-image
 * (anchored on the identity sheet) where verbose prompts risk the 400 gotcha.
 */
export function getCharacterAnimationSheetPrompt(
  prop: { name: string; description?: string },
  genre: string
): string {
  const desc = prop.description?.trim() ? ` ${prop.description.trim()}` : "";
  return `2d anime character animation sheet on a clean white background, the same character as the reference identity sheet. Keep the face, hair, eye color, and outfit identical to the reference. Arrange all panels on a strict, evenly-spaced grid of two rows with seven cells each. Each panel occupies its own separate cell — panels must never overlap, and never place an inset or close-up on top of another panel. Row one, seven face close-ups showing mouth shapes A, E, I, O, U, talking, and closed. Row two, seven full-body poses: idle, walk, run, and wind, then the same standing pose under three lighting conditions — daylight, backlit, and night or magic light. The three lighting panels are full body only, identical pose, differing only in light — do not add any face close-up in the lighting panels, and render all three as distinct cells. Label every panel in both Korean and English. Do not add props or accessories not shown in the reference.${desc} ${genre}.`;
}

export function getCharacterDesignSheetPrompt(
  prop: { name: string; description: string; csvDescription?: string },
  genre: string,
  styleKeyword: string
): string {
  // Helper to ensure text ends with period
  const ensurePeriod = (text: string): string => {
    const trimmed = text.trim();
    return trimmed.endsWith('.') ? trimmed : `${trimmed}.`;
  };

  const csvDesc = prop.csvDescription?.trim() ? ensurePeriod(prop.csvDescription) : "";
  const visualDesc = prop.description ? ensurePeriod(prop.description) : "";
  const description = [csvDesc, visualDesc].filter(Boolean).join(" ");
  return buildCharacterIdentitySheetPrompt({ name: prop.name, description, genre });
}

// Easy Mode template for character design sheet
export function getEasyModeCharacterPrompt(
  prop: {
    name: string;
    description: string;
    csvDescription?: string;
    age?: string;
    gender?: string;
    hairColor?: string;
    hairStyle?: string;
    eyeColor?: string;
    dominantOutfitColor?: string;
    expression?: string;
    personality?: string;
    role?: string;
  },
  genre?: string
): string {
  const genreText = genre || "Modern";

  // Helper to ensure text ends with period
  const ensurePeriod = (text: string): string => {
    const trimmed = text.trim();
    return trimmed.endsWith('.') ? trimmed : `${trimmed}.`;
  };

  // If we have CSV description, use it with visual description
  if (prop.csvDescription && prop.csvDescription.trim()) {
    const csvDesc = ensurePeriod(prop.csvDescription);
    const visualDesc = prop.description ? ensurePeriod(prop.description) : '';
    return buildCharacterIdentitySheetPrompt({
      name: prop.name,
      description: `${csvDesc} ${visualDesc}`.trim(),
      genre: genreText,
    });
  }

  // Otherwise build from Easy Mode metadata
  const age = prop.age || "20";
  const gender = prop.gender || "Female";
  const hairColor = prop.hairColor || "black";
  const hairStyle = prop.hairStyle || "medium length";
  const eyeColor = prop.eyeColor || "brown";
  const dominantOutfitColor = prop.dominantOutfitColor || "";
  const expression = prop.expression || "";
  const personality = prop.personality || "Smart and calm";
  const role = prop.role || "Companion";
  const description = prop.description || "";

  // Build relationship phrase correctly based on the role
  let relationshipPhrase = "";
  const lowerRole = role.toLowerCase();
  
  if (lowerRole === "protagonist" || lowerRole === "main character") {
    relationshipPhrase = "the protagonist";
  } else if (lowerRole.includes("son") || lowerRole.includes("daughter") || 
             lowerRole.includes("child") || lowerRole.includes("offspring")) {
    relationshipPhrase = `the protagonist's ${role.toLowerCase()}`;
  } else if (lowerRole.includes("father") || lowerRole.includes("mother") || 
             lowerRole.includes("parent") || lowerRole.includes("dad") || lowerRole.includes("mom")) {
    relationshipPhrase = `the protagonist's ${role.toLowerCase()}`;
  } else if (lowerRole.includes("brother") || lowerRole.includes("sister") || lowerRole.includes("sibling")) {
    relationshipPhrase = `the protagonist's ${role.toLowerCase()}`;
  } else if (lowerRole.includes("wife") || lowerRole.includes("husband") || 
             lowerRole.includes("spouse") || lowerRole.includes("partner")) {
    relationshipPhrase = `the protagonist's ${role.toLowerCase()}`;
  } else if (lowerRole.includes("friend") || lowerRole.includes("ally") || 
             lowerRole.includes("companion") || lowerRole.includes("comrade")) {
    relationshipPhrase = `a ${role.toLowerCase()} of the protagonist`;
  } else if (lowerRole.includes("mentor") || lowerRole.includes("teacher") || 
             lowerRole.includes("master") || lowerRole.includes("guide")) {
    relationshipPhrase = `the protagonist's ${role.toLowerCase()}`;
  } else if (lowerRole.includes("student") || lowerRole.includes("disciple") || 
             lowerRole.includes("apprentice") || lowerRole.includes("pupil")) {
    relationshipPhrase = `the protagonist's ${role.toLowerCase()}`;
  } else if (lowerRole.includes("rival") || lowerRole.includes("enemy") || 
             lowerRole.includes("antagonist") || lowerRole.includes("opponent")) {
    relationshipPhrase = `the protagonist's ${role.toLowerCase()}`;
  } else if (lowerRole.includes("younger") || lowerRole.includes("past") || 
             lowerRole.includes("childhood") || lowerRole.includes("young")) {
    relationshipPhrase = `the protagonist (${role.toLowerCase()})`;
  } else {
    relationshipPhrase = `the protagonist's ${role.toLowerCase()}`;
  }

  // Build visual features string
  const outfitPart = dominantOutfitColor ? `, ${dominantOutfitColor} outfit` : "";
  const visualFeatures = `${hairColor} ${hairStyle} hair, ${eyeColor} eyes${outfitPart}`;
  const expressionPart = expression ? ` ${expression}.` : "";

  const structuredDesc = `${relationshipPhrase}, ${age}-year old ${gender}. ${visualFeatures}. ${personality}.${expressionPart} ${description}`.trim();
  return buildCharacterIdentitySheetPrompt({
    name: prop.name,
    description: structuredDesc,
    genre: genreText,
    lockedAttrs: visualFeatures,
  });
}
