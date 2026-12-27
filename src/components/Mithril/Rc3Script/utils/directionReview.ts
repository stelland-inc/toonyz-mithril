/**
 * Step 4 review: every problem, warning and suggestion about a direction in one shape, so the page can group them, say
 * why each one matters and what the producer can do, and say in one word whether the direction can be approved. Pure:
 * the words are translation keys. The backend still decides what may be approved (`rc3_workflow`).
 */
import type { TranslationKey } from '@/lib/i18n';
import type { Rc3Direction } from '../../services/firestore/types';
import { SHOT_BUDGET, SHOT_TEXT_POLICY } from './directionReading';

export type ReviewGroup = 'blockers' | 'story' | 'camera' | 'staging' | 'duration' | 'text' | 'sheets';
/**
 * - `blocker`: cannot be approved until it is fixed or the direction is made again;
 * - `override`: can be approved only with a written reason;
 * - `warning`: worth a look, never in the way;
 * - `suggestion`: an idea from the checks of the reading and the shots.
 */
export type ReviewSeverity = 'blocker' | 'override' | 'warning' | 'suggestion';

export type Readiness = 'approved' | 'ready' | 'ready_warnings' | 'needs_reason' | 'needs_fix' | 'outdated' | 'not_ready';

/** The order the groups are shown in. */
export const REVIEW_GROUPS: readonly ReviewGroup[] = ['blockers', 'story', 'camera', 'staging', 'duration', 'text', 'sheets'];

export interface CheckWords {
  group: ReviewGroup;
  title: TranslationKey;
  why: TranslationKey;
  action: TranslationKey;
}

/** The direction check codes an approval can clear with a written reason (backend `rc3_workflow.REPAIRS`). */
const OVERRIDABLE = new Set([
  'UNKNOWN_ASSET',
  'PRESETS_DISABLED',
  'PRESET_ACTOR_SCOPE',
  'PRESET_FIELD_CONFLICT',
  'PRESET_MODE',
  'PRESET_NOT_ALLOWLISTED',
  'PRESET_REF',
  'PRESET_UNVERIFIED',
  'INVALID_ESTIMATE',
  'PD_NOT_APPROVED',
  'PD_REVIEW_MISSING',
  'REVIEW_CHECKS_INCOMPLETE',
  'REVIEW_EVIDENCE_MISSING',
  'UNRESOLVED_ISSUES',
  'STATE_REVIEW',
  'STAGING_STALE',
  'AGREE',
  'SHOT_MULTI_FRAMING',
  SHOT_BUDGET,
  SHOT_TEXT_POLICY,
]);

/** What a check code means to a producer. Codes of one kind share their words. */
const CHECK_WORDS: Record<string, CheckWords> = {
  BEAT_COVERAGE_OR_ORDER: { group: 'story', title: 'rc3_review_beats_title', why: 'rc3_review_beats_why', action: 'rc3_review_beats_action' },
  UNKNOWN_SCENE: { group: 'story', title: 'rc3_review_scene_title', why: 'rc3_review_scene_why', action: 'rc3_review_scene_action' },
  SHOT_SCENE_MISMATCH: { group: 'story', title: 'rc3_review_scene_title', why: 'rc3_review_scene_why', action: 'rc3_review_scene_action' },
  DUPLICATE_SHOT: { group: 'story', title: 'rc3_review_duplicate_shot_title', why: 'rc3_review_duplicate_shot_why', action: 'rc3_review_duplicate_shot_action' },
  ACTING_SCOPE: { group: 'story', title: 'rc3_review_acting_title', why: 'rc3_review_acting_why', action: 'rc3_review_acting_action' },
  DUPLICATE_ACTING: { group: 'story', title: 'rc3_review_acting_title', why: 'rc3_review_acting_why', action: 'rc3_review_acting_action' },
  UNKNOWN_ASSET: { group: 'sheets', title: 'rc3_review_asset_title', why: 'rc3_review_asset_why', action: 'rc3_review_asset_action' },
  SHOT_BACKGROUND_MISSING: { group: 'sheets', title: 'rc3_review_background_title', why: 'rc3_review_background_why', action: 'rc3_review_background_action' },
  SHOT_BACKGROUND_FOREIGN: { group: 'sheets', title: 'rc3_review_background_title', why: 'rc3_review_background_why', action: 'rc3_review_background_action' },
  STATE_REVIEW: { group: 'staging', title: 'rc3_review_state_review_title', why: 'rc3_review_state_review_why', action: 'rc3_review_state_review_action' },
  STATE_UNVERIFIED: { group: 'staging', title: 'rc3_review_state_unverified_title', why: 'rc3_review_state_unverified_why', action: 'rc3_review_state_unverified_action' },
  STAGING_FAILED: { group: 'staging', title: 'rc3_review_staging_failed_title', why: 'rc3_review_staging_failed_why', action: 'rc3_review_staging_failed_action' },
  STAGING_STALE: { group: 'staging', title: 'rc3_review_staging_stale_title', why: 'rc3_review_staging_stale_why', action: 'rc3_review_staging_stale_action' },
  SHOT_MULTI_FRAMING: { group: 'camera', title: 'rc3_review_framing_title', why: 'rc3_review_framing_why', action: 'rc3_review_framing_action' },
  [SHOT_TEXT_POLICY]: { group: 'text', title: 'rc3_review_text_policy_title', why: 'rc3_review_text_policy_why', action: 'rc3_review_text_policy_action' },
  [SHOT_BUDGET]: { group: 'duration', title: 'rc3_review_budget_title', why: 'rc3_review_budget_why', action: 'rc3_review_budget_action' },
};

const OTHER_CHECK: CheckWords = { group: 'blockers', title: 'rc3_review_other_title', why: 'rc3_review_other_why', action: 'rc3_review_other_action' };

/**
 * Slice 3: the direction checked against the approved Step 3 facts. Its check errors are `FACT:<code>:<shot>`; none can
 * be approved over with a reason (the direction is corrected, or the camera side chosen).
 */
export const FACT_KIND = 'FACT';
export const VIEWPOINT_MISSING = 'FACT_VIEWPOINT_MISSING';
export const VIEWPOINT_CONFLICT = 'FACT_VIEWPOINT_CONFLICT';
/** The fact codes whose row offers the camera-side choice. */
export const VIEWPOINT_CHOICE = new Set([VIEWPOINT_MISSING, VIEWPOINT_CONFLICT]);
const FACT_WORDS: Record<string, CheckWords> = {
  FACT_DOOR_CONFLICT: { group: 'blockers', title: 'rc4_fact_door_title', why: 'rc4_fact_door_why', action: 'rc4_fact_door_action' },
  FACT_OUTFIT_CONFLICT: { group: 'blockers', title: 'rc4_fact_outfit_title', why: 'rc4_fact_outfit_why', action: 'rc4_fact_outfit_action' },
  FACT_OBJECT_CONFLICT: { group: 'blockers', title: 'rc4_fact_object_title', why: 'rc4_fact_object_why', action: 'rc4_fact_object_action' },
  FACT_FIRST_MOMENT: { group: 'blockers', title: 'rc4_fact_first_moment_title', why: 'rc4_fact_first_moment_why', action: 'rc4_fact_first_moment_action' },
  FACT_VIEWPOINT_MISSING: { group: 'blockers', title: 'rc4_fact_viewpoint_title', why: 'rc4_fact_viewpoint_why', action: 'rc4_fact_viewpoint_action' },
  FACT_VIEWPOINT_UNKNOWN: { group: 'blockers', title: 'rc4_fact_viewpoint_unknown_title', why: 'rc4_fact_viewpoint_why', action: 'rc4_fact_viewpoint_action' },
  FACT_VIEWPOINT_CONFLICT: { group: 'blockers', title: 'rc4_fact_viewpoint_conflict_title', why: 'rc4_fact_viewpoint_conflict_why', action: 'rc4_fact_viewpoint_action' },
  FACT_SOURCE_UNAVAILABLE: { group: 'blockers', title: 'rc4_fact_unchecked_title', why: 'rc4_fact_unchecked_why', action: 'rc4_fact_unchecked_action' },
};

/**
 * One truth per shot: `AGREE:<code>:<shot>` where a shot's words and its staged scene still differ, or where something
 * carried through the shots, or clothes, has no Step 3 card. Approved over with a written reason only.
 */
export const AGREE_KIND = 'AGREE';
const AGREE_WORDS: Record<string, CheckWords> = {
  PERSON_NOT_THERE: { group: 'staging', title: 'rc4_agree_person_title', why: 'rc4_agree_why', action: 'rc4_agree_again_action' },
  DOOR_STATE: { group: 'staging', title: 'rc4_agree_door_title', why: 'rc4_agree_why', action: 'rc4_agree_again_action' },
  CAMERA_SIDE: { group: 'staging', title: 'rc4_agree_side_title', why: 'rc4_agree_why', action: 'rc4_agree_again_action' },
  START_STATE: { group: 'staging', title: 'rc4_agree_start_title', why: 'rc4_agree_start_why', action: 'rc4_agree_start_action' },
  ITEM_NO_CARD: { group: 'sheets', title: 'rc4_agree_item_title', why: 'rc4_agree_item_why', action: 'rc4_agree_item_action' },
  OUTFIT_UNFIT: { group: 'sheets', title: 'rc4_agree_outfit_title', why: 'rc4_agree_outfit_why', action: 'rc4_agree_outfit_action' },
};

/** The words of a check code: a fact check's by its own code, any other by its kind. */
function wordsOf(kind: string, rest: string[]): CheckWords {
  if (kind === FACT_KIND) {
    const code = rest[0] ?? '';
    return Object.prototype.hasOwnProperty.call(FACT_WORDS, code) ? FACT_WORDS[code] : OTHER_CHECK;
  }
  if (kind === AGREE_KIND) {
    const code = rest[0] ?? '';
    return Object.prototype.hasOwnProperty.call(AGREE_WORDS, code) ? AGREE_WORDS[code] : OTHER_CHECK;
  }
  return Object.prototype.hasOwnProperty.call(CHECK_WORDS, kind) ? CHECK_WORDS[kind] : OTHER_CHECK;
}

export interface CheckItem {
  code: string;
  /** The part before the first colon. */
  kind: string;
  severity: 'blocker' | 'override';
  words: CheckWords;
  /** The shot the code names, when it names one of the direction's shots. */
  shotId: string | null;
  /** The scene the code names, when it names one. */
  sceneId: string | null;
}

/** Whether a check code can be approved over with a written reason. */
export function canOverride(code: string): boolean {
  return OVERRIDABLE.has(code.split(':', 1)[0]);
}

export function checkItems(direction: Rc3Direction): CheckItem[] {
  const shots = new Map((direction.direction?.shots ?? []).map((s) => [s.shot_id, s.scene_id]));
  const scenes = new Set(shots.values());
  return direction.checkErrors.map((code) => {
    const [kind, ...rest] = code.split(':');
    const shotId = rest.find((part) => shots.has(part)) ?? null;
    const sceneId = shotId ? shots.get(shotId) ?? null : rest.find((part) => scenes.has(part)) ?? null;
    return { code, kind, severity: canOverride(code) ? 'override' : 'blocker', words: wordsOf(kind, rest), shotId, sceneId };
  });
}

const ADVICE_GROUP: Record<string, ReviewGroup> = {
  READING_MISSING: 'story',
  READING_INVALID: 'story',
  READING_SCENES: 'story',
  READING_BEAT: 'story',
  SHOT_NOTE_MISSING: 'camera',
  SHOT_NOTE_INVALID: 'camera',
  TENSION_FLAT: 'story',
  TENSION_ALL_HIGH: 'story',
  KEY_MOMENT_CROWDED: 'story',
  REACTION_UNSEEN: 'staging',
  SHOT_LINES_TOO_LONG: 'duration',
  SCENE_SHOTS_OVER_TIME: 'duration',
  FRAMING_MAY_BREAK: 'camera',
  TEXT_CUT_OFF: 'text',
};

/** Which group an advice code belongs to; an unknown one is about the story. */
export function adviceGroup(code: string): ReviewGroup {
  return Object.prototype.hasOwnProperty.call(ADVICE_GROUP, code) ? ADVICE_GROUP[code] : 'story';
}

export interface ReadinessInput {
  direction: Rc3Direction;
  approved: boolean;
  /** On the current script with unchanged sheets. */
  current: boolean;
  warnings: number;
  /** False on a server where check errors never stop an approval (no workflow contract). */
  strict: boolean;
  /** Stage 4A: position questions nobody settled; no written reason lifts them. */
  holding?: number;
}

/** The one thing a producer needs to know first: can this direction be approved, and on what terms. */
export function readiness({ direction, approved, current, warnings, strict, holding = 0 }: ReadinessInput): Readiness {
  if (direction.status !== 'ready' || !direction.direction) return 'not_ready';
  if (approved && current) return 'approved';
  if (!current) return 'outdated';
  if (holding > 0) return 'needs_fix';
  const items = checkItems(direction);
  if (items.length > 0 && strict) return items.some((item) => item.severity === 'blocker') ? 'needs_fix' : 'needs_reason';
  return items.length > 0 || warnings > 0 ? 'ready_warnings' : 'ready';
}

/** How many staging findings a direction carries that are worth a look (the scene checks and the episode checks). */
export function stagingWarnings(direction: Rc3Direction): number {
  if (direction.sceneGraphDigest !== direction.directionDigest) return 0;
  const scenes = Object.values(direction.sceneGraphs ?? {});
  const own = scenes.filter((entry) => !entry.stateValidation).reduce((sum, entry) => sum + entry.violations.length, 0);
  const lists = [direction.ledgerConflicts, direction.relationshipChecks, direction.abilityChecks, direction.timelineChecks, direction.worldChecks];
  return own + lists.reduce((sum, list) => sum + (list?.length ?? 0), 0);
}
