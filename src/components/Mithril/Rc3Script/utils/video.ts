import {
  isRc3DirectionCurrent,
  isRc3DirectionSheetsCurrent,
  isRc3StoryboardCurrent,
  isRc3VideoPlanCurrent,
  type Rc3SheetDocsLike,
} from '../../services/firestore/rc3Runs';
import type {
  Rc3Clip,
  Rc3Direction,
  Rc3Run,
  Rc3Storyboard,
  Rc3VideoPlan,
} from '../../services/firestore/types';

import { STEP3_CHANGED, jobFailureText } from '@/lib/credits/refusal';
import type { Translate } from '@/lib/i18n';
import { lipsyncBadgeData, type LipsyncBadgeData } from '../../shared/lipsyncBadge';

const IN_FLIGHT = ['queued', 'submitting', 'queued_for_provider', 'generating'];

/**
 * Owner decision R1 (2026-11-18): the clip's (or re-voice's) error code when the line's eleven_v3 take could not be
 * prepared. Nothing was rendered, and no other voice model read the line. Mirrors `rc3_clip_generation`.
 */
export const VOICE_PREPARE_FAILED = 'VOICE_PREPARE_FAILED';

/**
 * E2E 2026-11-18 (L-2): the clip's error code when its line is longer than the shot can lip-sync and the speaker is on
 * screen. Nothing was rendered; the clip records the line and the limit in `lipsyncFit`. Mirrors `rc3_clip_generation`.
 */
export const LINE_DOES_NOT_FIT = 'LINE_DOES_NOT_FIT';

/** Step 6 story audit: the clip was stopped before it was paid for; its picture has to be drawn again first. Mirrors
 * `rc4_clip_story.HELD`. */
export const PICTURE_AHEAD_OF_STORY = 'PICTURE_AHEAD_OF_STORY';

/** Stage 6: the clip was stopped before it was paid for; a picture it needs is not ready. Mirrors `rc4_approved_clip.PICTURE_FIRST`. */
export const CLIP_WAITS_FOR_PICTURE = 'CLIP_WAITS_FOR_PICTURE';
/** Stage 6: stopped before it was paid for; its text would open otherwise than its approved picture. Mirrors `rc4_approved_clip.HOLD`. */
export const CLIP_NOT_AS_APPROVED = 'CLIP_NOT_AS_APPROVED';

/**
 * Stage 6: the pictures a clip waits for: its own, and that of the shot it goes straight on from (as the plan recorded;
 * without that record, the shot before it). Mirrors `rc4_approved_clip.waits_for`.
 */
export function rc3ClipWaitsFor(plan: Rc3VideoPlan, shotId: string, notReady: ReadonlySet<string>): string[] {
  const ids = (plan.plan?.jobs ?? []).map((job) => job.shot_ids[0]);
  const before = plan.goingOn ? plan.goingOn[shotId] : ids[ids.indexOf(shotId) - 1];
  return [...new Set([shotId, before])].filter((id): id is string => Boolean(id) && notReady.has(id as string));
}

/**
 * 2026-12-15 (owner): Seedance's copyright filter refused the audio it made. The filter checks the output, which differs
 * each render, so the page asks to try again, in amber, not red. Mirrors `rc3_clip_generation`.
 */
export const AUDIO_COPYRIGHT_REFUSED = 'AUDIO_COPYRIGHT_REFUSED';

/** The provider's request id in the clip's error message, for support; null when it has none. */
export function rc3ClipRequestId(clip: Rc3Clip | undefined): string | null {
  const error = clip?.error;
  const message = typeof error === 'string' ? error : error?.message;
  return message?.match(/request id:\s*([A-Za-z0-9-]+)/i)?.[1] ?? null;
}

/**
 * Whether the PD may edit this plan's clip prompts (#998 D1, D6). Mirrors the backend route:
 * a ready plan with a plan and a generation, current against the storyboard, the direction and
 * the script, and no clip queued, submitting or generating.
 */
export function isRc3PlanPromptEditable(
  plan: Rc3VideoPlan,
  storyboard: Rc3Storyboard,
  direction: Rc3Direction,
  run: Rc3Run,
  clips: Rc3Clip[],
  sheetDocs?: Rc3SheetDocsLike
): boolean {
  return (
    plan.status === 'ready' &&
    plan.plan !== null &&
    plan.generation !== null &&
    isRc3VideoPlanCurrent(plan, storyboard) &&
    isRc3DirectionCurrent(direction, run) &&
    isRc3DirectionSheetsCurrent(direction, sheetDocs) &&
    isRc3StoryboardCurrent(storyboard, direction) &&
    !clips.some((clip) => IN_FLIGHT.includes(clip.status))
  );
}

function promptIn(generation: Rc3VideoPlan['generation'], plan: Rc3VideoPlan, shotId: string): string | null {
  const planJob = plan.plan?.jobs.find((j) => j.shot_ids[0] === shotId);
  if (!planJob) return null;
  return generation?.jobs.find((j) => j.job_id === planJob.job_id)?.provider_prompt ?? null;
}

/** The shot's prompt before any PD edit (#998 D5), or null when the plan was never edited. */
export function modelPrompt(plan: Rc3VideoPlan, shotId: string): string | null {
  return plan.modelGeneration ? promptIn(plan.modelGeneration, plan, shotId) : null;
}

/** True when the shot's prompt differs from the frozen model copy (#998 O7). False before any edit. */
export function promptDiffersFromModel(plan: Rc3VideoPlan, shotId: string): boolean {
  const model = modelPrompt(plan, shotId);
  const live = promptIn(plan.generation, plan, shotId);
  return model !== null && live !== null && model !== live;
}

export type LipsyncBadge = LipsyncBadgeData;

/** The lip-sync badge for a shot row (#1009 R11), or null for a clip with no spoken line or one made before lip-sync existed. */
export function lipsyncBadge(clip: Rc3Clip | undefined): LipsyncBadge | null {
  return lipsyncBadgeData(
    clip?.lipsyncStatus,
    clip?.lipsyncReason,
    clip?.lipsyncAttempts,
    clip?.lipsyncFit,
    clip?.lipsyncSpeedup,
    clip?.audioSource,
    clip?.nativeReason,
    clip?.dialogueAudio,
    // #1030: only a clip voiced on that path (a list of voices, or the RC3 voice list) reads as "voiced".
    Array.isArray(clip?.lipsyncVoice) || Boolean(clip?.voiceList)
  );
}

/**
 * The line shown under a failed clip. `BALANCE_TOO_LOW` (#1053 S9) is the chain stopping because
 * the account cannot cover the next render; it reads as a localized, actionable sentence.
 */
export function rc3ClipErrorText(clip: Rc3Clip | undefined, t: Translate): string | null {
  if (!clip?.error) return null;
  if (typeof clip.error === 'string') return jobFailureText(clip.error);
  if (clip.error.code === 'BALANCE_TOO_LOW') return t('credit_clip_balance_too_low');
  // Phase B review M-4: CC-3 refused the clip in the worker (an approved Step 3 record changed).
  if (clip.error.code === STEP3_CHANGED) return t('rc3_job_refused_step3_changed');
  // Step 6 check: the worker's own line names the numbers only ("Recorded cost $15.25 reached the $15.00 cap").
  // Step 6 story audit: the picture the clip opens on already shows what only comes in during the shot.
  if (clip.error.code === PICTURE_AHEAD_OF_STORY) return t('rc3_video_error_picture_ahead');
  if (clip.error.code === CLIP_WAITS_FOR_PICTURE) return t('rc4_clip_waits_error');
  if (clip.error.code === CLIP_NOT_AS_APPROVED) return t('rc4_clip_held');
  if (clip.error.code === 'BUDGET_REACHED') return t('rc3_video_error_budget_reached');
  return jobFailureText(clip.error.message);
}
