import type {
  BackgroundDocument,
  IdConverterEntity,
  PropDocument,
  Rc3Run,
} from '../../services/firestore/types';

/**
 * RC3 sheets step (#991 D7): which character and background sheets an approved script needs.
 *
 * No detection. The script already names its actors (beat `actor_refs`) and places (scene
 * `location_ref`) by ID. Each ID becomes one row, keyed the way the direction job's
 * `build_assets` reads sheets (`rc3_direction.py`): a character prop by `name`, a background by
 * `matchedLocationId`. A row is reused when such a doc exists, so creating entries twice never
 * duplicates them.
 */

export type Rc3SheetKind = 'character' | 'background';

export interface Rc3SheetRow {
  kind: Rc3SheetKind;
  /** Script ID: the prop `name` / background `matchedLocationId` to write. */
  id: string;
  /** Human label: glossary entity name, else story-pack display name, else the ID. */
  label: string;
  /** Prompt text: glossary variant description, else story-pack `facts`, else "". */
  description: string;
  /** Existing prop / background doc id, or null when the entry is not created yet. */
  docId: string | null;
  /** Sheet image already drawn (prop `designSheetImageRef` / first background angle image). */
  imageRef: string | null;
}

interface GlossaryHit {
  name: string;
  description: string;
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function glossaryIndex(glossary: IdConverterEntity[] | null | undefined): Map<string, GlossaryHit> {
  const index = new Map<string, GlossaryHit>();
  for (const entity of glossary ?? []) {
    for (const variant of entity?.variants ?? []) {
      const id = text(variant?.id);
      if (id && !index.has(id)) {
        index.set(id, { name: text(entity.name), description: text(variant.description) });
      }
    }
  }
  return index;
}

function storyPackIndex(
  storyPack: Rc3Run['storyPack'],
  listKey: 'entities' | 'locations',
  idKey: 'entity_id' | 'location_id'
): Map<string, { name: string; facts: string }> {
  const index = new Map<string, { name: string; facts: string }>();
  const items = Array.isArray(storyPack?.[listKey]) ? (storyPack[listKey] as unknown[]) : [];
  for (const item of items as Array<Record<string, unknown>>) {
    const id = text(item?.[idKey]);
    if (id && !index.has(id)) {
      index.set(id, { name: text(item.display_name), facts: text(item.facts) });
    }
  }
  return index;
}

/** Script actors (beat `actor_refs`) and places (scene `location_ref`), first-seen order, no repeats. */
export function scriptRefs(script: Rc3Run['script']): { characters: string[]; locations: string[] } {
  const characters: string[] = [];
  const locations: string[] = [];
  const scenes = Array.isArray(script?.scenes) ? (script.scenes as unknown[]) : [];
  for (const scene of scenes as Array<Record<string, unknown>>) {
    const place = text(scene?.location_ref);
    if (place && !locations.includes(place)) locations.push(place);
    const beats = Array.isArray(scene?.beats) ? (scene.beats as Array<Record<string, unknown>>) : [];
    for (const beat of beats) {
      const refs = Array.isArray(beat?.actor_refs) ? (beat.actor_refs as unknown[]) : [];
      for (const ref of refs) {
        const id = text(ref);
        if (id && !characters.includes(id)) characters.push(id);
      }
    }
  }
  return { characters, locations };
}

function firstAngleImage(background: BackgroundDocument): string | null {
  for (const angle of background.angles ?? []) {
    if (text(angle?.imageRef)) return angle.imageRef;
  }
  return null;
}

/** One row per script actor, then one per script place. */
export function buildRc3SheetRows(args: {
  script: Rc3Run['script'];
  storyPack: Rc3Run['storyPack'];
  glossary: IdConverterEntity[] | null | undefined;
  props: PropDocument[];
  backgrounds: BackgroundDocument[];
}): Rc3SheetRow[] {
  const { characters, locations } = scriptRefs(args.script);
  const glossary = glossaryIndex(args.glossary);
  const entities = storyPackIndex(args.storyPack, 'entities', 'entity_id');
  const places = storyPackIndex(args.storyPack, 'locations', 'location_id');

  const rows: Rc3SheetRow[] = [];
  for (const id of characters) {
    // Same pick as build_assets: character props keyed by name; the first drawn one (by doc
    // id) is what the direction job will use, else the first undrawn entry is reused.
    const matches = args.props
      .filter((p) => p.category === 'character' && text(p.name) === id)
      .sort((a, b) => a.id.localeCompare(b.id));
    const prop = matches.find((p) => text(p.designSheetImageRef) !== '') ?? matches[0];
    rows.push({
      kind: 'character',
      id,
      label: glossary.get(id)?.name || entities.get(id)?.name || id,
      description: glossary.get(id)?.description || entities.get(id)?.facts || '',
      docId: prop?.id ?? null,
      imageRef: text(prop?.designSheetImageRef) || null,
    });
  }
  for (const id of locations) {
    const matches = args.backgrounds
      .filter((b) => text(b.matchedLocationId) === id)
      .sort((a, b) => a.id.localeCompare(b.id));
    // Prefer one that is already drawn, so a drawn sheet is never shown as missing.
    const background = matches.find((b) => firstAngleImage(b) !== null) ?? matches[0];
    rows.push({
      kind: 'background',
      id,
      label: glossary.get(id)?.name || id,
      description: glossary.get(id)?.description || places.get(id)?.facts || '',
      docId: background?.id ?? null,
      imageRef: background ? firstAngleImage(background) : null,
    });
  }
  return rows;
}
