import type { Language } from '@/components/Types';
import { interpolate, translate, type Translate, type TranslationKey } from '@/lib/i18n';
import { formatSpend } from './format';
import { getActiveLanguage } from '@/lib/i18n/activeLanguage';

/**
 * Spend refusals (#1053 S16). The backend answers 402 `{code, message, balanceUsd, estimateUsd}`;
 * the submit proxies pass the object through `submitError`, and the orchestrator hooks turn it
 * into localized text here. Pure apart from `readStoredLanguage`.
 */

export const SPEND_REFUSAL_KEYS: Record<string, TranslationKey> = {
  no_credits: 'credit_refusal_no_credits',
  balance_too_low: 'credit_refusal_balance_too_low',
};

/** True for the two codes `enforce_spend` raises. */
export function isSpendRefusalCode(code: unknown): code is 'no_credits' | 'balance_too_low' {
  return typeof code === 'string' && code in SPEND_REFUSAL_KEYS;
}

/** The page's language for code outside React: a stored override, else what the page shows, else Korean. */
export function readStoredLanguage(): Language {
  try {
    const stored = typeof localStorage === 'undefined' ? null : localStorage.getItem('language_override');
    return (stored as Language | null) || getActiveLanguage() || 'ko';
  } catch {
    return 'ko';
  }
}

export interface SpendRefusalFields {
  code?: unknown;
  balanceUsd?: unknown;
  estimateUsd?: unknown;
  /** What unfinished jobs still hold against the balance (#1053 step 16). */
  committedUsd?: unknown;
}

/** Localized refusal text with the balance and the estimate filled in; `null` for any other error. */
export function spendRefusalText(
  fields: SpendRefusalFields,
  language: Language = readStoredLanguage(),
): string | null {
  return spendRefusalTextWith(fields, (key) => translate(key, language));
}

/** Same as `spendRefusalText` for callers that already hold a `t()` (components). */
export function spendRefusalTextWith(fields: SpendRefusalFields, t: Translate): string | null {
  if (!isSpendRefusalCode(fields.code)) return null;
  const balance = typeof fields.balanceUsd === 'number' ? fields.balanceUsd : 0;
  const estimate = typeof fields.estimateUsd === 'number' ? fields.estimateUsd : 0;
  const committed = typeof fields.committedUsd === 'number' ? fields.committedUsd : 0;
  const key: TranslationKey =
    fields.code === 'balance_too_low' && committed > 0
      ? 'credit_refusal_balance_too_low_running'
      : SPEND_REFUSAL_KEYS[fields.code];
  return interpolate(t(key), {
    balance: formatSpend(balance),
    estimate: formatSpend(estimate),
    committed: formatSpend(committed),
  });
}

/**
 * CC-3 (Phase A review M-3): an approved Step 3 character or item changed after the direction was made; every job that
 * would draw from it is refused with this code, said in the page's own words in either language.
 */
export const STEP3_CHANGED = 'step3_changed';

/** What a submit hook returns as `error`: the localized refusal, else the proxy's message. */
export function submitFailureText(
  data: SpendRefusalFields & { error?: unknown },
  fallback: string,
  language: Language = readStoredLanguage(),
): string {
  const refusal = spendRefusalText(data, language);
  if (refusal) return refusal;
  if (data.code === STEP3_CHANGED) return translate('rc3_job_refused_step3_changed', language);
  const known = typeof data.code === 'string' ? FRIENDLY_CODE_KEYS[data.code] : undefined;
  if (known) return translate(known, language);
  if (typeof data.error === 'string' && data.error && !looksTechnical(data.error)) return data.error;
  // Handoff §4.3: never a bare technical line; the generic sentence says what happened and what to do.
  // An empty fallback means the caller words the failure itself.
  if (fallback === '') return '';
  return !looksTechnical(fallback) ? fallback : translate('error_not_started_generic', language);
}

/**
 * Codes that have a plain sentence of their own (handoff §6 error-copy table). The backend's own
 * sentences are kept for every other refusal: they name the item that changed and what to do.
 */
export const FRIENDLY_CODE_KEYS: Record<string, TranslationKey> = {
  duplicate_request: 'paid_in_progress_notice',
  paid_action_in_progress: 'paid_in_progress_notice',
  paid_action_cancelled: 'paid_cancelled_notice',
  paid_action_unconfirmed: 'paid_cancelled_notice',
  already_started: 'error_already_running',
  // Handoff P0-2: the server refuses a second start of work still running (rc3_running_guard).
  already_running: 'error_already_running',
  network_error: 'error_network',
  backend_unreadable: 'error_server_problem',
  VIDEO_PROVIDER_UNAVAILABLE: 'error_video_service_unavailable',
  // Stage 6: the picture this clip opens on is not ready.
  CLIP_WAITS_FOR_PICTURE: 'rc4_clip_waits_error',
};

/** A developer's line (fallbacks such as "Failed to submit RC3 frame job", HTTP codes, stack traces). */
export function looksTechnical(text: string): boolean {
  return (
    /^Failed to \w+/i.test(text) ||
    /^Unknown error\b/i.test(text) ||
    /^Job [0-9a-f-]{8,} not found/i.test(text) ||
    /\bJSON\b|Internal Server Error|Bad Gateway/i.test(text) ||
    /\b(RC3|HTTP|status code|Traceback|Exception|TypeError|undefined|null)\b/.test(text) ||
    /\b[A-Z][A-Za-z]*Error\b/.test(text) ||
    // An exception's class name first ("InvalidArgument: 400 …").
    /^[A-Z][a-z]+[A-Z][A-Za-z]*: /.test(text) ||
    // The same with nothing to say: one word and "None", or only "None" ("Unknown: None", "Cancelled: None").
    /^(?:[A-Z][A-Za-z]*: ?)?(?:None)?$/.test(text.trim()) ||
    // A service's own status name in front ("Unavailable: 503 connection reset", "Aborted: too much contention").
    /^(?:Aborted|Cancelled|Canceled|Conflict|Forbidden|Internal|Unauthenticated|Unauthorized|Unavailable|Unknown): /.test(text) ||
    /^[a-z]+(_[a-z]+)+$/.test(text.trim())
  );
}

/**
 * A finished job's failure, in a plain sentence (handoff §4.3): a provider's usage limit or a time-out gets its own
 * sentence, any other developer's line the generic one; a sentence the server wrote for people is kept.
 */
export function jobFailureText(error: unknown, language: Language = readStoredLanguage()): string {
  const text = typeof error === 'string' ? error.trim() : '';
  const held = heldFrameText(text, language);
  if (held) return held;
  if (!text || text === 'failed' || text === 'blocked') return translate('error_job_failed_generic', language);
  if (/quota|rate.?limit|\b429\b|too many requests|resource.?exhausted/i.test(text)) return translate('error_provider_quota', language);
  if (/timed? ?out|timeout|deadline exceeded/i.test(text)) return translate('error_provider_timeout', language);
  return looksTechnical(text) ? translate('error_job_failed_generic', language) : text;
}

/** A keyframe held before it was paid for, because no picture could show what it asks (the server's `rc3_frame_prompt`). */
const HELD_FRAMES: Record<string, TranslationKey> = {
  FRAME_HELD_BEHIND_DOOR: 'rc3_frame_held_behind_door',
  FRAME_HELD_DOOR_PICTURE: 'rc3_frame_held_door_picture',
};

/** What the person can do about a held keyframe, in the page's words; null for any other failure. */
export function heldFrameText(error: unknown, language: Language = readStoredLanguage()): string | null {
  const key = typeof error === 'string' ? HELD_FRAMES[error.split(':', 1)[0].trim()] : undefined;
  return key ? translate(key, language) : null;
}

/** The text of a "Not now" in the confirmation: the person's own choice, so a page shows no error for it. */
export function saidNotNow(error: unknown): boolean {
  return error === translate('paid_cancelled_notice', 'ko') || error === translate('paid_cancelled_notice', 'en');
}

/** A browser's own words for a request that never reached the server. */
const NETWORK_FAILURE = /failed to fetch|networkerror|network request failed|load failed|err_internet_disconnected/i;

/**
 * An action the person pressed that did not go through (stop, redraw, make again), in a plain sentence (handoff §4.3):
 * a dropped connection says so, a developer's line becomes the generic sentence, a sentence written for people is kept.
 */
export function actionFailureText(error: unknown, language: Language = readStoredLanguage()): string {
  const text = typeof error === 'string' ? error.trim() : error instanceof Error ? error.message.trim() : '';
  if (text && NETWORK_FAILURE.test(text)) return translate('error_network', language);
  if (!text || looksTechnical(text)) return translate('error_action_failed_generic', language);
  return text;
}
