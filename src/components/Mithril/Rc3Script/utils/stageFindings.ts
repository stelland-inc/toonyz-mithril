/**
 * Step 4 StageBoard: what the plan's checks found, in the producer's words. Advice only: nothing here stops an approval.
 * Every code the server has a sentence for is here (a test keeps the two lists equal); a new one gets a general sentence,
 * never its code. Pure.
 */
import { interpolate, type TranslationKey } from '@/lib/i18n';
import type { Rc3BlockingFinding } from '@/lib/rc3/rc3Blocking';
import { particles, type StageName } from './stageWords';

type T = (key: TranslationKey) => string;

export const FINDING_KEYS: Record<string, TranslationKey> = {
  SCENE_NOT_STAGED: 'rc3_stage_find_scene_not_staged',
  SHOT_NOT_STAGED: 'rc3_stage_find_shot_not_staged',
  ACTOR_NOT_STAGED: 'rc3_stage_find_actor_not_staged',
  POSITION_UNKNOWN: 'rc3_stage_find_position_unknown',
  FACING_UNKNOWN: 'rc3_stage_find_facing_unknown',
  ITEM_NOT_STAGED: 'rc3_stage_find_item_not_staged',
  SEAT_UNKNOWN: 'rc3_stage_find_seat_unknown',
  MOVES_WHILE_SEATED: 'rc3_stage_find_moves_while_seated',
  ENTERS_AWAY_FROM_DOOR: 'rc3_stage_find_enters_away_from_door',
  EXITS_AWAY_FROM_DOOR: 'rc3_stage_find_exits_away_from_door',
  DOOR_CLOSED: 'rc3_stage_find_door_closed',
  CONTACT_FROM_AFAR: 'rc3_stage_find_contact_from_afar',
  SCENE_START_CHANGED: 'rc3_stage_find_scene_start_changed',
  IN_FRAME_ABSENT: 'rc3_stage_find_in_frame_absent',
  IN_FRAME_UNKNOWN: 'rc3_stage_find_in_frame_unknown',
  BEHIND_CLOSED_DOOR: 'rc3_stage_find_behind_closed_door',
  CAMERA_TARGET_ABSENT: 'rc3_stage_find_camera_target_absent',
  CAMERA_TARGET_NOT_IN_FRAME: 'rc3_stage_find_camera_target_not_in_frame',
  ACTOR_OFF_SCREEN: 'rc3_stage_find_actor_off_screen',
  FACE_NOT_STAGED: 'rc3_stage_find_face_not_staged',
  AXIS_CROSSED: 'rc3_stage_find_axis_crossed',
  SINGLE_SIDE_FLIPPED: 'rc3_stage_find_single_side_flipped',
  CONTINUOUS_SIDE_JUMP: 'rc3_stage_find_continuous_side_jump',
  CONTINUOUS_SETUP_CHANGED: 'rc3_stage_find_continuous_setup_changed',
  REACTION_MISSING: 'rc3_stage_find_reaction_missing',
  REACTION_OFF_SCREEN: 'rc3_stage_find_reaction_off_screen',
  FACE_HIDDEN: 'rc3_stage_find_face_hidden',
  GAZE_TARGET_ABSENT: 'rc3_stage_find_gaze_target_absent',
  FACING_LEFT_BEHIND: 'rc3_stage_find_facing_left_behind',
};

const ATTRIBUTES: Record<string, TranslationKey> = {
  zone: 'rc3_stage_field_zone',
  posture: 'rc3_stage_field_posture',
  holding: 'rc3_stage_field_holding',
  outfit: 'rc3_stage_field_outfit',
};

const own = (map: Record<string, TranslationKey>, value: string): TranslationKey | undefined =>
  Object.prototype.hasOwnProperty.call(map, value) ? map[value] : undefined;

/** One finding as a sentence. `name` reads the ids of its own scene, `shotName` a shot's. */
export function findingText(t: T, finding: Rc3BlockingFinding, name: StageName, shotName: (id: string) => string): string {
  const detail = finding.detail ?? {};
  const value = (key: string) => (typeof detail[key] === 'string' ? (detail[key] as string) : '');
  const named = (id: string) => (id ? name(id) : t('rc3_stage_unknown'));
  const attribute = own(ATTRIBUTES, value('attribute'));
  return particles(
    interpolate(t(own(FINDING_KEYS, finding.code) ?? 'rc3_stage_find_other'), {
      who: finding.entity ? name(finding.entity) : t('rc3_stage_find_this_shot'),
      other: named(value('other') || value('actor')),
      place: named(value('zone')),
      door: named(value('opening')),
      target: named(value('facing')),
      since: value('since') ? shotName(value('since')) : t('rc3_stage_unknown'),
      attribute: attribute ? t(attribute) : t('rc3_stage_unknown'),
    })
  );
}
