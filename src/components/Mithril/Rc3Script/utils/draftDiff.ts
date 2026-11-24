/**
 * Step 4 editor pass: the first version of a direction beside the one the editor left. The first version is not on the
 * direction document; it is in the recorded editor call, which the page reads only when asked. Pure.
 */
import type { Rc3Direction, Rc3DirectionCall, Rc3Shot, Rc3ShotTextField } from '../../services/firestore/types';

export const DRAFT_FIELDS: readonly Rc3ShotTextField[] = ['purpose', 'entry_state', 'exit_state', 'camera_movement', 'focus', 'composition', 'audio_intent'];

export interface DraftFieldChange {
  field: Rc3ShotTextField | 'acting' | 'beats';
  /** For `acting`: the actor and beat. */
  actor?: string;
  before: string;
  after: string;
}

export type DraftShotChange =
  | { kind: 'same' }
  | { kind: 'added'; from: string[] }
  | { kind: 'changed'; draftShotId: string; fields: DraftFieldChange[] };

export interface DraftComparison {
  /** By the shot's id in the edited direction. */
  shots: Record<string, DraftShotChange>;
  /** First-version shots no edited shot continues, with the beats they carried. */
  removed: Array<{ shotId: string; purpose: string }>;
  counts: { same: number; changed: number; added: number; removed: number };
}

/** The recorded call of the editor pass, when its edit was kept. */
export function editorCall(direction: Rc3Direction): Rc3DirectionCall | null {
  if (direction.editorPass?.outcome !== 'edited') return null;
  return (direction.calls as Array<Omit<Rc3DirectionCall, 'stage'> & { stage: string }>).find(
    (call) => call.stage === 'rc3_direction_editor' && call.status !== 'failed'
  ) as Rc3DirectionCall | undefined ?? null;
}

const isShot = (value: unknown): value is Rc3Shot =>
  Boolean(value) && typeof value === 'object' && typeof (value as Rc3Shot).shot_id === 'string' && Array.isArray((value as Rc3Shot).primary_beat_ids);

/** The first version's shots out of a recorded editor call; null when the record is not one. */
export function draftShots(record: unknown): Rc3Shot[] | null {
  const draft = (record as { request?: { user?: { draft_direction?: { shots?: unknown } } } })?.request?.user?.draft_direction;
  const shots = draft?.shots;
  if (!Array.isArray(shots) || shots.length === 0 || !shots.every(isShot)) return null;
  return shots.map((shot) => ({ ...shot, acting: Array.isArray(shot.acting) ? shot.acting : [] }));
}

const same = (a: string, b: string) => a.trim() === b.trim();

/**
 * Compares the two versions by the script beats they show, not by shot numbers: the editor may split, join or renumber
 * shots. An edited shot continues the first-version shot that holds its first beat, unless an earlier edited shot
 * already does: then it was added (split off).
 */
export function compareDraft(draft: Rc3Shot[], edited: Rc3Shot[]): DraftComparison {
  const holder = new Map<string, Rc3Shot>();
  for (const shot of draft) for (const beat of shot.primary_beat_ids) holder.set(beat, shot);
  const continued = new Set<string>();
  const shots: Record<string, DraftShotChange> = {};
  const counts = { same: 0, changed: 0, added: 0, removed: 0 };
  for (const shot of edited) {
    const sources = [...new Set(shot.primary_beat_ids.map((beat) => holder.get(beat)?.shot_id).filter((id): id is string => Boolean(id)))];
    const source = sources.map((id) => draft.find((d) => d.shot_id === id)!).find((d) => !continued.has(d.shot_id));
    if (!source) {
      shots[shot.shot_id] = { kind: 'added', from: sources };
      counts.added += 1;
      continue;
    }
    for (const id of sources) continued.add(id);
    const fields: DraftFieldChange[] = [];
    if (source.primary_beat_ids.join('|') !== shot.primary_beat_ids.join('|')) {
      fields.push({ field: 'beats', before: source.primary_beat_ids.join('|'), after: shot.primary_beat_ids.join('|') });
    }
    for (const field of DRAFT_FIELDS) if (!same(source[field] ?? '', shot[field] ?? '')) fields.push({ field, before: source[field] ?? '', after: shot[field] ?? '' });
    const keys = [...new Set([...source.acting, ...shot.acting].map((a) => `${a.beat_id}|${a.actor_ref}`))];
    for (const key of keys) {
      const find = (list: Rc3Shot['acting']) => list.find((a) => `${a.beat_id}|${a.actor_ref}` === key)?.instruction ?? '';
      const before = find(source.acting);
      const after = find(shot.acting);
      if (!same(before, after)) fields.push({ field: 'acting', actor: key.slice(key.indexOf('|') + 1), before, after });
    }
    if (fields.length === 0) {
      shots[shot.shot_id] = { kind: 'same' };
      counts.same += 1;
    } else {
      shots[shot.shot_id] = { kind: 'changed', draftShotId: source.shot_id, fields };
      counts.changed += 1;
    }
  }
  const removed = draft.filter((d) => !continued.has(d.shot_id)).map((d) => ({ shotId: d.shot_id, purpose: d.purpose }));
  counts.removed = removed.length;
  return { shots, removed, counts };
}
