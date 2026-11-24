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
export const SHOT_BUDGET = 'SHOT_BUDGET';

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

/** The shot ids of a scene, in shot order. */
export function shotsOfScene(direction: Rc3Direction, sceneId: string): string[] {
  return (direction.direction?.shots ?? []).filter((shot) => shot.scene_id === sceneId).map((shot) => shot.shot_id);
}

/** True for a code a marked direction adds: one framing per shot, or the shot budget. */
export function isShotRuleCode(code: string): boolean {
  return code === SHOT_BUDGET || code.startsWith(`${SHOT_MULTI_FRAMING}:`);
}

/** The plain sentence for a shot-rule check code, or null for any other code (shown as it is). */
export function shotRuleLabel(t: T, code: string): string | null {
  if (code === SHOT_BUDGET) return t('rc3_check_shot_budget');
  if (code.startsWith(`${SHOT_MULTI_FRAMING}:`)) {
    return interpolate(t('rc3_check_shot_multi_framing'), { shot: shotLabel(t, code.slice(SHOT_MULTI_FRAMING.length + 1)) });
  }
  return null;
}

/**
 * A readable name for an advice `ref`: a shot id, a scene id, or "scene/thing" (a beat, an actor or an event).
 * `beatText` and `nameOf` turn a beat id and an actor id into words; anything else is spelled out.
 */
export function adviceRefLabel(
  t: T,
  ref: string | null,
  beatText: (beatId: string) => string | undefined,
  nameOf: (id: string) => string
): string {
  if (!ref) return '';
  const [head, tail] = ref.split('/', 2);
  const one = (id: string): string => {
    if (/^S\d+_SH(?:OT)?\d+$/i.test(id)) return shotLabel(t, id);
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
  nameOf: (id: string) => string
): string {
  const key = ADVICE_KEYS[advice.code];
  if (!key) return interpolate(t('rc3_advice_unknown'), { code: advice.code });
  const detail = (advice.detail && typeof advice.detail === 'object' ? advice.detail : {}) as Record<string, unknown>;
  return interpolate(t(key), {
    ref: adviceRefLabel(t, advice.ref, beatText, nameOf),
    count: String(detail.shots ?? ''),
    shots: String(detail.shots ?? ''),
    seconds: String(detail.estimatedSec ?? ''),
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
