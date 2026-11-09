export type { CsvColumnMapping, CsvFrame, CsvFrameStatus } from '../ImageToVideo/CsvVideoGenerator/types';
import type { TrailerLipsync } from '../shared/lipsyncBadge';
import type { CsvColumnMapping, CsvFrame } from '../ImageToVideo/CsvVideoGenerator/types';
import type { DirectionAnalysis, VideoPromptOrigin } from '../services/firestore/types';

/** One previously-current video that got replaced by a regeneration. The S3
 *  file itself is never deleted (generate_video_filename always produces a
 *  unique, timestamped name) — only the Firestore pointer used to move on
 *  without a way back. This records what it used to point to. */
export interface VideoHistoryEntry {
  url: string;
  s3FileName: string | null;
  createdAt: number;
}

// ============================================================
// Extended frame type for the 4-variant model
// ============================================================

export interface WebnovelTrailerFrame extends CsvFrame {
  shotGroup: number;
  // Real scene/clip coords from "N-M" clip ID — used ONLY for Stage 7 image matching
  sceneIndex: number;
  clipIndex: number;
  // Which variant is selected as the video start frame
  selectedVariant: 'A' | 'B' | 'C' | 'D';
  // Per-variant image URLs (populated from Stage 7 / ImageGenerator)
  imageUrlA: string | null;
  imageUrlB: string | null;
  imageUrlC: string | null;
  imageUrlD: string | null;
  // Per-variant image prompts (from CSV)
  imagePromptA?: string;
  imagePromptB?: string;
  imagePromptC?: string;
  imagePromptD?: string;
  // Per-variant video prompts (from CSV / UI)
  videoPromptA?: string;
  videoPromptB?: string;
  videoPromptC?: string;
  videoPromptD?: string;
  /** Who wrote the override in videoPromptX: the director or a CSV import (#987). Absent on an override = unknown. */
  videoPromptOriginA?: VideoPromptOrigin;
  videoPromptOriginB?: VideoPromptOrigin;
  videoPromptOriginC?: VideoPromptOrigin;
  videoPromptOriginD?: VideoPromptOrigin;
  // Per-variant background IDs (from CSV)
  backgroundIdA?: string;
  backgroundIdB?: string;
  backgroundIdC?: string;
  backgroundIdD?: string;
  // Attention focus labels per variant
  attentionDevice?: string;
  attentionAction?: string;
  attentionExpression?: string;
  attentionMood?: string;
  // Per-variant video output
  videoUrlA?: string | null;
  videoUrlB?: string | null;
  videoUrlC?: string | null;
  videoUrlD?: string | null;
  jobIdA?: string | null;
  jobIdB?: string | null;
  jobIdC?: string | null;
  jobIdD?: string | null;
  statusA?: string;
  statusB?: string;
  statusC?: string;
  statusD?: string;
  s3FileNameA?: string | null;
  s3FileNameB?: string | null;
  s3FileNameC?: string | null;
  s3FileNameD?: string | null;
  /** Extra reference images the director added to this clip (sent to the video model with the character sheets). */
  extraReferenceUrls?: string[];
  // Previous videos a regeneration replaced, most recent last.
  videoHistoryA?: VideoHistoryEntry[];
  videoHistoryB?: VideoHistoryEntry[];
  videoHistoryC?: VideoHistoryEntry[];
  videoHistoryD?: VideoHistoryEntry[];
  // Dialogue-audio embed fields (#801)
  dialogueAudioHashA?: string | null;
  dialogueAudioHashB?: string | null;
  dialogueAudioHashC?: string | null;
  dialogueAudioHashD?: string | null;
  dialogueAudioS3KeyA?: string | null;
  dialogueAudioS3KeyB?: string | null;
  dialogueAudioS3KeyC?: string | null;
  dialogueAudioS3KeyD?: string | null;
  silentS3FileNameA?: string | null;
  silentS3FileNameB?: string | null;
  silentS3FileNameC?: string | null;
  silentS3FileNameD?: string | null;
  /** PD delivery tag for the spoken line, e.g. "[tearful]" (#1009 R6). Sent with each render. */
  dialogueDelivery?: string | null;
  /** Lip-sync outcome of each variant's last render (#1009 R3, R11). */
  lipsyncA?: TrailerLipsync | null;
  lipsyncB?: TrailerLipsync | null;
  lipsyncC?: TrailerLipsync | null;
  lipsyncD?: TrailerLipsync | null;
  // Provider-specific video prompts
  soraPrompt?: string;
  veoPromptOverride?: string;  // Veo-specific (overrides generic veoPrompt for Veo)
  pixaiPrompt?: string;
  // Narrative / audio context
  story?: string;
  dialogueKo?: string;
  narrationKo?: string;
  narrationEn?: string;
  sfxKo?: string;
  bgmKo?: string;
  bgmEn?: string;
  // Loaded from storyboard clip; used for on-demand Seedance prompt assembly (in-memory only, not persisted)
  directionAnalysis?: DirectionAnalysis;
  // Korean source text for translate-on-save video prompt fields, keyed by
  // field name (#803). English stays canonical; this holds what the
  // director typed (currently only videoPromptA-D are wired).
  promptSourceKo?: Record<string, string>;
}

// ============================================================
// Column mapping for the 31-column reference CSV
// ============================================================

export interface WebnovelTrailerColumnMapping extends CsvColumnMapping {
  // CSV columns 5-10
  backgroundId:        string;
  background:          string;
  backgroundIdA:       string;
  backgroundIdB:       string;
  backgroundIdC:       string;
  backgroundIdD:       string;
  // CSV col 11
  story:               string;
  // CSV cols 12-15
  attentionDevice:     string;
  attentionAction:     string;
  attentionExpression: string;
  attentionMood:       string;
  // CSV cols 16-19
  imagePromptA:        string;
  imagePromptB:        string;
  imagePromptC:        string;
  imagePromptD:        string;
  // Variant-specific video prompt columns
  videoPromptA:        string;
  videoPromptB:        string;
  videoPromptC:        string;
  videoPromptD:        string;
  // CSV cols 21-23 (col 20 = veoPrompt, inherited from CsvColumnMapping)
  soraPrompt:          string;
  veoPromptCol:        string;
  pixaiPrompt:         string;
  // CSV cols 24-31
  dialogueKo:          string;
  dialogueEn:          string;
  narrationKo:         string;
  narrationEn:         string;
  sfxKo:               string;
  sfxEn:               string;
  bgmKo:               string;
  bgmEn:               string;
}

export const DEFAULT_WEBNOVEL_MAPPING: WebnovelTrailerColumnMapping = {
  // Inherited from CsvColumnMapping
  frameNumber:         '',
  veoPrompt:           '',
  referenceFilename:   '',
  dialogue:            '',
  sfx:                 '',
  clipLength:          '',
  videoApi:            '',
  // New fields
  backgroundId:        '',
  background:          '',
  backgroundIdA:       '',
  backgroundIdB:       '',
  backgroundIdC:       '',
  backgroundIdD:       '',
  story:               '',
  attentionDevice:     '',
  attentionAction:     '',
  attentionExpression: '',
  attentionMood:       '',
  imagePromptA:        '',
  imagePromptB:        '',
  imagePromptC:        '',
  imagePromptD:        '',
  videoPromptA:        '',
  videoPromptB:        '',
  videoPromptC:        '',
  videoPromptD:        '',
  soraPrompt:          '',
  veoPromptCol:        '',
  pixaiPrompt:         '',
  dialogueKo:          '',
  dialogueEn:          '',
  narrationKo:         '',
  narrationEn:         '',
  sfxKo:               '',
  sfxEn:               '',
  bgmKo:               '',
  bgmEn:               '',
};
