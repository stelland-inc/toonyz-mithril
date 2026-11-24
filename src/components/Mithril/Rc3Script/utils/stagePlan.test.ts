import { describe, expect, it } from 'vitest';
import sample from '@/lib/rc3/__fixtures__/blockingPlan.json';
import type { Rc3BlockingPlan, Rc3BlockingScene } from '@/lib/rc3/rc3Blocking';
import type { Rc3Direction } from '../../services/firestore/types';
import { actorDiff, sceneEnd, sceneOrder, shotGaps, stagedScene, verifiedScene } from './stagePlan';
import { ROOMS, WALLS_ENTRY, WALLS_PLAN, character, event, planActor, planChange, planEnd, planScene, planShot, sceneEntry, stagedShot } from './stageFixture';

const scene = (plan: Rc3BlockingScene, entry = sceneEntry()) => verifiedScene(plan, stagedScene(plan.sceneId, entry)!)!;
const real = (sceneId: string) => {
  const { plan, sceneGraphs } = ROOMS();
  return scene(plan.scenes.find((s) => s.sceneId === sceneId)!, sceneGraphs[sceneId]);
};
const shotOf = (s: ReturnType<typeof real>, id: string) => s.shots.find((x) => x.shotId === id)!;

describe('stagePlan: what the staging proposes', () => {
  it('is null for a scene that was never staged', () => {
    expect(stagedScene('S', undefined)).toBeNull();
    expect(stagedScene('S', { graph: null, violations: [], repaired: false, error: 'x' })).toBeNull();
  });

  it('holds the camera, the picture, the feelings and the cut, and not one position', () => {
    const staged = stagedScene('S01_DOOR', sceneEntry({ shots: [stagedShot('S01_SH01', { events: [event('move', { to: 'z_hall' })] })] }))!;
    expect(staged.shots[0]).toEqual({
      shotId: 'S01_SH01',
      camera: { size: 'MS', angle: 'eye', move: 'static', toward: 'C_ANA' },
      transition: { kind: 'cut_in', reason: 'r' },
      frame: [{ id: 'C_ANA', screen: 'left', depth: 'mid' }],
      performances: [],
    });
    expect(staged.cast).toEqual(['C_ANA', 'C_BO']);
    const keys = new Set<string>();
    JSON.stringify(staged, (key, value) => (keys.add(key), value));
    for (const physical of ['zone', 'posture', 'facing', 'holding', 'holder', 'present', 'events', 'state', 'doors']) expect(keys.has(physical)).toBe(false);
  });
});

describe('stagePlan: the verified state', () => {
  it('has nothing without a verified plan, whatever the staging wrote', () => {
    const staged = stagedScene('S01_DOOR', sceneEntry({ shots: [stagedShot('S01_SH01', { events: [event('move', { to: 'z_hall' })] })] }))!;
    expect(verifiedScene(null, staged)).toBeNull();
    expect(verifiedScene(undefined, staged)).toBeNull();
    expect(verifiedScene({ ...planScene('S01_DOOR'), status: 'state_unavailable' }, staged)).toBeNull();
    expect(verifiedScene({ ...planScene('S01_DOOR'), status: 'failed', layout: undefined }, staged)).toBeNull();
    expect(verifiedScene({ sceneId: 'S01_DOOR', status: 'ok', shots: [] }, staged)).toBeNull();
  });

  it('takes every position from the plan, not from the staged scene', () => {
    // The staging says Ana is in the hall and sits; the plan says the room and standing.
    const entry = sceneEntry({ characters: [character('C_ANA', { zone: 'z_hall', posture: 'sitting', holding: ['p_bag'] }), character('C_BO', { zone: 'z_room' })] });
    const s = scene(planScene('S01_DOOR'), entry);
    expect(s.shots[0].start.actors.C_ANA).toMatchObject({ present: true, zone: 'z_room', posture: 'standing', facing: 'C_BO', holding: [] });
    expect(s.entry.actors.C_BO.zone).toBe('z_hall');
    expect(s.entry.doors).toEqual({ o_door: 'closed' });
  });

  it('ends a shot as the plan does: those it lists, over the start', () => {
    const s = real('S01_LIVING');
    const two = shotOf(s, 'S01_SH02');
    expect([two.start.actors.C_ARIN.zone, two.end.actors.C_ARIN.zone]).toEqual(['z_sofa', 'z_entry']);
    expect(two.end.actors.C_ARIN.holding).toEqual(['I_CUP']);
    expect(two.end.actors.C_BORA).toMatchObject({ present: true, zone: 'ext_z_entry', posture: 'standing' });
    // The plan does not say how someone moves or what they are doing at a shot's end.
    expect(two.end.actors.C_BORA.movement).toBeUndefined();
    expect(two.end.actors.C_BORA.doing).toBeUndefined();
    expect(two.end.actors.C_CHAN.present).toBe(false);
  });

  it('moves nobody for an event the engine refused or holds', () => {
    const s = real('S01_LIVING');
    const five = shotOf(s, 'S01_SH05');
    expect(five.changes).toEqual([expect.objectContaining({ kind: 'exit', actor: 'C_BORA', applied: false, waiting: true, from: 'z_entry' })]);
    expect(five.end.actors.C_BORA).toMatchObject({ present: true, zone: 'z_entry' });
    expect(shotOf(s, 'S01_SH06').start.actors.C_BORA).toMatchObject({ present: true, zone: 'z_entry' });
    // The raw graph of the same scene does say she leaves: it is never read for that.
    expect(JSON.stringify(ROOMS().sceneGraphs.S01_LIVING)).toContain('"verb":"exit"');
  });

  it('reads a door at the end of a shot from the next one, and does not guess the last', () => {
    const s = real('S01_LIVING');
    expect(shotOf(s, 'S01_SH02').start.doors).toEqual({ obj_front_door: 'closed' });
    expect(shotOf(s, 'S01_SH02').end.doors).toEqual({ obj_front_door: 'open' });
    expect(shotOf(s, 'S01_SH06').end.doors).toEqual({ obj_front_door: 'open' }); // closing it was refused
    const last = shotOf(real('S03_GATE'), 'S03_SH02');
    expect(last.start.doors).toEqual({ o_gate: 'closed' });
    expect(last.end.doors).toEqual({ o_gate: null });
  });

  it('someone the plan does not list in a shot is not there', () => {
    const s = scene(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', 'z_room')], end: [planEnd('C_BO', 'z_hall')] })], start: { actors: [{ id: 'C_BO', present: false, zone: null, posture: null, facing: null, holding: [] }] } }));
    expect(s.cast).toEqual(['C_ANA', 'C_BO']);
    expect(s.shots[0].start.actors.C_BO.present).toBe(false);
    expect(s.shots[0].end.actors.C_BO).toMatchObject({ present: true, zone: 'z_hall' });
  });

  it('spreads a repositioning at the cut over the people it moves', () => {
    const reblock = planChange('reblock', null, { verb: 'reblock', atCut: true, moves: [{ id: 'C_ANA', from: 'z_room', to: 'z_hall', posture: 'sitting', facing: null }, { id: 'C_BO', from: 'z_hall', to: 'z_hall', posture: null, facing: 'C_ANA' }] });
    const s = scene(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { changes: [reblock] })] }));
    expect(s.shots[0].changes.map((c) => [c.kind, c.actor, c.from, c.to, c.atCut])).toEqual([['reblock', 'C_ANA', 'z_room', 'z_hall', true], ['reblock', 'C_BO', 'z_hall', 'z_hall', true]]);
  });

  it('keeps what the plan does not know as unknown, and survives a thin plan', () => {
    const thin = { sceneId: 'S01_DOOR', status: 'ok', layout: { source: 'staging', zones: null }, shots: [{ shotId: 'S01_SH01' }] } as unknown as Rc3BlockingScene;
    const s = scene(thin);
    expect(s).toMatchObject({ source: 'areas', roomId: null, layoutVersion: null, zones: [], openings: [], gaps: [] });
    expect(s.shots[0].start).toEqual({ actors: {}, doors: {} });
    const lost = scene(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', null, { posture: null })], doors: { o_door: null } })] }));
    expect(lost.shots[0].start.actors.C_ANA).toMatchObject({ zone: null, posture: null, facing: null, movement: null });
    expect(lost.shots[0].start.doors).toEqual({ o_door: null });
  });

  it('tells what is in hand from what is worn or put away', () => {
    const things = (id: string, carry: string) => ({ id, label: id, carry });
    const s = scene(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', 'z_room', { holding: [things('p_bag', 'hand'), things('p_coat', 'worn'), things('p_key', 'pocket')] })], end: [planEnd('C_ANA', 'z_room', { holding: [things('p_coat', 'hand')] })] })] }));
    expect(s.shots[0].start.actors.C_ANA).toMatchObject({ holding: ['p_bag'], worn: ['p_coat'], pocket: ['p_key'] });
    expect(s.shots[0].end.actors.C_ANA).toMatchObject({ holding: ['p_coat'], worn: [], pocket: [] });
    expect(actorDiff(s.shots[0].start.actors.C_ANA, { ...s.shots[0].start.actors.C_ANA, holding: ['p_bag', 'p_coat'], worn: [] })).toEqual(['holding']);
    expect(s.things).toEqual(expect.arrayContaining(['p_bag', 'p_coat', 'p_key']));
  });

  it('does not call a door closed at the end of a scene when an accepted event opened it, by its id, its name or neither', () => {
    const last = (target: string | null) => scene(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { changes: [planChange('door', 'C_ANA', { verb: 'open', target })] })] })).shots[0];
    expect(last('o_door').end.doors).toEqual({ o_door: null });
    expect(last('The front door').changes[0].target).toBe('o_door'); // the engine reads a door by its name too
    expect(last('The front door').end.doors).toEqual({ o_door: null });
    expect(last('some other door').end.doors).toEqual({ o_door: null });
    expect(last(null).end.doors).toEqual({ o_door: null });
    const refused = scene(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { changes: [planChange('door', 'C_ANA', { verb: 'open', target: 'o_door', applied: false })] })] })).shots[0];
    expect(refused.end.doors).toEqual({ o_door: 'closed' });
  });

  it('says partway only of a door that is not then closed', () => {
    const close = (after: string) => scene(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { changes: [planChange('door', 'C_ANA', { verb: 'close', target: 'o_door', to: 'ajar' })] }), planShot('S01_SH02', { doors: { o_door: after } })] })).shots[0].changes[0].to;
    expect(close('ajar')).toBe('ajar');
    expect(close('closed')).toBeNull();
  });

  it('reads an event with no verb as an unnamed one', () => {
    const s = scene(planScene('S01_DOOR', { shots: [planShot('S01_SH01', { changes: [planChange('other', 'C_ANA', { verb: null as never, applied: false })] })] }));
    expect(s.shots[0].changes[0].verb).toBe('');
  });

  it('lists what is not known about a shot', () => {
    expect(shotGaps(real('S01_LIVING'), shotOf(real('S01_LIVING'), 'S01_SH04'))).toEqual(['camera_position', 'things', 'connection']);
    expect(shotGaps(real('S03_GATE'), shotOf(real('S03_GATE'), 'S03_SH02'))).toEqual(['camera_position', 'doors']);
    const s = scene(WALLS_PLAN(), WALLS_ENTRY());
    expect(shotGaps(s, { ...s.shots[0], camera: { ...s.shots[0].camera, toward: null }, start: { ...s.shots[0].start, actors: { C_ANA: { ...s.shots[0].start.actors.C_ANA, facing: null, zone: null } } } })).toEqual(['camera_position', 'zone', 'facing', 'camera_toward', 'things']);
  });

  it('knows where a scene leaves everyone', () => {
    expect(sceneEnd(real('S01_LIVING')).actors.C_BORA.zone).toBe('z_counter');
    expect(sceneEnd(scene(planScene('S01_DOOR', { shots: [] }))).actors).toEqual({});
  });
});

describe('stagePlan: the server\'s other sample', () => {
  // `blockingPlan.json` is kept equal to what the server gives by its own test.
  const plan = sample.plan as unknown as Rc3BlockingPlan;

  it('reads every scene of it, with each start, end, move and door as the server has it', () => {
    expect(plan.scenes.map((s) => s.status)).toEqual(['ok', 'ok']);
    for (const planned of plan.scenes) {
      const s = scene(planned, sceneEntry({ characters: [], shots: planned.shots.map((shot) => stagedShot(shot.shotId)) }));
      expect(s.shots.map((shot) => shot.shotId)).toEqual(planned.shots.map((shot) => shot.shotId));
      planned.shots.forEach((shot, i) => {
        for (const a of shot.actors) {
          expect(s.shots[i].start.actors[a.id]).toMatchObject({ present: a.present, zone: a.zone, posture: a.posture, facing: a.facing });
          const things = s.shots[i].start.actors[a.id];
          expect([...things.holding, ...things.worn, ...things.pocket].sort()).toEqual(a.holding.map((h) => h.id).sort());
        }
        for (const e of shot.end) expect(s.shots[i].end.actors[e.id]).toMatchObject({ present: e.present, zone: e.zone, posture: e.posture, facing: e.facing });
        expect(s.shots[i].start.doors).toEqual(shot.doors);
        expect(s.shots[i].changes.filter((c) => c.kind !== 'reblock').map((c) => [c.verb, c.actor, c.from, c.to, c.applied, c.waiting])).toEqual(
          shot.changes.filter((c) => c.kind !== 'reblock').map((c) => [c.verb, c.actor, c.from, c.to, c.applied, c.waiting])
        );
        // Where a shot ends is where the next one starts, unless the cut between them repositions someone.
        const next = planned.shots[i + 1];
        if (next && !next.changes.some((c) => c.atCut)) for (const a of next.actors) expect(s.shots[i].end.actors[a.id]?.zone ?? null).toBe(a.zone);
      });
    }
  });
});

describe('stagePlan: continuity', () => {
  const direction = { sceneGraphs: { S03_C: {}, S01_A: {}, S02_B: {} }, direction: { shots: [] } } as unknown as Rc3Direction;

  it('orders scenes as the script does, whatever order they are stored in', () => {
    expect(sceneOrder(direction, { scenes: [{ scene_id: 'S01_A' }, { scene_id: 'S02_B' }, { scene_id: 'S03_C' }] })).toEqual(['S01_A', 'S02_B', 'S03_C']);
    expect(sceneOrder(direction, null)).toEqual(['S01_A', 'S02_B', 'S03_C']);
  });

  it('names what differs for a person, and nothing while they are away', () => {
    const at = (zone: string | null, extra = {}) => ({ id: 'C_ANA', present: zone !== null, zone, posture: 'standing', movement: null, facing: null, doing: null, holding: [], worn: [], pocket: [], ...extra });
    expect(actorDiff(at('z_room'), at('z_hall', { posture: 'sitting', holding: ['p_bag'] }))).toEqual(['zone', 'posture', 'holding']);
    expect(actorDiff(at('z_room'), at(null))).toEqual(['presence']);
    expect(actorDiff(undefined, at('z_room'))).toEqual([]);
    // An unknown movement is not a change of it.
    expect(actorDiff(at('z_room', { movement: 'walking' }), at('z_room', { movement: undefined }))).toEqual([]);
    expect(actorDiff(at('z_room', { movement: 'walking' }), at('z_room'))).toEqual(['posture']);
  });
});
