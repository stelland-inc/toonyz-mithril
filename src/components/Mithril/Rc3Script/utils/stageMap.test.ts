import { describe, expect, it } from 'vitest';
import type { Rc3BibleRoomReview } from '@/lib/rc3/rc3Bible';
import { layoutFits, mapTokens, pointOf, roomLayout, stageMap, unplaced, type Box } from './stageMap';
import { stageScene } from './stagePlan';
import { LAYOUT, ROOM_ENTRY, character, sceneEntry } from './stageFixture';

const label = (id: string) => id;
const inside = (box: Box, room: Box) => box.x >= room.x && box.y >= room.y && box.x + box.w <= room.x + room.w && box.y + box.h <= room.y + room.h;
const overlap = (a: Box, b: Box) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

describe('stageMap with an approved room layout', () => {
  const scene = stageScene('S', ROOM_ENTRY())!;
  const model = stageMap(scene, LAYOUT, label);
  const zone = (id: string) => model.zones.find((z) => z.id === id)!;
  const object = (id: string) => model.objects.find((o) => o.id === id)!;

  it('is used only when every area inside the room is one the layout names', () => {
    expect(layoutFits(LAYOUT, scene)).toBe(true);
    expect(layoutFits(LAYOUT, stageScene('S', sceneEntry())!)).toBe(false);
    expect(layoutFits(null, scene)).toBe(false);
  });

  it('puts each thing on its wall, in its order facing that wall from inside', () => {
    const room = model.room!;
    expect(model.hasPlan).toBe(true);
    expect(object('obj_window').y).toBeLessThan(room.y + 20); // north is up
    expect(object('obj_window').x).toBeLessThan(model.doors[0].x); // order 1 is on the left of the north wall
    expect(object('obj_lamp').y).toBeGreaterThan(object('obj_bed').y); // facing west, the left is south
    expect(object('obj_desk').y).toBeLessThan(object('obj_shelf').y); // facing east, the left is north
    expect(model.objects.some((o) => o.id === 'obj_door')).toBe(false); // a door is drawn as a door
    expect(model.doors).toHaveLength(1);
    expect(model.doors[0]).toMatchObject({ id: 'obj_door', wall: 'N', y: room.y });
  });

  it('keeps the areas inside the room apart, and a space beyond the door outside it', () => {
    const within = model.zones.filter((z) => !z.outside);
    expect(within.every((z) => inside(z, model.room!))).toBe(true);
    within.forEach((a, i) => within.slice(i + 1).forEach((b) => expect([a.id, b.id, overlap(a, b)]).toEqual([a.id, b.id, false])));
    const beyond = zone('ext_z_door');
    expect(beyond.outside).toBe(true);
    expect(beyond.y + beyond.h).toBeLessThanOrEqual(model.room!.y);
    expect(model.height).toBeGreaterThan(model.room!.y + model.room!.h);
  });

  it('places people in their area only, and finds nothing for free words', () => {
    const tokens = mapTokens(model, scene.shots[0].start, scene.cast);
    expect(tokens.map((t) => [t.id, t.zone])).toEqual([['C_ANA', 'z_bed']]);
    expect(overlap({ x: tokens[0].x, y: tokens[0].y, w: 0.1, h: 0.1 }, zone('z_bed'))).toBe(true);
    expect(pointOf(model, tokens, 'up')).toBeNull();
    expect(pointOf(model, tokens, null)).toBeNull();
    expect(pointOf(model, tokens, 'obj_door')).toEqual({ x: model.doors[0].x, y: model.doors[0].y });
    expect(pointOf(model, tokens, 'obj_desk')).not.toBeNull();
    expect(unplaced(model, scene.shots[1].end, scene.cast)).toEqual([]);
  });
});

describe('stageMap without a floor plan', () => {
  it('draws the areas side by side with the door between them, and says it has no plan', () => {
    const scene = stageScene('S', sceneEntry())!;
    const model = stageMap(scene, null, label);
    expect(model).toMatchObject({ hasPlan: false, room: null, objects: [] });
    expect(model.zones.map((z) => z.id)).toEqual(['z_room', 'z_hall']);
    expect(overlap(model.zones[0], model.zones[1])).toBe(false);
    expect(model.doors[0].x).toBeGreaterThan(model.zones[0].x + model.zones[0].w);
    expect(model.doors[0].x).toBeLessThan(model.zones[1].x);
  });

  it('spreads people in one area and lists those whose area is not stated', () => {
    const scene = stageScene('S', sceneEntry({ characters: [character('C_ANA'), character('C_BO'), character('C_CY', { zone: null })] }))!;
    const model = stageMap(scene, null, label);
    const tokens = mapTokens(model, scene.entry, scene.cast);
    expect(tokens.map((t) => t.id)).toEqual(['C_ANA', 'C_BO']);
    expect(Math.abs(tokens[0].x - tokens[1].x)).toBeGreaterThan(60);
    expect(unplaced(model, scene.entry, scene.cast)).toEqual(['C_CY']);
  });
});

describe('roomLayout', () => {
  const review = (state: string) =>
    ({
      room: { approval: { state } },
      currentVersion: { version: 3, zones: [{ zoneId: 'z_bed', label: 'bed area', wall: 'W', anchors: ['obj_bed'], displayLabels: { ko: 'KO BED' } }], objects: [{ objectId: 'obj_bed', name: 'bed', against: 'W', order: 1 }, { objectId: 'obj_x', against: 'UP' }] },
    }) as unknown as Rc3BibleRoomReview;

  it('reads the approved version in the page language, and refuses a room that is not approved', () => {
    expect(roomLayout(review('approved'), 'ko')?.zones[0]).toEqual({ id: 'z_bed', label: 'KO BED', wall: 'W', anchors: ['obj_bed'] });
    expect(roomLayout(review('approved'), 'en')?.zones[0].label).toBe('bed area');
    expect(roomLayout(review('approved'), 'en')?.objects[1]).toEqual({ id: 'obj_x', label: 'obj_x', wall: null, order: null });
    expect(roomLayout(review('draft'), 'en')).toBeNull();
    expect(roomLayout(null, 'en')).toBeNull();
  });
});
