/**
 * Step 4 staging: readable names for everything a scene's staging names by id: people, things, doors, areas, the room's
 * furniture, and the free words it writes ("up", "the door from inside z_entry"). Pure; the words come from `t`.
 */
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { spellId } from './entityLabels';
import type { StageScene } from './stagePlan';
import type { RoomLayout } from './stageMap';
import type { StageName } from './stageWords';

type T = (key: TranslationKey) => string;

const ID = /\b(?:C|I|L|P|p|o|z|obj|ext)_[A-Za-z0-9_]+\b/g;
const IS_ID = /^(?:C|I|L|P|p|o|z|obj|ext)_[A-Za-z0-9_]+$/;

/** The few free words staging uses for a direction. */
const WORDS: Record<string, TranslationKey> = {
  camera: 'rc3_stage_the_camera',
  'the camera': 'rc3_stage_the_camera',
  up: 'rc3_stage_word_up',
  down: 'rc3_stage_word_down',
  away: 'rc3_stage_word_away',
  forward: 'rc3_stage_word_forward',
  ceiling: 'rc3_stage_word_up',
  floor: 'rc3_stage_word_down',
};

export interface SceneNames {
  /** Anything: a person, a thing, a door, an area, furniture, or free words with ids in them. */
  name: StageName;
  /** An area, in the room layout's own words when it has one. */
  zone: StageName;
}

export function sceneNames(
  t: T,
  scene: StageScene,
  layout: RoomLayout | null,
  /** The page's own labels for the story's people, things and places; ids it does not know are absent. */
  labels: Record<string, string>
): SceneNames {
  const zoneLabels = new Map((layout?.zones ?? []).map((z) => [z.id, z.label]));
  const objects = new Map((layout?.objects ?? []).map((o) => [o.id, o.label]));
  const described = new Map(scene.zones.map((z) => [z.id, z.description]));
  const door = (id: string): string | null => {
    const opening = scene.openings.find((o) => o.id === id);
    if (!opening) return null;
    return scene.openings.length === 1 ? t('rc3_stage_the_door') : opening.description || objects.get(id) || spellId(id);
  };
  const zone: StageName = (id) => {
    if (!id) return t('rc3_stage_unspecified');
    const own = zoneLabels.get(id) || described.get(id);
    if (own) return own;
    const beyond = scene.openings.find((o) => o.between.includes(id));
    if (beyond) return interpolate(t('rc3_stage_beyond'), { door: door(beyond.id) ?? '' });
    return spellId(id);
  };
  const isZone = (id: string) => zoneLabels.has(id) || described.has(id) || scene.openings.some((o) => o.between.includes(id));
  const one = (id: string): string => {
    const actor = scene.entry.actors[id];
    if (actor) return labels[id] || actor.name || spellId(id);
    const prop = scene.entry.props[id];
    if (prop) return labels[id] || prop.description || spellId(id);
    if (labels[id]) return labels[id];
    const opening = door(id);
    if (opening) return opening;
    if (isZone(id)) return zone(id);
    return objects.get(id) || spellId(id);
  };
  const name: StageName = (value) => {
    if (!value) return t('rc3_stage_unspecified');
    if (scene.entry.actors[value] || scene.entry.props[value] || IS_ID.test(value) || isZone(value) || scene.openings.some((o) => o.id === value)) return one(value);
    const free = WORDS[value.trim().toLowerCase()];
    if (free) return t(free);
    return value.replace(ID, (id) => one(id));
  };
  return { name, zone };
}
