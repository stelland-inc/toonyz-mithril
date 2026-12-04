import { describe, expect, it } from 'vitest';
import type { Rc3BlockingChange, Rc3BlockingScene } from '@/lib/rc3/rc3Blocking';
import { stagedScene, verifiedScene } from './stagePlan';
import { anyChange, joining, sceneTransitions, shotPaths, shotSpaces, spaceOf, stepsOf, transitions, usedZones } from './stageRooms';
import { AREAS, ROOMS, WALLS, WALLS_ENTRY, planActor, planChange, planEnd, planScene, planShot, sceneEntry } from './stageFixture';

const build = (plan: Rc3BlockingScene, entry = sceneEntry()) => verifiedScene(plan, stagedScene(plan.sceneId, entry)!)!;
const real = (sceneId: string) => {
  const { plan, sceneGraphs } = ROOMS();
  return build(plan.scenes.find((s) => s.sceneId === sceneId)!, sceneGraphs[sceneId]);
};
const living = real('S01_LIVING');
const kitchen = real('S02_KITCHEN');
const gate = real('S03_GATE');
const shot = (scene: typeof living, id: string) => scene.shots.find((s) => s.shotId === id)!;

describe('stageRooms: spaces', () => {
  it('tells the room, what is beyond its openings, and an area that is in another room', () => {
    expect(spaceOf(living, 'z_sofa').kind).toBe('room');
    expect(spaceOf(living, 'z_archway').key).toBe(spaceOf(living, 'z_sofa').key);
    expect(spaceOf(living, 'ext_z_entry').kind).toBe('beyond');
    expect(spaceOf(living, 'z_counter').kind).toBe('elsewhere'); // a kitchen area: this scene's layout does not have it
    expect(spaceOf(living, null).kind).toBe('unknown');
  });

  it('keeps each area of a place with no room apart', () => {
    expect(['z_path', 'z_lawn', 'z_far_hill'].map((z) => spaceOf(gate, z))).toEqual(['z_path', 'z_lawn', 'z_far_hill'].map((zone) => ({ key: `area:${zone}`, kind: 'area', zone })));
  });

  it('joins two spaces only by an opening the plan names between them', () => {
    expect(joining(living, 'ext_z_entry', 'z_entry')).toBe('obj_front_door');
    expect(joining(living, 'ext_z_entry', 'z_sofa')).toBe('obj_front_door'); // the same two spaces
    expect(joining(living, 'z_archway', 'z_counter')).toBeNull(); // another room: no opening in the plan
    expect(joining(living, 'z_entry', 'z_sofa')).toBeNull(); // inside one room there is nothing to pass
    expect(joining(gate, 'z_path', 'z_lawn')).toBe('o_gate');
    expect(joining(gate, 'z_lawn', 'z_far_hill')).toBeNull();
    expect(joining(gate, 'z_path', 'z_lawn', 'o_gate')).toBe('o_gate');
  });

  it('an event that names another opening does not pass the one that would fit', () => {
    const layout = { ...AREAS, zones: [...AREAS.zones, { id: 'z_yard', label: 'the yard', boundary: false, anchors: [], outside: false }], openings: [{ ...AREAS.openings[0], state: 'open' }, { id: 'o_window', label: 'the window', between: ['z_room', 'z_yard'], state: 'open' }] };
    const cross = (target: string | null) => build(planScene('S01_DOOR', { layout, shots: [planShot('S01_SH01', { doors: { o_door: 'open', o_window: 'open' }, changes: [planChange('move', 'C_ANA', { verb: 'cross', target, from: 'z_room', to: 'z_hall' })], end: [planEnd('C_ANA', 'z_hall')] })] }));
    const via = (target: string | null) => {
      const s = cross(target);
      return [transitions(s, s.shots[0])[0].via, shotPaths(s, s.shots[0])[0].legs.length];
    };
    expect(via('o_door')).toEqual(['o_door', 1]);
    expect(via('the front door')).toEqual(['o_door', 1]);
    expect(via('o_window')).toEqual([null, 0]);
    expect(via('C_BO')).toEqual([null, 0]);
    expect(via(null)).toEqual(['o_door', 1]);
  });

  it('a plain move passes an opening only while it is known to be open', () => {
    const move = planChange('move', 'C_ANA', { from: 'z_room', to: 'z_hall' });
    const door = (verb: string, applied = true) => planChange('door', 'C_BO', { verb, target: 'o_door', applied });
    const via = (state: string | null, changes: Rc3BlockingChange[]) => {
      const s = build(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { doors: { o_door: state }, changes, end: [planEnd('C_ANA', 'z_hall')] })] }));
      return transitions(s, s.shots[0])[0].via;
    };
    expect(via('open', [move])).toBe('o_door');
    expect(via('ajar', [move])).toBe('o_door');
    expect(via('closed', [move])).toBeNull();
    expect(via(null, [move])).toBeNull();
    expect(via('closed', [door('open'), move])).toBe('o_door');
    expect(via('closed', [door('open', false), move])).toBeNull(); // opening it was refused
    expect(via('closed', [move, door('open')])).toBeNull(); // opened after
    expect(via('open', [door('close'), move])).toBeNull();
    expect(via('closed', [planChange('move', 'C_ANA', { verb: 'cross', target: 'o_door', from: 'z_room', to: 'z_hall' })])).toBe('o_door'); // the plan says they cross it
  });

  it('does not choose between two openings unless the accepted event names one', () => {
    const two = build(planScene('S01_DOOR', { layout: { ...AREAS, openings: [...AREAS.openings, { id: 'o_window', label: 'the window', between: ['z_hall', 'z_room'], state: 'open' }] } }));
    expect(joining(two, 'z_room', 'z_hall')).toBeNull();
    expect(joining(two, 'z_room', 'z_hall', 'o_window')).toBe('o_window');
    expect(joining(two, 'z_room', 'z_hall', 'o_gate')).toBeNull();
    // One that joins three areas joins no two of them.
    const three = build(planScene('S01_DOOR', { layout: { ...AREAS, zones: [...AREAS.zones, { id: 'z_yard', label: 'the yard', boundary: false, anchors: [], outside: false }], openings: [{ id: 'o_odd', label: 'odd', between: ['z_room', 'z_hall', 'z_yard'], state: 'open' }] } }));
    expect(joining(three, 'z_room', 'z_hall')).toBeNull();
  });

  it('never takes an area for another scene\'s room because their ids are the same', () => {
    // z_counter is the kitchen's own id in S02; in S01 it stays an unplaced other room.
    expect(kitchen.zones.some((z) => z.id === 'z_counter')).toBe(true);
    expect(spaceOf(living, 'z_counter')).toEqual({ key: 'elsewhere:z_counter', kind: 'elsewhere', zone: 'z_counter' });
  });

  it('lists a shot\'s spaces with who is in each at its start and end', () => {
    expect(shotSpaces(living, shot(living, 'S01_SH01'))).toEqual([
      { key: 'room', kind: 'room', zone: null, start: ['C_ARIN'], end: ['C_ARIN'] },
      { key: 'beyond:ext_z_entry', kind: 'beyond', zone: 'ext_z_entry', start: ['C_BORA'], end: ['C_BORA'] },
    ]);
    const four = shotSpaces(living, shot(living, 'S01_SH04'));
    expect(four.map((s) => [s.key, s.start, s.end])).toEqual([
      ['room', ['C_ARIN', 'C_BORA'], ['C_BORA']],
      ['elsewhere:z_counter', [], ['C_ARIN']],
    ]);
    const five = shotSpaces(living, shot(living, 'S01_SH05'));
    expect(five.map((s) => [s.key, s.start])).toEqual([['room', ['C_BORA']], ['elsewhere:z_counter', ['C_ARIN']]]);
    expect(shotSpaces(gate, shot(gate, 'S03_SH01')).map((s) => s.key)).toEqual(['area:z_path', 'area:z_lawn', 'area:z_far_hill']);
  });

  it('one room with two people is one space', () => {
    expect(shotSpaces(kitchen, shot(kitchen, 'S02_SH01'))).toEqual([{ key: 'room', kind: 'room', zone: null, start: ['C_ARIN', 'C_BORA'], end: ['C_ARIN', 'C_BORA'] }]);
  });

  it('knows which areas a scene uses', () => {
    expect([...usedZones(living)].sort()).toEqual(expect.arrayContaining(['ext_z_entry', 'z_archway', 'z_counter', 'z_entry', 'z_sofa']));
    expect(usedZones(living).has('z_middle')).toBe(false);
  });
});

describe('stageRooms: movement', () => {
  it('counts only what the engine accepted', () => {
    expect(stepsOf(shot(living, 'S01_SH05'))).toEqual([]); // her exit was refused
    expect(stepsOf(shot(living, 'S01_SH06')).map((s) => [s.actor, s.from, s.to])).toEqual([['C_BORA', 'z_entry', 'z_archway'], ['C_BORA', 'z_archway', 'z_counter']]);
  });

  it('a move through a verified door is connected; one to another room is not', () => {
    expect(transitions(living, shot(living, 'S01_SH03'))).toEqual([{ actor: 'C_BORA', from: 'ext_z_entry', to: 'z_entry', via: 'obj_front_door', atCut: false }]);
    expect(transitions(living, shot(living, 'S01_SH04'))).toEqual([{ actor: 'C_ARIN', from: 'z_archway', to: 'z_counter', via: null, atCut: false }]);
    expect(transitions(living, shot(living, 'S01_SH06'))).toEqual([{ actor: 'C_BORA', from: 'z_archway', to: 'z_counter', via: null, atCut: false }]);
    expect(transitions(gate, shot(gate, 'S03_SH02'))[0]).toMatchObject({ actor: 'C_ARIN', via: 'o_gate' });
  });

  it('draws legs in order, and never a line across an unknown connection', () => {
    expect(shotPaths(living, shot(living, 'S01_SH04'))).toEqual([
      { actor: 'C_ARIN', legs: [{ from: 'z_entry', to: 'z_archway', via: null }], unknown: [{ from: 'z_archway', to: 'z_counter' }], enters: [], leaves: [] },
    ]);
    expect(shotPaths(living, shot(living, 'S01_SH03'))).toEqual([{ actor: 'C_BORA', legs: [{ from: 'ext_z_entry', to: 'z_entry', via: 'obj_front_door' }], unknown: [], enters: [], leaves: [] }]);
    expect(shotPaths(living, shot(living, 'S01_SH05'))).toEqual([]);
    const jump = build(planScene('S03', { layout: gateLayout(), shots: [planShot('S03_SH01', { actors: [planActor('C_ANA', 'z_lawn')], changes: [planChange('move', 'C_ANA', { from: 'z_lawn', to: 'z_far_hill' })], end: [planEnd('C_ANA', 'z_far_hill')] })] }));
    expect(shotPaths(jump, jump.shots[0])).toEqual([{ actor: 'C_ANA', legs: [], unknown: [{ from: 'z_lawn', to: 'z_far_hill' }], enters: [], leaves: [] }]);
  });

  it('a repositioning at the cut is a transition, but nobody is drawn walking it', () => {
    const cut = build(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', 'z_hall')], changes: [planChange('reblock', null, { atCut: true, moves: [{ id: 'C_ANA', from: 'z_room', to: 'z_hall', posture: null, facing: null }] })] })] }));
    expect(transitions(cut, cut.shots[0])).toEqual([{ actor: 'C_ANA', from: 'z_room', to: 'z_hall', via: null, atCut: true }]);
    expect(shotPaths(cut, cut.shots[0])).toEqual([]);
  });
});

describe('stageRooms: movement, the odd ones', () => {
  const shotOf = (changes: Rc3BlockingChange[], extra = {}) => {
    const s = build(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { doors: { o_door: 'open' }, changes, ...extra })] }));
    return { s, paths: shotPaths(s, s.shots[0]), moves: transitions(s, s.shots[0]) };
  };

  it('nobody is drawn walking a repositioning, also when an older engine does not call it a cut', () => {
    const { paths, moves } = shotOf([planChange('reblock', null, { atCut: false, moves: [{ id: 'C_ANA', from: 'z_room', to: 'z_hall', posture: null, facing: null }] })]);
    expect(paths).toEqual([{ actor: 'C_ANA', legs: [], unknown: [{ from: 'z_room', to: 'z_hall' }], enters: [], leaves: [] }]);
    expect(moves).toEqual([{ actor: 'C_ANA', from: 'z_room', to: 'z_hall', via: null, atCut: true }]);
    // Inside one room as well.
    const room = build(planScene('S01_DOOR', { layout: WALLS, shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', 'z_bed')], doors: {}, changes: [planChange('reblock', null, { atCut: false, moves: [{ id: 'C_ANA', from: 'z_bed', to: 'z_door', posture: null, facing: null }] })] })] }), WALLS_ENTRY());
    expect(shotPaths(room, room.shots[0])).toEqual([{ actor: 'C_ANA', legs: [], unknown: [{ from: 'z_bed', to: 'z_door' }], enters: [], leaves: [] }]);
  });

  it('leaving and coming back in one shot are both there', () => {
    const { paths } = shotOf([planChange('exit', 'C_ANA', { from: 'z_room' }), planChange('enter', 'C_ANA', { to: 'z_hall' })]);
    expect(paths).toEqual([{ actor: 'C_ANA', legs: [], unknown: [], enters: ['z_hall'], leaves: ['z_room'] }]);
  });

  it('coming from an unknown area is not coming into the scene', () => {
    const { paths, moves } = shotOf([planChange('move', 'C_ANA', { from: null, to: 'z_hall' })], { actors: [planActor('C_ANA', null)] });
    expect(paths).toEqual([{ actor: 'C_ANA', legs: [], unknown: [{ from: null, to: 'z_hall' }], enters: [], leaves: [] }]);
    expect(moves).toEqual([]);
  });

  it('there and back is two legs, and a change although it ends as it began', () => {
    const { s, paths } = shotOf([planChange('move', 'C_ANA', { from: 'z_room', to: 'z_hall' }), planChange('move', 'C_ANA', { from: 'z_hall', to: 'z_room' })]);
    expect(paths[0].legs.map((l) => [l.from, l.to, l.via])).toEqual([['z_room', 'z_hall', 'o_door'], ['z_hall', 'z_room', 'o_door']]);
    expect(anyChange(s.shots[0])).toBe(true);
    expect(anyChange(shotOf([]).s.shots[0])).toBe(false);
    expect(anyChange(shotOf([planChange('move', 'C_ANA', { from: 'z_room', to: 'z_hall', applied: false })]).s.shots[0])).toBe(false);
  });
});

describe('stageRooms: from one scene to the next', () => {
  it('shows who starts in another room, from both scenes\' verified states', () => {
    // Arin's end area is the one she starts in, and the plan sees no change: nothing is claimed about her.
    expect(sceneTransitions(living, kitchen)).toEqual([{ actor: 'C_BORA', from: 'z_counter', to: 'z_stove' }]);
    expect(sceneTransitions(kitchen, gate).map((t) => [t.actor, t.from, t.to])).toEqual([['C_ARIN', 'z_counter', 'z_path'], ['C_BORA', 'z_counter', 'z_lawn']]);
  });

  it('follows someone from the living room into the kitchen', () => {
    const { plan, sceneGraphs } = ROOMS();
    const first = plan.scenes.find((s) => s.sceneId === 'S01_LIVING')!;
    first.shots = first.shots.slice(0, 2); // the scene ends with Arin at the front door
    expect(sceneTransitions(build(first, sceneGraphs.S01_LIVING), kitchen)).toContainEqual({ actor: 'C_ARIN', from: 'z_entry', to: 'z_counter' });
  });

  it('says nothing when the plan did not compare the two scenes, or someone was away', () => {
    expect(sceneTransitions(null, kitchen)).toEqual([]);
    expect(sceneTransitions(gate, kitchen)).toEqual([]);
    expect(sceneTransitions(kitchen, { ...gate, start: { ...gate.start, from: null } })).toEqual([]);
    expect(sceneTransitions(living, kitchen).some((t) => t.actor === 'C_CHAN')).toBe(false);
  });

  it('the same area id in two different rooms is not the same place', () => {
    const room = (sceneId: string, roomId: string, place: string, from: string | null) =>
      build(planScene(sceneId, { layout: { ...WALLS, roomId, place }, shots: [planShot(`${sceneId}_SH01`, { actors: [planActor('C_ANA', 'z_door')], doors: { obj_door: 'open' } })], start: { from } }), WALLS_ENTRY());
    expect(sceneTransitions(room('S01', 'room_a', 'L_A', null), room('S02', 'room_b', 'L_B', 'S01'))).toEqual([{ actor: 'C_ANA', from: 'z_door', to: 'z_door' }]);
    expect(sceneTransitions(room('S01', 'room_a', 'L_A', null), room('S02', 'room_a', 'L_A', 'S01'))).toEqual([]);
  });

  it('in one place with no room, only what the plan lists as a change of area is a move', () => {
    const areas = (sceneId: string, zone: string, changes: Array<{ entity: string; attribute: string; from: unknown; to: unknown }> = []) =>
      build(planScene(sceneId, { layout: { ...AREAS, zones: [...AREAS.zones, { id: 'z_by_hall', label: 'by the hall', boundary: false, anchors: [], outside: false }] }, shots: [planShot(`${sceneId}_SH01`, { actors: [planActor('C_ANA', zone)] })], start: { from: sceneId === 'S02' ? 'S01' : null, changes } }));
    // Staging worded the same area anew: the plan sees no change.
    expect(sceneTransitions(areas('S01', 'z_hall'), areas('S02', 'z_by_hall'))).toEqual([]);
    expect(sceneTransitions(areas('S01', 'z_hall'), areas('S02', 'z_room', [{ entity: 'C_ANA', attribute: 'zone', from: 'z_hall', to: 'z_room' }]))).toEqual([{ actor: 'C_ANA', from: 'z_hall', to: 'z_room' }]);
  });
});

function gateLayout() {
  return structuredClone(ROOMS().plan.scenes.find((s) => s.sceneId === 'S03_GATE')!.layout!);
}
