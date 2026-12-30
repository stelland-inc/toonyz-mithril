import type {
  AgeCategory,
  BackgroundDocument,
  ComicPick,
  IdConverterEntity,
  IdConverterEntityRole,
  PropDocument,
  Rc3Run,
  Rc3SheetDraw,
} from '../../services/firestore/types';
import { withoutVariantSentence } from '@/lib/rc3/rc3Identity';
import { AGE_ORDER } from '@/lib/rc3/voiceStages';
import { isRc3ItemRef } from '@/lib/rc3/refs';
import { currentDrawOf, historyList } from './sheetHistory';

/**
 * RC3 sheets step (#991 D7): which character and background sheets an approved script needs.
 *
 * No detection. The script already names its actors (beat `actor_refs`) and places (scene
 * `location_ref`) by ID. Each ID becomes one row, keyed the way the direction job's
 * `build_assets` reads sheets (`rc3_direction.py`): a character prop by `name`, a background by
 * `matchedLocationId`. A row is reused when such a doc exists, so creating entries twice never
 * duplicates them.
 */

export type Rc3SheetKind = 'character' | 'background' | 'item';

export interface Rc3SheetRow {
  kind: Rc3SheetKind;
  /** Script ID: the prop `name` / background `matchedLocationId` to write. */
  id: string;
  /** Human label: glossary entity name, else story-pack display name, else the ID. */
  label: string;
  /**
   * Description the direction job reads (#1000 D1): the doc's own text when it has one, else the
   * glossary variant description, else story-pack `facts`, else "".
   */
  description: string;
  /**
   * The glossary / `facts` text, only when it differs from `description` (D1: shown as
   * "original"). null when there is nothing to show. Never written back to the glossary.
   */
  glossaryDescription: string | null;
  /** #1097 D1: English copy of the doc's `description`, or null. Use `promptDescription`, never this directly. */
  descriptionEn?: string | null;
  /** #1097 D1: the exact `description` the copy was made from, or null. */
  descriptionEnBasis?: string | null;
  /** #1121: how a background's copy was made; absent on rows with no mode (all characters and items). */
  descriptionEnMode?: 'set:v1' | 'literal' | null;
  /** #1121: Korean rendering of a set copy, for the card. */
  descriptionSetKo?: string | null;
  /** Stored sheet prompt (prop `designSheetPrompt` / `medium` angle `prompt`), or null. */
  prompt: string | null;
  /** Korean the PD typed for `prompt`, for redisplay (#803). */
  promptSourceKo: string | null;
  /**
   * Description the prompt edit was made against (D3). Present = the PD edited the prompt;
   * absent = the stored prompt is just the last default that was sent.
   */
  promptBasis: string | null;
  /**
   * S3-004b CP4.2: the description the PD chose Keep for, on the prompt guard's suggestion (characters only). While the
   * description is exactly this, nothing is suggested again. Absent when the PD never chose Keep.
   */
  lookSuggestionKept?: string | null;
  /** Uploaded reference images (characters and items only; backgrounds always `[]`). */
  referenceImageRefs: string[];
  /** #1209: the saved panel picks (absent: not decided) and the roster entry a person chose. */
  comicPanels?: ComicPick[];
  comicRosterId?: string;
  /** Epoch ms of the last RC3 draw (D7), or null. */
  sheetDrawnAt: number | null;
  /** Existing prop / background doc id, or null when the entry is not created yet. */
  docId: string | null;
  /** Places only: the script IDs of the places it opens onto, as the producer left them; absent: from the script IDs. */
  connectedTo?: string[] | null;
  /** Sheet image already drawn (prop `designSheetImageRef` / first background angle image). */
  imageRef: string | null;
  /**
   * Item rows only (#999 D11): whether a script paragraph tags the item. `false` = a glossary
   * item no beat reaches, which the PD can still draw and add to a shot by hand.
   */
  reached?: boolean;
  /**
   * Character rows only: `false` = the row exists only because `allStoryCharacters` adds every story-pack character, and
   * no beat of the script reaches it. Draw all leaves it out; its own card still draws it. Absent = in the script.
   */
  inScript?: boolean;
  /**
   * When a series sheet was copied onto this entry (`seriesSource.at`, ms). A reuse keeps the source's `sheetDrawnAt`,
   * so this is when its picture landed here. Absent = never reused.
   */
  seriesReusedAt?: number;
  /**
   * #1013: false = the script uses this ID but the glossary has no entry. true when the glossary
   * is empty (nothing to compare). Badge checks `=== false`.
   */
  inGlossary: boolean;
  /**
   * #1020: the record of the current sheet image (`sheetDraw`), only while it still matches the
   * doc's image (prop `designSheetImageRef`, background medium angle `imageRef`); else null.
   */
  currentDraw: Rc3SheetDraw | null;
  /** #1020: earlier sheet images, newest first, D6 entries last (S9). [] without a doc or history. */
  history: Rc3SheetDraw[];
  /**
   * Batch 12: for a row with no sheet, the drawn sheets of the same kind that no ID of this
   * script uses (an earlier ID, renamed by a later script run). The PD may link one.
   */
  orphans?: Rc3SheetOrphan[];
}

export interface Rc3SheetOrphan {
  docId: string;
  /** The ID the sheet was made for. */
  key: string;
  imageRef: string;
}

/** Batch 12: the doc's own script ID and every earlier ID the PD linked to it. */
function keysOf(own: unknown, aliases: string[] | undefined): string[] {
  return [text(own), ...(aliases ?? []).map(text)].filter((k, i, all) => k !== '' && all.indexOf(k) === i);
}

interface GlossaryHit {
  name: string;
  description: string;
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

/** Doc text wins when non-empty (D1); the fallback is shown as "original" only when different. */
function pickDescription(
  docText: unknown,
  fallback: string
): { description: string; glossaryDescription: string | null } {
  const own = text(docText);
  if (!own) return { description: fallback, glossaryDescription: null };
  return { description: own, glossaryDescription: fallback && fallback !== own ? fallback : null };
}

/**
 * #1097 D2: the description a sheet prompt is built from: the English copy while it is current (made from exactly this
 * description, ignoring spaces at the ends, which a reload trims), else the description as it stands. An outdated copy
 * is never used.
 */
export function promptDescription(
  row: Pick<Rc3SheetRow, 'description' | 'descriptionEn' | 'descriptionEnBasis'> &
    Partial<Pick<Rc3SheetRow, 'kind' | 'descriptionEnMode'>>,
  opts?: { setText?: boolean }
): string {
  const en = text(row.descriptionEn);
  const basis = text(row.descriptionEnBasis);
  // #1121 D13: with the switch off, a set copy is not drawn from (the row falls back to its description).
  if (opts?.setText === false && row.kind === 'background' && row.descriptionEnMode === 'set:v1') return row.description;
  if (en && basis && basis === text(row.description)) return en;
  return row.description;
}

/**
 * #1121 D7/D13: true when the row's English copy has to be made again: no copy, or one made from other text. A
 * background's copy is also outdated when its mode is not the one the switch wants (`set:v1` with the switch on,
 * anything else with it off). Characters and items use the first rule only.
 */
export function copyOutdated(
  row: Pick<Rc3SheetRow, 'description' | 'descriptionEn' | 'descriptionEnBasis'> &
    Partial<Pick<Rc3SheetRow, 'kind' | 'descriptionEnMode'>>,
  opts: { setText: boolean }
): boolean {
  if (!text(row.descriptionEn) || !text(row.descriptionEnBasis) || text(row.descriptionEnBasis) !== text(row.description)) {
    return true;
  }
  if (row.kind !== 'background') return false;
  return opts.setText ? row.descriptionEnMode !== 'set:v1' : row.descriptionEnMode === 'set:v1';
}

/**
 * What an edited prompt is stored as written against (#1000 D4): the description. S3-005 review R-2: '' there reads as
 * not edited, so an edit on a row with no description is marked with a dash, or it would be lost once saved.
 */
export function promptBasisOf(description: string | null | undefined): string {
  return text(description) ? (description as string) : '-';
}

function mediumAngle(background: BackgroundDocument) {
  return (background.angles ?? []).find((a) => a?.angle === 'medium');
}

/** #1097: only when the doc has a copy, so a row without one is exactly as before (the S3-008 goldens hash rows). */
function descriptionEnFields(
  doc: { descriptionEn?: string; descriptionEnBasis?: string; descriptionEnMode?: 'set:v1' | 'literal'; descriptionSetKo?: string } | undefined
) {
  return text(doc?.descriptionEn) && text(doc?.descriptionEnBasis)
    ? {
        descriptionEn: text(doc?.descriptionEn),
        descriptionEnBasis: doc?.descriptionEnBasis as string,
        // #1121: only when the doc has them, so a row with no mode is exactly as before.
        ...(doc?.descriptionEnMode ? { descriptionEnMode: doc.descriptionEnMode } : {}),
        ...(text(doc?.descriptionSetKo) ? { descriptionSetKo: text(doc?.descriptionSetKo) } : {}),
      }
    : {};
}

/** `seriesSource.at` of a doc a series sheet was copied onto, in ms; nothing when absent or unreadable. */
function seriesReusedAtOf(doc: unknown): { seriesReusedAt?: number } {
  const source = (doc as { seriesSource?: { at?: unknown } } | undefined)?.seriesSource;
  const at = typeof source?.at === 'string' ? Date.parse(source.at) : NaN;
  return Number.isNaN(at) ? {} : { seriesReusedAt: at };
}

function propSheetFields(prop: PropDocument | undefined) {
  // S3-004b CP4.2: only when the PD chose Keep, so a row is otherwise exactly as before.
  const kept = text(prop?.rc3LookSuggestionKept);
  return {
    ...(kept ? { lookSuggestionKept: kept } : {}),
    ...descriptionEnFields(prop),
    // #1209: only when the doc has them, so a row is otherwise exactly as before.
    ...(Array.isArray(prop?.comicPanels) ? { comicPanels: prop.comicPanels } : {}),
    ...(typeof prop?.comicRosterId === 'string' ? { comicRosterId: prop.comicRosterId } : {}),
    // S3-005 review R-6: an edit of a linked character stored before that fix can end with the same-person sentence the
    // draw adds itself; it is neither shown as the PD's words nor sent again (the stored document is not rewritten).
    prompt: (text(prop?.designSheetPromptBasis) ? withoutVariantSentence(text(prop?.designSheetPrompt)) : text(prop?.designSheetPrompt)) || null,
    promptSourceKo: text(prop?.designSheetPromptSourceKo) || null,
    // '' is how a prop doc clears the basis (updateProp drops undefined), so it reads as unedited.
    promptBasis: text(prop?.designSheetPromptBasis) || null,
    referenceImageRefs: (prop?.referenceImageRefs ?? []).filter((u) => text(u) !== ''),
    sheetDrawnAt: typeof prop?.sheetDrawnAt === 'number' ? prop.sheetDrawnAt : null,
    ...seriesReusedAtOf(prop),
    currentDraw: prop ? currentDrawOf('prop', prop) : null,
    history: prop ? historyList(prop) : [],
  };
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

/** Glossary `ITEM` variant IDs in glossary order, no repeats (mirrors backend `glossary_item_ids`). */
function glossaryItemIds(glossary: IdConverterEntity[] | null | undefined): string[] {
  const ids: string[] = [];
  for (const entity of glossary ?? []) {
    if (text(entity?.type).toUpperCase() !== 'ITEM') continue;
    for (const variant of entity?.variants ?? []) {
      const id = text(variant?.id);
      if (id && !ids.includes(id)) ids.push(id);
    }
  }
  return ids;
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

/** IA F-2: actors the glossary types ITEM leave the characters and join the items (no repeats). */
function withGlossaryItemActors(
  refs: { characters: string[]; locations: string[]; items: string[] },
  glossary: IdConverterEntity[] | null | undefined
): { characters: string[]; locations: string[]; items: string[] } {
  const itemIds = new Set(glossaryItemIds(glossary));
  if (itemIds.size === 0) return refs;
  const moved = refs.characters.filter((id) => itemIds.has(id));
  return {
    characters: refs.characters.filter((id) => !itemIds.has(id)),
    locations: refs.locations,
    items: [...refs.items, ...moved.filter((id) => !refs.items.includes(id))],
  };
}

/** Script actors (beat `actor_refs`) and places (scene `location_ref`), first-seen order, no repeats. */
export function scriptRefs(
  script: Rc3Run['script'],
  sourceItemRefs?: Rc3Run['sourceItemRefs']
): { characters: string[]; locations: string[]; items: string[] } {
  const characters: string[] = [];
  const items: string[] = [];
  const locations: string[] = [];
  // IA F-1/F-2: an actor the run's paragraphs carry as an item ("she reacts to the phone") is an
  // item, not a character; it joins the items after the paragraph items.
  const knownItems = new Set(Object.values(sourceItemRefs ?? {}).flatMap((ids) => (Array.isArray(ids) ? ids : [])));
  const itemActors: string[] = [];
  const scenes = Array.isArray(script?.scenes) ? (script.scenes as unknown[]) : [];
  for (const scene of scenes as Array<Record<string, unknown>>) {
    const place = text(scene?.location_ref);
    if (place && !locations.includes(place)) locations.push(place);
    const beats = Array.isArray(scene?.beats) ? (scene.beats as Array<Record<string, unknown>>) : [];
    for (const beat of beats) {
      const refs = Array.isArray(beat?.actor_refs) ? (beat.actor_refs as unknown[]) : [];
      for (const ref of refs) {
        const id = text(ref);
        if (!id) continue;
        // An `I_` actor ref is an item, not a character (#1039 D5); IA F-2: so is one the paragraphs carry as an item.
        if (isRc3ItemRef(id) || knownItems.has(id)) {
          if (!itemActors.includes(id)) itemActors.push(id);
        } else if (!characters.includes(id)) {
          characters.push(id);
        }
      }
    }
  }
  // Items come from the paragraphs the beats cite (D3); a beat with no refs adds none.
  const paragraphs = new Map<string, string[]>(Object.entries(sourceItemRefs ?? {}));
  for (const scene of scenes as Array<Record<string, unknown>>) {
    const beats = Array.isArray(scene?.beats) ? (scene.beats as Array<Record<string, unknown>>) : [];
    for (const beat of beats) {
      const refs = Array.isArray(beat?.source_refs) ? (beat.source_refs as unknown[]) : [];
      for (const ref of refs) {
        for (const id of paragraphs.get(text(ref)) ?? []) {
          if (text(id) && !items.includes(id)) items.push(id);
        }
      }
    }
  }
  for (const id of itemActors) if (!items.includes(id)) items.push(id);
  return { characters, locations, items };
}

export interface Rc3GlossaryGap {
  kind: Rc3SheetKind;
  id: string;
  /** Character: story-pack `display_name`; place: first sentence of `facts`; else the ID. */
  name: string;
  /** Story-pack `facts` ("" for items and when the pack has none). */
  facts: string;
}

/** First sentence of a place's `facts` (split on . 。 ! ? or newline), whole text when none ends. */
function firstSentence(value: string): string {
  const match = value.match(/^[^.。!?\n]*[.。!?]?/);
  return (match?.[0] ?? value).trim();
}

/**
 * #1013: script characters, places and items with no glossary entry, in sheet-row order. Same
 * refs and same glossary index as `buildRc3SheetRows`, so the list and the row badges agree.
 * An empty glossary returns [] (D3): flagging everything would be noise, not a gap.
 */
export function glossaryGaps(args: {
  script: Rc3Run['script'];
  storyPack: Rc3Run['storyPack'];
  glossary: IdConverterEntity[] | null | undefined;
  sourceItemRefs?: Rc3Run['sourceItemRefs'];
}): Rc3GlossaryGap[] {
  const glossary = glossaryIndex(args.glossary);
  if (glossary.size === 0) return [];
  const { characters, locations, items } = withGlossaryItemActors(scriptRefs(args.script, args.sourceItemRefs), args.glossary);
  const entities = storyPackIndex(args.storyPack, 'entities', 'entity_id');
  const places = storyPackIndex(args.storyPack, 'locations', 'location_id');

  const gaps: Rc3GlossaryGap[] = [];
  for (const id of characters) {
    if (glossary.has(id)) continue;
    const hit = entities.get(id);
    gaps.push({ kind: 'character', id, name: hit?.name || id, facts: hit?.facts ?? '' });
  }
  for (const id of locations) {
    if (glossary.has(id)) continue;
    const facts = places.get(id)?.facts ?? '';
    gaps.push({ kind: 'background', id, name: firstSentence(facts) || id, facts });
  }
  for (const id of items) {
    if (glossary.has(id)) continue;
    gaps.push({ kind: 'item', id, name: id, facts: '' });
  }
  return gaps;
}

function firstAngleImage(background: BackgroundDocument): string | null {
  for (const angle of background.angles ?? []) {
    if (text(angle?.imageRef)) return angle.imageRef;
  }
  return null;
}

/**
 * Draw all (spec D7): marks the character rows no beat of the script reaches (`inScript: false`), those only
 * `allStoryCharacters` added. A separate step, so `buildRc3SheetRows` keeps the exact rows the goldens pin.
 */
export function markCharactersOutsideScript(
  rows: Rc3SheetRow[],
  args: { script: Rc3Run['script']; glossary: IdConverterEntity[] | null | undefined; sourceItemRefs?: Rc3Run['sourceItemRefs'] }
): Rc3SheetRow[] {
  const scripted = new Set(withGlossaryItemActors(scriptRefs(args.script, args.sourceItemRefs), args.glossary).characters);
  return rows.map((row) => (row.kind === 'character' && !scripted.has(row.id) ? { ...row, inScript: false } : row));
}

/** One row per script actor, then one per script place. */
export function buildRc3SheetRows(args: {
  script: Rc3Run['script'];
  storyPack: Rc3Run['storyPack'];
  glossary: IdConverterEntity[] | null | undefined;
  props: PropDocument[];
  backgrounds: BackgroundDocument[];
  sourceItemRefs?: Rc3Run['sourceItemRefs'];
  /**
   * Audit P1.2 (VIS-09, blocker 7): every character of the story pack gets a row, not only those who
   * act in a beat. A listener seen in a shot needs a sheet, and the ShotSpec blocks the keyframe
   * until it is drawn, so the row must exist.
   */
  allStoryCharacters?: boolean;
}): Rc3SheetRow[] {
  const refs = withGlossaryItemActors(scriptRefs(args.script, args.sourceItemRefs), args.glossary);
  const { locations, items } = refs;
  const characters = [...refs.characters];
  if (args.allStoryCharacters) {
    const pack = (args.storyPack ?? {}) as { entities?: Array<{ entity_id?: unknown }> };
    for (const entity of pack.entities ?? []) {
      const id = typeof entity?.entity_id === 'string' ? entity.entity_id : '';
      if (id.startsWith('C_') && !characters.includes(id)) characters.push(id);
    }
  }
  const glossary = glossaryIndex(args.glossary);
  const entities = storyPackIndex(args.storyPack, 'entities', 'entity_id');
  const places = storyPackIndex(args.storyPack, 'locations', 'location_id');
  // Empty glossary: nothing to compare, so no row is flagged (matches glossaryGaps).
  const inGlossary = (id: string) => glossary.size === 0 || glossary.has(id);

  const rows: Rc3SheetRow[] = [];
  for (const id of characters) {
    // Same pick as build_assets: character props keyed by name; the first drawn one (by doc
    // id) is what the direction job will use, else the first undrawn entry is reused.
    const matches = args.props
      .filter((p) => p.category === 'character' && keysOf(p.name, p.rc3Aliases).includes(id))
      .sort((a, b) => a.id.localeCompare(b.id));
    const prop = matches.find((p) => text(p.designSheetImageRef) !== '') ?? matches[0];
    rows.push({
      kind: 'character',
      id,
      inGlossary: inGlossary(id),
      label: glossary.get(id)?.name || entities.get(id)?.name || id,
      ...pickDescription(prop?.description, glossary.get(id)?.description || entities.get(id)?.facts || ''),
      docId: prop?.id ?? null,
      imageRef: text(prop?.designSheetImageRef) || null,
      ...propSheetFields(prop),
    });
  }
  for (const id of locations) {
    const matches = args.backgrounds
      .filter((b) => keysOf(b.matchedLocationId, b.rc3Aliases).includes(id))
      .sort((a, b) => a.id.localeCompare(b.id));
    // Prefer one that is already drawn, so a drawn sheet is never shown as missing.
    const background = matches.find((b) => firstAngleImage(b) !== null) ?? matches[0];
    const medium = background ? mediumAngle(background) : undefined;
    rows.push({
      kind: 'background',
      id,
      inGlossary: inGlossary(id),
      label: glossary.get(id)?.name || id,
      ...pickDescription(background?.description, glossary.get(id)?.description || places.get(id)?.facts || ''),
      docId: background?.id ?? null,
      ...(Array.isArray(background?.connectedTo) && { connectedTo: background.connectedTo.filter((v) => typeof v === 'string') }),
      ...(Array.isArray(background?.comicPanels) && { comicPanels: background.comicPanels }),
      ...descriptionEnFields(background),
      imageRef: background ? firstAngleImage(background) : null,
      prompt: text(medium?.prompt) || null,
      promptSourceKo: text(medium?.promptSourceKo) || null,
      promptBasis: text(medium?.promptBasis) || null,
      referenceImageRefs: [],
      sheetDrawnAt: typeof medium?.sheetDrawnAt === 'number' ? medium.sheetDrawnAt : null,
      ...seriesReusedAtOf(background),
      currentDraw: background ? currentDrawOf('background', background) : null,
      history: background ? historyList(background) : [],
    });
  }
  // Reached items first (script order), then every other glossary item (D11). A reached ID the
  // glossary lacks still gets a row.
  const reached = new Set(items);
  const itemIds = [...items, ...glossaryItemIds(args.glossary).filter((id) => !reached.has(id))];
  for (const id of itemIds) {
    // Object props keyed by name, like characters; the drawn one wins.
    const matches = args.props
      .filter((p) => p.category === 'object' && keysOf(p.name, p.rc3Aliases).includes(id))
      .sort((a, b) => a.id.localeCompare(b.id));
    const prop = matches.find((p) => text(p.designSheetImageRef) !== '') ?? matches[0];
    rows.push({
      kind: 'item',
      id,
      inGlossary: inGlossary(id),
      label: glossary.get(id)?.name || id,
      ...pickDescription(prop?.description, glossary.get(id)?.description || ''),
      docId: prop?.id ?? null,
      imageRef: text(prop?.designSheetImageRef) || null,
      ...propSheetFields(prop),
      reached: reached.has(id),
    });
  }

  // Batch 12: drawn sheets no current ID reaches, offered on the rows with no sheet.
  const used = new Set(rows.map((r) => r.id));
  const unusedKey = (keys: string[]) => keys.length > 0 && keys.every((k) => !used.has(k));
  const orphans: Record<Rc3SheetKind, Rc3SheetOrphan[]> = { character: [], background: [], item: [] };
  for (const p of args.props) {
    const image = text(p.designSheetImageRef);
    const keys = keysOf(p.name, p.rc3Aliases);
    if (!image || !unusedKey(keys)) continue;
    orphans[p.category === 'character' ? 'character' : 'item'].push({ docId: p.id, key: keys[0], imageRef: image });
  }
  for (const b of args.backgrounds) {
    const image = firstAngleImage(b);
    const keys = keysOf(b.matchedLocationId, b.rc3Aliases);
    if (!image || !unusedKey(keys)) continue;
    orphans.background.push({ docId: b.id, key: keys[0], imageRef: image });
  }
  for (const row of rows) {
    if (!row.docId && orphans[row.kind].length > 0) row.orphans = orphans[row.kind];
  }
  return rows;
}

/**
 * Step 3 M1-8 (S3-103 part a): what the story glossary says about a card beyond its name and description. Shown on the
 * card for information; never part of `Rc3SheetRow`, never sent anywhere.
 */
export interface Rc3GlossaryFacts {
  /** The person's role (main, supporting, extra); only for a character card of a CHARACTER record. */
  role: IdConverterEntityRole | null;
  /** The version's age group; only for a character card of a CHARACTER record. */
  ageCategory: AgeCategory | null;
  /** The version's keywords exactly as the glossary lists them; `keywordsToShow` decides which are shown. */
  tags: string[];
  /** The glossary record's own name. */
  name: string;
}

const ROLES: readonly string[] = ['main', 'supporting', 'extra'];
/** The Voice Bible's own list of age groups, so a mark shown here always has a word (`stageKey`). */
const AGE_CATEGORIES: readonly string[] = AGE_ORDER;

/**
 * M1-8: the glossary facts of one card. The entry is found by the rule the card's name already uses (`glossaryIndex`):
 * the first record whose version list holds the ID, so the role always belongs to the record whose name the card
 * shows. A role or age that is missing or not one of the known values is null, never shown raw. Null when there is no
 * glossary, the ID is not in it, or there is nothing to show.
 */
export function glossaryFactsOf(
  glossary: IdConverterEntity[] | null | undefined,
  kind: Rc3SheetKind,
  id: string
): Rc3GlossaryFacts | null {
  for (const entity of glossary ?? []) {
    for (const variant of entity?.variants ?? []) {
      if (!text(variant?.id) || text(variant?.id) !== id) continue;
      const person = kind === 'character' && text(entity.type).toUpperCase() === 'CHARACTER';
      const role = text(entity.role);
      const age = text(variant.ageCategory);
      const facts: Rc3GlossaryFacts = {
        role: person && ROLES.includes(role) ? (role as IdConverterEntityRole) : null,
        ageCategory: person && AGE_CATEGORIES.includes(age) ? (age as AgeCategory) : null,
        tags: Array.isArray(variant.tags) ? variant.tags.filter((tag): tag is string => typeof tag === 'string') : [],
        name: text(entity.name),
      };
      return facts.role || facts.ageCategory || facts.tags.length > 0 ? facts : null;
    }
  }
  return null;
}

/** M1-8 (OQ-4): at most this many keywords are shown; the rest are counted. */
export const KEYWORDS_SHOWN = 6;
/** M1-8 (OQ-4): a longer keyword is left out, never cut short. Counted in Unicode code points. */
export const KEYWORD_MAX_CHARS = 20;
/** Capitals and digits joined by `_` (C_NARIN): an ID, never shown. */
const ID_LIKE = /^[A-Z0-9]+(?:_[A-Z0-9]+)+$/;
const withoutSpaces = (value: string) => value.replace(/\s+/g, '');

/**
 * M1-8 (OQ-4, plan revision 7 section 4.2): the keywords a card shows, in this order of steps: trim; drop empty values;
 * drop values longer than 20 characters (left out, not cut); drop ID-like values; drop values that match a name or
 * version word in `exclude`, ignoring spaces; drop repeats. The first 6 are shown; `more` counts the rest (values dropped
 * by the steps are not counted).
 */
export function keywordsToShow(tags: readonly unknown[], exclude: readonly string[]): { shown: string[]; more: number } {
  const excluded = new Set(exclude.map(withoutSpaces).filter((value) => value !== ''));
  const kept: string[] = [];
  for (const tag of tags) {
    if (typeof tag !== 'string') continue;
    const value = tag.trim();
    if (value === '') continue;
    if (Array.from(value).length > KEYWORD_MAX_CHARS) continue;
    if (ID_LIKE.test(value)) continue;
    if (excluded.has(withoutSpaces(value))) continue;
    if (kept.includes(value)) continue;
    kept.push(value);
  }
  return { shown: kept.slice(0, KEYWORDS_SHOWN), more: Math.max(0, kept.length - KEYWORDS_SHOWN) };
}

/**
 * S3-005 final pass: the translation key of a row's draw button, which every line naming the action reuses, so a
 * notice never says Draw beside a Redraw button: Redraw once the row has a sheet.
 */
/**
 * 12-17 (real-output proof): the place a background row is part of, its home: the background row whose script ID
 * this one's extends by `_<more>` (L_NARIN_STUDIO_ENTRY is part of L_NARIN_STUDIO), the longest such. The glossary
 * has no link between places, but the script IDs carry it. null when there is none.
 */
export function homePlaceOf(row: Pick<Rc3SheetRow, 'kind' | 'id'>, rows: readonly Rc3SheetRow[]): Rc3SheetRow | null {
  if (row.kind !== 'background' || !row.id) return null;
  let best: Rc3SheetRow | null = null;
  for (const other of rows) {
    if (other.kind !== 'background' || !other.id || other.id === row.id) continue;
    if (!row.id.startsWith(`${other.id}_`)) continue;
    if (!best || other.id.length > best.id.length) best = other;
  }
  return best;
}

/**
 * The places a background row opens onto. The producer's own list once they made one; until then, its home and its parts
 * by script ID (`homePlaceOf`). Never two parts of one home: that they touch is not said anywhere.
 */
export function connectedPlacesOf(row: Rc3SheetRow, rows: readonly Rc3SheetRow[]): Rc3SheetRow[] {
  if (row.kind !== 'background' || !row.id) return [];
  const places = rows.filter((other) => other.kind === 'background' && other.id && other.id !== row.id);
  if (row.connectedTo) return places.filter((other) => row.connectedTo?.includes(other.id));
  const home = homePlaceOf(row, rows);
  return places.filter((other) => other.id === home?.id || homePlaceOf(other, rows)?.id === row.id);
}

export const drawActionKey = (row: Pick<Rc3SheetRow, 'imageRef'>): 'rc3_sheets_draw' | 'rc3_sheets_redraw' =>
  row.imageRef ? 'rc3_sheets_redraw' : 'rc3_sheets_draw';
