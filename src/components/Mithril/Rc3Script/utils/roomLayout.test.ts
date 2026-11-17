import { describe, expect, it } from 'vitest';

import type { Rc3BibleVersion } from '@/lib/rc3/rc3Bible';
import {
  add,
  changes,
  fromVersion,
  inSlot,
  move,
  moveToSlot,
  overwrites,
  payload,
  problems,
  remove,
  staleObjects,
  update,
} from './roomLayout';

const VERSION: Rc3BibleVersion = {
  version: 2,
  objects: [
    { objectId: 'obj_window', name: 'window', category: 'structural', permanence: 'fixed', against: 'N', order: 1, continuityEssential: true },
    { objectId: 'obj_desk', name: 'desk', category: 'furniture', permanence: 'movable', against: 'N', order: 2, continuityEssential: true },
    { objectId: 'obj_door', name: 'door', category: 'structural', permanence: 'fixed', against: 'N', order: 3, continuityEssential: true },
    { objectId: 'obj_bed', name: 'bed', category: 'furniture', permanence: 'movable', against: 'E', order: 1, continuityEssential: true },
    { objectId: 'obj_light', name: 'ceiling light', category: 'fixture', permanence: 'fixed', against: null, order: null, continuityEssential: true },
  ],
  zones: [{ zoneId: 'z_door', anchors: ['obj_door'], wall: 'N', boundary: true }],
};

const ids = (objects: ReturnType<typeof fromVersion>, slot: Parameters<typeof inSlot>[1]) =>
  inSlot(objects, slot).map((o) => `${o.order ?? '-'}:${o.objectId ?? o.name}`);

describe('room layout model (RC4 E2-4)', () => {
  it('starts from the version, marks anchored objects and keeps orders 1..k', () => {
    const objects = fromVersion(VERSION);
    expect(ids(objects, 'N')).toEqual(['1:obj_window', '2:obj_desk', '3:obj_door']);
    expect(ids(objects, 'none')).toEqual(['-:obj_light']);
    expect(objects.find((o) => o.objectId === 'obj_door')?.anchored).toBe(true);
    expect(changes(VERSION.objects!, objects)).toEqual([]);
  });

  it('reorders within a wall, and never past its ends', () => {
    let objects = move(fromVersion(VERSION), 'obj_desk', -1);
    expect(ids(objects, 'N')).toEqual(['1:obj_desk', '2:obj_window', '3:obj_door']);
    expect(move(objects, 'obj_desk', -1)).toBe(objects);
    objects = move(objects, 'obj_door', 1);
    expect(ids(objects, 'N')).toEqual(['1:obj_desk', '2:obj_window', '3:obj_door']);
    expect(changes(VERSION.objects!, objects).map((c) => `${c.objectId}:${c.change}`)).toEqual([
      'obj_desk:reordered', 'obj_window:reordered',
    ]);
  });

  it('moves an object to the end of another wall and renumbers both, but never an anchored one', () => {
    const objects = moveToSlot(fromVersion(VERSION), 'obj_desk', 'E');
    expect(ids(objects, 'N')).toEqual(['1:obj_window', '2:obj_door']);
    expect(ids(objects, 'E')).toEqual(['1:obj_bed', '2:obj_desk']);
    expect(changes(VERSION.objects!, objects)).toContainEqual({ objectId: 'obj_desk', change: 'moved', from: 'N', to: 'E' });
    const before = fromVersion(VERSION);
    expect(moveToSlot(before, 'obj_door', 'S')).toBe(before);
    const off = moveToSlot(fromVersion(VERSION), 'obj_bed', 'none');
    expect(off.find((o) => o.objectId === 'obj_bed')).toMatchObject({ against: null, order: null });
  });

  it('removes an object (not an anchored one) and changes flags', () => {
    let objects = remove(fromVersion(VERSION), 'obj_desk');
    expect(ids(objects, 'N')).toEqual(['1:obj_window', '2:obj_door']);
    expect(remove(objects, 'obj_door')).toBe(objects);
    objects = update(objects, 'obj_bed', { continuityEssential: false, permanence: 'fixed' });
    expect(changes(VERSION.objects!, objects).map((c) => `${c.objectId}:${c.change}`)).toEqual([
      'obj_bed:essential', 'obj_bed:permanence', 'obj_desk:removed', 'obj_door:reordered',
    ]);
  });

  it('adds a new object with defaults from its category, and sends it by name', () => {
    const objects = add(fromVersion(VERSION), { name: ' plant ', category: 'decor', slot: 'S', description: 'a fern' });
    const plant = objects.find((o) => o.name === 'plant')!;
    expect(plant).toMatchObject({ objectId: null, against: 'S', order: 1, permanence: 'movable', continuityEssential: false });
    const sent = payload(objects);
    expect(sent).toContainEqual({
      name: 'plant', category: 'decor', description: 'a fern', against: 'S', order: 1, permanence: 'movable', continuityEssential: false,
    });
    expect(sent).toContainEqual({ objectId: 'obj_door', against: 'N', order: 3, permanence: 'fixed', continuityEssential: true });
    expect(sent.every((o) => !('position' in o))).toBe(true);
  });

  it('marks only the object the owner moved, never one renumbered by it (Q8)', () => {
    const moved = (objects: ReturnType<typeof fromVersion>) =>
      payload(objects).filter((o) => o.moved).map((o) => o.objectId);
    expect(moved(fromVersion(VERSION))).toEqual([]);
    // "move desk up": desk is moved, the window it swapped with is only renumbered
    expect(moved(move(fromVersion(VERSION), 'obj_desk', -1))).toEqual(['obj_desk']);
    // removing the desk renumbers the door: nothing is moved
    expect(moved(remove(fromVersion(VERSION), 'obj_desk'))).toEqual([]);
    // moving the bed off its wall marks the bed only
    expect(moved(moveToSlot(fromVersion(VERSION), 'obj_bed', 'S'))).toEqual(['obj_bed']);
    // a new object never carries the hint (it is new anyway)
    expect(payload(add(fromVersion(VERSION), { name: 'rug', category: 'decor', slot: 'N' })).find((o) => o.name === 'rug')).not.toHaveProperty('moved');
  });

  it('flags what the server would refuse', () => {
    expect(problems(fromVersion(VERSION))).toEqual([]);
    expect(problems(add(fromVersion(VERSION), { name: 'x'.repeat(81), category: 'decor', slot: 'none' }))).toEqual(['name']);
    expect(problems(add(fromVersion(VERSION), { name: 'rug', category: 'carpet', slot: 'none' }))).toEqual(['category']);
    let many = fromVersion(VERSION);
    for (let i = 0; i < 100; i += 1) many = add(many, { name: `cup ${i}`, category: 'prop', slot: 'none' });
    expect(problems(many)).toContain('limit');
  });
});

// --- RC4 E2-4.1 (F2, option A+): what a save of the whole layout would undo in the latest version ----------------

type Objects = NonNullable<Rc3BibleVersion['objects']>;
const withObjects = (version: number, edit: (objects: Objects) => Objects): Rc3BibleVersion => ({
  ...VERSION,
  version,
  objects: edit(VERSION.objects!.map((o) => ({ ...o }))),
});
const summary = (items: ReturnType<typeof overwrites>) => items.map((c) => `${c.objectId}:${c.change}:${c.from}->${c.to}`);

describe('conflict review (RC4 E2-4.1)', () => {
  it('lists nothing when the latest version changed no object', () => {
    const local = move(fromVersion(VERSION), 'obj_desk', -1);
    expect(overwrites(VERSION, { ...VERSION, version: 4 }, local)).toEqual([]);
    expect(overwrites(VERSION, VERSION, local)).toEqual([]);
  });

  it('lists the other change the save would put back, and never the owner’s own edit', () => {
    // The other tab put the desk first; the owner only changed the bed's essential flag on the old layout.
    const latest = withObjects(4, (objects) =>
      objects.map((o) => (o.objectId === 'obj_desk' ? { ...o, order: 1 } : o.objectId === 'obj_window' ? { ...o, order: 2 } : o))
    );
    const local = update(fromVersion(VERSION), 'obj_bed', { continuityEssential: false });
    expect(summary(overwrites(VERSION, latest, local))).toEqual(['obj_desk:reordered:1->2', 'obj_window:reordered:2->1']);
    expect(changes(fromVersion(latest), local).map((c) => c.objectId)).toContain('obj_bed'); // saved, but not listed
  });

  it('lists a field both sides changed (the owner’s value replaces theirs)', () => {
    const latest = withObjects(4, (objects) => objects.map((o) => (o.objectId === 'obj_desk' ? { ...o, permanence: 'fixed' } : o)));
    const local = update(fromVersion(VERSION), 'obj_desk', { permanence: 'temporary' });
    expect(summary(overwrites(VERSION, latest, local))).toEqual(['obj_desk:permanence:fixed->temporary']);
  });

  it('lists an object the other side added that the save drops, and one it changed that the owner removes', () => {
    const latest = withObjects(4, (objects) => [
      ...objects.map((o) => (o.objectId === 'obj_desk' ? { ...o, permanence: 'fixed' } : o)),
      { objectId: 'obj_plant', name: 'plant', category: 'decor', permanence: 'movable', against: 'S', order: 1, continuityEssential: false },
    ]);
    const local = remove(remove(fromVersion(VERSION), 'obj_desk'), 'obj_bed'); // the other side never touched the bed
    const listed = overwrites(VERSION, latest, local);
    expect(listed.map((c) => `${c.objectId}:${c.change}`)).toEqual(['obj_desk:removed', 'obj_plant:removed']);
  });

  it('never lists the owner’s new objects', () => {
    const latest = withObjects(4, (objects) => objects.map((o) => (o.objectId === 'obj_bed' ? { ...o, permanence: 'fixed' } : o)));
    const local = add(fromVersion(VERSION), { name: 'rug', category: 'decor', slot: 'S' });
    expect(overwrites(VERSION, latest, local).map((c) => c.objectId)).toEqual(['obj_bed']);
  });

  it('names the edited objects the latest version no longer has, and leaves them out of the list', () => {
    const latest = withObjects(4, (objects) =>
      objects.filter((o) => o.objectId !== 'obj_window').map((o) => (o.against === 'N' ? { ...o, order: o.order! - 1 } : o))
    );
    const local = fromVersion(VERSION);
    expect(staleObjects(latest, local).map((o) => o.objectId)).toEqual(['obj_window']);
    expect(overwrites(VERSION, latest, local).map((c) => c.objectId)).not.toContain('obj_window');
    expect(staleObjects(latest, remove(local, 'obj_window'))).toEqual([]);
    expect(staleObjects(VERSION, add(local, { name: 'rug', category: 'decor', slot: 'S' }))).toEqual([]); // no id yet
  });
});
