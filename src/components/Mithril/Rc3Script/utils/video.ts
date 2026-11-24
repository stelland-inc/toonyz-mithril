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

import type { Translate } from '@/lib/i18n';
import { lipsyncBadgeData, type LipsyncBadgeData } from '../../shared/lipsyncBadge';

const IN_FLIGHT = ['queued', 'submitting', 'generating'];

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
    clip?.nativeReason
  );
}

/**
 * The line shown under a failed clip. `BALANCE_TOO_LOW` (#1053 S9) is the chain stopping because
 * the account cannot cover the next render; it reads as a localized, actionable sentence.
 */
export function rc3ClipErrorText(clip: Rc3Clip | undefined, t: Translate): string | null {
  if (!clip?.error) return null;
  if (typeof clip.error === 'string') return clip.error;
  if (clip.error.code === 'BALANCE_TOO_LOW') return t('credit_clip_balance_too_low');
  return clip.error.message;
}
