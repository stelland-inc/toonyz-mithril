import { interpolate, type Translate, type TranslationKey } from '@/lib/i18n';
import { spendRefusalTextWith } from '@/lib/credits/refusal';
import type { Rc3SceneTexts } from '@/lib/rc3/sceneText';
import {
  isRc3DirectionCurrent,
  isRc3FrameApproved,
  isRc3FrameImageCurrent,
  isRc3StoryboardCurrent,
  isRc3VideoPlanCurrent,
} from '../../services/firestore/rc3Runs';
import type {
  Rc3AssetSource,
  Rc3Direction,
  Rc3Frame,
  Rc3Run,
  Rc3Storyboard,
  Rc3VideoPlan,
} from '../../services/firestore/types';

/**
 * Pure helpers for starting RC3's next text stage when the PD approves (#1023).
 * No React, no Firestore, no fetch.
 */

/** What an approval can also start (S1). Frames and clips are never started this way (R9). */
export type Rc3AutoStage = 'direction' | 'storyboard' | 'plan';

/** The three approvals, named by the doc being approved. */
export type Rc3ApprovalKind = 'script' | 'direction' | 'frame';

export interface Rc3ApproveLabel {
  key: TranslationKey;
  /** Values for `interpolate`; present only when the key has placeholders. */
  params?: { cap: string } | { count: number };
}

/** The backend refuses a duplicate with these two codes; neither is an error to the PD (S8). */
const SILENT_CODES = ['already_started', 'already_exists'];

export function isSilentAutoStartRefusal(code: string | null | undefined): boolean {
  return code !== null && code !== undefined && SILENT_CODES.includes(code);
}

/** `sheets_missing` (#1025): the approval is saved and nothing started, by design. Not an error. */
const WAITING_CODES = ['sheets_missing'];

export function isWaitingAutoStartRefusal(code: string | null | undefined): boolean {
  return code !== null && code !== undefined && WAITING_CODES.includes(code);
}

/**
 * The line shown when an auto-start was refused. The two spend refusals (#1053 S16) read as a
 * localized reason with the balance and estimate; any other code keeps the generic sentence.
 */
export function rc3AutoStartErrorText(
  error: { code: string; message?: string; balanceUsd?: number | null; estimateUsd?: number; committedUsd?: number },
  t: Translate,
  params: { stage: string; step: string }
): string {
  // E-04b (S3-110): the character approval check stopped the automatic start; the Direction step names who.
  if (error.code === 'step3_not_ready') return t('rc3_step3_gate_auto_stopped');
  if (error.code === 'step3_script_changed') return t('rc3_step3_gate_script_changed');
  // Audit P0.3 (UX-08): the backend's reason stands in for the bare code when present.
  return (
    spendRefusalTextWith(error, t) ??
    interpolate(t('rc3_auto_start_failed'), { stage: params.stage, code: error.message || error.code, step: params.step })
  );
}

/** `20` -> "20", `7.5` -> "7.5", `0.125` -> "0.13": what the PD would type, no trailing zeros. */
export function formatRc3Cap(capUsd: number): string {
  return String(Number(capUsd.toFixed(2)));
}

/**
 * True when approving the frame for `shotId` is the approval that completes the storyboard (S7):
 * it names a shot, that frame is drawn but not yet approved, and every other shot's frame is
 * approved. Computed from the frames the page already has, not from the next snapshot, so the
 * approval handler can decide before its own write lands.
 */
export function completesRc3Storyboard(
  storyboard: Rc3Storyboard,
  frames: Rc3Frame[],
  shotId: string,
  assetSources?: Record<string, Rc3AssetSource>,
  sceneTexts?: Record<string, Rc3SceneTexts>
): boolean {
  const shotIds = (storyboard.storyboard?.frames ?? []).map((f) => f.shot_id);
  if (!shotIds.includes(shotId)) return false;
  const byShot = new Map(frames.map((f) => [f.shotId, f]));
  const target = byShot.get(shotId);
  if (!target || !isRc3FrameImageCurrent(target, storyboard, assetSources, sceneTexts)) return false;
  if (isRc3FrameApproved(target, storyboard, assetSources, sceneTexts)) return false;
  return shotIds.every((id) => {
    if (id === shotId) return true;
    const frame = byShot.get(id);
    return frame !== undefined && isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts);
  });
}

/**
 * The approve button's label (S9). Script and direction approvals always say what they start. A
 * frame says so only when this approval completes the storyboard and the run has a cap to reuse
 * (S6); every other frame, and a run without a cap, keeps the plain label.
 */
export function rc3ApproveLabel(
  kind: Rc3ApprovalKind,
  options: {
    completesStoryboard?: boolean;
    lastBudgetUsd?: number | null;
    /** Script characters and places the sheets still lack; 0 or absent while docs load (#1025 S6). */
    missingCount?: number;
    /** A running or ready direction already fits the script: re-approving starts nothing (#1027 S17). */
    hasCurrentDirection?: boolean;
    /** A running or ready storyboard already fits the direction: same (#1027 S17). */
    hasCurrentStoryboard?: boolean;
  } = {}
): Rc3ApproveLabel {
  if (kind === 'script') {
    if (options.hasCurrentDirection) return { key: 'rc3_script_approve' };
    const count = options.missingCount;
    return typeof count === 'number' && count > 0
      ? { key: 'rc3_approve_needs_sheets', params: { count } }
      : { key: 'rc3_approve_and_start_direction' };
  }
  if (kind === 'direction') {
    return options.hasCurrentStoryboard
      ? { key: 'rc3_direction_approve' }
      : { key: 'rc3_approve_and_make_storyboard' };
  }
  const cap = options.lastBudgetUsd;
  if (options.completesStoryboard && typeof cap === 'number' && Number.isFinite(cap) && cap > 0) {
    return { key: 'rc3_approve_and_build_plan', params: { cap: formatRc3Cap(cap) } };
  }
  return { key: 'rc3_storyboard_frame_approve' };
}

/**
 * True when the storyboard already has a running or ready video plan that still fits it (#1026
 * S10). Re-approving a redrawn frame then starts nothing, and the approve button says so by
 * keeping its plain label. Mirrors the backend's blocking rule; a failed plan never counts.
 */
export function rc3HasCurrentPlan(plans: Rc3VideoPlan[], storyboard: Rc3Storyboard): boolean {
  return plans.some(
    (plan) => (plan.status === 'running' || plan.status === 'ready') && isRc3VideoPlanCurrent(plan, storyboard)
  );
}

/** The cap the plan auto-start sends, or null when the run has none (then nothing starts). */
export function rc3AutoPlanCap(lastBudgetUsd: number | null | undefined): number | null {
  return typeof lastBudgetUsd === 'number' && Number.isFinite(lastBudgetUsd) && lastBudgetUsd > 0
    ? lastBudgetUsd
    : null;
}

const BLOCKING = ['running', 'ready'];

/**
 * True when a running or ready direction already fits the run's script (#1027 S17). Re-approving
 * the script then starts nothing, and the approve button keeps its plain label. Mirrors the
 * backend's `covers` for the direction stage; a failed direction never counts.
 */
export function rc3HasCurrentDirection(directions: Rc3Direction[], run: Rc3Run): boolean {
  return directions.some((d) => BLOCKING.includes(d.status) && isRc3DirectionCurrent(d, run));
}

/** The storyboard twin of `rc3HasCurrentDirection`: a live storyboard that still fits the direction. */
export function rc3HasCurrentStoryboard(storyboards: Rc3Storyboard[], direction: Rc3Direction): boolean {
  return storyboards.some((s) => BLOCKING.includes(s.status) && isRc3StoryboardCurrent(s, direction));
}
