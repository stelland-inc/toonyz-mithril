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
  /**
   * The Korean the director typed, when `designSheetPrompt` is a translation of
   * it (#803). Its presence also marks the prompt as director-authored, so the
   * identity-sheet rebuild in `computeSeededPrompt`/`handleGenerate` leaves it
   * alone instead of overwriting Korean work with a freshly built English sheet.
   */
  designSheetPromptSourceKo?: string;
  designSheetImageBase64?: string; // For newly generated images
  designSheetImageUrl?: string; // S3 URL for persisted images
  headlessSheetImageUrl?: string; // S3 URL — head-cropped variant, shown behind a toggle
  isGenerating: boolean;

  // Reference image support (user can upload) - supports multiple images
  referenceImageBase64?: string; // Legacy: single image
  referenceImageUrl?: string; // Legacy: single URL
  referenceImages?: string[]; // NEW: Array of base64 or URLs for multiple references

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

  // The prop's own `description` as it was just before being linked to a master.
  // While linked, `description` is replaced by the master's canonical appearance
  // seed (master = single source of truth); this preserves the original so
  // unlinking can restore it. Undefined when not (and never) linked.
  descriptionBeforeMaster?: string;

  // Style consistency — runtime-only (from job doc, not written to PropDocument)
  runId?: string;
  styleScore?: number | null; // null: not measured (audit P2.3, VIS-07)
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
  /**
   * The Korean the director typed, when `designSheetPrompt` is a translation of
   * it (#803). Its presence also marks the prompt as director-authored, so the
   * identity-sheet rebuild in `computeSeededPrompt`/`handleGenerate` leaves it
   * alone instead of overwriting Korean work with a freshly built English sheet.
   */
  designSheetPromptSourceKo?: string;
  designSheetImageRef: string; // S3 URL
  headlessSheetImageRef?: string; // S3 URL — head-cropped variant from the opt-in backend pass
  referenceImageRef?: string; // S3 URL (legacy single)
  referenceImageRefs?: string[]; // S3 URLs (multiple references)

  // Character metadata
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

  // Variant info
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

/** #1209: how many comic panels a sheet's identity pictures end with, and how many go before them. */
export interface PanelPictures {
  count: number;
  others: number;
}

/**
 * Shared complete-design-sheet layout for character sheets (#547).
 *
 * The series-wide visual anchor: a 5-view turnaround, 5 expressions, 5 mouth
 * shapes, 4 motion poses, and 3 lighting variants, plus a [DO NOT CHANGE] stamp
 * and English panel labels. Written as flattened prose rather than a rigid
 * multi-section block to avoid the gemini-3-pro-image-preview image-to-image 400
 * that triggers on long/over-structured prompts.
 *
 * The wording is not free-form — it is the arm that won an 80-run A/B (`.probe/`,
 * `mithril-backend/scripts/probe_character_sheet_layout.py`). Sheets intermittently
 * came back with drawn panel grids; the old prompt forbade them in words and was
 * ignored on 65% of runs. Two findings shaped what is here:
 *
 * 1. Naming a thing while forbidding it still conditions on it. Every token of
 *    "grid", "border", "box", "frame" is gone, along with the phrase "character
 *    design sheet" (the strongest gridded-sheet trigger). Panels are described
 *    positively, as floating on a shared page.
 * 2. Prose alone could not fix this — reworded prompts scored within noise of the
 *    original. What worked was pairing this with a blank page reference image,
 *    added backend-side in prop_design_sheet_generation.py. The two ship together;
 *    this text alone recovers little.
 *
 * Grids still appear on ~30% of runs. A retry gate is the intended follow-up.
 * Not fixed: the NIGHT panel draws itself a dark backdrop ~75% of the time,
 * unmoved by three separate prompt rewrites.
 *
 * Row two carries a neutral panel alongside smile: the pair is what makes the
 * sheet a usable expression anchor, since a smile alone gives downstream stages
 * no resting face to diff against. It replaced "worried" rather than extending
 * the row, because the probe measured panel layout — the 5/5/4+3 geometry is the
 * result, the expression identities were never the variable. Swapping within a
 * row leaves the measured arm intact; adding a sixth panel would not.
 *
 * The page is neutral mid-grey, moved off white so the sheet reads as a lighting
 * reference rather than a cutout. The colour is NOT prompt-only: the surface is
 * `make_blank_page` in mithril-backend (`LAYOUT_PAGE_COLOR`), and the wording
 * here narrates that exact image. Change one without the other and the prompt
 * describes a page the model was not handed. They move together, always.
 *
 * Two consequences of the move are open and unmeasured. The 80-run A/B was won
 * on white, so the ~30% residual grid rate above does not carry over until
 * `probe_character_sheet_layout.py` is rerun against grey. And the NIGHT panel's
 * self-drawn dark backdrop was diagnosable against white because the contrast was
 * maximal; on grey that gap narrows, so the defect may be harder to see rather
 * than less frequent.
 */
export function buildCharacterIdentitySheetPrompt(args: {
  name: string;
  description: string;
  genre: string;
  lockedAttrs?: string;
  // True when an image of THIS character (its previously generated master sheet, or
  // for a variant its base character's sheet) is supplied as a labelled identity
  // anchor. It does NOT relax the style-only rule for the remaining images.
  //
  // Text is the identity source in every case. The pre-existing "use the reference
  // image as the exact visual anchor" default was the opposite of that and applied to
  // whatever image happened to be first — including a shared Easy Mode mannequin,
  // which turned distinct characters into look-alikes ("quintuplets").
  identityAnchor?: boolean;
  // Audit P1.3 (VIS-04): no printed labels or "DO NOT CHANGE" list. The sheet stays a PD document;
  // keyframes get crops cut from it, and printed words on it leaked into frames.
  textFree?: boolean;
  // #1097 D9: this character's face is never shown (the saved face_hidden constraint). The sheet asks for
  // no face close-ups or mouth shapes and names no face features. False or absent: today's string, byte for byte.
  faceHidden?: boolean;
  // #1209 E18: identity pictures include panels of the webtoon. `others`: a base sheet and uploads sent before them.
  fromPanels?: PanelPictures;
}): string {
  const { name, description, genre } = args;
  const faceHidden = Boolean(args.faceHidden);
  const desc = description.trim();
  const lockList = args.lockedAttrs?.trim()
    ? args.lockedAttrs.trim()
    : faceHidden
      ? "hair color and core costume design (ornaments, patterns, signature colors)"
      : "hair color, eye color, and core costume design (ornaments, patterns, signature colors)";
  // Only the identity-from-text wording was measured (the probe sent no reference
  // images). The style-only and identity-anchor sentences are untested additions.
  const panels = args.fromPanels;
  const identityClause = panels
    ? `The ${panels.others ? `last ${panels.count} ` : ""}identity pictures are panels of the original webtoon showing ${name}. Draw exactly this person: the same ${faceHidden ? "" : "face, "}hair, body, clothes, accessories and colours. Where the description differs from the panels, follow the panels. Use the description only for what the panels do not show. Do not copy the panels' pose, framing, background, speech bubbles, lettering or effects.`
    : faceHidden
    ? `Hairstyle, hair color, and outfit come only from the character description below. Any other image is a generic pose and proportion guide — use it for posing and framing only, and do not copy its face, clothing, or colors.`
    : `Face shape, hairstyle, hair color, eye color, and outfit come only from the character description below. Any other image is a generic pose and proportion guide — use it for posing and framing only, and do not copy its face, clothing, or colors.`;
  const styleClause = faceHidden
    ? `Style reference images inform art style only: line weight, coloring method, shading, and color palette. Never take the hairstyle, outfit, or body proportions of any character shown in them. Drawing the character from a style reference is a failure.`
    : `Style reference images inform art style only: line weight, coloring method, shading, and color palette. Never take the face shape, hairstyle, eye color, outfit, or body proportions of any character shown in them. Drawing the character from a style reference is a failure.`;
  const rimLine = faceHidden
    ? ` This character's face is NEVER shown: draw no eyes, no nose, no mouth, no facial features in any panel.`
    : ` No rim light.`;
  const faceRows = faceHidden
    ? `Row two, five head-and-shoulders views from different angles (front, three-quarter left, three-quarter right, slightly from below, slightly from above); in every one the face is lost in bright white backlight glare, only the outline of the hair readable. Row three, four full-body motion poses`
    : `Row two, five face close-ups: neutral, smile, surprise, angry, sad. Row three, five face close-ups showing mouth shapes A, E, I, O, U. Row four, four full-body motion poses`;
  const keepLine = faceHidden ? "hair, outfit, and proportions" : "hair, eye color, facial features, outfit, and proportions";
  // #1097 D9: with the face hidden, the anchor gives hair and build only; asking for its facial features would contradict
  // the face-never-shown line.
  const anchorClause = !args.identityAnchor || panels
    ? ""
    : faceHidden
      ? ` Use the supplied identity anchor image as the PRIMARY reference for hair style, hair color, and build — it is this character's canonical appearance. Take nothing of its face. The style-only rule still applies to every other image.`
      : ` Use the supplied identity anchor image as the PRIMARY reference for facial features, hair style, and hair color — it is this character's canonical appearance. The style-only rule still applies to every other image.`;
  return `The first image is the page to draw on: one clean, unbroken neutral mid-grey page. Everything you draw sits directly on it, and it stays unbroken mid-grey behind every panel. 2d anime character reference panels for "${name}", drawn on one continuous unbroken mid-grey page. Every panel floats directly on that shared mid-grey page, separated from its neighbours by empty grey space alone. Light every panel with soft directional light, no hard shadows and no blown highlights. No studio, no equipment, no visible walls.${rimLine} ${identityClause} ${styleClause}${anchorClause} Row one, a turnaround of the same character in one consistent outfit and proportions, each framed from the neck down with the head cropped out and both hands empty: front, left side, right side, back, and a solid black silhouette. The left-side view faces left and the right-side view faces right, facing opposite directions. ${faceRows} with both hands empty — walking, running, sitting, jumping — followed by the same standing pose full body under three lighting conditions: daylight, backlit, night, identical pose, on the same mid-grey page as every other panel, with only the light on the character changing. ${args.textFree ? "The page holds only the drawn panels." : `Label every panel in English only. In the top-right corner, print the words DO NOT CHANGE followed by: ${lockList}.`} Keep ${keepLine} identical across every panel.${desc ? ` ${desc}` : ""} ${genre}.`;
}

/**
 * True when a character prompt is already the current identity sheet. Anything else —
 * a legacy 3-view prompt from the detect route, a raw master-appearance seed on a
 * linked character, or an empty value — is NOT an identity sheet and should be
 * upgraded at creation and generate time, so the sheet is consistent no matter which
 * path (detection, master link, easy mode) seeded it.
 *
 * The marker tracks the identity-sourcing clause rather than the layout wording, and
 * moves whenever that clause changes. It has moved twice for that reason:
 *   - off "complete design sheet", which named the prompt's own layout and was the
 *     phrase that most reliably summoned a drawn grid;
 *   - off "character reference panels", which every version of the layout emits and so
 *     could not tell the text-identity prompt from its predecessor. Prompts stored
 *     before that split say "use the reference image as the exact visual anchor for the
 *     character's appearance" — they take identity from whatever image landed first,
 *     including a shared mannequin, and must be upgraded on next generate.
 */
export function isIdentitySheetPrompt(prompt: string | undefined | null): boolean {
  return Boolean(
    prompt && prompt.toLowerCase().includes("come only from the character description")
  );
}

const GENDER_WORD = /\b(female|male|woman|man|girl|boy)\b/i;

/**
 * #968 (FR4): puts a source-backed gender word in front of a description so it reaches the
 * sheet prompt even when `csvDescription` carries the identity. Skips when the description
 * already names a gender (it only ever avoids adding, never removes), and for anything but
 * `Female` / `Male`.
 */
export function withSourceGender(description: string, gender: string | undefined): string {
  if (gender !== "Female" && gender !== "Male") return description;
  if (GENDER_WORD.test(description)) return description;
  return `${gender}. ${description}`.trim();
}

export function getCharacterDesignSheetPrompt(
  prop: { name: string; description: string; csvDescription?: string; gender?: string; genderSource?: "source" | "unset" },
  genre: string,
  styleKeyword: string,
  // Set when a canonical sheet of this character is sent as a labelled identity
  // anchor (variant -> base character's sheet). Identity still comes from text;
  // this only adds the anchor sentence.
  identityAnchor?: boolean,
  // Audit P1.3 (VIS-04): no printed text on the sheet (identity assets on).
  textFree?: boolean,
  // #1097 D9: the character's face is hidden (RC3 identity record); Pipeline A callers don't pass it.
  faceHidden?: boolean,
  fromPanels?: PanelPictures
): string {
  // Helper to ensure text ends with period
  const ensurePeriod = (text: string): string => {
    const trimmed = text.trim();
    return trimmed.endsWith('.') ? trimmed : `${trimmed}.`;
  };

  const csvDesc = prop.csvDescription?.trim() ? ensurePeriod(prop.csvDescription) : "";
  const visualDesc = prop.description ? ensurePeriod(prop.description) : "";
  const joined = [csvDesc, visualDesc].filter(Boolean).join(" ");
  const description = prop.genderSource === "source" ? withSourceGender(joined, prop.gender) : joined;
  return buildCharacterIdentitySheetPrompt({ name: prop.name, description, genre, identityAnchor, textFree, faceHidden, fromPanels });
}

/**
 * C-12 (S3-202, M2): a character sheet drawn from its approved Step 3 record version. A new template function beside
 * the ones above, which stay byte-identical. `lookText` is the approved look the server composed
 * (`app/core/rc4_sheet_from_record.py`: the record's shared traits and the ID's own state, English only, in the card
 * line's words, no face words for a hidden face), and it is the character description: nothing else of the character
 * is added (no card line, no glossary `csvDescription`, no gender word). The layout, the identity rule (the look comes
 * only from the description), the identity-anchor sentence, the printed-text choice and the genre are the identity
 * sheet's own.
 */
export function getCharacterSheetFromRecordPrompt(
  name: string,
  lookText: string,
  genre: string,
  identityAnchor?: boolean,
  textFree?: boolean,
  faceHidden?: boolean,
  fromPanels?: PanelPictures
): string {
  return buildCharacterIdentitySheetPrompt({ name, description: lookText, genre, identityAnchor, textFree, faceHidden, fromPanels });
}

// Easy Mode template for character design sheet
export function getEasyModeCharacterPrompt(
  prop: {
    name: string;
    description: string;
    csvDescription?: string;
    age?: string;
    gender?: string;
    genderSource?: "source" | "unset";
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
    const joined = `${csvDesc} ${visualDesc}`.trim();
    return buildCharacterIdentitySheetPrompt({
      name: prop.name,
      description: prop.genderSource === "source" ? withSourceGender(joined, prop.gender) : joined,
      genre: genreText,
    });
  }

  // Otherwise build from Easy Mode metadata. Bug (#character-sheet-easy-mode-drift):
  // these used to default to fabricated values ("20", "Female", "black" hair, "brown"
  // eyes, ...) whenever extraction left a field blank, and those fabricated values were
  // then passed as `lockedAttrs` below — actively overriding the character's real
  // appearance from `description` and producing a visibly different sheet than Expert
  // mode (which never fabricates or locks attributes). Missing fields are now omitted
  // instead of guessed, so only traits Easy Mode actually knows get locked.
  const age = prop.age || "";
  const gender = prop.gender || "";
  const hairColor = prop.hairColor || "";
  const hairStyle = prop.hairStyle || "";
  const eyeColor = prop.eyeColor || "";
  const dominantOutfitColor = prop.dominantOutfitColor || "";
  const expression = prop.expression || "";
  const personality = prop.personality || "";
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

  // Build visual features string from only the traits Easy Mode actually knows.
  const hairPart = hairColor || hairStyle ? `${[hairColor, hairStyle].filter(Boolean).join(" ")} hair` : "";
  const eyePart = eyeColor ? `${eyeColor} eyes` : "";
  const outfitPart = dominantOutfitColor ? `${dominantOutfitColor} outfit` : "";
  const visualFeatures = [hairPart, eyePart, outfitPart].filter(Boolean).join(", ");
  const expressionPart = expression ? ` ${expression}.` : "";
  const agePart = age ? `, ${age}-year old${gender ? ` ${gender}` : ""}` : gender ? `, ${gender}` : "";

  const structuredDesc = [
    `${relationshipPhrase}${agePart}.`,
    visualFeatures ? `${visualFeatures}.` : "",
    personality ? `${personality}.` : "",
    expressionPart,
    description,
  ].filter(Boolean).join(" ").trim();
  return buildCharacterIdentitySheetPrompt({
    name: prop.name,
    description: structuredDesc,
    genre: genreText,
    ...(visualFeatures ? { lockedAttrs: visualFeatures } : {}),
  });
}
