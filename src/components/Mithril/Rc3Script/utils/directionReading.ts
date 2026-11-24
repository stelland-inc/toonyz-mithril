/**
 * Step 4 direction reading: pure helpers for the page (STEP4_DIRECTION_TARGET_ARCHITECTURE.md §7).
 *
 * The reading is the AI's explanation, written before the shots; it is read-only and never approved by itself. These
 * helpers turn its codes and ids into plain words (story roles, framings, the two shot rules, the advice list) and
 * answer the small questions the page asks (which shots belong to a scene, may a direction with only shot-rule
 * errors be edited). No React, no Firestore.
 */
import { interpolate, type TranslationKey } from '@/lib/i18n';
import type {
  Rc3Direction,
  Rc3DirectionAdvice,
  Rc3FramingAngle,
  Rc3FramingSize,
  Rc3ReadingShot,
  Rc3StoryRole,
} from '../../services/firestore/types';
import { sceneLabel, shotLabel } from './shotLabels';
import { spellId } from './entityLabels';

type T = (key: TranslationKey) => string;

/** The check codes a marked direction adds (backend `rc3_direction_reading`). */
export const SHOT_MULTI_FRAMING = 'SHOT_MULTI_FRAMING';
export const SHOT_TEXT_POLICY = 'SHOT_TEXT_POLICY';
export const SHOT_BUDGET = 'SHOT_BUDGET';

/**
 * Where a shot-rule message is read, which decides the way out it offers:
 * - `editable`: the direction can be edited here (rewrite the shot, or run Direction again);
 * - `locked`: it cannot (a v4 direction, or one that is stale or busy): approve with a reason, or run Direction again;
 * - `edit`: an edit was refused for adding the problem: say what to change in the text.
 */
export type ShotRuleContext = 'editable' | 'locked' | 'edit';

const SHOT_RULE_KEYS: Record<string, Record<ShotRuleContext, TranslationKey>> = {
  [SHOT_MULTI_FRAMING]: {
    editable: 'rc3_check_shot_multi_framing',
    locked: 'rc3_check_shot_multi_framing_locked',
    edit: 'rc3_check_shot_multi_framing_edit',
  },
  [SHOT_TEXT_POLICY]: {
    editable: 'rc3_check_shot_text_policy',
    locked: 'rc3_check_shot_text_policy_locked',
    edit: 'rc3_check_shot_text_policy_edit',
  },
};

const STORY_ROLE_KEYS: Record<Rc3StoryRole, TranslationKey> = {
  opening: 'rc3_story_role_opening',
  setup: 'rc3_story_role_setup',
  inciting_incident: 'rc3_story_role_inciting_incident',
  development: 'rc3_story_role_development',
  escalation: 'rc3_story_role_escalation',
  turning_point: 'rc3_story_role_turning_point',
  climax: 'rc3_story_role_climax',
  falling_action: 'rc3_story_role_falling_action',
  resolution: 'rc3_story_role_resolution',
  transition: 'rc3_story_role_transition',
};

const SIZE_KEYS: Record<Rc3FramingSize, TranslationKey> = {
  extreme_wide: 'rc3_framing_size_extreme_wide',
  wide: 'rc3_framing_size_wide',
  full: 'rc3_framing_size_full',
  medium: 'rc3_framing_size_medium',
  medium_close: 'rc3_framing_size_medium_close',
  close_up: 'rc3_framing_size_close_up',
  extreme_close_up: 'rc3_framing_size_extreme_close_up',
};

const ANGLE_KEYS: Record<Rc3FramingAngle, TranslationKey> = {
  eye_level: 'rc3_framing_angle_eye_level',
  high: 'rc3_framing_angle_high',
  low: 'rc3_framing_angle_low',
  overhead: 'rc3_framing_angle_overhead',
  over_the_shoulder: 'rc3_framing_angle_over_the_shoulder',
  pov: 'rc3_framing_angle_pov',
  dutch: 'rc3_framing_angle_dutch',
};

const ADVICE_KEYS: Record<string, TranslationKey> = {
  READING_MISSING: 'rc3_advice_reading_missing',
  READING_INVALID: 'rc3_advice_reading_invalid',
  READING_SCENES: 'rc3_advice_reading_scenes',
  READING_BEAT: 'rc3_advice_reading_beat',
  READING_EVENT: 'rc3_advice_reading_event',
  READING_REVEAL: 'rc3_advice_reading_reveal',
  READING_ACTOR: 'rc3_advice_reading_actor',
  READING_NOTE_REF: 'rc3_advice_reading_note_ref',
  SHOT_NOTE_MISSING: 'rc3_advice_shot_note_missing',
  SHOT_NOTE_INVALID: 'rc3_advice_shot_note_invalid',
  TENSION_FLAT: 'rc3_advice_tension_flat',
  TENSION_ALL_HIGH: 'rc3_advice_tension_all_high',
  KEY_MOMENT_CROWDED: 'rc3_advice_key_moment_crowded',
  FRAMING_REPEATED: 'rc3_advice_framing_repeated',
  SCENE_SHOTS_OVER_TIME: 'rc3_advice_scene_over_time',
  READING_TREATMENT_SEQUENCE: 'rc3_advice_treatment_sequence',
  KEY_MOMENT_PLAN_MULTI_FRAMING: 'rc3_advice_key_moment_plan_multi_framing',
  KEY_MOMENT_NOT_SPLIT: 'rc3_advice_key_moment_not_split',
  TEXT_CUT_OFF: 'rc3_advice_text_cut_off',
};

/** The shot field names `TEXT_CUT_OFF` lists, as the shot view labels them. */
const FIELD_KEYS: Record<string, TranslationKey> = {
  purpose: 'rc3_direction_shot_purpose',
  entry_state: 'rc3_direction_edit_entry_state',
  exit_state: 'rc3_direction_edit_exit_state',
  camera_movement: 'rc3_direction_shot_camera',
  focus: 'rc3_direction_shot_focus',
  composition: 'rc3_direction_shot_composition',
  audio_intent: 'rc3_direction_shot_audio',
  acting: 'rc3_direction_shot_acting',
};

/** "Climax" for `climax`; an unknown value is spelled out. */
export function storyRoleLabel(t: T, role: string): string {
  const key = STORY_ROLE_KEYS[role as Rc3StoryRole];
  return key ? t(key) : spellId(role);
}

/** "Close-up · Low angle" for a shot's framing; an unknown value is spelled out. */
export function framingLabel(t: T, framing: { size: string; angle: string }): string {
  const size = SIZE_KEYS[framing.size as Rc3FramingSize];
  const angle = ANGLE_KEYS[framing.angle as Rc3FramingAngle];
  return [size ? t(size) : spellId(framing.size), angle ? t(angle) : spellId(framing.angle)].join(' · ');
}

/** The reading's notes for one shot, or null. */
export function readingShot(direction: Rc3Direction, shotId: string): Rc3ReadingShot | null {
  return direction.reading?.shots?.find((shot) => shot.shot_id === shotId) ?? null;
}

/** A test for "is this one of the direction's shot ids", for advice refs (shot ids come in several forms). */
export function shotIdTest(direction: Rc3Direction): (id: string) => boolean {
  const ids = new Set((direction.direction?.shots ?? []).map((shot) => shot.shot_id));
  return (id) => ids.has(id);
}

/** The shot ids of a scene, in shot order. */
export function shotsOfScene(direction: Rc3Direction, sceneId: string): string[] {
  return (direction.direction?.shots ?? []).filter((shot) => shot.scene_id === sceneId).map((shot) => shot.shot_id);
}

/** True for a code a marked direction adds: one framing per shot, the text policy, or the shot budget. */
export function isShotRuleCode(code: string): boolean {
  return code === SHOT_BUDGET || code.startsWith(`${SHOT_MULTI_FRAMING}:`) || code.startsWith(`${SHOT_TEXT_POLICY}:`);
}

/**
 * The plain sentence for a shot-rule check code, or null for any other code (shown as it is). `context` picks the way
 * out the sentence offers (see `ShotRuleContext`); the shot budget reads the same everywhere.
 */
export function shotRuleLabel(t: T, code: string, context: ShotRuleContext = 'editable'): string | null {
  if (code === SHOT_BUDGET) return t('rc3_check_shot_budget');
  const colon = code.indexOf(':');
  const keys = colon > 0 ? SHOT_RULE_KEYS[code.slice(0, colon)] : undefined;
  if (!keys) return null;
  return interpolate(t(keys[context]), { shot: shotLabel(t, code.slice(colon + 1)) });
}

/**
 * The approval refusal in the PD's words (Step 4 fix B2): what is in the way and what to do, never the server's English
 * sentence or its list of codes. `count` is the number of check errors the refusal names. Unknown codes get the
 * generic "could not save" sentence.
 */
export function approvalRefusalText(t: T, code: string | undefined, count: number): string {
  switch (code) {
    case 'override_reason_required':
      return interpolate(t('rc3_direction_approve_needs_reason'), { count: String(count) });
    case 'check_errors':
      return interpolate(t('rc3_direction_approve_blocked'), { count: String(count) });
    case 'direction_not_ready':
      return t('rc3_direction_approve_not_ready');
    case 'direction_changed':
      return t('rc3_direction_approve_direction_changed');
    case 'script_changed':
      return t('rc3_direction_approve_script_changed');
    default:
      return t('rc3_direction_approve_failed');
  }
}

/**
 * Step 4 fix B3: a v4 direction (made with checked scene states, `stateValidationSummary`) is never editable; the
 * server refuses every edit and reset of it (rc3_direction_jobs edit route). The page hides Edit and says why.
 */
export function isV4Direction(direction: Rc3Direction): boolean {
  return direction.stateValidationSummary != null;
}

/** The shot-level advice for one shot (advice whose `ref` is that shot id). */
export function shotAdvice(direction: Rc3Direction, shotId: string): Rc3DirectionAdvice[] {
  return (direction.directionAdvice ?? []).filter((item) => item.ref === shotId);
}

/**
 * A readable name for an advice `ref`: a shot id, a scene id, or "scene/thing" (a beat, an actor or an event).
 * `beatText` and `nameOf` turn a beat id and an actor id into words; anything else is spelled out.
 */
export function adviceRefLabel(
  t: T,
  ref: string | null,
  beatText: (beatId: string) => string | undefined,
  nameOf: (id: string) => string,
  isShot: (id: string) => boolean = () => false
): string {
  if (!ref) return '';
  const [head, tail] = ref.split('/', 2);
  const one = (id: string): string => {
    // `isShot`: the direction's own shot ids, whatever their form ("s03_03", "SH08"), so none is read as a scene.
    if (isShot(id) || /^S\d+_SH(?:OT)?\d+$/i.test(id)) return shotLabel(t, id);
    // A beat before a scene: beat ids ("S02_B04") also start like scene ids.
    const text = beatText(id);
    if (text) return `“${text.length > 40 ? `${text.slice(0, 40)}…` : text}”`;
    if (/^S\d+_/i.test(id)) return sceneLabel(t, id);
    return nameOf(id);
  };
  return tail === undefined ? one(head) : `${one(head)} · ${one(tail)}`;
}

/** The plain sentence for one advice item. */
export function adviceLabel(
  t: T,
  advice: Rc3DirectionAdvice,
  beatText: (beatId: string) => string | undefined,
  nameOf: (id: string) => string,
  isShot?: (id: string) => boolean
): string {
  const key = ADVICE_KEYS[advice.code];
  if (!key) return interpolate(t('rc3_advice_unknown'), { code: advice.code });
  const detail = (advice.detail && typeof advice.detail === 'object' ? advice.detail : {}) as Record<string, unknown>;
  const fields = Array.isArray(advice.detail)
    ? (advice.detail as unknown[])
        .filter((field): field is string => typeof field === 'string')
        .map((field) => (FIELD_KEYS[field] ? t(FIELD_KEYS[field]) : spellId(field)))
        .join(', ')
    : '';
  return interpolate(t(key), {
    ref: adviceRefLabel(t, advice.ref, beatText, nameOf, isShot),
    count: String(detail.shots ?? ''),
    shots: String(detail.shots ?? ''),
    seconds: String(detail.estimatedSec ?? ''),
    planned: String(detail.planned ?? ''),
    fields,
  });
}

/** A tension value (1-5) as a bar width in percent; anything else is 0. */
export function tensionPercent(value: unknown): number {
  return typeof value === 'number' && value >= 1 && value <= 5 ? Math.round((value / 5) * 100) : 0;
}

/**
 * Whether a direction's check errors leave it editable: none, or only shot-rule codes. A marked direction is always
 * made with the workflow contract, so the server accepts an edit that adds no error (rc3_direction_jobs edit route).
 */
export function onlyShotRuleErrors(checkErrors: string[]): boolean {
  return checkErrors.every(isShotRuleCode);
}
