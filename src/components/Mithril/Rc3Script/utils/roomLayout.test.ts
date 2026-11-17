import { describe, expect, it } from 'vitest';

import type { Rc3BibleVersion } from '@/lib/rc3/rc3Bible';
import { add, changes, fromVersion, inSlot, move, moveToSlot, payload, problems, remove, update } from './roomLayout';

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
