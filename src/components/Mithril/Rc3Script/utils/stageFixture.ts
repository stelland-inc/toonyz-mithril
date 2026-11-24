/** Test data for the staging views: a small invented scene in a two-area place, shaped like a stored scene graph. */
import type { Rc3SceneGraphEntry } from '../../services/firestore/types';
import type { RoomLayout } from './stageMap';

type Loose = Record<string, unknown>;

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

/** An approved layout: a window and a door on the north wall, a bed on the west, nothing known about the middle. */
export const LAYOUT: RoomLayout = {
  version: 3,
  zones: [
    { id: 'z_window', label: 'Window', wall: 'N', anchors: ['obj_window'] },
    { id: 'z_door', label: 'Door area', wall: 'N', anchors: ['obj_door'] },
    { id: 'z_bed', label: 'Bed', wall: 'W', anchors: ['obj_bed'] },
    { id: 'z_floor', label: 'Middle', wall: null, anchors: [] },
  ],
  objects: [
    { id: 'obj_window', label: 'window', wall: 'N', order: 1 },
    { id: 'obj_door', label: 'door', wall: 'N', order: 2 },
    { id: 'obj_lamp', label: 'lamp', wall: 'W', order: 1 },
    { id: 'obj_bed', label: 'bed', wall: 'W', order: 2 },
    { id: 'obj_desk', label: 'desk', wall: 'E', order: 1 },
    { id: 'obj_shelf', label: 'shelf', wall: 'E', order: 2 },
  ],
};

export const ROOM_ENTRY = (): Rc3SceneGraphEntry =>
  sceneEntry({
    zones: LAYOUT.zones.map((z) => ({ zone_id: z.id, description: z.label })),
    openings: [{ opening_id: 'obj_door', between: ['z_door', 'ext_z_door'], description: 'the door' }],
    doors: [{ opening_id: 'obj_door', state: 'closed' }],
    characters: [character('C_ANA', { zone: 'z_bed', facing: 'up' }), character('C_BO', { present: false, zone: null })],
    shots: [
      stagedShot('S01_SH01', { events: [event('move', { to: 'z_door' })] }),
      stagedShot('S01_SH02', { events: [event('enter', { actor: 'C_BO', to: 'ext_z_door' })], camera: { size: 'CU', angle: 'low', move: 'static', toward: 'obj_door' } }),
    ],
  });
