/**
 * Step 4 StageBoard: readable names for everything the plan or the staging names by id: people, things, doors, areas, the
 * room's furniture, and the free words the staging writes ("up", "the door from inside z_entry"). Pure; words come from `t`.
 */
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { spellId } from './entityLabels';
import type { StageScene, StagedScene } from './stagePlan';
import { spaceOf } from './stageRooms';
import type { RoomLabels } from './stageMap';
import type { StageName } from './stageWords';

type T = (key: TranslationKey) => string;

/** Any id: words joined by underscores, whatever it starts with. Staging's own prose has none. */
const ID = /[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+/g;
const IS_ID = /^[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+$/;

/** An id nothing names, as words: never shown raw. */
const plainWords = (id: string) => {
  const bare = id.replace(/^(?:obj|ext_z|ext|z|op|o|p)_/, '');
  return bare === id ? spellId(id) : spellId(bare).toLowerCase();
};

/** A label that itself holds an id (staging may write one into its words): the id as words. */
const tidy = (label: string) => label.replace(ID, plainWords);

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
  /** An area, in the page's own words for that room when it has them. */
  zone: StageName;
  /** The space an area is in: the scene's room by its place, the far side of a door, an area, or another room. */
  space: StageName;
  /** The scene's own place. */
  room: string;
}

export function sceneNames(
  t: T,
  staged: StagedScene,
  /** Null without a plan: then only people, things and the staging's own words are named. */
  scene: StageScene | null,
  /** The page's words for the room the plan used (`labelsFit`). */
  words: RoomLabels | null,
  /** The page's own labels for the story's people, things and places; ids it does not know are absent. */
  labels: Record<string, string>,
  objectLabel: (label: string) => string = (label) => label
): SceneNames {
  // A name that is only the id again is no name.
  const written = Object.fromEntries(Object.entries({ ...staged.names, ...(scene?.names ?? {}) }).filter(([id, words]) => words !== id));
  const zones = new Map((scene?.zones ?? []).map((z) => [z.id, z]));
  const objects = new Map((scene?.objects ?? []).map((o) => [o.id, o.label]));
  const openings = scene?.openings ?? [];
  const door = (id: string): string | null => {
    const opening = openings.find((o) => o.id === id);
    if (!opening) return null;
    return openings.length === 1 ? t('rc3_stage_the_door') : objectLabel(words?.objects[id] || opening.label) || plainWords(id);
  };
  const zone: StageName = (id) => {
    if (!id) return t('rc3_stage_unknown');
    const known = zones.get(id);
    if (known?.outside) {
      const opening = openings.find((o) => o.between.includes(id));
      if (opening) return interpolate(t('rc3_stage_beyond'), { door: door(opening.id) ?? '' });
    }
    return tidy(words?.zones[id] || known?.label || written[id] || plainWords(id));
  };
  const isZone = (id: string) => zones.has(id) || openings.some((o) => o.between.includes(id));
  const people = new Set([...(scene?.cast ?? []), ...staged.cast]);
  const one = (id: string): string => {
    if (people.has(id)) return labels[id] || written[id] || plainWords(id);
    if (labels[id]) return labels[id];
    const opening = door(id);
    if (opening) return opening;
    if (isZone(id)) return zone(id);
    if (objects.has(id)) return objectLabel(words?.objects[id] || objects.get(id) || '') || plainWords(id);
    return written[id] || plainWords(id);
  };
  const name: StageName = (value) => {
    if (!value) return t('rc3_stage_unknown');
    if (people.has(value) || labels[value] || written[value] || objects.has(value) || IS_ID.test(value) || isZone(value) || openings.some((o) => o.id === value)) return tidy(one(value));
    const free = WORDS[value.trim().toLowerCase()];
    if (free) return t(free);
    return value.replace(ID, (id) => tidy(one(id)));
  };
  const room = (scene?.place && (labels[scene.place] || spellId(scene.place))) || t('rc3_stage_room_main');
  const space: StageName = (id) => {
    if (!scene) return t('rc3_stage_unknown');
    const at = spaceOf(scene, id ?? null);
    if (at.kind === 'room') return room;
    if (at.kind === 'elsewhere') return interpolate(t('rc3_stage_room_elsewhere'), { area: zone(id) });
    return zone(id);
  };
  return { name, zone, space, room };
}
