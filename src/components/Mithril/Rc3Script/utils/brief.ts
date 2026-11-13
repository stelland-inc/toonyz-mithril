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

export function buildBrief(form: Rc3BriefForm): Record<string, unknown> {
  return {
    package_version: 'RC3',
    purpose: form.purpose.trim() || DEFAULT_BRIEF_FORM.purpose,
    target_duration_sec: form.targetDurationSec,
    fps: 24,
    dialogue_language: 'ko',
    // Audio V6: narration only when the feature is on and the PD chose it for this run.
    allow_voiceover: isRc3VoiceoverEnabled() && Boolean(form.allowVoiceover),
    style: form.style.trim() || DEFAULT_BRIEF_FORM.style,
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
