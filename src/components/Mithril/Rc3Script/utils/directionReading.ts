/**
 * Step 4 direction reading and editor pass: pure helpers for the page (STEP4_FINAL_QUALITY_REPORT.md).
 *
 * The reading is the AI's explanation, written before the shots; it is read-only and never approved by itself. These
 * helpers turn its codes and ids into plain words (the take's camera path, the editor's problems, the shot rules, the
 * advice list) and answer the small questions the page asks. No React, no Firestore.
 */
import { interpolate, type TranslationKey } from '@/lib/i18n';
import type { Rc3Direction, Rc3DirectionAdvice, Rc3ReadingShot, Rc3TakePath } from '../../services/firestore/types';
import { sceneLabel, shotLabel } from './shotLabels';
import { spellId } from './entityLabels';

type T = (key: TranslationKey) => string;

/** The reading version this page shows; an earlier one is named, not drawn. */
export const READING_VERSION = 3;

/** The check codes a marked direction adds (backend `rc3_direction_reading`). */
export const SHOT_TEXT_POLICY = 'SHOT_TEXT_POLICY';
export const SHOT_BUDGET = 'SHOT_BUDGET';

/**
 * Where a shot-rule message is read, which decides the way out it offers:
 * - `editable`: the direction can be edited here (rewrite the shot, or run Direction again);
 * - `locked`: it cannot (a v4 direction, or one that is stale or busy): approve with a reason, or run Direction again;
 * - `edit`: an edit was refused for adding the problem: say what to change in the text.
 */
export type ShotRuleContext = 'editable' | 'locked' | 'edit';

const TEXT_POLICY_KEYS: Record<ShotRuleContext, TranslationKey> = {
  editable: 'rc3_check_shot_text_policy',
  locked: 'rc3_check_shot_text_policy_locked',
  edit: 'rc3_check_shot_text_policy_edit',
};

const PATH_KEYS: Record<Rc3TakePath, TranslationKey> = {
  static: 'rc3_take_path_static',
  push_in: 'rc3_take_path_push_in',
  pull_out: 'rc3_take_path_pull_out',
  pan: 'rc3_take_path_pan',
  tilt: 'rc3_take_path_tilt',
  track: 'rc3_take_path_track',
  follow_handheld: 'rc3_take_path_follow_handheld',
  arc: 'rc3_take_path_arc',
  crane: 'rc3_take_path_crane',
  pov_move: 'rc3_take_path_pov_move',
  rack_focus: 'rc3_take_path_rack_focus',
};

const PROBLEM_KEYS: Record<string, TranslationKey> = {
  two_pictures: 'rc3_editor_problem_two_pictures',
  unseen_acting: 'rc3_editor_problem_unseen_acting',
  camera_conflict: 'rc3_editor_problem_camera_conflict',
  crowded_moment: 'rc3_editor_problem_crowded_moment',
  missing_reaction: 'rc3_editor_problem_missing_reaction',
  named_emotion: 'rc3_editor_problem_named_emotion',
  weak_first_frame: 'rc3_editor_problem_weak_first_frame',
  no_change: 'rc3_editor_problem_no_change',
  on_screen_text: 'rc3_editor_problem_on_screen_text',
  invented: 'rc3_editor_problem_invented',
  continuity: 'rc3_editor_problem_continuity',
  flat_opening: 'rc3_editor_problem_flat_opening',
  flat_ending: 'rc3_editor_problem_flat_ending',
  code_found: 'rc3_editor_problem_code_found',
};

const ADVICE_KEYS: Record<string, TranslationKey> = {
  READING_MISSING: 'rc3_advice_reading_missing',
  READING_INVALID: 'rc3_advice_reading_invalid',
  READING_SCENES: 'rc3_advice_reading_scenes',
  READING_BEAT: 'rc3_advice_reading_beat',
  SHOT_NOTE_MISSING: 'rc3_advice_shot_note_missing',
  SHOT_NOTE_INVALID: 'rc3_advice_shot_note_invalid',
  TENSION_FLAT: 'rc3_advice_tension_flat',
  TENSION_ALL_HIGH: 'rc3_advice_tension_all_high',
  KEY_MOMENT_CROWDED: 'rc3_advice_key_moment_crowded',
  REACTION_UNSEEN: 'rc3_advice_reaction_unseen',
  SHOT_LINES_TOO_LONG: 'rc3_advice_lines_too_long',
  FRAMING_MAY_BREAK: 'rc3_advice_framing_may_break',
  SCENE_SHOTS_OVER_TIME: 'rc3_advice_scene_over_time',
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

/** "Slow push-in" for a take's path; an unknown value is spelled out. */
export function takePathLabel(t: T, path: string): string {
  const key = PATH_KEYS[path as Rc3TakePath];
  return key ? t(key) : spellId(path);
}

/** The editor's problem in plain words; an unknown value is spelled out. */
export function editorProblemLabel(t: T, problem: string): string {
  return PROBLEM_KEYS[problem] ? t(PROBLEM_KEYS[problem]) : spellId(problem);
}

/** The editor's sentence without the beat and shot ids it sometimes quotes ("… (S02_B04, S02_B05)"). */
export function withoutIds(text: string): string {
  return text.replace(/\s*\((?:S\d+_(?:B|SH)\d+[a-z]?(?:\s*(?:[,·와과및&~-]|,?\s*\b(?:and|or|to)\b)\s*)?)+\)/gi, '').trim();
}

/** The reading's take for one shot, or null. */
export function readingShot(direction: Rc3Direction, shotId: string): Rc3ReadingShot | null {
  const shot = direction.reading?.shots?.find((item) => item.shot_id === shotId) ?? null;
  return shot?.take ? shot : null;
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

/** True for a code a marked direction adds: the text policy, or the shot budget. */
export function isShotRuleCode(code: string): boolean {
  return code === SHOT_BUDGET || code.startsWith(`${SHOT_TEXT_POLICY}:`);
}

/**
 * The plain sentence for a shot-rule check code, or null for any other code (shown as it is). `context` picks the way
 * out the sentence offers (see `ShotRuleContext`); the shot budget reads the same everywhere.
 */
export function shotRuleLabel(t: T, code: string, context: ShotRuleContext = 'editable'): string | null {
  if (code === SHOT_BUDGET) return t('rc3_check_shot_budget');
  if (!code.startsWith(`${SHOT_TEXT_POLICY}:`)) return null;
  return interpolate(t(TEXT_POLICY_KEYS[context]), { shot: shotLabel(t, code.slice(SHOT_TEXT_POLICY.length + 1)) });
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
    case 'staging_changed': // stage 2F: the positions changed after the page showed them
      return t('rc3_direction_approve_direction_changed');
    case 'script_changed':
      return t('rc3_direction_approve_script_changed');
    case 'direction_contradicts_facts':
      return t('rc4_fact_approve_refused');
    case 'facts_unreadable':
      return t('rc4_fact_unchecked_title');
    case 'shots_unchecked':
      return t('rc4_agree_unchecked');
    case 'positions_open': // stage 4A: no written reason lifts it
      return interpolate(t('rc4_positions_approve_held'), { count: String(count) });
    case 'positions_not_compared':
      return interpolate(t('rc4_positions_approve_unsure'), { count: String(count) });
    case 'step3_changed':
      // CC-3: an approved Step 3 character or item changed after this direction was made (the server refuses).
      return t('rc3_direction_approve_step3_changed');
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

/** The advice for one shot (its `ref` is the shot id, alone or before a beat). */
export function shotAdvice(direction: Rc3Direction, shotId: string): Rc3DirectionAdvice[] {
  return (direction.directionAdvice ?? []).filter((item) => item.ref === shotId || item.ref?.startsWith(`${shotId}/`));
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
    seconds: String(detail.estimatedSec ?? detail.seconds ?? ''),
    lines: String(detail.lines ?? ''),
    limit: String(detail.limit ?? ''),
    name: typeof detail.actor === 'string' ? nameOf(detail.actor) : '',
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
