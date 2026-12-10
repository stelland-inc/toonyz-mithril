import { interpolate, type Translate, type TranslationKey } from '@/lib/i18n';
import type {
  RoomConstraint,
  RoomObject,
  RoomOrigin,
  RoomPage,
  RoomText,
  RoomValue,
  RoomWallId,
} from '@/lib/rc4/roomRecords';

/**
 * S3-302: the room page's plain words. No code reaches the owner: a wall is "north wall", a third of a wall is "left
 * of the wall", an unknown value is "not stated", and every value's origin is a word ("from the story", "your design",
 * "suggested", "not stated").
 */

/** A word value's text in the current language, else in the other one. */
export function textOf(text: unknown, language: string): string {
  if (typeof text === 'string') return text;
  if (!text || typeof text !== 'object') return '';
  const map = text as RoomText & Record<string, string | undefined>;
  return map[language] || (language === 'ko' ? map.en || map.ko : map.en || map.ko) || '';
}

/** What a value says: the decided value, else what is stated (a suggestion included). */
export function shownOf<T>(value: RoomValue<T> | null | undefined): T | null {
  if (!value) return null;
  return value.value ?? value.stated ?? null;
}

const kindWords = (kindKey: string) => kindKey.replace(/_/g, ' ');

/** An object's shown name: its name in the current language, else the other one, else its kind in words. */
export function objectName(object: RoomObject | undefined, language: string): string {
  if (!object) return '';
  return textOf(shownOf(object.name), language) || kindWords(object.kindKey);
}

/** Every object of the page, on a wall or not, by its ID. */
export function objectsById(page: RoomPage): Map<string, RoomObject> {
  const all = new Map<string, RoomObject>();
  for (const wall of page.walls) for (const object of wall.objects) all.set(object.objectId, object);
  for (const object of page.unplaced) all.set(object.objectId, object);
  return all;
}

/** The shown name of a kind of object: the name of one of its units, else the kind in words. */
export function kindName(page: RoomPage, kindKey: string, language: string): string {
  const unit = [...objectsById(page).values()].find((object) => object.kindKey === kindKey);
  return unit ? objectName(unit, language) : kindWords(kindKey);
}

export const WALL_KEY: Record<RoomWallId, TranslationKey> = {
  N: 'rc4_room_wall_n',
  E: 'rc4_room_wall_e',
  S: 'rc4_room_wall_s',
  W: 'rc4_room_wall_w',
};

export const PLAN_WALL_KEY: Record<RoomWallId, TranslationKey> = {
  N: 'rc4_room_plan_n',
  E: 'rc4_room_plan_e',
  S: 'rc4_room_plan_s',
  W: 'rc4_room_plan_w',
};

export const ORIGIN_KEY: Record<RoomOrigin, TranslationKey> = {
  source: 'rc4_room_origin_source',
  design: 'rc4_room_origin_design',
  suggested: 'rc4_room_origin_suggested',
  unknown: 'rc4_room_origin_unknown',
};

const CODES: Record<string, Record<string, TranslationKey>> = {
  wall: WALL_KEY,
  slot: {
    left: 'rc4_room_slot_left',
    centre: 'rc4_room_slot_centre',
    right: 'rc4_room_slot_right',
    'left centre': 'rc4_room_slot_left_centre',
    'centre right': 'rc4_room_slot_centre_right',
    'left centre right': 'rc4_room_slot_all',
  },
  mount: {
    floor: 'rc4_room_mount_floor',
    'wall-low': 'rc4_room_mount_wall_low',
    'wall-high': 'rc4_room_mount_wall_high',
    ceiling: 'rc4_room_mount_ceiling',
  },
  kind: {
    door: 'rc4_room_kind_door',
    doorway: 'rc4_room_kind_doorway',
    window: 'rc4_room_kind_window',
    other: 'rc4_room_kind_other',
  },
  glazing: { none: 'rc4_room_glazing_none', panel: 'rc4_room_glazing_panel', full: 'rc4_room_glazing_full' },
  hinge: { left: 'rc4_room_hinge_left', right: 'rc4_room_hinge_right' },
  opens: { inward: 'rc4_room_opens_inward', outward: 'rc4_room_opens_outward', sliding: 'rc4_room_opens_sliding' },
  opening: {
    fixed: 'rc4_room_opening_fixed',
    sliding: 'rc4_room_opening_sliding',
    casement: 'rc4_room_opening_casement',
  },
  covering: { none: 'rc4_room_covering_none', curtain: 'rc4_room_covering_curtain', blind: 'rc4_room_covering_blind' },
};

export const FIELD_KEY: Record<string, TranslationKey> = {
  name: 'rc4_room_field_name',
  colour: 'rc4_room_field_colour',
  look: 'rc4_room_field_look',
  wall: 'rc4_room_field_wall',
  order: 'rc4_room_field_order',
  slot: 'rc4_room_field_slot',
  mount: 'rc4_room_field_mount',
  kind: 'rc4_room_field_kind',
  glazing: 'rc4_room_field_glazing',
  hinge: 'rc4_room_field_hinge',
  opens: 'rc4_room_field_opens',
  opening: 'rc4_room_field_opening',
  covering: 'rc4_room_field_covering',
  leadsTo: 'rc4_room_field_leads_to',
  label: 'rc4_room_wall_label',
  finish: 'rc4_room_wall_finish',
};

const WORD_FIELDS = new Set(['name', 'colour', 'look', 'label', 'finish']);

/** A value of a field in plain words ("not stated" when nothing is stated; never a code). */
export function valueWords(field: string, value: RoomValue | null | undefined, t: Translate, language: string): string {
  const shown = shownOf(value);
  if (shown === null || shown === undefined || shown === '') return t('rc4_room_not_stated');
  if (WORD_FIELDS.has(field)) return textOf(shown, language) || t('rc4_room_not_stated');
  const code = typeof shown === 'string' ? shown : textOf(shown, 'en');
  if (field === 'order') return interpolate(t('rc4_room_order_value'), { n: code });
  if (field === 'leadsTo') return t(code === 'outside' ? 'rc4_room_leads_outside' : 'rc4_room_leads_other_room');
  const key = CODES[field]?.[code];
  return key ? t(key) : t('rc4_room_not_stated');
}

/** The code a coded value states (decided, else stated), or null. */
export function codeOf(value: RoomValue | null | undefined): string | null {
  const shown = shownOf(value);
  return typeof shown === 'string' && shown ? shown : null;
}

/** What an opening is: its stated kind, else its kind key when that names one. */
export function openingKind(object: RoomObject): 'door' | 'doorway' | 'window' | null {
  const kind = codeOf(object.kind) ?? object.kindKey;
  return kind === 'door' || kind === 'doorway' || kind === 'window' ? kind : null;
}

const RELATION_KEY: Record<string, TranslationKey> = {
  left_of: 'rc4_room_relation_left_of',
  right_of: 'rc4_room_relation_right_of',
  under: 'rc4_room_relation_under',
  above: 'rc4_room_relation_above',
  next_to: 'rc4_room_relation_next_to',
  on: 'rc4_room_relation_on',
};

/** A rule in plain words, naming the objects by their shown names. */
export function constraintWords(page: RoomPage, constraint: RoomConstraint, t: Translate, language: string): string {
  if (constraint.type === 'count') {
    return interpolate(t('rc4_room_constraint_count'), {
      name: kindName(page, constraint.kindKey, language),
      equals: constraint.equals,
      listed: constraint.listed,
    });
  }
  const all = objectsById(page);
  const a = objectName(all.get(constraint.a), language) || t('rc4_room_not_stated');
  const b = objectName(all.get(constraint.b), language) || t('rc4_room_not_stated');
  return interpolate(t(RELATION_KEY[constraint.is] ?? 'rc4_room_relation_other'), { a, b });
}

/** One reason the pending version cannot be approved yet, in plain words. */
export function blockWords(page: RoomPage, block: RoomPage['blocking'][number], t: Translate, language: string): string {
  const all = objectsById(page);
  switch (block.code) {
    case 'SHAPE':
      return t('rc4_room_block_shape');
    case 'OBJECT_NOT_DECIDED':
      return interpolate(t('rc4_room_block_object'), {
        name: objectName(all.get(block.objectId ?? ''), language) || t('rc4_room_not_stated'),
      });
    case 'CONSTRAINT_NOT_DECIDED': {
      const constraint = page.constraints.find((c) => c.constraintId === block.constraintId);
      return constraint
        ? interpolate(t('rc4_room_block_constraint'), { rule: constraintWords(page, constraint, t, language) })
        : t('rc4_room_block_other');
    }
    case 'OPEN_QUESTION': {
      const question = page.questions.find((q) => q.questionId === block.questionId);
      return question
        ? interpolate(t('rc4_room_block_question'), { name: kindName(page, question.kindKey, language) })
        : t('rc4_room_block_other');
    }
    case 'COUNT':
      return interpolate(t('rc4_room_block_count'), {
        name: kindName(page, block.kindKey ?? '', language),
        equals: block.equals ?? '',
        listed: block.listed ?? '',
      });
    case 'PACK_NO_LAYOUT':
      return t('rc4_pack_block_layout');
    case 'PACK_NO_MASTER':
      return t('rc4_pack_block_master');
    case 'PACK_NO_BINDING':
      return t('rc4_pack_block_binding');
    case 'PACK_NO_PICTURE':
      return t('rc4_pack_block_picture');
    case 'PACK_NOT_DECIDED':
      return t('rc4_pack_block_suggested');
    case 'PACK_VIEW_PEOPLE':
      return t('rc4_pack_block_people');
    case 'PACK_SHAPE':
      return t('rc4_pack_block_shape');
    // World builder: the placement checks and stale pictures, named in words (never a code or an ID)
    case 'PACK_SIZE_CONFLICT':
    case 'PACK_NO_DESIGN':
    case 'PACK_WALL':
      return interpolate(t(`rc4_wb_block_${block.code === 'PACK_SIZE_CONFLICT' ? 'size' : block.code === 'PACK_NO_DESIGN' ? 'design' : 'wall'}`), {
        name: objectName(all.get(block.id ?? ''), language) || t('rc4_room_not_stated'),
      });
    case 'PACK_MASTER_STALE':
      return t('rc4_wb_block_master_stale');
    case 'PACK_PICTURES_STALE':
      return t('rc4_wb_block_pictures_stale');
    case 'PACK_LAYOUT':
    case 'PACK_SELF_DOORWAY':
      return t('rc4_wb_block_layout');
    default:
      return t('rc4_room_block_other');
  }
}

/** The room's shown name. */
export function roomTitle(page: { name: RoomValue<RoomText> | null } | null, t: Translate, language: string): string {
  return textOf(shownOf(page?.name ?? null), language) || t('rc4_room_unnamed');
}
