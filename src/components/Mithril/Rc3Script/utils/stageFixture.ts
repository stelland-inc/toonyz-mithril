/**
 * Test data for the StageBoard.
 * - `ROOMS`: a plan the server's own blocking code made (see the file's `_`), with the staged scenes it was made from.
 * - the builders: a small invented scene graph, and plan scenes in the server's shape, for cases the first does not hold.
 */
import type { Rc3BlockingActor, Rc3BlockingChange, Rc3BlockingEnd, Rc3BlockingFinding, Rc3BlockingLayout, Rc3BlockingPlan, Rc3BlockingScene, Rc3BlockingShot } from '@/lib/rc3/rc3Blocking';
import rooms from '@/lib/rc3/__fixtures__/stageRooms.json';
import type { Rc3SceneGraphEntry } from '../../services/firestore/types';

type Loose = Record<string, unknown>;

/** A fresh copy of the server-made plan and its direction, safe to change in a test. */
export const ROOMS = () =>
  structuredClone(rooms) as unknown as {
    codes: string[];
    plan: Rc3BlockingPlan;
    sceneGraphs: Record<string, Rc3SceneGraphEntry>;
    script: { scenes: Array<{ scene_id: string; location_ref: string }> };
  };

export function character(id: string, extra: Loose = {}): Loose {
  return { entity_id: id, name: id, present: true, zone: 'z_room', posture: 'standing', facing: '', holding: [], outfit: '', condition: '', ...extra };
}

export function stagedShot(id: string, extra: Loose = {}): Loose {
  return {
    shot_id: id,
    camera: { size: 'MS', angle: 'eye', move: 'static', toward: 'C_ANA' },
    in_frame: [{ entity_id: 'C_ANA', screen: 'left', depth: 'mid' }],
    events: [],
    transition_in: { kind: 'cut_in', reason: 'r' },
    ...extra,
  };
}

export const event = (verb: string, extra: Loose = {}): Loose => ({ verb, actor: 'C_ANA', target: null, to: null, outfit: null, source_refs: [], ...extra });

export function sceneEntry(options: { characters?: Loose[]; props?: Loose[]; shots?: Loose[]; zones?: Loose[]; openings?: Loose[]; doors?: Loose[]; stamped?: boolean; extra?: Loose } = {}): Rc3SceneGraphEntry {
  return {
    graph: {
      status: 'ready',
      issues: [],
      ...(options.stamped ? { stamp: { stateModel: 'v2', reader: { release: 'none' } } } : {}),
      scene: {
        scene_id: 'S01_DOOR',
        look: { time_of_day: 'evening', light: 'warm lamp' },
        geography: {
          zones: options.zones ?? [
            { zone_id: 'z_room', description: 'the room' },
            { zone_id: 'z_hall', description: 'the hall' },
          ],
          openings: options.openings ?? [{ opening_id: 'o_door', between: ['z_room', 'z_hall'], description: 'the front door' }],
        },
        entry: {
          characters: options.characters ?? [character('C_ANA', { facing: 'C_BO' }), character('C_BO', { zone: 'z_hall', facing: 'o_door' })],
          props: options.props ?? [{ prop_id: 'p_bag', description: 'a bag', holder: null, zone: 'z_room', condition: '' }],
          openings: options.doors ?? [{ opening_id: 'o_door', state: 'closed' }],
        },
        shots: options.shots ?? [stagedShot('S01_SH01')],
      },
    },
    violations: [],
    repaired: false,
    error: null,
    ...options.extra,
  } as unknown as Rc3SceneGraphEntry;
}

export const planActor = (id: string, zone: string | null, extra: Partial<Rc3BlockingActor> = {}): Rc3BlockingActor => ({
  id,
  present: true,
  zone,
  posture: 'standing',
  movement: 'stationary',
  facing: null,
  doing: null,
  holding: [],
  inFrame: id === 'C_ANA',
  arriving: false,
  screen: null,
  depth: null,
  behind: null,
  view: null,
  ...extra,
});

export const planEnd = (id: string, zone: string | null, extra: Partial<Rc3BlockingEnd> = {}): Rc3BlockingEnd => ({ id, present: zone !== null, zone, posture: 'standing', facing: null, holding: [], ...extra });

export const planChange = (kind: Rc3BlockingChange['kind'], actor: string | null, extra: Partial<Rc3BlockingChange> = {}): Rc3BlockingChange => ({
  kind,
  verb: kind,
  actor,
  target: null,
  from: null,
  to: null,
  applied: true,
  waiting: false,
  atCut: false,
  beats: [],
  ...extra,
});

export const planShot = (shotId: string, extra: Partial<Rc3BlockingShot> = {}): Rc3BlockingShot => ({
  shotId,
  camera: { size: 'MS', angle: 'eye', move: 'static', toward: 'C_ANA' },
  transition: 'cut_in',
  actors: [planActor('C_ANA', 'z_room', { facing: 'C_BO' }), planActor('C_BO', 'z_hall', { facing: 'o_door' })],
  relations: [],
  doors: { o_door: 'closed' },
  changes: [],
  end: [],
  ...extra,
});

/** Areas with no room: a room and a hall the front door joins. */
export const AREAS: Rc3BlockingLayout = {
  source: 'staging',
  roomId: null,
  layoutVersion: null,
  place: 'L_ROOM',
  zones: [
    { id: 'z_room', label: 'the room', boundary: false, anchors: [], outside: false },
    { id: 'z_hall', label: 'the hall', boundary: false, anchors: [], outside: false },
  ],
  openings: [{ id: 'o_door', label: 'the front door', between: ['z_room', 'z_hall'], state: 'closed' }],
  objects: [],
  gaps: ['NO_ROOM'],
};

/** A room with its walls: a window and a door on the north wall, a bed on the west, nothing known about the middle. */
export const WALLS: Rc3BlockingLayout = {
  source: 'room',
  roomId: 'room',
  layoutVersion: 3,
  place: 'L_ROOM',
  zones: [
    { id: 'z_window', label: 'Window', boundary: false, anchors: ['obj_window'], outside: false, wall: 'N' },
    { id: 'z_door', label: 'Door area', boundary: true, anchors: ['obj_door'], outside: false, wall: 'N' },
    { id: 'z_bed', label: 'Bed', boundary: false, anchors: ['obj_bed'], outside: false, wall: 'W' },
    { id: 'z_floor', label: 'Middle', boundary: false, anchors: [], outside: false, wall: null },
    { id: 'ext_z_door', label: 'outside the door (not modelled)', boundary: false, anchors: [], outside: true },
  ],
  openings: [{ id: 'obj_door', label: 'door', between: ['z_door', 'ext_z_door'], state: 'closed' }],
  objects: [
    { id: 'obj_window', label: 'window', wall: 'N', order: 1 },
    { id: 'obj_door', label: 'door', wall: 'N', order: 2 },
    { id: 'obj_lamp', label: 'lamp', wall: 'W', order: 1 },
    { id: 'obj_bed', label: 'bed', wall: 'W', order: 2 },
    { id: 'obj_desk', label: 'desk', wall: 'E', order: 1 },
    { id: 'obj_shelf', label: 'shelf', wall: 'E', order: 2 },
  ],
  gaps: [],
};

export function planScene(sceneId: string, options: { layout?: Rc3BlockingLayout; shots?: Rc3BlockingShot[]; start?: Partial<NonNullable<Rc3BlockingScene['start']>>; names?: Record<string, string> } = {}): Rc3BlockingScene {
  const shots = options.shots ?? [planShot('S01_SH01')];
  return {
    sceneId,
    status: 'ok',
    layout: structuredClone(options.layout ?? AREAS),
    names: options.names ?? {},
    start: {
      mode: null,
      from: null,
      changes: [],
      actors: (shots[0]?.actors ?? []).map(({ id, present, zone, posture, facing, holding }) => ({ id, present, zone, posture, facing, holding })),
      ...options.start,
    },
    shots,
  };
}

export const blockingPlan = (scenes: Rc3BlockingScene[], findings: Rc3BlockingFinding[] = [], extra: Partial<Rc3BlockingPlan> = {}): Rc3BlockingPlan => ({ version: 1, current: true, scenes, findings, counts: {}, ...extra });

/** The staged scene `WALLS` belongs to: Ana walks from the bed to the door, then Bo comes in beyond it. */
export const WALLS_ENTRY = (): Rc3SceneGraphEntry =>
  sceneEntry({
    zones: WALLS.zones.filter((z) => !z.outside).map((z) => ({ zone_id: z.id, description: z.label })),
    openings: [{ opening_id: 'obj_door', between: ['z_door', 'ext_z_door'], description: 'the door' }],
    doors: [{ opening_id: 'obj_door', state: 'closed' }],
    characters: [character('C_ANA', { zone: 'z_bed', facing: 'up' }), character('C_BO', { present: false, zone: null })],
    shots: [stagedShot('S01_SH01'), stagedShot('S01_SH02', { camera: { size: 'CU', angle: 'low', move: 'static', toward: 'obj_door' } })],
  });

export const WALLS_PLAN = (): Rc3BlockingScene =>
  planScene('S01_DOOR', {
    layout: WALLS,
    shots: [
      planShot('S01_SH01', {
        actors: [planActor('C_ANA', 'z_bed', { facing: 'up' })],
        doors: { obj_door: 'closed' },
        changes: [planChange('move', 'C_ANA', { from: 'z_bed', to: 'z_door' })],
        end: [planEnd('C_ANA', 'z_door', { facing: 'up' })],
      }),
      planShot('S01_SH02', {
        camera: { size: 'CU', angle: 'low', move: 'static', toward: 'obj_door' },
        actors: [planActor('C_ANA', 'z_door', { facing: 'up' })],
        doors: { obj_door: 'open' },
        changes: [planChange('enter', 'C_BO', { to: 'ext_z_door' })],
        end: [planEnd('C_BO', 'ext_z_door')],
      }),
    ],
    start: { actors: [{ id: 'C_ANA', present: true, zone: 'z_bed', posture: 'standing', facing: 'up', holding: [] }, { id: 'C_BO', present: false, zone: null, posture: 'standing', facing: null, holding: [] }] },
  });
