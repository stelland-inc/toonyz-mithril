export interface Continuity {
  /** Stage-05 provenance (#807), attached by the storyboard handler by position.
   *  Absent on clips produced before this landed. */
  clipUid?: string;
  sceneUid?: string;
  /** Generation provenance (#809), stamped by the producer. Carried through the save path
   *  so a director edit does not erase what produced the clip. */
  provider?: string;
  providerModelVersion?: string;
  generationParams?: import('../../services/firestore/types').ClipGenerationParams;
  story: string;
  imagePrompt: string;
  imagePromptEnd?: string; // End frame prompt for Vidu (motion-heavy clips only)
  // Webnovel-trailer A/B/C/D image prompt variations (1 per type)
  attentionDevice?: string;     // 오브젝/인서트컷 item → reference for imagePromptA
  attentionAction?: string;     // 행동 item → reference for imagePromptB
  attentionExpression?: string; // 감정 item → reference for imagePromptC
  attentionMood?: string;       // kept for structure (D is free methodology)
  imagePromptA?: string;        // 오브젝/인서트컷 (attention_device)
  imagePromptB?: string;        // 행동 (attention_action)
  imagePromptC?: string;        // 감정 (attention_expression)
  imagePromptD?: string;        // 감정 증폭 (free methodology)
  videoPrompt: string;
  soraVideoPrompt: string;
  veoVideoPrompt: string;
  videoPromptA?: string;
  videoPromptB?: string;
  videoPromptC?: string;
  videoPromptD?: string;
  pixAiPrompt?: string;
  dialogue: string;
  dialogueEn: string;
  /** #938: glossary ID of who speaks `dialogue`; absent on clips generated before it. */
  speaker?: string;
  /** #938: glossary IDs left in the TTS-read text at generation time (warn-only). */
  glossaryIdLeaks?: import('../../services/firestore/types').StoryboardGlossaryIdLeaks;
  narration: string; // Narration text (Korean) - for clips without dialogue
  narrationEn: string; // Narration text (English)
  sfx: string;
  sfxEn: string;
  bgm: string;
  bgmEn: string;
  length: string;
  accumulatedTime: string;
  backgroundPrompt: string;
  backgroundId: string;
  backgroundIdA?: string;
  backgroundIdB?: string;
  backgroundIdC?: string;
  backgroundIdD?: string;
  characterInfo?: string; // Brief character relationships (e.g., "AREL=Protagonist's son, 19-year-old")
  imageRef?: string; // S3 URL for generated storyboard image
  // Webnovel trailer script fields
  trailerScriptKo?: string;
  trailerScriptEn?: string;
  // Direction analysis (Stage 4c — optional until direction analysis job completes)
  directionAnalysis?: import('../../services/firestore/types').DirectionAnalysis;
  // Korean source text for translate-on-save prompt fields, keyed by field
  // name (#803). English stays canonical; this holds what the director typed.
  promptSourceKo?: Record<string, string>;
  // Direction grammar Layer 1 (#813 3/3) — beat tag from the storyboard model, plus
  // the rule trace the backend stamps on by (sceneIndex, clipIndex) position.
  patternBeat?: string;
  patternBeatIndex?: number;
  directionRuleIds?: string[];
}

export interface RubricScores {
  scene_description_free: number;
  copywriting_style: number;
  dialogue_fidelity: number;
  no_repetition: number;
  critique: string;
}

export interface TrailerOption {
  id: number;
  title: string;
  script: string[];
  rubric_scores?: RubricScores;
  rubric_avg?: number;
  flagged?: boolean;
}

// Scene image generation state per clip
export interface ClipImageState {
  selectedBgId: string | null; // Selected background reference ID from BgSheet
  generatedImageBase64: string | null; // Generated scene image (base64 or S3 URL)
  isS3Url?: boolean; // Flag to indicate if generatedImageBase64 is actually an S3 URL
  isGenerating: boolean;
  error: string | null;
}

export interface VoicePrompt {
  promptKo: string;
  promptEn: string;
}

export interface CharacterIdSummary {
  characterId: string;
  description: string; // e.g., "Protagonist. Default" or "19 year old version of ELISA_PRESENT"
}

export interface Scene {
  sceneTitle: string;
  styleId?: string;
  /** Stage-05 provenance (#807). Mirrors the per-clip `sceneUid`. */
  sceneUid?: string;
  /** Character reference format the Storyboard job applied (#978). Absent means default. */
  characterRefFormat?: 'id_only' | 'id_appearance';
  clips: Continuity[];
}

export interface AdaptationLogEntry {
  id: string;
  original: string;
  action: "keep" | "compress" | "transform" | "remove";
  reason: string;
  output_cuts: string[];
}

export interface GenerationResult {
  scenes: Scene[];
  voicePrompts: VoicePrompt[];
  characterIdSummary?: CharacterIdSummary[]; // Summary of all character IDs with relationships
  genre?: string; // Story genre (e.g., "Western Fantasy", "Wuxia", "Modern Romance")
  adaptation_log?: AdaptationLogEntry[];
}

export interface SplitResult {
  parts: string[];
}

// Reference image from BgSheet (background references)
export interface ReferenceImage {
  id: string;
  bgId: string;
  bgName: string;
  angle: string;
  base64: string;  // Can be base64 data or S3 URL (check isS3Url flag)
  mimeType: string;
  isS3Url?: boolean;  // Flag to indicate if base64 is actually an S3 URL
}

// Character reference image from CharacterSheet
export interface CharacterReferenceImage {
  id: string;
  characterId: string;
  characterName: string;
  base64: string;  // Can be base64 data or S3 URL (check isS3Url flag)
  mimeType: string;
  isS3Url?: boolean;  // Flag to indicate if base64 is actually an S3 URL
}
