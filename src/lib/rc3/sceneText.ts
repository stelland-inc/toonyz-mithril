/**
 * RC3 on-screen text (#1037): which shots show a written line, and whether a frame or clip was
 * made with the text its shot shows now. Pure mirror of `mithril-backend/app/core/rc3_scene_text.py`
 * (`shot_texts`, `texts_by_shot`, `current`); the currency rule shares
 * `mithril-backend/tests/fixtures/rc3_scene_text_currency.json` with pytest.
 */

import { isRc3ItemRef } from '@/lib/rc3/refs';

export interface Rc3SceneTextEntry {
  id: string;
  beatId: string;
  /** `I_…` item ID the line is written on; `''` when none could be told (the PD picks). */
  itemId: string;
  text: string;
  source: 'auto' | 'pd';
}

/** `{itemId: text}` a shot shows, or the one recorded on a frame or clip. */
export type Rc3SceneTexts = Record<string, string>;

interface ShotLike {
  shot_id: string;
  primary_beat_ids: string[];
  asset_ids?: string[];
}

const ITEM_ASSET_PREFIX = 'ITEM:';

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
}

function scriptBeats(script: Record<string, unknown> | null | undefined): Record<string, unknown>[] {
  const scenes = asRecord(script)?.scenes;
  if (!Array.isArray(scenes)) return [];
  const beats: Record<string, unknown>[] = [];
  for (const scene of scenes) {
    const list = asRecord(scene)?.beats;
    if (!Array.isArray(list)) continue;
    for (const beat of list) {
      const record = asRecord(beat);
      if (record) beats.push(record);
    }
  }
  return beats;
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : [];
}

/** Items a beat reaches through its `source_refs` paragraphs, first-seen order (`beat_items`). */
function beatItems(beat: Record<string, unknown>, itemRefs?: Record<string, string[]> | null): string[] {
  const items: string[] = [];
  if (!itemRefs) return items;
  for (const paragraph of strings(beat.source_refs)) {
    for (const item of itemRefs[paragraph] ?? []) {
      if (!items.includes(item)) items.push(item);
    }
  }
  return items;
}

/**
 * The item a beat's written line is on (D3), or `''`: the `I_…` actor ref; else the beat's single
 * item through `sourceItemRefs`; else the shot's single `ITEM:` asset. Mirrors `item_for`.
 */
function itemFor(
  beat: Record<string, unknown>,
  itemRefs: Record<string, string[]> | null | undefined,
  shotAssetIds: string[]
): string {
  for (const ref of strings(beat.actor_refs)) {
    if (isRc3ItemRef(ref)) return ref;
  }
  const reached = beatItems(beat, itemRefs);
  if (reached.length === 1) return reached[0];
  const items = shotAssetIds.filter((a) => a.startsWith(ITEM_ASSET_PREFIX));
  if (items.length === 1) return items[0].slice(ITEM_ASSET_PREFIX.length);
  return '';
}

/**
 * `{itemId: text}` one shot shows now (D5, D9). An entry shows when the shot's `primary_beat_ids`
 * hold its `beatId`; empty text is skipped; an entry with no item takes `itemFor`; two entries on
 * one item join with a newline in entry order. Mirrors `shot_texts`.
 */
export function rc3ShotTexts(
  shot: ShotLike,
  entries: Rc3SceneTextEntry[] | null | undefined,
  script?: Record<string, unknown> | null,
  itemRefs?: Record<string, string[]> | null
): Rc3SceneTexts {
  const beats = new Map(scriptBeats(script).map((b) => [String(b.beat_id), b]));
  const out: Rc3SceneTexts = {};
  for (const entry of entries ?? []) {
    const text = (entry.text ?? '').trim();
    if (!text || !shot.primary_beat_ids.includes(entry.beatId)) continue;
    const item = entry.itemId || itemFor(beats.get(entry.beatId) ?? {}, itemRefs, shot.asset_ids ?? []);
    if (!item) continue;
    out[item] = item in out ? `${out[item]}\n${text}` : text;
  }
  return out;
}

/** `{shotId: {itemId: text}}` for every shot of the direction. Mirrors `texts_by_shot`. */
export function rc3SceneTextsByShot(
  direction: { shots: ShotLike[] } | null | undefined,
  entries: Rc3SceneTextEntry[] | null | undefined,
  script?: Record<string, unknown> | null,
  itemRefs?: Record<string, string[]> | null
): Record<string, Rc3SceneTexts> {
  const out: Record<string, Rc3SceneTexts> = {};
  for (const shot of direction?.shots ?? []) out[shot.shot_id] = rc3ShotTexts(shot, entries, script, itemRefs);
  return out;
}

/**
 * The per-shot texts the pages compare with, or `undefined` (no comparison) for a run that never
 * had the feature on: the backend writes `sceneText` (even `[]`) only with the gate ON.
 */
export function rc3SceneTextsForRun(
  run: { sceneText?: Rc3SceneTextEntry[]; script?: Record<string, unknown> | null; sourceItemRefs?: Record<string, string[]> } | null | undefined,
  direction: { shots: ShotLike[] } | null | undefined
): Record<string, Rc3SceneTexts> | undefined {
  if (!run || !Array.isArray(run.sceneText)) return undefined;
  return rc3SceneTextsByShot(direction, run.sceneText, run.script, run.sourceItemRefs);
}

/** True when two `{itemId: text}` maps are equal; a missing map reads as `{}`. Mirrors `current`. */
export function rc3SceneTextCurrent(
  recorded: Rc3SceneTexts | null | undefined,
  now: Rc3SceneTexts | null | undefined
): boolean {
  const a = recorded ?? {};
  const b = now ?? {};
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((k) => k in b && a[k] === b[k]);
}
