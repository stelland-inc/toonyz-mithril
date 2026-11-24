/**
 * Step 4 staging in the producer's words: the staging pass writes short English codes ("MCU", "shot_reverse_shot",
 * "fear.panic"); the page never shows one. An unknown value is spelled out, never hidden. No React.
 */
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { spellId } from './entityLabels';
import type { StageActor, StageChange } from './stagePlan';

type T = (key: TranslationKey) => string;
/** The readable name of an id (a person, a place in the scene, a door, an object). */
export type StageName = (id: string | null | undefined) => string;

const POSTURE: Record<string, TranslationKey> = {
  standing: 'rc3_stage_posture_standing',
  sitting: 'rc3_stage_posture_sitting',
  lying: 'rc3_stage_posture_lying',
  kneeling: 'rc3_stage_posture_kneeling',
  fallen: 'rc3_stage_posture_fallen',
  walking: 'rc3_stage_posture_walking',
  running: 'rc3_stage_posture_running',
};
const SIZE: Record<string, TranslationKey> = {
  ECU: 'rc3_stage_size_ECU',
  CU: 'rc3_stage_size_CU',
  MCU: 'rc3_stage_size_MCU',
  MS: 'rc3_stage_size_MS',
  MLS: 'rc3_stage_size_MLS',
  WS: 'rc3_stage_size_WS',
  EWS: 'rc3_stage_size_EWS',
};
const ANGLE: Record<string, TranslationKey> = {
  eye: 'rc3_stage_angle_eye',
  low: 'rc3_stage_angle_low',
  high: 'rc3_stage_angle_high',
  top: 'rc3_stage_angle_top',
  pov: 'rc3_stage_angle_pov',
};
const MOVE: Record<string, TranslationKey> = {
  static: 'rc3_stage_move_static',
  pan: 'rc3_stage_move_pan',
  tilt: 'rc3_stage_move_tilt',
  dolly_in: 'rc3_stage_move_dolly_in',
  dolly_out: 'rc3_stage_move_dolly_out',
  track: 'rc3_stage_move_track',
  handheld: 'rc3_stage_move_handheld',
};
const SCREEN: Record<string, TranslationKey> = {
  left: 'rc3_stage_screen_left',
  center: 'rc3_stage_screen_center',
  right: 'rc3_stage_screen_right',
};
const DEPTH: Record<string, TranslationKey> = {
  fore: 'rc3_stage_depth_fore',
  mid: 'rc3_stage_depth_mid',
  back: 'rc3_stage_depth_back',
};
const DOOR: Record<string, TranslationKey> = {
  closed: 'rc3_stage_door_closed',
  ajar: 'rc3_stage_door_ajar',
  open: 'rc3_stage_door_open',
};
const TRANSITION: Record<string, TranslationKey> = {
  continuous: 'rc3_stage_transition_continuous',
  match_on_action: 'rc3_stage_transition_match_on_action',
  cut_in: 'rc3_stage_transition_cut_in',
  cut_out: 'rc3_stage_transition_cut_out',
  shot_reverse_shot: 'rc3_stage_transition_shot_reverse_shot',
  insert: 'rc3_stage_transition_insert',
  reaction: 'rc3_stage_transition_reaction',
  establishing: 'rc3_stage_transition_establishing',
  time_skip: 'rc3_stage_transition_time_skip',
  scene_change: 'rc3_stage_transition_scene_change',
  dream_exit: 'rc3_stage_transition_dream_exit',
  dream_enter: 'rc3_stage_transition_dream_enter',
};
const DOING: Record<string, TranslationKey> = {
  sitting_on: 'rc3_stage_doing_sitting_on',
  lying_on: 'rc3_stage_doing_lying_on',
  leaning_on: 'rc3_stage_doing_leaning_on',
  holding_hands: 'rc3_stage_doing_holding_hands',
  hugging: 'rc3_stage_doing_hugging',
  talking_to: 'rc3_stage_doing_talking_to',
  talking_on: 'rc3_stage_doing_talking_on',
  using: 'rc3_stage_doing_using',
  blocked_by: 'rc3_stage_doing_blocked_by',
  blocking: 'rc3_stage_doing_blocking',
};
const CHANGE: Record<string, TranslationKey> = {
  enter: 'rc3_stage_change_enter',
  appear: 'rc3_stage_change_appear',
  exit: 'rc3_stage_change_exit',
  disappear: 'rc3_stage_change_disappear',
  move: 'rc3_stage_change_move',
  cross: 'rc3_stage_change_cross',
  turn: 'rc3_stage_change_turn',
  sit: 'rc3_stage_change_sit',
  stand: 'rc3_stage_change_stand',
  lie: 'rc3_stage_change_lie',
  fall: 'rc3_stage_change_fall',
  reblock: 'rc3_stage_change_reblock',
  pick_up: 'rc3_stage_change_pick_up',
  put_down: 'rc3_stage_change_put_down',
  hand_over: 'rc3_stage_change_hand_over',
  open: 'rc3_stage_change_open',
  close: 'rc3_stage_change_close',
  block: 'rc3_stage_change_block',
  unblock: 'rc3_stage_change_unblock',
  hug: 'rc3_stage_change_hug',
  push: 'rc3_stage_change_push',
  change_outfit: 'rc3_stage_change_change_outfit',
  injure: 'rc3_stage_change_injure',
};
const NUANCE: Record<string, TranslationKey> = {
  'fear.startle': 'rc3_stage_nuance_fear_startle',
  'fear.dread': 'rc3_stage_nuance_fear_dread',
  'fear.panic': 'rc3_stage_nuance_fear_panic',
  'cognition.confusion': 'rc3_stage_nuance_cognition_confusion',
  'cognition.disbelief': 'rc3_stage_nuance_cognition_disbelief',
  'cognition.suspicion': 'rc3_stage_nuance_cognition_suspicion',
  'cognition.realisation': 'rc3_stage_nuance_cognition_realisation',
  'cognition.thinking': 'rc3_stage_nuance_cognition_thinking',
  'social.jealousy': 'rc3_stage_nuance_social_jealousy',
  'social.contempt': 'rc3_stage_nuance_social_contempt',
  'social.disgust': 'rc3_stage_nuance_social_disgust',
  'social.guilt': 'rc3_stage_nuance_social_guilt',
  'social.relief': 'rc3_stage_nuance_social_relief',
  'social.romantic_tension': 'rc3_stage_nuance_social_romantic_tension',
  'social.embarrassment': 'rc3_stage_nuance_social_embarrassment',
  'social.determination': 'rc3_stage_nuance_social_determination',
  'social.longing': 'rc3_stage_nuance_social_longing',
  'anger.open': 'rc3_stage_nuance_anger_open',
  'anger.suppressed': 'rc3_stage_nuance_anger_suppressed',
  'anger.cold': 'rc3_stage_nuance_anger_cold',
  'neutral.attentive': 'rc3_stage_nuance_neutral_attentive',
  'neutral.calm': 'rc3_stage_nuance_neutral_calm',
  'surprise.pleasant': 'rc3_stage_nuance_surprise_pleasant',
  'surprise.shock': 'rc3_stage_nuance_surprise_shock',
  'laugh.genuine': 'rc3_stage_nuance_laugh_genuine',
  'laugh.sinister': 'rc3_stage_nuance_laugh_sinister',
  'laugh.nervous': 'rc3_stage_nuance_laugh_nervous',
  'laugh.sarcastic': 'rc3_stage_nuance_laugh_sarcastic',
  'laugh.forced': 'rc3_stage_nuance_laugh_forced',
  'laugh.quiet_amusement': 'rc3_stage_nuance_laugh_quiet_amusement',
  'laugh.embarrassed': 'rc3_stage_nuance_laugh_embarrassed',
  'laugh.hysterical': 'rc3_stage_nuance_laugh_hysterical',
  'smile.warm': 'rc3_stage_nuance_smile_warm',
  'smile.joyful': 'rc3_stage_nuance_smile_joyful',
  'smile.sinister': 'rc3_stage_nuance_smile_sinister',
  'smile.manipulative': 'rc3_stage_nuance_smile_manipulative',
  'smile.masking': 'rc3_stage_nuance_smile_masking',
  'smile.sarcastic': 'rc3_stage_nuance_smile_sarcastic',
  'smile.awkward': 'rc3_stage_nuance_smile_awkward',
  'smile.sad': 'rc3_stage_nuance_smile_sad',
  'smile.relieved': 'rc3_stage_nuance_smile_relieved',
  'smile.affectionate': 'rc3_stage_nuance_smile_affectionate',
  'cry.grief': 'rc3_stage_nuance_cry_grief',
  'cry.pain': 'rc3_stage_nuance_cry_pain',
  'cry.joy': 'rc3_stage_nuance_cry_joy',
  'cry.fake': 'rc3_stage_nuance_cry_fake',
  'cry.frustration': 'rc3_stage_nuance_cry_frustration',
  'cry.fear': 'rc3_stage_nuance_cry_fear',
  'cry.silent': 'rc3_stage_nuance_cry_silent',
  'cry.hysterical': 'rc3_stage_nuance_cry_hysterical',
  'cry.suppressed': 'rc3_stage_nuance_cry_suppressed',
};

/** The plain words a room layout names its furniture with; anything else is shown as the layout says it. */
const OBJECT: Record<string, TranslationKey> = {
  window: 'rc3_stage_object_window',
  door: 'rc3_stage_object_door',
  bed: 'rc3_stage_object_bed',
  desk: 'rc3_stage_object_desk',
  nightstand: 'rc3_stage_object_nightstand',
  'air conditioner': 'rc3_stage_object_air_conditioner',
  chair: 'rc3_stage_object_chair',
  table: 'rc3_stage_object_table',
  sofa: 'rc3_stage_object_sofa',
  wardrobe: 'rc3_stage_object_wardrobe',
  closet: 'rc3_stage_object_wardrobe',
  shelf: 'rc3_stage_object_shelf',
  bookshelf: 'rc3_stage_object_shelf',
  lamp: 'rc3_stage_object_lamp',
  refrigerator: 'rc3_stage_object_refrigerator',
  sink: 'rc3_stage_object_sink',
  mirror: 'rc3_stage_object_mirror',
  curtain: 'rc3_stage_object_curtain',
};

const own = (map: Record<string, TranslationKey>, value: string): TranslationKey | undefined =>
  Object.prototype.hasOwnProperty.call(map, value) ? map[value] : undefined;

function word(t: T, map: Record<string, TranslationKey>, value: string | null | undefined, none: TranslationKey = 'rc3_stage_unspecified'): string {
  if (!value) return t(none);
  const key = own(map, value);
  return key ? t(key) : spellId(value);
}

export const sizeWord = (t: T, value: string | null) => word(t, SIZE, value);
export const angleWord = (t: T, value: string | null) => word(t, ANGLE, value);
export const moveWord = (t: T, value: string | null) => word(t, MOVE, value);
export const screenWord = (t: T, value: string | null) => word(t, SCREEN, value);
export const depthWord = (t: T, value: string | null) => word(t, DEPTH, value);
export const doorWord = (t: T, value: string | null) => word(t, DOOR, value, 'rc3_stage_unknown');
export const transitionWord = (t: T, value: string | null) => word(t, TRANSITION, value);
export const postureWord = (t: T, value: string | null) => word(t, POSTURE, value, 'rc3_stage_unknown');

/**
 * Korean particles after a name are written "을(를)" in the copy; this picks the one the name needs. A name that does not
 * end in a Hangul letter keeps both.
 */
export function particles(text: string): string {
  return text.replace(/([가-힣])(을\(를\)|이\(가\)|와\(과\)|은\(는\))/g, (_, letter: string, pair: string) => {
    const closed = (letter.charCodeAt(0) - 0xac00) % 28 > 0;
    const [a, b] = pair.replace(')', '').split('(');
    // "와(과)" lists the open form first, the others the closed form.
    return letter + (pair.startsWith('와') ? (closed ? b : a) : closed ? a : b);
  });
}

/** "공황 → 드러낸 분노", or one feeling when it does not change. */
export function nuanceWord(t: T, start: string, end: string): string {
  const one = (value: string) => {
    const key = own(NUANCE, value);
    return key ? t(key) : spellId(value.replace('.', '_'));
  };
  if (!start && !end) return '';
  if (!start || start === end) return one(end);
  if (!end) return one(start);
  return `${one(start)} → ${one(end)}`;
}

/** A piece of furniture as the page names it. */
export function objectWord(t: T, label: string): string {
  const key = own(OBJECT, label.trim().toLowerCase());
  return key ? t(key) : label;
}

/** A person's stance: movement when they move, else posture, then what they are doing. At a shot's end the plan says only the posture. */
export function stanceWords(t: T, actor: StageActor, name: StageName): string {
  const base = actor.movement ? postureWord(t, actor.movement) : postureWord(t, actor.posture);
  const key = actor.doing ? own(DOING, actor.doing.kind) : undefined;
  if (!actor.doing) return base;
  return key ? particles(interpolate(t(key), { with: name(actor.doing.with) })) : base;
}

/** What someone has on them, in words: in hand, worn, in a pocket. */
export function thingsText(t: T, actor: StageActor, name: StageName): string[] {
  const of = (key: TranslationKey, ids: string[]) => (ids.length > 0 ? [interpolate(t(key), { things: ids.map((id) => name(id)).join(', ') })] : []);
  return [...of('rc3_stage_holds_short', actor.holding), ...of('rc3_stage_wears_short', actor.worn), ...of('rc3_stage_pocket_short', actor.pocket)];
}

/** One staged change as a sentence. `isThing`: whether an id is a thing (putting something into it, not down). */
export function changeText(t: T, change: StageChange, name: StageName, isThing: (id: string) => boolean = () => false): string {
  const within = change.verb === 'move' && change.from !== null && change.from === change.to;
  const ajar = change.verb === 'close' && change.to === 'ajar';
  const key = within
    ? 'rc3_stage_change_move_within'
    : change.verb === 'reblock' && change.from === change.to
      ? 'rc3_stage_change_adjust'
    : ajar
      ? 'rc3_stage_change_close_ajar'
      : change.verb === 'put_down' && change.to && isThing(change.to)
        ? 'rc3_stage_change_put_into'
        : own(CHANGE, change.verb) ?? (change.verb ? 'rc3_stage_change_other' : 'rc3_stage_change_unnamed');
  const place = (id: string | null) => (id ? name(id) : t('rc3_stage_unknown'));
  return particles(interpolate(t(key as TranslationKey), {
    who: change.actor ? name(change.actor) : t('rc3_stage_unknown'),
    target: change.target ? name(change.target) : t('rc3_stage_unknown'),
    from: place(change.from),
    to: place(change.to),
    verb: spellId(change.verb),
  }));
}
