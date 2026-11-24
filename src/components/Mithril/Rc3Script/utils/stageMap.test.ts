import { describe, expect, it } from 'vitest';
import type { Rc3BibleRoomReview } from '@/lib/rc3/rc3Bible';
import type { Rc3BlockingScene } from '@/lib/rc3/rc3Blocking';
import { drawPath, elsewhereMap, facingPoint, hasWalls, labelsFit, mapTokens, orderKnown, pointOf, roomLabels, stageMap, type Box } from './stageMap';
import { stagedScene, verifiedScene } from './stagePlan';
import { shotPaths } from './stageRooms';
import { AREAS, ROOMS, WALLS, WALLS_ENTRY, WALLS_PLAN, planActor, planChange, planEnd, planScene, planShot, sceneEntry } from './stageFixture';

const label = (id: string) => id;
const build = (plan: Rc3BlockingScene, entry = sceneEntry()) => verifiedScene(plan, stagedScene(plan.sceneId, entry)!)!;
const real = (sceneId: string) => {
  const { plan, sceneGraphs } = ROOMS();
  return build(plan.scenes.find((s) => s.sceneId === sceneId)!, sceneGraphs[sceneId]);
};
const inside = (box: Box, room: Box) => box.x >= room.x && box.y >= room.y && box.x + box.w <= room.x + room.w && box.y + box.h <= room.y + room.h;
const overlap = (a: Box, b: Box) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

describe('stageMap: a room whose walls the plan knows', () => {
  const scene = build(WALLS_PLAN(), WALLS_ENTRY());
  const model = stageMap(scene, label);
  const zone = (id: string) => model.zones.find((z) => z.id === id)!;
  const object = (id: string) => model.objects.find((o) => o.id === id)!;

  it('puts each thing on its wall, in its order facing that wall from inside', () => {
    const room = model.room!;
    expect(model.kind).toBe('room');
    expect(object('obj_window').y).toBeLessThan(room.y + 20); // north is up
    expect(object('obj_window').x).toBeLessThan(model.doors[0].x); // order 1 is on the left of the north wall
    expect(object('obj_lamp').y).toBeGreaterThan(object('obj_bed').y); // facing west, the left is south
    expect(object('obj_desk').y).toBeLessThan(object('obj_shelf').y); // facing east, the left is north
    expect(model.objects.some((o) => o.id === 'obj_door')).toBe(false); // a door is drawn as a door
    expect(model.doors).toHaveLength(1);
    expect(model.doors[0]).toMatchObject({ id: 'obj_door', wall: 'N', y: room.y });
  });

  it('keeps the areas inside the room apart, and the space beyond the door outside it', () => {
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
  });

  it('marks an area whose wall is not known', () => {
    const plan = WALLS_PLAN();
    plan.layout!.gaps = ['ZONE_WITHOUT_WALL:z_floor'];
    expect(stageMap(build(plan, WALLS_ENTRY()), label).zones.find((z) => z.id === 'z_floor')!.wallUnknown).toBe(true);
    expect(zone('z_floor').wallUnknown).toBe(false);
  });

  it('keeps every room apart from overlaps, wide and narrow, whatever walls its areas are on', () => {
    const walls = ['N', 'E', 'S', 'W', null] as const;
    for (let n = 1; n <= 9; n += 1) {
      const plan = WALLS_PLAN();
      plan.layout!.zones = Array.from({ length: n }, (_, i) => ({ id: `z_${i}`, label: `z ${i}`, boundary: false, anchors: [], outside: false, wall: walls[i % 5] ?? null }));
      plan.layout!.openings = [];
      const wide = stageMap(build(plan, WALLS_ENTRY()), label);
      for (const drawn of [wide, wide.narrow!]) {
        expect(drawn.zones).toHaveLength(n);
        expect(drawn.zones.every((z) => inside(z, drawn.room!) && z.w >= 60 && z.h >= 60)).toBe(true);
        drawn.zones.forEach((a, i) => drawn.zones.slice(i + 1).forEach((b) => expect([n, a.id, b.id, overlap(a, b)]).toEqual([n, a.id, b.id, false])));
        expect(drawn.room!.x + drawn.room!.w).toBeLessThanOrEqual(drawn.width);
        expect(drawn.room!.y + drawn.room!.h).toBeLessThanOrEqual(drawn.height);
      }
    }
  });

  it('draws a space beyond an opening only when the scene uses it', () => {
    const unused = WALLS_PLAN();
    unused.shots = unused.shots.slice(0, 1);
    expect(stageMap(build(unused, WALLS_ENTRY()), label).zones.map((z) => z.id)).not.toContain('ext_z_door');
  });

  it('a door is in a wall only when the plan puts it there: otherwise it is on the edge of each area it joins', () => {
    const cases: Array<(layout: typeof WALLS) => void> = [
      (layout) => { layout.objects = layout.objects.filter((o) => o.id !== 'obj_door'); }, // not among the objects
      (layout) => { layout.objects = layout.objects.map((o) => (o.id === 'obj_door' ? { ...o, wall: null } : o)); }, // its own wall unknown
      (layout) => { // beside something that does stand on a wall
        layout.objects = layout.objects.map((o) => (o.id === 'obj_door' ? { ...o, wall: null } : o));
        layout.zones.find((z) => z.id === 'z_door')!.anchors = ['obj_door', 'obj_shelf'];
      },
    ];
    for (const change of cases) {
      const plan = WALLS_PLAN();
      change(plan.layout!);
      const drawn = stageMap(build(plan, WALLS_ENTRY()), label);
      expect(drawn.doors.map((d) => [d.id, d.wall, d.edgeOf])).toEqual([['obj_door', null, 'z_door'], ['obj_door', null, 'ext_z_door']]);
      const box = drawn.zones.find((z) => z.id === 'ext_z_door')!;
      expect(box.y).toBeGreaterThan(drawn.room!.y + drawn.room!.h); // apart, not outside any wall
      expect(box.y + box.h).toBeLessThan(drawn.height);
      expect(box.x + box.w).toBeLessThanOrEqual(drawn.width);
      for (const door of drawn.doors) {
        const zone = drawn.zones.find((z) => z.id === door.edgeOf)!;
        expect(door.y).toBe(zone.y + zone.h);
        expect(door.x > zone.x && door.x < zone.x + zone.w).toBe(true);
      }
    }
  });

  it('knows whether the order along every wall is stated', () => {
    expect(orderKnown(scene)).toBe(true);
    for (const order of [null, 1]) {
      const plan = WALLS_PLAN();
      plan.layout!.objects.find((o) => o.id === 'obj_shelf')!.order = order;
      expect(orderKnown(build(plan, WALLS_ENTRY()))).toBe(false);
    }
  });
});

describe('stageMap: areas without walls', () => {
  it('draws the areas side by side with a door only where the plan joins two', () => {
    const model = stageMap(build(planScene('S01_DOOR')), label);
    expect(model).toMatchObject({ kind: 'areas', room: null, objects: [] });
    expect(model.zones.map((z) => z.id)).toEqual(['z_room', 'z_hall']);
    expect(overlap(model.zones[0], model.zones[1])).toBe(false);
    expect(model.doors[0].x).toBeGreaterThan(model.zones[0].x + model.zones[0].w);
    expect(model.doors[0].x).toBeLessThan(model.zones[1].x);
    expect(model.links.map((l) => l.door)).toEqual(['o_door']);
  });

  it('joins nothing the plan does not join', () => {
    const model = stageMap(real('S03_GATE'), label);
    expect(model.zones.map((z) => z.id)).toEqual(['z_path', 'z_lawn', 'z_far_hill']);
    expect(model.links.map((l) => l.door)).toEqual(['o_gate']);
    expect(stageMap(build(planScene('S01_DOOR', { layout: { ...AREAS, openings: [] } })), label)).toMatchObject({ links: [], doors: [] });
  });

  it('a room with no known walls is areas too, never a floor plan', () => {
    const bare = { ...WALLS, zones: WALLS.zones.map((z) => ({ ...z, wall: null })), objects: [], gaps: ['NO_WALLS'] };
    const scene = build(planScene('S01_DOOR', { layout: bare, shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', 'z_bed')], doors: { obj_door: 'closed' } })] }));
    expect(hasWalls(scene)).toBe(false);
    expect(stageMap(scene, label)).toMatchObject({ kind: 'areas', room: null });
    expect(hasWalls(build(WALLS_PLAN(), WALLS_ENTRY()))).toBe(true);
  });

  it('never puts a door or a line in an area it has nothing to do with', () => {
    const area = (id: string) => ({ id, label: id, boundary: false, anchors: [], outside: false });
    const between = (a: string, b: string, n = 0) => ({ id: `o_${a}_${b}${n || ''}`, label: `${a} ${b}`, between: [a, b], state: 'open' });
    const names = ['a', 'b', 'c', 'd', 'e', 'f', 'g'];
    const layouts = [
      [['hub', 'b', 'c'], [between('hub', 'b'), between('hub', 'c')]],
      [['hub', 'b', 'c', 'd', 'e'], ['b', 'c', 'd', 'e'].map((x) => between('hub', x))],
      [names, names.flatMap((x, i) => names.slice(i + 1).map((y) => between(x, y)))], // everything with everything
      [['a', 'b'], [between('a', 'b'), between('a', 'b', 2), between('a', 'b', 3)]], // three doors between two areas
    ] as Array<[string[], ReturnType<typeof between>[]]>;
    for (const [ids, openings] of layouts) {
      const s = build(planScene('S01_DOOR', { layout: { ...AREAS, zones: ids.map(area), openings }, shots: [planShot('S01_SH01', { actors: [], doors: {} })] }));
      const wide = stageMap(s, label);
      for (const drawn of [wide, wide.narrow!]) {
        for (const door of drawn.doors) {
          const opening = openings.find((o) => o.id === door.id)!;
          const inside = drawn.zones.filter((z) => door.x > z.x && door.x < z.x + z.w && door.y > z.y && door.y < z.y + z.h);
          expect(inside.map((z) => z.id).filter((id) => !opening.between.includes(id))).toEqual([]);
          if (door.edgeOf) expect(opening.between).toContain(door.edgeOf);
          expect(door.x > 0 && door.x < drawn.width && door.y > 0 && door.y < drawn.height).toBe(true);
        }
        for (const link of drawn.links) {
          const opening = openings.find((o) => o.id === link.door)!;
          for (const z of drawn.zones) {
            if (opening.between.includes(z.id)) continue;
            for (let k = 0; k <= 20; k += 1) {
              const x = link.x1 + ((link.x2 - link.x1) * k) / 20;
              const y = link.y1 + ((link.y2 - link.y1) * k) / 20;
              expect(x > z.x && x < z.x + z.w && y > z.y && y < z.y + z.h).toBe(false);
            }
          }
        }
        // Every opening is drawn: between two neighbours, or once on each area it joins. No two marks share a spot.
        for (const o of openings) expect(drawn.doors.filter((d) => d.id === o.id).length).toBe(drawn.links.some((l) => l.door === o.id) ? 1 : 2);
        const spots = drawn.doors.map((d) => `${Math.round(d.x)}:${Math.round(d.y)}`);
        expect(new Set(spots).size).toBe(spots.length);
      }
    }
  });

  it('never draws walls for areas with no room, whatever they carry', () => {
    const walled = { ...AREAS, zones: AREAS.zones.map((z) => ({ ...z, wall: 'N' as const })) };
    expect(stageMap(build(planScene('S01_DOOR', { layout: walled })), label)).toMatchObject({ kind: 'areas', room: null });
  });

  it('has a one-column drawing for a narrow screen, with every area and door still in it', () => {
    const wide = stageMap(real('S03_GATE'), label);
    const narrow = wide.narrow!;
    expect(narrow.zones.map((z) => z.id)).toEqual(wide.zones.map((z) => z.id));
    expect(new Set(narrow.zones.map((z) => z.x)).size).toBe(1);
    narrow.zones.slice(1).forEach((z, i) => expect(z.y).toBeGreaterThan(narrow.zones[i].y + narrow.zones[i].h));
    expect(narrow.width).toBeLessThan(wide.width);
    expect(narrow.doors.map((d) => d.id)).toEqual(['o_gate']);
    expect(narrow.zones.every((z) => z.x + z.w <= narrow.width && z.y + z.h <= narrow.height)).toBe(true);
  });

  it('spreads people in one area, and draws nobody whose area is not known', () => {
    const scene = build(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', 'z_room'), planActor('C_BO', 'z_room'), planActor('C_CY', null)] })] }));
    const model = stageMap(scene, label);
    const tokens = mapTokens(model, scene.shots[0].start, scene.cast);
    expect(tokens.map((t) => t.id)).toEqual(['C_ANA', 'C_BO']);
    expect(Math.abs(tokens[0].x - tokens[1].x)).toBeGreaterThan(60);
  });
});

describe('mapTokens', () => {
  it('keeps everyone on one spot of an area through a shot, and lands nobody on somebody', () => {
    const living = real('S01_LIVING');
    const model = stageMap(living, label);
    const three = living.shots.find((s) => s.shotId === 'S01_SH03')!; // Bora comes in to where Arin stands
    const start = mapTokens(model, three.start, living.cast, 30, three.end);
    const end = mapTokens(model, three.end, living.cast, 30, three.start);
    const at = (tokens: typeof start, id: string) => tokens.find((x) => x.id === id)!;
    expect(at(start, 'C_ARIN')).toEqual(at(end, 'C_ARIN'));
    expect(Math.hypot(at(end, 'C_BORA').x - at(start, 'C_ARIN').x, at(end, 'C_BORA').y - at(start, 'C_ARIN').y)).toBeGreaterThanOrEqual(60);
  });
});

describe('facingPoint', () => {
  const at = (s: ReturnType<typeof build>, id: string, facing: string | null, moment: 'start' | 'end' = 'start') => {
    const drawn = stageMap(s, label);
    const tokens = mapTokens(drawn, s.shots[0][moment], s.cast);
    return facingPoint(drawn, s.openings, tokens, tokens.find((x) => x.id === id)!, facing);
  };

  it('across areas, points only straight through the opening that joins two neighbours', () => {
    const gate = real('S03_GATE');
    const door = stageMap(gate, label).doors.find((d) => d.id === 'o_gate')!;
    expect(at(gate, 'C_ARIN', 'o_gate')).toEqual({ x: door.x, y: door.y });
    expect(at(gate, 'C_ARIN', 'C_BORA')).toEqual({ x: door.x, y: door.y });
    expect(at(gate, 'C_ARIN', 'z_lawn')).toEqual({ x: door.x, y: door.y });
    expect(at(gate, 'C_CHAN', 'C_ARIN')).toBeNull(); // a far hill: which way she is, nobody knows
    expect(at(gate, 'C_CHAN', 'o_gate')).toBeNull();
    expect(at(gate, 'C_ARIN', 'z_path')).toBeNull(); // her own area
    expect(at(gate, 'C_ARIN', 'C_ARIN')).toBeNull();
    expect(at(gate, 'C_ARIN', 'up')).toBeNull();
    expect(at(gate, 'C_CHAN', null)).toBeNull();
  });

  it('in a room points at what has a place in it, and at nothing that has none', () => {
    const living = real('S01_LIVING');
    expect(at(living, 'C_ARIN', 'C_BORA')).not.toBeNull();
    expect(at(living, 'C_ARIN', 'obj_front_door')).not.toBeNull();
    expect(at(living, 'C_ARIN', 'z_archway')).not.toBeNull();
    expect(at(living, 'C_ARIN', 'z_sofa')).toBeNull(); // her own area has no direction
    expect(at(living, 'C_ARIN', 'z_counter')).toBeNull(); // another room
    const plan = WALLS_PLAN();
    plan.layout!.gaps = ['ZONE_WITHOUT_WALL:z_floor'];
    expect(at(build(plan, WALLS_ENTRY()), 'C_ANA', 'z_floor')).toBeNull(); // drawn in the middle only because its wall is not known
    const unknownDoor = WALLS_PLAN();
    unknownDoor.layout!.objects = unknownDoor.layout!.objects.filter((o) => o.id !== 'obj_door');
    for (const facing of ['obj_door', 'ext_z_door']) expect(at(build(unknownDoor, WALLS_ENTRY()), 'C_ANA', facing)).toBeNull();
  });

  it('two people in one area may face each other', () => {
    const together = build(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', 'z_room'), planActor('C_BO', 'z_room')] })] }));
    expect(at(together, 'C_ANA', 'C_BO')).not.toBeNull();
  });
});

describe('stageMap: another room', () => {
  it('is one area alone, joined to nothing', () => {
    const model = elsewhereMap('z_counter', label);
    expect(model).toMatchObject({ kind: 'elsewhere', doors: [], links: [], objects: [], room: null });
    expect(model.zones.map((z) => z.id)).toEqual(['z_counter']);
  });
});

describe('drawPath', () => {
  const living = real('S01_LIVING');
  const model = stageMap(living, label);
  const path = (id: string, on = model) => {
    const shot = living.shots.find((s) => s.shotId === id)!;
    return shotPaths(living, shot).map((p) => drawPath(on, p, mapTokens(on, shot.start, living.cast), mapTokens(on, shot.end, living.cast)));
  };

  it('goes through the verified door, and lands beyond it', () => {
    const [drawn] = path('S01_SH03');
    const door = model.doors.find((d) => d.id === 'obj_front_door')!;
    expect(drawn.lines).toHaveLength(1);
    expect(drawn.lines[0]).toMatchObject({ door: 'obj_front_door' });
    expect(drawn.lines[0].points[1]).toEqual({ x: door.x, y: door.y });
    expect(drawn.landing).toMatchObject({ in: false });
  });

  it('stops at the last area the plan connects, and lands in the other room apart from it', () => {
    const [drawn] = path('S01_SH04');
    expect(drawn.lines).toHaveLength(1);
    expect(drawn.lines[0].points).toHaveLength(2);
    expect(drawn.landing).toBeNull();
    const [there] = path('S01_SH04', elsewhereMap('z_counter', label));
    expect(there.lines).toEqual([]);
    expect(there.landing).not.toBeNull();
  });

  it('a door drawn on two edges makes one move in two lines, up to it and on from it', () => {
    const area = (id: string) => ({ id, label: id, boundary: false, anchors: [], outside: false });
    const layout = { ...AREAS, zones: ['hub', 'b', 'c'].map(area), openings: ['b', 'c'].map((x) => ({ id: `o_${x}`, label: x, between: ['hub', x], state: 'open' })) };
    const s = build(planScene('S01_DOOR', { layout, shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', 'hub')], doors: { o_b: 'open', o_c: 'open' }, changes: [planChange('move', 'C_ANA', { verb: 'cross', target: 'o_c', from: 'hub', to: 'c' })], end: [planEnd('C_ANA', 'c')] })] }));
    const m = stageMap(s, label);
    const [drawn] = shotPaths(s, s.shots[0]).map((x) => drawPath(m, x, mapTokens(m, s.shots[0].start, s.cast), mapTokens(m, s.shots[0].end, s.cast)));
    const [hub, b, c] = ['hub', 'b', 'c'].map((id) => m.zones.find((z) => z.id === id)!);
    expect(drawn.lines.map((l) => [l.door, l.step, l.points.length])).toEqual([['o_c', 0, 2], ['o_c', 0, 2]]);
    for (const line of drawn.lines) for (const p of line.points) expect(p.x > b.x && p.x < b.x + b.w).toBe(false);
    expect(drawn.lines[0].points[0].x < hub.x + hub.w && drawn.lines[1].points[1].x > c.x).toBe(true);
  });

  it('there and back are two lines beside each other', () => {
    const s = build(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { doors: { o_door: 'open' }, changes: [planChange('move', 'C_ANA', { from: 'z_room', to: 'z_hall' }), planChange('move', 'C_ANA', { from: 'z_hall', to: 'z_room' })] })] }));
    const m = stageMap(s, label);
    const [drawn] = shotPaths(s, s.shots[0]).map((x) => drawPath(m, x, mapTokens(m, s.shots[0].start, s.cast), mapTokens(m, s.shots[0].end, s.cast)));
    expect(drawn.lines).toHaveLength(2);
    expect(drawn.lines[0].points[0]).not.toEqual(drawn.lines[1].points[2]);
    expect(drawn.landing).toBeNull();
  });

  it('draws no line through a door this drawing does not show', () => {
    const [drawn] = path('S01_SH03', { ...model, doors: [] });
    expect(drawn.lines).toEqual([]);
  });

  it('draws nothing for a refused move', () => {
    expect(path('S01_SH05')).toEqual([]);
  });
});

describe('roomLabels', () => {
  const review = (state: string, extra = {}) =>
    ({
      roomId: 'room',
      room: { approval: { state } },
      currentVersion: { version: 3, zones: [{ zoneId: 'z_bed', label: 'bed area', wall: 'W', anchors: ['obj_bed'], displayLabels: { ko: 'KO BED' } }], objects: [{ objectId: 'obj_bed', name: 'bed', against: 'W', order: 1 }] },
      ...extra,
    }) as unknown as Rc3BibleRoomReview;

  it('reads words only, of an approved version, in the page language', () => {
    expect(roomLabels(review('approved'), 'ko')).toEqual({ roomId: 'room', version: 3, zones: { z_bed: 'KO BED' }, objects: { obj_bed: 'bed' } });
    expect(roomLabels(review('approved'), 'en')?.zones.z_bed).toBe('bed area');
    expect(roomLabels(review('draft'), 'en')).toBeNull();
    expect(roomLabels(null, 'en')).toBeNull();
  });

  it('are used only for the very room and version the plan used', () => {
    const scene = build(WALLS_PLAN(), WALLS_ENTRY());
    expect(labelsFit(roomLabels(review('approved'), 'ko'), scene)).toBe(true);
    expect(labelsFit(roomLabels(review('approved', { roomId: 'other' }), 'ko'), scene)).toBe(false);
    expect(labelsFit({ ...roomLabels(review('approved'), 'ko')!, version: 4 }, scene)).toBe(false);
    expect(labelsFit(roomLabels(review('approved'), 'ko'), build(planScene('S01_DOOR')))).toBe(false);
    expect(labelsFit(null, scene)).toBe(false);
  });
});
