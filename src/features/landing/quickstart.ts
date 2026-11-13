/**
 * Trailer quick-start: constants and the pure pieces of project creation.
 *
 * Ported 1:1 from the previous homepage (toonyz-mithril src/app/page.tsx,
 * createQuickstartProject and the popup state). The behavior — what gets
 * written to Firestore and sessionStorage, and where the user is sent — must
 * stay identical; __tests__/quickstart.test.ts pins it down.
 */
import type { WorkGenreId } from '@/components/Mithril/config/workGenres';
import type { CreateProjectInput, PipelineSettings } from '@/components/Mithril/services/firestore/types';
import type { AspectRatio } from '@/components/Mithril/VideoGenerator/providers/types';
import type { TranslationKey } from '@/lib/i18n';

/** Files the story field accepts: plain text, or a Word document read with mammoth. */
export const QUICKSTART_FILE_ACCEPT =
  '.txt,.docx,text/plain,application/vnd.openxmlformats-officedocument.wordprocessingml.document';

export function isDocxFile(file: Pick<File, 'name' | 'type'>): boolean {
  return (
    file.name.toLowerCase().endsWith('.docx') ||
    file.type === 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
  );
}

// Mirrors the real Stage 1 (ID Converter) options — components/Mithril/IdConverter.tsx
export const QUICKSTART_DURATIONS = [
  { value: '30s', labelKey: 'mithril_home_duration_30s' },
  { value: '60s', labelKey: 'mithril_home_duration_60s' },
  { value: '90s', labelKey: 'mithril_home_duration_90s' },
] as const satisfies ReadonlyArray<{ value: string; labelKey: TranslationKey }>;
export type QuickstartDuration = (typeof QUICKSTART_DURATIONS)[number]['value'];

export const QUICKSTART_EPISODE_DEFAULT = 8;
export const QUICKSTART_EPISODE_MIN = 2;
export const QUICKSTART_EPISODE_MAX = 50;

// Values match the provider ids in VideoGenerator/providers/index.ts's registry —
// Stage 7 (VideoGenerator) reads this back as its initial provider via pipelineSettings.
export const MODEL_OPTIONS = [
  { value: 'seedance', label: 'Seedance 2.5' },
  { value: 'veo3', label: 'Veo 3' },
] as const;
export type QuickstartModel = (typeof MODEL_OPTIONS)[number]['value'];

export type UploadType = 'novel' | 'chapter';
export const UPLOAD_TYPES = [
  { value: 'novel', labelKey: 'mithril_home_upload_type_novel' },
  { value: 'chapter', labelKey: 'mithril_home_upload_type_chapter' },
] as const satisfies ReadonlyArray<{ value: UploadType; labelKey: TranslationKey }>;

// 3:4/4:3 are display-only: VideoGenerator's AspectRatio and the Seedance/Veo3
// configs only define 16:9 and 9:16, so those two are clamped before saving.
export type DisplayAspectRatio = AspectRatio | '3:4' | '4:3';
export const QUICKSTART_ASPECT_RATIOS: ReadonlyArray<{ value: DisplayAspectRatio; dims: { w: number; h: number } }> = [
  { value: '16:9', dims: { w: 16, h: 9 } },
  { value: '9:16', dims: { w: 9, h: 16 } },
  { value: '4:3', dims: { w: 15, h: 11.25 } },
  { value: '3:4', dims: { w: 11.25, h: 15 } },
];

/**
 * Episode field: the input keeps its raw text so clearing it to retype does not
 * snap back. Returns the clamped value to commit, or null when the text is not
 * a number (nothing is committed then).
 */
export function parseEpisodeCount(raw: string): number | null {
  const parsed = parseInt(raw, 10);
  if (Number.isNaN(parsed)) return null;
  return Math.max(QUICKSTART_EPISODE_MIN, Math.min(QUICKSTART_EPISODE_MAX, parsed));
}

export function quickstartProjectName(storyText: string): string {
  return storyText.trim().slice(0, 40) || 'New project';
}

/** Directing style and visual style pack both map to project.styleId; directing style wins. */
export function buildQuickstartProjectInput(args: {
  storyText: string;
  ownerId: string;
  selectedStyleId?: string;
  visualStyleId?: string;
}): CreateProjectInput {
  const { storyText, ownerId, selectedStyleId, visualStyleId } = args;
  return {
    name: quickstartProjectName(storyText),
    // The homepage "Make a trailer" entry point belongs on the reduced
    // webnovel-trailer pipeline (useGuidedAdaptation branches on this type).
    projectType: 'webnovel-trailer',
    ownerId,
    ...(selectedStyleId ? { styleId: selectedStyleId } : visualStyleId ? { styleId: visualStyleId } : {}),
  };
}

export function toSupportedAspectRatio(ratio: DisplayAspectRatio): AspectRatio {
  return ratio === '16:9' || ratio === '9:16' ? ratio : '16:9';
}

/**
 * Firestore's setDoc rejects explicit `undefined`, so optional fields are only added when set.
 * The genre is required (#920): the form refuses to submit without one.
 */
export function buildQuickstartPipelineSettings(args: {
  targetDuration: QuickstartDuration;
  model: QuickstartModel;
  aspectRatio: DisplayAspectRatio;
  genre: WorkGenreId;
  uploadType: UploadType;
  episodeCount: number;
  customInstruction: string;
}): PipelineSettings {
  const { targetDuration, model, aspectRatio, genre, uploadType, episodeCount, customInstruction } = args;
  return {
    targetDuration,
    videoProvider: model,
    aspectRatio: toSupportedAspectRatio(aspectRatio),
    genreHint: genre,
    ...(uploadType === 'novel' ? { episodeCount } : {}),
    ...(customInstruction.trim() ? { customInstruction: customInstruction.trim() } : {}),
  };
}

/** Read (then removed) by /mithril/quickstart — components/Mithril/Studio/QuickstartIngest.tsx. */
export function quickstartStagingKey(projectId: string): string {
  return `mithril_quickstart_text_${projectId}`;
}

export function quickstartStagingValue(storyText: string, fileName?: string): string {
  return JSON.stringify({ text: storyText, fileName: fileName || 'Story text' });
}

export function quickstartRoute(projectId: string): string {
  return `/mithril/quickstart?project=${projectId}`;
}
