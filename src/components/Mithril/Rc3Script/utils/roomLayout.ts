/**
 * RC4 E2-4: the wall-order editor's model. Pure: no React, no fetch.
 *
 * A layout is qualitative (E2-D6): each object stands against a wall (N, E, S, W) at an order along it, or against
 * no wall. The editor keeps the orders on each wall at 1..k after every step, never lets an object a zone anchors
 * leave its wall or be removed (E2-4 Q5), and sends every object of the new layout: an existing one by id with its
 * wall, order, permanence and essential flag (Q7), a new one by name and category. The server validates it all again
 * and makes the new ids (Q6).
 *
 * RC4 E2-4b: `applySuggestions` takes a view read's suggestions in (a new object at the end of its wall, a movable
 * conflict moved to the read's wall), each with a `fromRead` hint so the server saves it as `confidence: read`.
 * Moving such an object to another wall drops its hint (the owner placed it); any other change keeps the hint and the
 * server then saves it as `measured`.
 */

import type {
  Rc3BibleObject,
  Rc3BibleObjectChange,
  Rc3BibleObjectEdit,
  Rc3BibleReadHint,
  Rc3BibleVersion,
  Rc3BibleViewRead,
  Rc3BibleWall,
} from '@/lib/rc3/rc3Bible';

export const WALLS: readonly Rc3BibleWall[] = ['N', 'E', 'S', 'W'];
export type WallSlot = Rc3BibleWall | 'none';
export const SLOTS: readonly WallSlot[] = [...WALLS, 'none'];
// The categories and defaults the backend uses (app/core/rc3_environments.py, PERMANENCE and ESSENTIAL).
export const CATEGORIES = ['decor', 'fixture', 'functional', 'furniture', 'prop', 'structural', 'unclassified'] as const;
export const PERMANENCES = ['fixed', 'movable', 'temporary'] as const;
const DEFAULT_PERMANENCE: Record<string, string> = {
  structural: 'fixed', fixture: 'fixed', furniture: 'movable', decor: 'movable', functional: 'movable',
  prop: 'temporary', unclassified: 'movable',
};
const ESSENTIAL = new Set(['structural', 'fixture', 'furniture']);
export const MAX_OBJECTS = 100; // E2-4 Q12
export const NAME_MAX = 80;
export const DESCRIPTION_MAX = 300;

export interface EditorObject {
  key: string; // the object id, or a local key for a new object
  objectId: string | null;
  name: string;
  category: string;
  description: string;
  permanence: string;
  against: Rc3BibleWall | null;
  order: number | null;
  continuityEssential: boolean;
  anchored: boolean;
  /** E2-4 Q8: the owner moved this object itself (a neighbour it swapped with, or one renumbered, is not moved). */
  moved: boolean;
  /** RC4 E2-4b: taken from a view read's suggestion (checked by the server, never stored). */
  fromRead?: Rc3BibleReadHint;
}

export const slotOf = (o: { against?: Rc3BibleWall | null }): WallSlot => (o.against && WALLS.includes(o.against) ? o.against : 'none');

/** The objects a zone of the version anchors: they keep their wall and cannot be removed. */
export function anchoredIds(version: Rc3BibleVersion | null | undefined): Set<string> {
  const out = new Set<string>();
  for (const zone of version?.zones ?? []) for (const a of zone.anchors ?? []) out.add(a);
  return out;
}

/** The editor's starting point: the version's objects, with orders renumbered 1..k per wall. */
export function fromVersion(version: Rc3BibleVersion | null | undefined): EditorObject[] {
  const anchors = anchoredIds(version);
  const objects = (version?.objects ?? []).map((o: Rc3BibleObject) => ({
    key: o.objectId,
    objectId: o.objectId,
    name: o.name ?? o.objectId,
    category: o.category ?? 'unclassified',
    description: o.description ?? '',
    permanence: o.permanence ?? DEFAULT_PERMANENCE[o.category ?? 'unclassified'] ?? 'movable',
    against: o.against && WALLS.includes(o.against) ? o.against : null,
    order: o.against ? (o.order ?? null) : null,
    continuityEssential: Boolean(o.continuityEssential),
    anchored: anchors.has(o.objectId),
    moved: false,
  }));
  return renumber(objects);
}

/** The objects of one slot, in order. */
export function inSlot(objects: EditorObject[], slot: WallSlot): EditorObject[] {
  const mine = objects.filter((o) => slotOf(o) === slot);
  return slot === 'none' ? mine : [...mine].sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
}

/** Orders 1..k on every wall (keeping the relative order), none off the walls. */
export function renumber(objects: EditorObject[]): EditorObject[] {
  const order = new Map<string, number>();
  for (const wall of WALLS) {
    objects
      .filter((o) => o.against === wall)
      .sort((a, b) => (a.order ?? Number.MAX_SAFE_INTEGER) - (b.order ?? Number.MAX_SAFE_INTEGER)) // stable for ties
      .forEach((o, i) => order.set(o.key, i + 1));
  }
  return objects.map((o) => ({ ...o, order: o.against ? (order.get(o.key) ?? null) : null }));
}

/** Swap an object with its neighbour on the same wall (`delta` -1 up, +1 down). Only the object the owner moved is
 * marked `moved`; the neighbour is merely renumbered (Q8). */
export function move(objects: EditorObject[], key: string, delta: -1 | 1): EditorObject[] {
  const target = objects.find((o) => o.key === key);
  if (!target || !target.against) return objects;
  const wall = inSlot(objects, target.against);
  const i = wall.findIndex((o) => o.key === key);
  const j = i + delta;
  if (j < 0 || j >= wall.length) return objects;
  const other = wall[j];
  return objects.map((o) =>
    o.key === key ? { ...o, order: other.order, moved: true } : o.key === other.key ? { ...o, order: target.order } : o
  );
}

/** Move an object to the end of another wall (or off the walls); both walls are renumbered. An anchored object keeps
 * its wall. The owner placed it, so a read's hint is dropped (E2-4b). */
export function moveToSlot(objects: EditorObject[], key: string, slot: WallSlot): EditorObject[] {
  const target = objects.find((o) => o.key === key);
  if (!target || target.anchored || slotOf(target) === slot) return objects;
  const against = slot === 'none' ? null : slot;
  const end = against ? inSlot(objects, against).length + 1 : null;
  return renumber(
    objects.map((o) => (o.key === key ? { ...o, against, order: end, moved: true, fromRead: undefined } : o))
  );
}

const sameHint = (a: Rc3BibleReadHint | undefined, b: Rc3BibleReadHint) =>
  Boolean(a) && a!.viewId === b.viewId && a!.readId === b.readId && a!.index === b.index;

/**
 * RC4 E2-4b (D-4, D-10, S-1): take a read's suggestions into the edit. A `new` suggestion adds the object at the end
 * of its wall; a `conflict` on an object a zone does not anchor moves it to the end of the read's wall. Each carries
 * its `fromRead` hint. Confirmed and ambiguous suggestions change nothing, and a suggestion already taken, or whose
 * object is no longer in the edit, is skipped.
 */
export function applySuggestions(objects: EditorObject[], read: Rc3BibleViewRead): EditorObject[] {
  let out = objects;
  for (const s of read.suggestions) {
    const hint: Rc3BibleReadHint = { viewId: read.viewId, readId: read.readId, index: s.index };
    if (out.some((o) => sameHint(o.fromRead, hint))) continue;
    if (s.kind === 'new') {
      const added = add(out, { name: s.element, category: s.category ?? 'unclassified', description: s.description, slot: s.against });
      const created = added[added.length - 1];
      out = added.map((o) => (o.key === created.key ? { ...o, fromRead: hint } : o));
    } else if (s.kind === 'conflict' && !s.anchored && s.objectId) {
      const target = out.find((o) => o.objectId === s.objectId);
      if (!target || target.anchored || target.against === s.against) continue;
      const end = inSlot(out, s.against).length + 1;
      out = renumber(out.map((o) => (o.key === target.key ? { ...o, against: s.against, order: end, fromRead: hint } : o)));
    }
  }
  return out;
}

export function update(objects: EditorObject[], key: string, patch: Partial<Pick<EditorObject, 'permanence' | 'continuityEssential'>>): EditorObject[] {
  return objects.map((o) => (o.key === key ? { ...o, ...patch } : o));
}

/** Remove an object; an anchored one stays. */
export function remove(objects: EditorObject[], key: string): EditorObject[] {
  const target = objects.find((o) => o.key === key);
  if (!target || target.anchored) return objects;
  return renumber(objects.filter((o) => o.key !== key));
}

let localKeys = 0;

/** Add a new object at the end of a wall (or off the walls), with permanence and essential from its category. */
export function add(
  objects: EditorObject[],
  input: { name: string; category: string; description?: string; slot: WallSlot }
): EditorObject[] {
  const against = input.slot === 'none' ? null : input.slot;
  localKeys += 1;
  const created: EditorObject = {
    key: `new-${localKeys}`,
    objectId: null,
    name: input.name.trim(),
    category: input.category,
    description: (input.description ?? '').trim(),
    permanence: DEFAULT_PERMANENCE[input.category] ?? 'movable',
    against,
    order: against ? inSlot(objects, against).length + 1 : null,
    continuityEssential: ESSENTIAL.has(input.category),
    anchored: false,
    moved: false,
  };
  return [...objects, created];
}

// RC4 E2-4.1 (F2): 'stale' is an object of the edit that the latest version no longer has (see `staleObjects`).
export type LayoutProblem = 'limit' | 'name' | 'description' | 'category' | 'stale';

/** Guidance only (the server decides): what keeps the edit from being sent. */
export function problems(objects: EditorObject[]): LayoutProblem[] {
  const out = new Set<LayoutProblem>();
  if (objects.length > MAX_OBJECTS) out.add('limit');
  for (const o of objects) {
    if (o.objectId) continue;
    if (!o.name || o.name.length > NAME_MAX) out.add('name');
    if (o.description.length > DESCRIPTION_MAX) out.add('description');
    if (!(CATEGORIES as readonly string[]).includes(o.category)) out.add('category');
  }
  return [...out];
}

/** The edit as the API takes it: every object of the new layout. An existing object the owner moved carries
 * `moved: true`, so the server marks it `measured` and leaves objects that were only renumbered as they were (Q8).
 * RC4 E2-4b: an object taken from a read carries its `fromRead` hint (a new one also its `moved`, so a reordered
 * suggestion is saved as the owner's). */
export function payload(objects: EditorObject[]): Rc3BibleObjectEdit[] {
  return renumber(objects).map((o) =>
    o.objectId
      ? {
          objectId: o.objectId,
          against: o.against,
          order: o.order,
          permanence: o.permanence,
          continuityEssential: o.continuityEssential,
          ...(o.moved ? { moved: true } : {}),
          ...(o.fromRead ? { fromRead: o.fromRead } : {}),
        }
      : {
          name: o.name,
          category: o.category,
          ...(o.description ? { description: o.description } : {}),
          against: o.against,
          order: o.order,
          permanence: o.permanence,
          continuityEssential: o.continuityEssential,
          ...(o.fromRead ? { fromRead: o.fromRead, ...(o.moved ? { moved: true } : {}) } : {}),
        }
  );
}

type Comparable = { key: string; against: Rc3BibleWall | null; order: number | null; continuityEssential: boolean; permanence: string };

const comparable = (o: Rc3BibleObject | EditorObject): Comparable => ({
  key: 'key' in o ? o.key : o.objectId,
  against: o.against ?? null,
  order: o.against ? (o.order ?? null) : null,
  continuityEssential: Boolean(o.continuityEssential),
  permanence: o.permanence ?? '',
});

/**
 * RC4 E2-4.1 (F2): the existing objects of an edit that the latest version no longer has (another change removed
 * them). The server would refuse the save (`OBJECT_ID`), so the editor blocks it first and names them.
 */
export function staleObjects(latest: Rc3BibleVersion | null | undefined, objects: EditorObject[]): EditorObject[] {
  const ids = new Set((latest?.objects ?? []).map((o) => o.objectId));
  return objects.filter((o) => o.objectId != null && !ids.has(o.objectId));
}

type ChangedPart = 'exists' | 'place' | 'essential' | 'permanence';
const PART: Record<Rc3BibleObjectChange['change'], ChangedPart> = {
  added: 'exists', removed: 'exists', moved: 'place', reordered: 'place', essential: 'essential', permanence: 'permanence',
};

/**
 * RC4 E2-4.1 (F2): what saving `local` would undo or replace in `latest`. Saving sends the whole layout, so every
 * change between `latest` and `local` happens; this is the part of it that touches what changed between `reference`
 * (the version the edits are based on) and `latest`: a field the other change set and the edit puts back or replaces,
 * an object it added that the edit drops, an object it changed that the edit removes. A subset of
 * `changes(latest, local)`, in the same form (from = the latest value, to = the value saved). Objects `latest` no
 * longer has are `staleObjects`, not listed here. Display only: `changes` and `payload` are unchanged.
 */
export function overwrites(
  reference: Rc3BibleVersion | null | undefined,
  latest: Rc3BibleVersion | null | undefined,
  local: EditorObject[]
): Rc3BibleObjectChange[] {
  const concurrent = changes(fromVersion(reference), fromVersion(latest));
  if (concurrent.length === 0) return [];
  const touched = new Map<string, Set<ChangedPart>>();
  for (const c of concurrent) touched.set(c.objectId, (touched.get(c.objectId) ?? new Set()).add(PART[c.change]));
  return changes(fromVersion(latest), local).filter((c) => {
    const parts = touched.get(c.objectId);
    if (!parts || c.change === 'added') return false;
    return c.change === 'removed' || parts.has(PART[c.change]);
  });
}

/** What changed between two layouts, object by object (the server's `object_changes` rule). */
export function changes(before: Array<Rc3BibleObject | EditorObject>, after: Array<Rc3BibleObject | EditorObject>): Rc3BibleObjectChange[] {
  const a = new Map(before.map((o) => [comparable(o).key, comparable(o)]));
  const b = new Map(after.map((o) => [comparable(o).key, comparable(o)]));
  const out: Rc3BibleObjectChange[] = [];
  for (const key of [...new Set([...a.keys(), ...b.keys()])].sort()) {
    const x = a.get(key);
    const y = b.get(key);
    if (!x && y) out.push({ objectId: key, change: 'added', from: null, to: { against: y.against, order: y.order } });
    else if (x && !y) out.push({ objectId: key, change: 'removed', from: { against: x.against, order: x.order }, to: null });
    else if (x && y) {
      if (x.against !== y.against) out.push({ objectId: key, change: 'moved', from: x.against, to: y.against });
      else if (x.order !== y.order) out.push({ objectId: key, change: 'reordered', from: x.order, to: y.order });
      if (x.continuityEssential !== y.continuityEssential)
        out.push({ objectId: key, change: 'essential', from: x.continuityEssential, to: y.continuityEssential });
      if (x.permanence !== y.permanence) out.push({ objectId: key, change: 'permanence', from: x.permanence, to: y.permanence });
    }
  }
  return out;
}
