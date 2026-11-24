import { describe, expect, it } from 'vitest';
import type { Rc3Direction } from '../../services/firestore/types';
import { actorDiff, framedButAbsent, sceneOrder, sceneStartChanges, screenFlips, shotGaps, stageScene } from './stagePlan';
import { character, event, sceneEntry, stagedShot } from './stageFixture';

const run = (events: Array<Record<string, unknown>>, options: Parameters<typeof sceneEntry>[0] = {}) =>
  stageScene('S01_DOOR', sceneEntry({ shots: [stagedShot('S01_SH01', { events })], ...options }))!.shots[0];

describe('stagePlan: positions are what the events make of the start', () => {
  it('is null for a scene that was never staged', () => {
    expect(stageScene('S', undefined)).toBeNull();
    expect(stageScene('S', { graph: null, violations: [], repaired: false, error: 'x' })).toBeNull();
  });

  it('moves, enters, leaves and crosses between areas, and ignores an area the scene does not have', () => {
    const moved = run([event('move', { to: 'z_hall' })]);
    expect([moved.start.actors.C_ANA.zone, moved.end.actors.C_ANA.zone]).toEqual(['z_room', 'z_hall']);
    expect(moved.changes[0]).toMatchObject({ kind: 'move', from: 'z_room', to: 'z_hall', applied: true });
    expect(run([event('move', { to: 'z_moon' })]).end.actors.C_ANA.zone).toBe('z_room');
    expect(run([event('cross', { target: 'o_door' })]).end.actors.C_ANA.zone).toBe('z_hall');
    const left = run([event('exit')]);
    expect(left.end.actors.C_ANA).toMatchObject({ present: false, zone: null });
    const back = run([event('exit'), event('enter', { to: 'z_hall' })]);
    expect(back.end.actors.C_ANA).toMatchObject({ present: true, zone: 'z_hall' });
  });

  it('turns, changes posture, and only falls when the words say a fall', () => {
    expect(run([event('turn', { target: 'C_BO' })]).end.actors.C_ANA.facing).toBe('C_BO');
    expect(run([event('sit')]).end.actors.C_ANA.posture).toBe('sitting');
    expect(run([event('fall')]).end.actors.C_ANA.posture).toBe('fallen');
    expect(run([event('fall', { detail: 'bumps into his chest' })]).end.actors.C_ANA.posture).toBe('standing');
  });

  it('follows things from hand to hand and into other things', () => {
    expect(run([event('pick_up', { target: 'p_bag' })]).end.actors.C_ANA.holding).toEqual(['p_bag']);
    const given = run([event('pick_up', { target: 'p_bag' }), event('hand_over', { target: 'p_bag', to: 'C_BO' })]);
    expect(given.end.props.p_bag.holder).toBe('C_BO');
    expect(given.end.actors.C_ANA.holding).toEqual([]);
    const props = [
      { prop_id: 'p_bag', description: 'a bag', holder: 'C_ANA', zone: null, condition: '' },
      { prop_id: 'p_phone', description: 'a phone', holder: 'C_ANA', zone: null, condition: '' },
    ];
    const packed = run([event('put_down', { target: 'p_phone', to: 'p_bag' })], { props });
    expect(packed.end.props.p_phone).toMatchObject({ holder: null, inside: 'p_bag', zone: null });
  });

  it('opens, half closes and blocks doors; a blocked door does not close', () => {
    expect(run([event('open', { target: 'o_door' })]).end.doors.o_door.state).toBe('open');
    const stamped = { stamped: true };
    expect(run([event('open', { target: 'o_door' }), event('close', { target: 'o_door', to: 'ajar' })], stamped).end.doors.o_door.state).toBe('ajar');
    const blocked = run([event('open', { target: 'o_door' }), event('block', { target: 'o_door' }), event('close', { target: 'o_door', to: 'closed' })], stamped);
    expect(blocked.end.doors.o_door).toMatchObject({ state: 'open', blockedBy: 'C_ANA' });
    expect(blocked.end.actors.C_ANA.doing).toEqual({ kind: 'blocking', with: 'o_door' });
  });

  it('a v4 repositioning happens at the cut, before the first frame, and walking stops at a cut', () => {
    const scene = stageScene(
      'S01_DOOR',
      sceneEntry({
        stamped: true,
        characters: [character('C_ANA', { movement: 'walking' })],
        shots: [stagedShot('S01_SH01'), stagedShot('S01_SH02', { events: [event('reblock', { actor: null, characters: [{ entity_id: 'C_ANA', zone: 'z_hall', posture: 'sitting' }] })] })],
      })
    )!;
    expect(scene.shots[0].start.actors.C_ANA.movement).toBe('walking');
    expect(scene.shots[1].start.actors.C_ANA).toMatchObject({ zone: 'z_hall', posture: 'sitting', movement: null });
    expect(scene.shots[1].changes[0]).toMatchObject({ kind: 'reposition', atCut: true, from: 'z_room', to: 'z_hall' });
  });

  it('an event the engine holds changes nothing and says so', () => {
    const item = { id: '1', scene: 'S01_DOOR', kind: 'event', rules: ['R'], shot: 'S01_SH01', eventIndex: 0, verb: 'move', answers: [], open: true };
    const held = run([event('move', { to: 'z_hall' })], { stamped: true, extra: { stateValidation: { status: 'review', reviewItems: [item] } } });
    expect(held.end.actors.C_ANA.zone).toBe('z_room');
    expect(held.changes[0].applied).toBe(false);
    const answered = run([event('move', { to: 'z_hall' })], { stamped: true, extra: { stateValidation: { status: 'accepted', reviewItems: [{ ...item, open: false, answer: { answer: 'accept_staged' } }] } } });
    expect(answered.end.actors.C_ANA.zone).toBe('z_hall');
  });

  it('keeps what carried over while a change of the start waits for an answer', () => {
    const item = (open: boolean, answer?: string) => ({ id: '1', scene: 'S', kind: 'departure', entity: 'C_ANA', attribute: 'zone', inherited: 'z_hall', staged: 'z_room', rules: [], answers: [], open, ...(answer ? { answer: { answer } } : {}) });
    const start = (i: unknown) => stageScene('S', sceneEntry({ stamped: true, extra: { stateValidation: { status: 'review', reviewItems: [i] } } }))!.entry.actors.C_ANA.zone;
    expect(start(item(true))).toBe('z_hall');
    expect(start(item(false, 'keep_inherited'))).toBe('z_hall');
    expect(start(item(false, 'accept_staged'))).toBe('z_room');
  });

  it('leaves what staging did not state as missing', () => {
    const scene = stageScene('S', sceneEntry({ characters: [character('C_ANA', { zone: null })], doors: [] }))!;
    expect(scene.entry.actors.C_ANA).toMatchObject({ zone: null, facing: null, doing: null, movement: null });
    expect(scene.entry.doors.o_door.state).toBeNull();
    expect(shotGaps(scene.shots[0], false)).toEqual(['camera_position', 'zone', 'facing', 'floor_plan']);
    expect(shotGaps(stageScene('S', sceneEntry())!.shots[0], true)).toEqual(['camera_position']); // always missing
  });
});

describe('stagePlan: continuity', () => {
  const direction = { sceneGraphs: { S03_C: {}, S01_A: {}, S02_B: {} }, direction: { shots: [] } } as unknown as Rc3Direction;

  it('orders scenes as the script does, whatever order they are stored in', () => {
    expect(sceneOrder(direction, { scenes: [{ scene_id: 'S01_A' }, { scene_id: 'S02_B' }, { scene_id: 'S03_C' }] })).toEqual(['S01_A', 'S02_B', 'S03_C']);
    expect(sceneOrder(direction, null)).toEqual(['S01_A', 'S02_B', 'S03_C']);
  });

  it('names what differs for a person, and nothing while they are away', () => {
    const scene = stageScene('S', sceneEntry({ shots: [stagedShot('A', { events: [event('move', { to: 'z_hall' }), event('sit'), event('pick_up', { target: 'p_bag' })] }), stagedShot('B', { events: [event('exit')] }), stagedShot('C')] }))!;
    expect(actorDiff(scene.shots[0].start.actors.C_ANA, scene.shots[1].start.actors.C_ANA)).toEqual(['zone', 'posture', 'holding']);
    expect(actorDiff(scene.shots[1].start.actors.C_ANA, scene.shots[2].start.actors.C_ANA)).toEqual(['presence']);
    expect(actorDiff(undefined, scene.shots[0].start.actors.C_ANA)).toEqual([]);
  });

  it('notices a side flip only when nothing staged explains it', () => {
    const on = (side: string, extra = {}) => stagedShot('X', { in_frame: [{ entity_id: 'C_ANA', screen: side, depth: 'mid' }], ...extra });
    const flips = (first: Record<string, unknown>, second: Record<string, unknown>) => {
      const scene = stageScene('S', sceneEntry({ shots: [first, second] }))!;
      return screenFlips(scene.shots[0], scene.shots[1]);
    };
    expect(flips(on('left'), on('right'))).toEqual(['C_ANA']);
    expect(flips(on('left'), on('center'))).toEqual([]);
    expect(flips(on('left', { events: [event('move', { to: 'z_hall' })] }), on('right'))).toEqual([]);
    expect(flips(on('left'), on('right', { transition_in: { kind: 'time_skip', reason: '' } }))).toEqual([]);
    expect(flips(on('left'), on('right', { camera: { size: 'MS', angle: 'eye', move: 'pan', toward: 'x' } }))).toEqual([]);
  });

  it('notices someone framed while away, unless they come in during the shot', () => {
    const away = [character('C_ANA', { present: false, zone: null })];
    expect(framedButAbsent(run([], { characters: away }))).toEqual(['C_ANA']);
    expect(framedButAbsent(run([event('enter', { to: 'z_room' })], { characters: away }))).toEqual([]);
  });

  it('compares a scene with the one before only where they share an area', () => {
    const before = stageScene('S1', sceneEntry({ shots: [stagedShot('A', { events: [event('move', { to: 'z_hall' })] })] }))!;
    const after = stageScene('S2', sceneEntry())!;
    expect(sceneStartChanges(before, after).map((c) => [c.actor, c.fields])).toEqual([['C_ANA', ['zone']]]);
    const elsewhere = stageScene('S3', sceneEntry({ zones: [{ zone_id: 'z_beach', description: 'a beach' }], openings: [] }))!;
    expect(sceneStartChanges(before, elsewhere)).toEqual([]);
    expect(sceneStartChanges(null, after)).toEqual([]);
  });
});
