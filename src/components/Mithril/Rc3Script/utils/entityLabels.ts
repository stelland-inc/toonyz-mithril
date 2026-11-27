/**
 * Audit P2.2 (UX-13): what the PD reads for an entity.
 *
 * - **Never a raw id.** A missing display name is spelled out from the id: `C_NARIN_CHILD` → "Narin Child".
 * - **Variants stay apart.** A child and an adult who share a display name (나린, 나린) get the variant
 *   word from their id: "나린 (어린 시절)", "나린 (현재)".
 * - **Only characters speak.** Items and places are never offered as speakers.
 */

export interface StoryEntity {
  entity_id: string;
  display_name?: string;
}

const PREFIX = /^(C|L|I|P|ITEM|CHAR|BG)_/;

/** Items (`I_`) and places (`L_`) never speak; every other entity may (story packs do not all use `C_`). */
export const canSpeak = (id: string): boolean => !/^(I|L)_/.test(id);

/** An id spelled as words, for an entity with no display name: never shown raw. */
export function spellId(id: string): string {
  return id
    .replace(PREFIX, '')
    .split('_')
    .filter(Boolean)
    .map((w) => w.charAt(0) + w.slice(1).toLowerCase())
    .join(' ');
}

/**
 * S3-007 R-M1, R-M3: the label of every character, item and place a run's story names: `entityLabels` for its
 * entities, and its places (`locations`) by their own display names. Places never take a variant word.
 */
export function storyLabels(
  storyPack: unknown,
  variantWord: (token: string) => string = (token) => token.toLowerCase()
): Record<string, string> {
  const pack = (storyPack ?? {}) as {
    entities?: StoryEntity[];
    locations?: Array<{ location_id?: string; display_name?: string }>;
  };
  const places = (pack.locations ?? [])
    .filter((place): place is { location_id: string; display_name?: string } => typeof place?.location_id === 'string')
    .map((place) => ({ entity_id: place.location_id, display_name: place.display_name }));
  return { ...entityLabels(places), ...entityLabels(pack.entities ?? [], variantWord) };
}

/** Each entity's label. ``variantWord`` turns an id's last word (CHILD, PRESENT …) into the PD's language. */
export function entityLabels(
  entities: StoryEntity[],
  variantWord: (token: string) => string = (token) => token.toLowerCase()
): Record<string, string> {
  const base: Record<string, string> = {};
  const count: Record<string, number> = {};
  for (const entity of entities) {
    const name = entity.display_name?.trim() || spellId(entity.entity_id);
    base[entity.entity_id] = name;
    count[name] = (count[name] ?? 0) + 1;
  }
  const out: Record<string, string> = {};
  for (const [id, name] of Object.entries(base)) {
    if (count[name] < 2) {
      out[id] = name;
      continue;
    }
    const token = id.split('_').filter(Boolean).pop() ?? '';
    out[id] = token && !name.toUpperCase().endsWith(token) ? `${name} (${variantWord(token)})` : `${name} (${spellId(id)})`;
  }
  return out;
}
