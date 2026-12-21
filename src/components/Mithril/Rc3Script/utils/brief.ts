import type { Rc3SavedBrief } from '../../services/firestore/types';
import { pickStageStyle } from '../../Studio/styleConfig';
import { readsAsEnglish, type OutputLanguage } from '@/lib/rc3/outputLanguage';

/**
 * RC3 brief (#980 spec 5.1): the package's `data/brief.example.json` fields, with the four
 * the PD edits on the page. Everything else is sent as in the example (unverified provider
 * profile, null budget) and does not affect prompts 01/02.
 */
export interface Rc3BriefForm {
  purpose: string;
  targetDurationSec: number;
  style: string;
  /** The PD's conditions as plain sentences: must-keep events, hidden info, what not to add. */
  productionConditions: string;
  /** Audio V6: this run may use narration (voice-over); optional, off by default. */
  allowVoiceover?: boolean;
  /** What this project's stories were already asked before a script (`storyQuestions.ts`); never sent to the writer. */
  storyAnswers?: string[];
}

/**
 * Audit RC3-02: the `brief.purpose` values the 02 prompt maps (mithril-backend/app/prompts/rc3_purpose.py). Only
 * `series_regular` existed before (the package example's value, and every stored run's); `purpose` has no enum in
 * the package or the backend, so the other two are new values, not a changed contract.
 */
export const RC3_PURPOSES = ['series_regular', 'series_final', 'trailer'] as const;
export type Rc3Purpose = (typeof RC3_PURPOSES)[number];

/**
 * Audit N1: the purpose a project's own type fixes, or null when the type leaves it to the producer (a regular or a
 * final episode, chosen per part). A trailer project writes trailers (audit RC3-02).
 */
export function projectPurpose(projectType: string | null | undefined): Rc3Purpose | null {
  return projectType === 'webnovel-trailer-rc3' ? 'trailer' : null;
}

/** The purpose a project's script starts with: a trailer project writes a trailer, every other an episode. */
export function defaultPurposeFor(projectType: string | null | undefined): Rc3Purpose {
  return projectPurpose(projectType) ?? 'series_regular';
}

/** The purpose a stored run was written with, when it is one of `RC3_PURPOSES`; else null. */
export function runBriefPurpose(brief: Record<string, unknown> | null | undefined): Rc3Purpose | null {
  const purpose = brief?.purpose;
  return typeof purpose === 'string' && (RC3_PURPOSES as readonly string[]).includes(purpose) ? (purpose as Rc3Purpose) : null;
}

/**
 * Audit N1: the purpose the brief starts with, before the producer picks one on the page.
 * 1. The project's own purpose, when its type fixes one: a trailer project always starts as a trailer. Earlier runs do
 *    not count here: every run made before the trailer fix (RC3-02) recorded `series_regular`, chosen by nobody.
 * 2. Otherwise the purpose of the part's last run (audit RC3-29), so a final episode stays a final episode.
 * 3. Otherwise the project default.
 */
export function startingPurpose(
  projectType: string | null | undefined,
  lastRunPurpose: Rc3Purpose | null | undefined
): Rc3Purpose {
  return projectPurpose(projectType) ?? lastRunPurpose ?? defaultPurposeFor(projectType);
}

/** `DEFAULT_BRIEF_FORM.style` for a project that writes in English: the same style, sent to the model and shown on the page. */
export const DEFAULT_STYLE_EN = '2D Korean webtoon style';

/** Audio V6: mirrors the backend RC3_VOICEOVER_ENABLED; narration is then a per-run choice. */
export function isRc3VoiceoverEnabled(): boolean {
  return process.env.NEXT_PUBLIC_RC3_VOICEOVER_ENABLED === 'true';
}

export const DEFAULT_BRIEF_FORM: Rc3BriefForm = {
  purpose: 'series_regular',
  targetDurationSec: 60,
  style: '2D 한국 웹툰풍', // eslint-disable-line mithril/no-raw-hangul -- RC3 package test value, sent to the model
  productionConditions: '',
};

/**
 * The video lengths Story setup offers, in seconds. 180 s is also the longest a script may ask for: the final cut's
 * music track cannot be longer (backend `RC3_MUSIC_MAX_SEC`; `app/core/rc3_target_duration.py` refuses a longer
 * script before anything is paid for). Old projects keep whatever length they saved.
 */
export const RC3_TARGET_DURATIONS = [30, 60, 90, 120, 180] as const;
export const RC3_MAX_TARGET_DURATION_SEC = 180;

/** The page's wording for a refused Script submit (`code` from the server); null to show the server's message. */
export function submitRefusalKey(
  code: string | undefined | null
): 'rc3_script_refused_preparing' | 'rc3_script_refused_length' | null {
  if (code === 'source_preparing') return 'rc3_script_refused_preparing';
  if (code === 'target_duration_out_of_range') return 'rc3_script_refused_length';
  return null;
}

/** Story setup's choices as its saved values ("30s" ... "180s"). */
export const STORY_SETUP_DURATION_OPTIONS = RC3_TARGET_DURATIONS.map((seconds) => `${seconds}s` as const);

/** A length typed on the Script page, kept within 1 s .. the longest a script may ask for. */
export function clampTargetDuration(value: number): number {
  if (!Number.isFinite(value)) return 1;
  return Math.min(RC3_MAX_TARGET_DURATION_SEC, Math.max(1, Math.round(value)));
}

/**
 * Story setup's video length ("30s" ... "180s") in seconds, or null when unset/unknown. An older project may have
 * saved a longer length (240s); it reads as the longest a script may ask for, so the page never sends one the server
 * refuses.
 */
export function durationSecondsFromSetting(value: string | undefined | null): number | null {
  const match = /^\s*(\d+)\s*s?\s*$/i.exec(value ?? '');
  if (!match) return null;
  const seconds = Number(match[1]);
  return seconds > 0 ? clampTargetDuration(seconds) : null;
}

/**
 * The brief form as Story setup left it: its video length and its extra requests (as production
 * conditions). Fields Story setup does not have keep the form's own values.
 */
export function briefFormFromSetup(
  form: Rc3BriefForm,
  settings: { targetDuration?: string; customInstruction?: string } | null | undefined
): { form: Rc3BriefForm; changed: boolean } {
  const seconds = durationSecondsFromSetting(settings?.targetDuration);
  const conditions = settings?.customInstruction?.trim() ?? '';
  const next: Rc3BriefForm = {
    ...form,
    ...(seconds !== null ? { targetDurationSec: seconds } : {}),
    ...(conditions && !form.productionConditions.trim() ? { productionConditions: conditions } : {}),
  };
  const changed =
    next.targetDurationSec !== form.targetDurationSec || next.productionConditions !== form.productionConditions;
  return { form: next, changed };
}

/** Which Story-setup-owned fields the producer has changed on the Script page during this visit. */
export interface BriefEdits {
  length: boolean;
  conditions: boolean;
}

/**
 * Audit F7: Story setup owns the video length and the extra requests, so the brief follows them whenever they
 * change, until the producer edits that field here. The requests replace the form's (they came from Story setup
 * too), so requests removed there leave the brief as well. A length Story setup does not have, or cannot be read,
 * leaves the form's.
 */
export function applySetupToForm(
  form: Rc3BriefForm,
  settings: { targetDuration?: string; customInstruction?: string } | null | undefined,
  edits: BriefEdits
): Rc3BriefForm {
  if (!settings) return form;
  const seconds = durationSecondsFromSetting(settings.targetDuration);
  return {
    ...form,
    ...(!edits.length && seconds !== null ? { targetDurationSec: seconds } : {}),
    ...(!edits.conditions ? { productionConditions: settings.customInstruction?.trim() ?? '' } : {}),
  };
}

/**
 * Audit RC3-29: the choices a part's last run was written with, for the fields neither Story setup nor the project
 * owns: style and narration. The length and requests stay Story setup's (audit F7). The purpose is not copied here: it
 * goes through `startingPurpose`, where the project comes first (audit N1). Unknown or malformed values are ignored.
 */
export function formFromRunBrief(form: Rc3BriefForm, brief: Record<string, unknown> | null | undefined): Rc3BriefForm {
  if (!brief) return form;
  const style = typeof brief.style === 'string' && brief.style.trim() ? brief.style : null;
  return {
    ...form,
    ...(style !== null ? { style } : {}),
    ...(typeof brief.allow_voiceover === 'boolean' ? { allowVoiceover: brief.allow_voiceover } : {}),
  };
}

/**
 * G7 (audit 2026-12-19): the style the script is written for: what the producer typed, else the style chosen for the
 * project (the one the sheets are drawn in), else the app's own. A style the app wrote itself is not a typed one.
 */
export function briefStyle(form: Rc3BriefForm, projectStyle: string, language: OutputLanguage = 'ko'): string {
  const typed = form.style.trim() === DEFAULT_STYLE_EN ? DEFAULT_BRIEF_FORM.style : form.style;
  const style = pickStageStyle(typed, projectStyle, DEFAULT_BRIEF_FORM.style);
  return language === 'en' && style.trim() === DEFAULT_BRIEF_FORM.style ? DEFAULT_STYLE_EN : style;
}

/**
 * The brief sent with a script job. Audit F6b (owner-approved Option A): `genre` is Story setup's genre as its
 * canonical id (`toWorkGenreId`), placed after `style`; left out when there is none, so the brief is then as before.
 * No prompt text refers to it yet. #1156: `artStyle`, the drawing style set on the Sheets step, wins over the
 * form's style; the page has no style input of its own. Without it, G7's `briefStyle` picks the style.
 *
 * `dialogue_language` is the story's own: lines are said as the novel writes them, so an English novel asks for English.
 */
export function buildBrief(
  form: Rc3BriefForm,
  opts: {
    genre?: string | null;
    artStyle?: string | null;
    projectStyle?: string;
    language?: OutputLanguage;
    story?: string;
  } = {}
): Record<string, unknown> {
  return {
    package_version: 'RC3',
    purpose: form.purpose.trim() || DEFAULT_BRIEF_FORM.purpose,
    target_duration_sec: form.targetDurationSec,
    fps: 24,
    dialogue_language: readsAsEnglish(opts.story ?? '') ? 'en' : 'ko',
    // Audio V6: narration only when the feature is on and the PD chose it for this run.
    allow_voiceover: isRc3VoiceoverEnabled() && Boolean(form.allowVoiceover),
    style: opts.artStyle?.trim() || briefStyle(form, opts.projectStyle ?? '', opts.language).trim(),
    ...(opts.genre ? { genre: opts.genre } : {}),
    audio_mode: 'external',
    execution_route: 'single_shot_first_frame',
    resolution: '720p',
    allow_upscale: false,
    preset_mode: 'off',
    allowed_test_preset_ids: [],
    text_policy: { overlays: [], scene_text: [] },
    limits: { budget: null, max_retries: 1 },
    provider_profile: {
      verified: false,
      model_id: null,
      audio_modes: [],
      resolutions: [],
      request_durations_sec: [],
      reference_limit: null,
      evidence_ref: null,
    },
    production_conditions: form.productionConditions.trim(),
  };
}

/** Link to a call's request + reply JSON in S3, through the existing proxy; null without a CDN host. */
export function rc3CallUrl(s3Key: string, cdnHost = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT ?? ''): string | null {
  const host = cdnHost.replace(/^https?:\/\//, '').replace(/\/+$/, '');
  if (!host || !s3Key) return null;
  return `/api/mithril/s3/proxy?url=${encodeURIComponent(`https://${host}/${s3Key}`)}`;
}

/** The part of the brief [적용] saves for the project (stage 40): everything the producer edits on the page. */
export function savedBriefOf(form: Rc3BriefForm): Rc3SavedBrief {
  return {
    targetDurationSec: form.targetDurationSec,
    style: form.style,
    productionConditions: form.productionConditions,
    allowVoiceover: Boolean(form.allowVoiceover),
    // Left out when there is none: the store takes no `undefined`.
    ...(form.storyAnswers?.length ? { storyAnswers: form.storyAnswers } : {}),
  };
}

/** True when the two differ in any field [적용] saves; surrounding whitespace in text does not count. */
export function savedBriefDiffers(a: Rc3SavedBrief, b: Rc3SavedBrief): boolean {
  return (
    a.targetDurationSec !== b.targetDurationSec ||
    a.style.trim() !== b.style.trim() ||
    a.productionConditions.trim() !== b.productionConditions.trim() ||
    a.allowVoiceover !== b.allowVoiceover
  );
}

/**
 * The applied settings read back from the project, field by field: a missing or malformed field leaves the form's own
 * value. Null when nothing was ever applied.
 */
export function readSavedBrief(value: unknown): Partial<Rc3SavedBrief> | null {
  if (!value || typeof value !== 'object') return null;
  const raw = value as Record<string, unknown>;
  const saved: Partial<Rc3SavedBrief> = {};
  if (typeof raw.targetDurationSec === 'number' && Number.isFinite(raw.targetDurationSec) && raw.targetDurationSec >= 1) {
    // An older project's saved length above today's longest (240 s) reads as the longest.
    saved.targetDurationSec = clampTargetDuration(raw.targetDurationSec);
  }
  if (typeof raw.style === 'string') saved.style = raw.style;
  if (typeof raw.productionConditions === 'string') saved.productionConditions = raw.productionConditions;
  if (typeof raw.allowVoiceover === 'boolean') saved.allowVoiceover = raw.allowVoiceover;
  if (Array.isArray(raw.storyAnswers)) saved.storyAnswers = raw.storyAnswers.filter((a): a is string => typeof a === 'string');
  return Object.keys(saved).length > 0 ? saved : null;
}

/** The form with the project's applied settings on top. */
export function applySavedBrief(form: Rc3BriefForm, saved: Partial<Rc3SavedBrief> | null): Rc3BriefForm {
  return saved ? { ...form, ...saved } : form;
}
