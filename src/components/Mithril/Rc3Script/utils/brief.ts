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
}

/**
 * Audit RC3-02: the `brief.purpose` values the 02 prompt maps (mithril-backend/app/prompts/rc3_purpose.py). Only
 * `series_regular` existed before (the package example's value, and every stored run's); `purpose` has no enum in
 * the package or the backend, so the other two are new values, not a changed contract.
 */
export const RC3_PURPOSES = ['series_regular', 'series_final', 'trailer'] as const;
export type Rc3Purpose = (typeof RC3_PURPOSES)[number];

/** The purpose a project's script starts with: a trailer project writes a trailer, every other an episode. */
export function defaultPurposeFor(projectType: string | null | undefined): Rc3Purpose {
  return projectType === 'webnovel-trailer-rc3' ? 'trailer' : 'series_regular';
}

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

/** Story setup's video length ("30s", "60s", "90s", "180s") in seconds, or null when unset/unknown. */
export function durationSecondsFromSetting(value: string | undefined | null): number | null {
  const match = /^\s*(\d+)\s*s?\s*$/i.exec(value ?? '');
  if (!match) return null;
  const seconds = Number(match[1]);
  return seconds > 0 ? seconds : null;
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
 * Audit RC3-29: the choices a part's last run was written with, for the fields Story setup does not own: purpose,
 * style and narration. The length and requests stay Story setup's (audit F7). Unknown or malformed values are ignored.
 */
export function formFromRunBrief(form: Rc3BriefForm, brief: Record<string, unknown> | null | undefined): Rc3BriefForm {
  if (!brief) return form;
  const purpose = typeof brief.purpose === 'string' && (RC3_PURPOSES as readonly string[]).includes(brief.purpose)
    ? brief.purpose
    : null;
  const style = typeof brief.style === 'string' && brief.style.trim() ? brief.style : null;
  return {
    ...form,
    ...(purpose !== null ? { purpose } : {}),
    ...(style !== null ? { style } : {}),
    ...(typeof brief.allow_voiceover === 'boolean' ? { allowVoiceover: brief.allow_voiceover } : {}),
  };
}

/**
 * The brief sent with a script job. Audit F6b (owner-approved Option A): `genre` is Story setup's genre as its
 * canonical id (`toWorkGenreId`), placed after `style`; left out when there is none, so the brief is then as before.
 * No prompt text refers to it yet.
 */
export function buildBrief(form: Rc3BriefForm, opts: { genre?: string | null } = {}): Record<string, unknown> {
  return {
    package_version: 'RC3',
    purpose: form.purpose.trim() || DEFAULT_BRIEF_FORM.purpose,
    target_duration_sec: form.targetDurationSec,
    fps: 24,
    dialogue_language: 'ko',
    // Audio V6: narration only when the feature is on and the PD chose it for this run.
    allow_voiceover: isRc3VoiceoverEnabled() && Boolean(form.allowVoiceover),
    style: form.style.trim() || DEFAULT_BRIEF_FORM.style,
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
