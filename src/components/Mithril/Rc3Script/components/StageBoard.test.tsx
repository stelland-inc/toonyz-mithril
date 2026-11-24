// @vitest-environment jsdom
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { Rc3BlockingPlan } from '@/lib/rc3/rc3Blocking';
import { resetRc3ConfigForTests } from '@/lib/rc3/useRc3Config';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';
import { invalidateProjectRooms } from '../hooks/useProjectRooms';
import { forgetStageRooms } from '../hooks/useStageRoom';
import { useStage, type Stage, type StageStatus } from '../hooks/useStage';
import { AREAS, ROOMS, WALLS, WALLS_ENTRY, WALLS_PLAN, blockingPlan, character, event, planActor, planChange, planEnd, planScene, planShot, sceneEntry, stagedShot } from '../utils/stageFixture';
import { shotLabel } from '../utils/shotLabels';
import { StageBoard, stageShotAlerts } from './StageBoard';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const say = (key: Parameters<typeof translate>[0], values: Record<string, string>) => interpolate(t(key), values);
const fetchMock = vi.fn();
const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body, text: async () => JSON.stringify(body) });

/** What the server answers: the plan, `null` for a failed read, or a promise to hold it back; `off` has no such read. */
let server: { blocking: boolean; plan: Rc3BlockingPlan | null | Promise<Rc3BlockingPlan>; rooms?: unknown; review?: unknown };

const REAL_LABELS = { C_ARIN: 'Arin', C_BORA: 'Bora', C_CHAN: 'Chan', I_CUP: 'Tea cup', L_LIVING: 'Living room', L_KITCHEN: 'Kitchen', L_GATE: 'Garden gate' };
const LABELS = { C_ANA: 'Ana', C_BO: 'Bo', L_ROOM: "Ana's room" };
const directionOf = (graphs: Record<string, unknown>, extra: Record<string, unknown> = {}) =>
  ({ id: 'd1', runId: 'r1', status: 'ready', directionDigest: 'dd', sceneGraphDigest: 'dd', sceneGraphs: graphs, direction: { shots: [] }, ...extra }) as unknown as Rc3Direction;
const runOf = (scenes: Array<{ scene_id: string; location_ref: string }>) => ({ id: 'r1', script: { scenes } }) as unknown as Rc3Run;
const BACKGROUNDS = [{ id: 'bg1', matchedLocationId: 'L_ROOM' }];

let seen: Stage | null = null;
let replace: (doc: Rc3Direction) => void = () => {};
let openTo: (id: string) => void = () => {};

function Board({ first, run, labels, shotId, opened }: { first: Rc3Direction; run: Rc3Run; labels: Record<string, string>; shotId: string | null; opened?: (id: string) => void }) {
  const [open, setOpen] = useState<string | null>(shotId);
  const [doc, setDoc] = useState(first);
  replace = setDoc;
  openTo = setOpen;
  const stage = useStage(doc, run, 'p1', BACKGROUNDS, labels);
  seen = stage;
  if (!stage) return <p>none</p>;
  return (
    <StageBoard
      stage={stage}
      openShotId={open}
      onOpenShot={(id) => {
        setOpen(id);
        opened?.(id);
      }}
    />
  );
}

interface Options {
  graphs: Record<string, unknown>;
  scenes?: Array<{ scene_id: string; location_ref: string }>;
  labels?: Record<string, string>;
  shotId?: string | null;
  opened?: (id: string) => void;
  extra?: Record<string, unknown>;
}
function show({ graphs, scenes = [{ scene_id: 'S01_DOOR', location_ref: 'L_ROOM' }, { scene_id: 'S02_HALL', location_ref: 'L_HALL' }], labels = LABELS, shotId = null, opened, extra }: Options) {
  return render(
    <LanguageProvider>
      <Board first={directionOf(graphs, extra)} run={runOf(scenes)} labels={labels} shotId={shotId} opened={opened} />
    </LanguageProvider>
  );
}
/** The board with the server-made plan, opened on a shot. */
async function showRooms(shotId: string, change: (rooms: ReturnType<typeof ROOMS>) => void = () => {}, opened?: (id: string) => void) {
  const rooms = ROOMS();
  change(rooms);
  server.plan = rooms.plan;
  show({ graphs: rooms.sceneGraphs, scenes: rooms.script.scenes, labels: REAL_LABELS, shotId, opened });
  await screen.findByTestId(`stage-map-${shotId}`);
}
const ready = (shotId: string) => screen.findByTestId(`stage-map-${shotId}`);
const map = (shotId: string) => screen.getByTestId(`stage-map-${shotId}`);
const drawing = (shotId: string, space: string) => screen.getByTestId(`stage-map-${shotId}-rooms`).querySelector(`[data-space="${space}"]`);
const actorsIn = (element: Element | null) => [...(element?.querySelectorAll('[data-actor]') ?? [])].map((el) => el.getAttribute('data-actor'));
const toEnd = (shotId: string) => fireEvent.click(within(screen.getByTestId(`stage-shot-${shotId}`)).getByText(t('rc3_stage_moment_end')));
const go = (shotId: string) => act(() => openTo(shotId));

beforeEach(() => {
  invalidateProjectRooms();
  forgetStageRooms();
  resetRc3ConfigForTests();
  seen = null;
  server = { blocking: true, plan: null };
  fetchMock.mockReset().mockImplementation(async (input: string) => {
    const url = String(input);
    if (url.startsWith('/api/rc3-config')) return json({ blocking: server.blocking });
    if (url.startsWith('/api/rc3-blocking')) {
      const plan = await server.plan;
      return plan ? json(plan) : json({ error: 'x' }, 500);
    }
    if (url.includes('/project-rooms')) return server.rooms ? json(server.rooms) : json({ code: 'not_found' }, 404);
    return server.review ? json(server.review) : json({ code: 'not_found' }, 404);
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

describe('StageBoard: rooms', () => {
  it('1. one room with two people: one drawing, both in it', async () => {
    await showRooms('S02_SH01');
    expect(screen.getByTestId('stage-map-S02_SH01-rooms').querySelectorAll('[data-space]')).toHaveLength(1);
    expect(map('S02_SH01').getAttribute('data-plan')).toBe('room');
    expect(actorsIn(map('S02_SH01')).sort()).toEqual(['C_ARIN', 'C_BORA']);
    expect(drawing('S02_SH01', 'main')?.textContent).toContain('Kitchen');
    expect(screen.queryByTestId('stage-spaces-S02_SH01')?.querySelector('[data-kind="elsewhere"]') ?? null).toBeNull();
    expect(map('S02_SH01').querySelector('[data-holding="C_ARIN"]')).toBeTruthy();
    expect(map('S02_SH01').querySelector('[data-holding="C_BORA"]')).toBeNull();
    expect(map('S02_SH01').querySelector('[data-facing="C_ARIN"]')).toBeTruthy();
  });

  it('2. two rooms in one shot: each person only in their own, with nothing joining them', async () => {
    await showRooms('S01_SH05');
    const main = drawing('S01_SH05', 'main');
    const other = drawing('S01_SH05', 'elsewhere:z_counter');
    expect(actorsIn(main)).toEqual(['C_BORA']);
    expect(actorsIn(other)).toEqual(['C_ARIN']);
    expect(other?.textContent).toContain(say('rc3_stage_room_elsewhere', { area: 'counter' }));
    expect(other?.textContent).toContain(t('rc3_stage_room_elsewhere_note'));
    expect(other?.querySelector('[data-door], [data-link]')).toBeNull();
    const list = within(screen.getByTestId('stage-spaces-S01_SH05'));
    expect(list.getByText('Living room').closest('li')?.textContent).toContain('Bora');
    expect(list.getByText(say('rc3_stage_room_elsewhere', { area: 'counter' })).closest('li')?.textContent).toContain('Arin');
    // Inside and outside the front door in one shot: one drawing, because the plan joins the two.
    go('S01_SH01');
    expect(screen.getByTestId('stage-map-S01_SH01-rooms').querySelectorAll('[data-space]')).toHaveLength(1);
    expect(map('S01_SH01').querySelector('[data-zone="ext_z_entry"]')).toBeTruthy();
    expect(actorsIn(map('S01_SH01')).sort()).toEqual(['C_ARIN', 'C_BORA']);
  });

  it('3. from the living room to the kitchen between two shots: the map follows, with where they were', async () => {
    // Scene 1 ends with Arin at the front door of the living room; scene 2 starts with her in the kitchen.
    const opened = vi.fn();
    await showRooms('S01_SH02', ({ plan, sceneGraphs }) => {
      const first = plan.scenes.find((s) => s.sceneId === 'S01_LIVING')!;
      first.shots = first.shots.slice(0, 2);
      const graph = sceneGraphs.S01_LIVING.graph!;
      graph.scene.shots = graph.scene.shots.slice(0, 2);
    }, opened);
    expect(drawing('S01_SH02', 'main')?.textContent).toContain('Living room');
    expect(actorsIn(map('S01_SH02'))).toContain('C_ARIN');
    fireEvent.click(within(screen.getByTestId('stage-next')).getByRole('button', { name: shotLabel(t, 'S02_SH01') }));
    expect(opened).toHaveBeenCalledWith('S02_SH01');
    expect(drawing('S02_SH01', 'main')?.textContent).toContain('Kitchen');
    expect(drawing('S02_SH01', 'main')?.textContent).not.toContain('Living room');
    expect(map('S02_SH01').querySelector('[data-zone="z_sofa"]')).toBeNull();
    expect(screen.getByTestId('stage-spaces-S02_SH01-since').textContent).toContain(
      say('rc3_stage_transition_scene', { who: 'Arin', from: say('rc3_stage_space_area', { space: 'Living room', area: 'by the front door' }), to: say('rc3_stage_space_area', { space: 'Kitchen', area: 'counter' }) })
    );
    // Nobody is drawn walking between the two rooms.
    expect(map('S02_SH01').querySelector('[data-move="C_ARIN"]')).toBeNull();
    expect(within(screen.getByTestId('stage-previous')).getByText(shotLabel(t, 'S01_SH02'))).toBeTruthy();
  });

  it('4. a second person follows in a later shot', async () => {
    await showRooms('S01_SH04');
    toEnd('S01_SH04');
    expect(actorsIn(drawing('S01_SH04', 'elsewhere:z_counter'))).toEqual(['C_ARIN']);
    expect(actorsIn(drawing('S01_SH04', 'main'))).toEqual(['C_BORA']);
    go('S01_SH06');
    expect(actorsIn(drawing('S01_SH06', 'main'))).toEqual(['C_BORA']);
    toEnd('S01_SH06');
    expect(actorsIn(drawing('S01_SH06', 'elsewhere:z_counter'))).toEqual(['C_ARIN', 'C_BORA']);
    expect(actorsIn(drawing('S01_SH06', 'main'))).toEqual([]);
  });

  it('5. a verified door carries the path, and only then', async () => {
    await showRooms('S01_SH03');
    const leg = map('S01_SH03').querySelector('[data-move="C_BORA"] [data-leg]');
    expect(leg?.getAttribute('data-through')).toBe('obj_front_door');
    expect(leg?.querySelector('polyline')?.getAttribute('points')?.split(' ')).toHaveLength(3); // by way of the door
    expect(map('S01_SH03').querySelector('[data-door="obj_front_door"]')?.getAttribute('data-state')).toBe('open');
    expect(screen.getByTestId('stage-spaces-S01_SH03-moves').querySelector('[data-known="true"]')?.textContent).toContain('Bora');
  });

  it('6. an unknown connection has no path: marks at both ends, and the words say so', async () => {
    await showRooms('S01_SH04');
    const main = drawing('S01_SH04', 'main')!;
    const other = drawing('S01_SH04', 'elsewhere:z_counter')!;
    expect(main.querySelectorAll('[data-move="C_ARIN"] [data-leg]')).toHaveLength(1); // to the archway, no further
    expect(main.querySelector('[data-move="C_ARIN"] [data-through]')).toBeNull();
    expect(main.querySelector('[data-note="depart"][data-note-actor="C_ARIN"]')).toBeTruthy();
    expect(other.querySelector('[data-note="arrive"][data-note-actor="C_ARIN"]')).toBeTruthy();
    expect(other.querySelector('polyline, line')).toBeNull();
    expect(screen.getByTestId('stage-spaces-S01_SH04-moves').querySelector('[data-known="false"]')?.textContent).toContain('Arin');
    expect(screen.getByTestId('stage-gaps-S01_SH04').textContent).toContain(t('rc3_stage_gap_connection'));
  });

  it('6b. areas with no opening between them: no line and no door', async () => {
    const areas = { ...AREAS, openings: [] };
    server.plan = blockingPlan([planScene('S01_DOOR', { layout: areas, shots: [planShot('S01_SH01', { doors: {}, changes: [planChange('move', 'C_ANA', { from: 'z_room', to: 'z_hall' })], end: [planEnd('C_ANA', 'z_hall')] })] })]);
    show({ graphs: { S01_DOOR: sceneEntry() } });
    await ready('S01_SH01');
    expect(map('S01_SH01').querySelectorAll('[data-link], [data-door], [data-leg]')).toHaveLength(0);
    expect(map('S01_SH01').querySelector('[data-landing="C_ANA"]')).toBeTruthy();
    expect(screen.getByTestId('stage-spaces-S01_SH01-moves').querySelector('[data-known="false"]')).toBeTruthy();
  });

  it('11. no room geometry: an area schematic that says what it is', async () => {
    await showRooms('S03_SH01');
    expect(map('S03_SH01').getAttribute('data-plan')).toBe('areas');
    expect(drawing('S03_SH01', 'main')?.textContent).toContain(t('rc3_stage_room_areas'));
    expect(screen.getByTestId('stage-map-note').textContent).toBe(t('rc3_stage_map_note_areas'));
    expect(map('S03_SH01').querySelectorAll('[data-link]')).toHaveLength(1);
    expect(actorsIn(map('S03_SH01'))).toEqual(['C_ARIN', 'C_BORA', 'C_CHAN']);
    expect(screen.getByTestId('stage-gaps-S03_SH01').textContent).toContain(t('rc3_stage_gap_no_room'));
    const list = within(screen.getByTestId('stage-spaces-S03_SH01'));
    for (const area of ['the path outside the gate', 'the lawn', 'a far hill']) expect(list.getByText(area)).toBeTruthy();
  });

  it('11b. a room whose walls are not known is areas too, and says why', async () => {
    const bare = { ...WALLS, zones: WALLS.zones.map((z) => ({ ...z, wall: null })), objects: [], gaps: ['NO_WALLS'] };
    const plan = WALLS_PLAN();
    plan.layout = bare;
    server.plan = blockingPlan([plan]);
    show({ graphs: { S01_DOOR: WALLS_ENTRY() } });
    await ready('S01_SH01');
    expect(map('S01_SH01').getAttribute('data-plan')).toBe('areas');
    expect(screen.getByTestId('stage-map-note').textContent).toBe(t('rc3_stage_map_note_no_walls'));
    expect(screen.getByTestId('stage-gaps-S01_SH01').textContent).toContain(t('rc3_stage_gap_no_walls'));
  });

  it('13. several rooms stay usable on a narrow screen: one drawing under another, areas in one column', async () => {
    const observers: Array<(entries: unknown[]) => void> = [];
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: (entries: unknown[]) => void) {
        observers.push(callback);
      }
      observe() {}
      disconnect() {}
    });
    try {
      await showRooms('S01_SH05');
      const rooms = screen.getByTestId('stage-map-S01_SH05-rooms');
      // One column: the other room's drawing comes under the first, never squeezed beside it.
      expect(rooms.className.split(' ').filter((c) => c.includes('grid-cols'))).toEqual([]);
      const narrowRoom = map('S01_SH05').getAttribute('viewBox');
      act(() => observers.forEach((notify) => notify([{ contentRect: { width: 320 } }])));
      expect(map('S01_SH05').getAttribute('viewBox')).not.toBe(narrowRoom);
      act(() => observers.forEach((notify) => notify([{ contentRect: { width: 900 } }])));
      go('S03_SH01');
      const wide = map('S03_SH01').getAttribute('viewBox');
      act(() => observers.forEach((notify) => notify([{ contentRect: { width: 320 } }])));
      expect(map('S03_SH01').getAttribute('viewBox')).not.toBe(wide);
      const boxes = [...map('S03_SH01').querySelectorAll('[data-zone]')].map((el) => el.querySelector('rect')!.getAttribute('x'));
      expect(new Set(boxes).size).toBe(1);
      expect(actorsIn(map('S03_SH01'))).toEqual(['C_ARIN', 'C_BORA', 'C_CHAN']);
      // The same in words, for a drawing too small to read.
      expect(screen.getByTestId('stage-spaces-S03_SH01').textContent).toContain('Chan');
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe('StageBoard: verified state', () => {
  it('7. someone stays where the engine left them when their move was refused', async () => {
    await showRooms('S01_SH05');
    const refused = screen.getByTestId('stage-changes-S01_SH05').querySelector('[data-applied="false"]');
    expect(refused?.textContent).toContain(t('rc3_stage_held'));
    expect(map('S01_SH05').querySelector('[data-move="C_BORA"]')).toBeNull();
    toEnd('S01_SH05');
    expect(actorsIn(drawing('S01_SH05', 'main'))).toEqual(['C_BORA']);
    expect(screen.getByTestId('stage-cast-C_BORA')).toBeTruthy();
    go('S01_SH06');
    expect(screen.getByTestId('stage-cast-C_BORA').textContent).toContain('by the front door');
    // Told apart from one that was turned down for good.
    const declined = within(screen.getByTestId('stage-changes-S01_SH06'));
    expect(declined.getByText(t('rc3_stage_held'))).toBeTruthy();
  });

  it('7b. what the staging wrote never moves anyone: the plan decides', async () => {
    // The raw graph moves Ana to the hall, sits her and gives her the bag. The plan has her in the room, standing.
    const raw = sceneEntry({ characters: [character('C_ANA', { zone: 'z_hall', posture: 'sitting', holding: ['p_bag'] }), character('C_BO')], shots: [stagedShot('S01_SH01', { events: [event('move', { to: 'z_hall' })] })] });
    server.plan = blockingPlan([planScene('S01_DOOR')]);
    show({ graphs: { S01_DOOR: raw } });
    await ready('S01_SH01');
    expect(map('S01_SH01').getAttribute('aria-label')).toContain('Ana: the room');
    expect(map('S01_SH01').querySelector('[data-move], [data-holding]')).toBeNull();
    expect(screen.getByTestId('stage-changes-S01_SH01').textContent).toBe(t('rc3_stage_no_changes'));
    expect(screen.getByTestId('stage-cast-C_ANA').textContent).not.toContain(t('rc3_stage_posture_sitting'));
  });

  it('8. the start and the end of a shot, and what differs between them', async () => {
    await showRooms('S01_SH02');
    expect(map('S01_SH02').getAttribute('aria-label')).toContain('Arin: sofa area');
    expect(map('S01_SH02').querySelector('[data-door="obj_front_door"]')?.getAttribute('data-state')).toBe('closed');
    expect(map('S01_SH02').querySelector('[data-move="C_ARIN"]')).toBeTruthy();
    expect(map('S01_SH02').querySelector('[data-landing="C_ARIN"]')).toBeTruthy();
    toEnd('S01_SH02');
    expect(screen.getByTestId('stage-spaces-S01_SH02-doors').textContent).toBe(`${t('rc3_stage_the_door')}: ${t('rc3_stage_door_open')}`);
    expect(map('S01_SH02').getAttribute('aria-label')).toContain('Arin: by the front door');
    expect(map('S01_SH02').getAttribute('aria-label')).toContain(say('rc3_stage_holds_short', { things: 'Tea cup' }));
    expect(map('S01_SH02').querySelector('[data-door="obj_front_door"]')?.getAttribute('data-state')).toBe('open');
    expect(map('S01_SH02').querySelector('[data-move], [data-landing]')).toBeNull();
    expect(screen.getByTestId('stage-cast-C_ARIN').dataset.changed).toBe('zone');
    // The end of the last shot is not guessed.
    go('S03_SH02');
    toEnd('S03_SH02');
    expect(map('S03_SH02').querySelector('[data-door="o_gate"]')?.getAttribute('data-state')).toBe('unknown');
    expect(map('S03_SH02').querySelector('[data-door="o_gate"]')?.textContent).toContain(t('rc3_stage_unknown'));
  });

  it('8b. selecting another shot changes the map to it', async () => {
    await showRooms('S01_SH01');
    for (const [shotId, place] of [['S01_SH02', 'sofa area'], ['S01_SH03', 'by the front door']] as const) {
      fireEvent.click(within(screen.getByTestId('stage-scrubber')).getByRole('button', { name: shotLabel(t, shotId) }));
      expect(map(shotId).getAttribute('aria-label')).toContain(`Arin: ${place}`);
      expect(screen.queryByTestId('stage-map-S01_SH01')).toBeNull();
    }
  });

  it('9. an answer to a state review takes the old map away until the new plan is read', async () => {
    const review = (open: boolean) => ({ status: open ? 'review' : 'accepted', reviewItems: [{ id: 'q', open, ...(open ? {} : { answer: { answerId: 'a', answer: 'accept_staged' } }) }] });
    server.plan = blockingPlan([planScene('S01_DOOR')]);
    show({ graphs: { S01_DOOR: sceneEntry({ extra: { stateValidation: review(true) } }) } });
    await ready('S01_SH01');
    expect(map('S01_SH01').getAttribute('aria-label')).toContain('Ana: the room');
    let release: (plan: Rc3BlockingPlan) => void = () => {};
    server.plan = new Promise((resolve) => (release = resolve));
    act(() => replace(directionOf({ S01_DOOR: sceneEntry({ extra: { stateValidation: review(false) } }) })));
    expect(screen.queryByTestId('stage-map-S01_SH01')).toBeNull();
    expect(screen.getAllByTestId('stage-plan-note')[0].dataset.status).toBe('loading');
    expect(screen.queryByTestId('stage-continuity')).toBeNull();
    await act(async () => release(blockingPlan([planScene('S01_DOOR', { shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', 'z_hall')] })] })])));
    await waitFor(() => expect(map('S01_SH01').getAttribute('aria-label')).toContain('Ana: the hall'));
  });

  it('9b. a plan from before the direction changed is marked, never shown as current', async () => {
    server.plan = blockingPlan([planScene('S01_DOOR')], [], { current: false });
    show({ graphs: { S01_DOOR: sceneEntry() } });
    await ready('S01_SH01');
    expect(screen.getByTestId('stage-stale').textContent).toBe(t('rc3_stage_plan_stale'));
    expect(screen.getByTestId('stage-shot-S01_SH01').dataset.stale).toBe('true');
    expect(seen?.stale).toBe(true);
    cleanup();
    server.plan = blockingPlan([planScene('S01_DOOR')]);
    show({ graphs: { S01_DOOR: sceneEntry() }, extra: { sceneGraphDigest: 'older' } });
    await ready('S01_SH01');
    expect(screen.getByTestId('stage-stale')).toBeTruthy();
    expect(screen.getByTestId('stage-shot-S01_SH01').dataset.stale).toBe('true');
    cleanup();
    show({ graphs: { S01_DOOR: sceneEntry() } });
    await ready('S01_SH01');
    expect(screen.queryByTestId('stage-stale')).toBeNull();
    expect(screen.getByTestId('stage-shot-S01_SH01').dataset.stale).toBeUndefined();
  });

  it('9c. an outdated plan says so once for the whole board, also where the open shot is not in it', async () => {
    server.plan = blockingPlan([planScene('S01_DOOR')], [], { current: false });
    show({ graphs: { S01_DOOR: sceneEntry({ shots: [stagedShot('S01_SH01'), stagedShot('S01_SH02')] }) }, shotId: 'S01_SH02' });
    await screen.findByTestId('stage-continuity');
    expect(screen.getByTestId('stage-shot-S01_SH02').dataset.verified).toBe('false');
    expect(screen.getAllByTestId('stage-stale')).toHaveLength(1);
    expect(screen.getByTestId('stage-previous').querySelector('.opacity-70')).toBeTruthy();
  });

  it('says what is not known instead of filling it in', async () => {
    server.plan = blockingPlan([planScene('S01_DOOR', { shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', null, { posture: null })], doors: { o_door: null }, camera: { size: 'MS', angle: 'eye', move: 'static', toward: null } })] })]);
    show({ graphs: { S01_DOOR: sceneEntry() } });
    await ready('S01_SH01');
    expect(screen.getByTestId('stage-unplaced').textContent).toContain('Ana');
    expect(map('S01_SH01').querySelector('[data-actor]')).toBeNull();
    expect(map('S01_SH01').querySelector('[data-door="o_door"]')?.getAttribute('data-state')).toBe('unknown');
    expect(screen.getByTestId('stage-shot-S01_SH01').textContent).toContain(t('rc3_stage_unknown')); // where the camera stands
    expect(screen.getByTestId('stage-cast-C_ANA').textContent).toContain(t('rc3_stage_unknown'));
    for (const key of ['rc3_stage_gap_camera', 'rc3_stage_gap_zone', 'rc3_stage_gap_facing', 'rc3_stage_gap_toward', 'rc3_stage_gap_no_room', 'rc3_stage_gap_doors'] as const)
      expect(screen.getByTestId('stage-gaps-S01_SH01').textContent).toContain(t(key));
  });
});

describe('StageBoard: without a plan there are no positions', () => {
  // A staged scene full of raw positions and moves: none of it may be drawn.
  const raw = () => ({ S01_DOOR: sceneEntry({ shots: [stagedShot('S01_SH01', { events: [event('move', { to: 'z_hall' })], performances: [{ entity_id: 'C_ANA', intent: 'INTENT', start_nuance: 'fear.panic', end_nuance: 'fear.panic', intensity: 3 }] }), stagedShot('S01_SH02')] }) });
  const noPositions = () => {
    expect(document.querySelector('[data-actor], [data-move], [data-zone], [data-door], [data-landing], [data-arrive]')).toBeNull();
    expect(screen.queryByTestId('stage-continuity')).toBeNull();
    expect(screen.queryByTestId('stage-cast-C_ANA')).toBeNull();
    expect(screen.queryByTestId('stage-changes-S01_SH01')).toBeNull();
    const text = screen.getByTestId('stage-board').textContent ?? '';
    for (const place of ['the room', 'the hall']) expect(text).not.toContain(place);
    expect(text).not.toContain(t('rc3_stage_posture_standing'));
  };
  const note = () => screen.getAllByTestId('stage-plan-note')[0];

  const cases: Array<[StageStatus, () => void, TranslationKey]> = [
    ['off', () => { server.blocking = false; }, 'rc3_stage_plan_off'],
    ['error', () => { server.plan = null; }, 'rc3_stage_plan_error'],
    ['loading', () => { server.plan = new Promise<Rc3BlockingPlan>(() => {}); }, 'rc3_stage_plan_loading'],
    ['missing', () => { server.plan = blockingPlan([]); }, 'rc3_stage_plan_missing'],
    ['unreadable', () => { server.plan = blockingPlan([{ sceneId: 'S01_DOOR', status: 'state_unavailable', shots: [] }]); }, 'rc3_stage_plan_unreadable'],
  ];
  it.each(cases)('10. %s: a plain sentence, no map, and no fallback', async (status, set, key) => {
    set();
    show({ graphs: raw() });
    await waitFor(() => expect(note().dataset.status).toBe(status));
    expect(note().textContent).toContain(t(key));
    noPositions();
    // What is not a position is still there, marked as the staging's proposal.
    const panel = screen.getByTestId('stage-shot-S01_SH01');
    expect(panel.dataset.verified).toBe('false');
    expect(within(panel).getAllByText(t('rc3_stage_proposed')).length).toBeGreaterThan(0);
    expect(screen.getByTestId('stage-frame-S01_SH01')).toBeTruthy();
    expect(screen.getByTestId('stage-performance-C_ANA').textContent).toContain('INTENT');
    expect(screen.queryByTestId('stage-previous')?.querySelector('[data-actor]') ?? null).toBeNull();
    if (status === 'off') expect(fetchMock.mock.calls.some(([url]) => String(url).startsWith('/api/rc3-blocking'))).toBe(false);
  });

  it('a shot the plan does not have has no map, while its neighbours do', async () => {
    server.plan = blockingPlan([planScene('S01_DOOR', { shots: [planShot('S01_SH01')] })]);
    show({ graphs: raw(), shotId: 'S01_SH02' });
    await screen.findByTestId('stage-continuity');
    expect(screen.getByTestId('stage-shot-S01_SH02').dataset.verified).toBe('false');
    expect(within(screen.getByTestId('stage-shot-S01_SH02')).getByTestId('stage-plan-note').dataset.status).toBe('missing');
    expect(screen.getByTestId('stage-previous').querySelector('[data-actor="C_ANA"]')).toBeTruthy();
  });

  it('reads the plan again on request after a failure', async () => {
    show({ graphs: raw() });
    await waitFor(() => expect(note().dataset.status).toBe('error'));
    server.plan = blockingPlan([planScene('S01_DOOR')]);
    fireEvent.click(within(note()).getByRole('button', { name: t('rc3_stage_plan_retry') }));
    await ready('S01_SH01');
    expect(screen.queryByTestId('stage-plan-note')).toBeTruthy(); // the second shot has no verified state
  });

  it('waits for the server\'s switches before it says the plan is not available here', async () => {
    let answer: (value: unknown) => void = () => {};
    const usual = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string) => (String(url).startsWith('/api/rc3-config') ? new Promise((resolve) => (answer = resolve)) : usual(url)));
    server.plan = blockingPlan([planScene('S01_DOOR')]);
    show({ graphs: { S01_DOOR: sceneEntry() } });
    await waitFor(() => expect(note().dataset.status).toBe('loading'));
    await act(async () => answer(json({ blocking: true })));
    await ready('S01_SH01');
  });

  it('is nothing for a direction that was never staged', () => {
    show({ graphs: {} });
    expect(screen.getByText('none')).toBeTruthy();
  });
});

describe('StageBoard: findings', () => {
  it('12. a finding is on its own shot, names its person, opens its shot, and stops nothing', async () => {
    const opened = vi.fn();
    await showRooms('S02_SH01', () => {}, opened);
    expect(screen.queryByTestId('stage-findings-S02_SH01')).toBeNull();
    const list = screen.getByTestId('stage-scene-findings');
    fireEvent.click(within(list).getByRole('button', { name: shotLabel(t, 'S02_SH02') }));
    expect(opened).toHaveBeenCalledWith('S02_SH02');
    const findings = screen.getByTestId('stage-findings-S02_SH02');
    expect(findings.querySelector('[data-finding-entity="C_BORA"]')?.textContent).toContain(say('rc3_stage_find_moves_while_seated', { who: 'Bora' }));
    expect(findings.textContent).toContain(t('rc3_stage_findings_advice'));
    expect(findings.textContent).not.toMatch(/[A-Z]+_[A-Z]+/);
    const bundle = seen!.scenes.find((s) => s.sceneId === 'S02_KITCHEN')!;
    expect([stageShotAlerts(bundle, 'S02_SH01'), stageShotAlerts(bundle, 'S02_SH02')]).toEqual([0, 1]);
    expect(stageShotAlerts(seen!.scenes[0], 'S01_SH01')).toBe(0);
    expect(screen.getByTestId('stage-scene-S02_KITCHEN').textContent).toContain('1');
    go('S03_SH01');
    expect(screen.getByTestId('stage-findings-S03_SH01').textContent).toContain('Bora');
    // A scene lists its own findings and nobody else's.
    expect(screen.getByTestId('stage-scene-findings').querySelectorAll('li')).toHaveLength(1);
    expect(screen.getByTestId('stage-scene-S01_LIVING').textContent).not.toMatch(/1$/);
    go('S01_SH01');
    expect(screen.queryByTestId('stage-scene-findings')).toBeNull();
  });

  it('12b. a finding on a shot that was never staged opens that shot, not another scene', async () => {
    const opened = vi.fn();
    const shots = [{ shot_id: 'S01_SH01', scene_id: 'S01_DOOR' }, { shot_id: 'S02_SH01', scene_id: 'S02_HALL' }, { shot_id: 'S02_SH02', scene_id: 'S02_HALL' }];
    server.plan = blockingPlan([planScene('S01_DOOR'), planScene('S02_HALL', { shots: [planShot('S02_SH01')] })], [{ code: 'SHOT_NOT_STAGED', group: 'position', sceneId: 'S02_HALL', shotId: 'S02_SH02', entity: null }]);
    show({ graphs: { S01_DOOR: sceneEntry(), S02_HALL: sceneEntry({ shots: [stagedShot('S02_SH01')] }) }, shotId: 'S02_SH01', opened, extra: { direction: { shots } } });
    await ready('S02_SH01');
    expect(screen.getByTestId('stage-scene-S02_HALL').textContent).toContain('1');
    fireEvent.click(within(screen.getByTestId('stage-scene-findings')).getByRole('button', { name: shotLabel(t, 'S02_SH02') }));
    expect(opened).toHaveBeenCalledWith('S02_SH02');
    expect(screen.getByTestId('stage-scene-S02_HALL').getAttribute('aria-pressed')).toBe('true');
    const own = screen.getByTestId('stage-unstaged-S02_SH02');
    expect(own.textContent).toContain(t('rc3_stage_shot_missing'));
    expect(own.textContent).toContain(t('rc3_stage_find_shot_not_staged'));
    expect(own.querySelector('[data-actor]')).toBeNull();
    expect(seen!.sceneOf('S02_SH02')?.sceneId).toBe('S02_HALL');
    expect(stageShotAlerts(seen!.sceneOf('S02_SH02')!, 'S02_SH02')).toBe(1);
    expect(seen!.sceneOf('nowhere')).toBeNull();
  });

  it('a scene with no staging is said, with others or alone', async () => {
    const failed = { graph: null, violations: [], repaired: false, error: 'x' };
    server.plan = blockingPlan([planScene('S01_DOOR'), { sceneId: 'S02_HALL', status: 'failed', shots: [] }, { sceneId: 'S03_YARD', status: 'failed', shots: [] }], ['S02_HALL', 'S03_YARD'].map((sceneId) => ({ code: 'SCENE_NOT_STAGED', group: 'position' as const, sceneId, shotId: null, entity: null })));
    show({ graphs: { S01_DOOR: sceneEntry(), S02_HALL: failed } });
    await ready('S01_SH01');
    expect(screen.getByTestId('stage-failed-scenes').querySelectorAll('li')).toHaveLength(2);
    expect(screen.getByTestId('stage-failed-scenes').textContent).toContain(t('rc3_stage_find_scene_not_staged'));
    cleanup();
    show({ graphs: { S02_HALL: failed } });
    expect(await screen.findByTestId('stage-failed-scenes')).toBeTruthy();
  });

  it('a finding about the whole scene is shown without a shot', async () => {
    server.plan = blockingPlan([planScene('S01_DOOR')], [{ code: 'ACTOR_NOT_STAGED', group: 'position', sceneId: 'S01_DOOR', shotId: null, entity: 'C_BO' }]);
    show({ graphs: { S01_DOOR: sceneEntry() } });
    await ready('S01_SH01');
    expect(screen.getByTestId('stage-scene-findings').textContent).toContain(t('rc3_stage_whole_scene'));
    expect(screen.getByTestId('stage-scene-findings').textContent).toContain('Bo');
    expect(screen.queryByTestId('stage-findings-S01_SH01')).toBeNull();
  });

  it('an older staging keeps its own stored checks', async () => {
    server.plan = blockingPlan([planScene('S01_DOOR')]);
    show({ graphs: { S01_DOOR: sceneEntry({ extra: { violations: [{ code: 'X1', level: 'warn', shot_id: 'S01_SH01', message: 'STORED CHECK' }] } }) } });
    await ready('S01_SH01');
    expect(screen.getByTestId('stage-findings-S01_SH01').querySelectorAll('li')).toHaveLength(1);
    expect(stageShotAlerts(seen!.scenes[0], 'S01_SH01')).toBe(1);
    expect(screen.getByTestId('stage-scene-S01_DOOR').textContent).toContain('1');
    cleanup();
    // A newer scene has its own record of the same checks below the board: they are not counted twice.
    show({ graphs: { S01_DOOR: sceneEntry({ extra: { stateValidation: { status: 'accepted', reviewItems: [] }, violations: [{ code: 'X1', level: 'warn', shot_id: 'S01_SH01', message: 'STORED CHECK' }] } }) } });
    await ready('S01_SH01');
    expect(screen.queryByTestId('stage-findings-S01_SH01')).toBeNull();
  });
});

describe('StageBoard: the odd shots', () => {
  const one = async (extra: Parameters<typeof planShot>[1], scene: Parameters<typeof planScene>[1] = {}) => {
    server.plan = blockingPlan([planScene('S01_DOOR', { ...scene, shots: [planShot('S01_SH01', extra)] })]);
    show({ graphs: { S01_DOOR: sceneEntry() } });
    await ready('S01_SH01');
    return map('S01_SH01');
  };

  it('a repositioning is never drawn as a walk, whichever engine staged it', async () => {
    const drawn = await one({ doors: { o_door: 'open' }, changes: [planChange('reblock', null, { verb: 'reblock', atCut: false, moves: [{ id: 'C_ANA', from: 'z_room', to: 'z_hall', posture: null, facing: null }] })], end: [planEnd('C_ANA', 'z_hall')] });
    expect(drawn.querySelector('[data-leg]')).toBeNull();
    expect(screen.getByTestId('stage-spaces-S01_SH01-moves').textContent).toContain(say('rc3_stage_transition_cut', { who: 'Ana', from: 'the room', to: 'the hall' }));
  });

  it('leaving and coming back are both marked, and only someone who came in has the mark for it', async () => {
    const drawn = await one({ changes: [planChange('exit', 'C_ANA', { from: 'z_room' }), planChange('enter', 'C_ANA', { to: 'z_hall' })], end: [planEnd('C_ANA', 'z_hall')] });
    expect(drawn.querySelector('[data-note="leave"][data-note-actor="C_ANA"]')).toBeTruthy();
    expect(drawn.querySelector('[data-note="enter"][data-note-actor="C_ANA"]')).toBeTruthy();
    expect(drawn.querySelector('[data-landing="C_ANA"]')?.getAttribute('data-in')).toBe('true');
    cleanup();
    const moved = await one({ actors: [planActor('C_ANA', null)], changes: [planChange('move', 'C_ANA', { from: null, to: 'z_hall' })], end: [planEnd('C_ANA', 'z_hall')] });
    expect(moved.querySelector('[data-landing="C_ANA"]')?.getAttribute('data-in')).toBeNull();
    expect(moved.querySelector('[data-note="arrive"]')?.textContent).toContain(t('rc3_stage_unknown'));
  });

  it('someone who comes in during the shot is said to, among those not there yet', async () => {
    await one({ actors: [planActor('C_ANA', 'z_room'), planActor('C_BO', null, { present: false, inFrame: true, arriving: true })], changes: [planChange('enter', 'C_BO', { to: 'z_hall' })], end: [planEnd('C_BO', 'z_hall')] });
    const away = screen.getByTestId('stage-cast-list-S01_SH01-away');
    expect(away.textContent).toContain(`Bo (${t('rc3_stage_arriving')})`);
    toEnd('S01_SH01');
    expect(screen.queryByTestId('stage-cast-list-S01_SH01-away')).toBeNull();
    expect(screen.getByTestId('stage-cast-C_BO')).toBeTruthy();
  });

  it('says who is behind a closed door and who is seen from behind', async () => {
    await one({ actors: [planActor('C_ANA', 'z_room', { view: 'back' }), planActor('C_BO', 'z_hall', { inFrame: true, behind: 'o_door' })] });
    expect(screen.getByTestId('stage-cast-C_ANA').textContent).toContain(t('rc3_stage_view_back'));
    expect(screen.getByTestId('stage-cast-C_BO').textContent).toContain(say('rc3_stage_behind_door', { door: t('rc3_stage_the_door') }));
  });

  it('walks there and back, and does not say that nothing changes', async () => {
    const drawn = await one({ doors: { o_door: 'open' }, changes: [planChange('move', 'C_ANA', { from: 'z_room', to: 'z_hall' }), planChange('move', 'C_ANA', { from: 'z_hall', to: 'z_room' })] });
    const legs = [...drawn.querySelectorAll('[data-leg]')];
    expect(legs.map((leg) => leg.getAttribute('data-leg'))).toEqual(['1', '2']);
    expect(legs.map((leg) => leg.querySelector('text')?.textContent)).toEqual(['1', '2']);
    toEnd('S01_SH01');
    expect(screen.queryByText(t('rc3_stage_same_end'))).toBeNull();
    cleanup();
    await one({});
    toEnd('S01_SH01');
    expect(screen.getByText(t('rc3_stage_same_end'))).toBeTruthy();
  });

  it('what is worn is not called held', async () => {
    const drawn = await one({ actors: [planActor('C_ANA', 'z_room', { holding: [{ id: 'p_bag', label: 'a coat', carry: 'worn' }] })] });
    expect(drawn.querySelector('[data-holding]')).toBeNull();
    expect(screen.getByTestId('stage-cast-C_ANA').textContent).toContain(say('rc3_stage_wears_short', { things: 'a bag' }));
    expect(drawn.getAttribute('aria-label')).not.toContain(say('rc3_stage_holds_short', { things: '' }).trim());
  });

  it('says each door\'s state in words, for anyone who cannot see the drawing', async () => {
    const drawn = await one({ doors: { o_door: 'ajar' } });
    const words = `${t('rc3_stage_the_door')}: ${t('rc3_stage_door_ajar')}`;
    expect(drawn.getAttribute('aria-label')).toContain(words);
    expect(screen.getByTestId('stage-spaces-S01_SH01-doors').textContent).toBe(words);
  });

  it('names anyone no drawing shows', async () => {
    server.plan = blockingPlan([planScene('S01_DOOR', { layout: { ...WALLS, openings: [{ id: 'obj_door', label: 'door', between: ['z_door', 'ext_unlisted'], state: 'open' }] }, shots: [planShot('S01_SH01', { actors: [planActor('C_ANA', 'ext_unlisted')], doors: { obj_door: 'open' } })] })]);
    show({ graphs: { S01_DOOR: WALLS_ENTRY() } });
    await ready('S01_SH01');
    expect(map('S01_SH01').querySelector('[data-actor]')).toBeNull();
    expect(screen.getByTestId('stage-unplaced').textContent).toContain('Ana');
  });

  it('survives a plan with odd or missing parts', async () => {
    const odd = {
      actors: [planActor('C_ANA', 'z_nowhere'), planActor('C_ANA', 'z_room'), planActor('C_BO', null), ...Array.from({ length: 12 }, (_, i) => planActor(`C_P${i}`, 'z_room'))],
      changes: [planChange('other', 'C_ANA', { verb: null as never, applied: false }), planChange('something' as never, null, { verb: 'new_verb' }), planChange('move', null), planChange('reblock', null, { moves: undefined }), planChange('enter', 'C_NEW', { to: null })],
      end: [planEnd('C_NEW', 'z_hall'), planEnd('C_BO', null)],
      doors: undefined as never,
      relations: undefined as never,
    };
    await one(odd, { layout: { ...AREAS, openings: [{ id: 'o_one', label: '', between: ['z_room'], state: null }, { id: 'o_self', label: '', between: ['z_room', 'z_room'], state: 'open' }, { id: 'o_three', label: '', between: ['z_room', 'z_hall', 'z_x'], state: null }], objects: undefined as never, gaps: undefined as never } });
    expect(screen.getByTestId('stage-board').textContent).not.toMatch(/undefined|NaN|\bnull\b/);
    expect(screen.getByTestId('stage-changes-S01_SH01').textContent).toContain(say('rc3_stage_change_unnamed', { who: 'Ana' }));
    expect(document.querySelector('svg [cx="NaN"], svg [x="NaN"]')).toBeNull();
  });
});

describe('StageBoard: the workspace around the map', () => {
  const graphs = () => ({
    // Stored out of order: the page shows the script's order.
    S02_HALL: sceneEntry({ shots: [stagedShot('S02_SH01')] }),
    S01_DOOR: sceneEntry({
      shots: [stagedShot('S01_SH01'), stagedShot('S01_SH02', { in_frame: [{ entity_id: 'C_ANA', screen: 'right', depth: 'fore' }] }), stagedShot('S01_SH03')],
    }),
  });
  const plan = () =>
    blockingPlan([
      planScene('S01_DOOR', {
        shots: [
          planShot('S01_SH01', { changes: [planChange('move', 'C_ANA', { from: 'z_room', to: 'z_hall' })], end: [planEnd('C_ANA', 'z_hall', { facing: 'C_BO' })] }),
          planShot('S01_SH02', { actors: [planActor('C_ANA', 'z_hall', { facing: 'C_BO' }), planActor('C_BO', 'z_hall', { facing: 'o_door' })] }),
          planShot('S01_SH03', { actors: [planActor('C_ANA', 'z_hall', { facing: 'C_BO' }), planActor('C_BO', 'z_hall', { facing: 'o_door' })] }),
        ],
      }),
      planScene('S02_HALL', { shots: [planShot('S02_SH01')] }),
    ]);

  it('shows scenes in script order and opens one with its first shot', async () => {
    const opened = vi.fn();
    server.plan = plan();
    show({ graphs: graphs(), opened });
    await ready('S01_SH01');
    const buttons = screen.getAllByTestId(/^stage-scene-S/);
    expect(buttons.map((b) => b.dataset.testid)).toEqual(['stage-scene-S01_DOOR', 'stage-scene-S02_HALL']);
    expect(buttons[0].getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(buttons[1]);
    expect(opened).toHaveBeenCalledWith('S02_SH01');
    expect(screen.getByTestId('stage-shot-S02_SH01')).toBeTruthy();
  });

  it('keeps the side of the picture apart from the place in the room, and calls it a proposal', async () => {
    server.plan = plan();
    show({ graphs: graphs(), shotId: 'S01_SH02' });
    await ready('S01_SH02');
    const frame = screen.getByTestId('stage-frame-S01_SH02');
    expect(frame.querySelector('[data-frame="C_ANA"]')?.getAttribute('data-screen')).toBe('right');
    const cast = screen.getByTestId('stage-cast-C_ANA');
    expect(cast.textContent).toContain(say('rc3_stage_on_screen', { side: t('rc3_stage_screen_right'), depth: t('rc3_stage_depth_fore') }));
    expect(cast.textContent).toContain('the hall');
    expect(screen.getByTestId('stage-cast-C_BO').textContent).toContain(t('rc3_stage_off_screen'));
    expect(within(screen.getByTestId('stage-shot-S01_SH02')).getAllByText(t('rc3_stage_proposed'))).toHaveLength(2);
  });

  it('marks what changed since the shot before, with the neighbours beside it', async () => {
    server.plan = plan();
    show({ graphs: graphs() });
    await ready('S01_SH01');
    const scrubber = within(screen.getByTestId('stage-scrubber'));
    fireEvent.click(scrubber.getByRole('button', { name: t('rc3_stage_next') }));
    const cast = screen.getByTestId('stage-cast-C_ANA');
    expect(cast.dataset.changed).toBe('zone');
    expect(cast.textContent).toContain(say('rc3_stage_was_previous', { value: 'the room' }));
    fireEvent.click(scrubber.getByRole('button', { name: t('rc3_stage_next') }));
    expect((scrubber.getByRole('button', { name: t('rc3_stage_next') }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(screen.getByTestId('stage-previous')).getByText(shotLabel(t, 'S01_SH02'))).toBeTruthy();
    expect(within(screen.getByTestId('stage-next')).getByText(shotLabel(t, 'S02_SH01'))).toBeTruthy(); // the next scene's first
  });

  it('the neighbours are drawn as they start, with who differs from the open shot marked', async () => {
    server.plan = plan();
    show({ graphs: graphs(), shotId: 'S01_SH02' });
    await ready('S01_SH02');
    const before = within(screen.getByTestId('stage-previous'));
    const drawn = before.getByRole('img');
    expect(drawn.getAttribute('aria-label')).toContain('Ana: the room'); // where she was when it began
    expect([...drawn.querySelectorAll('[data-actor]')].filter((el) => el.querySelector('circle[stroke="rgb(var(--m-status-draft))"]')).map((el) => el.getAttribute('data-actor'))).toEqual(['C_ANA']);
    expect(before.getByText(/Ana .*→|Ana .*the hall/)).toBeTruthy();
    const after = within(screen.getByTestId('stage-next')).getByRole('img');
    expect(after.querySelector('circle[stroke="rgb(var(--m-status-draft))"]')).toBeNull(); // nothing differs there
  });

  it('lists every shot of the scene in one table and opens a shot from it', async () => {
    const opened = vi.fn();
    server.plan = plan();
    show({ graphs: graphs(), opened });
    await ready('S01_SH01');
    const table = within(screen.getByTestId('stage-continuity')).getByRole('table');
    expect(within(table).getAllByRole('columnheader')).toHaveLength(4);
    // Ana's second cell: the first shot to start with her in the hall.
    const cells = [...within(table).getAllByRole('row')[1].querySelectorAll('td')];
    expect(cells.map((cell) => cell.dataset.changed)).toEqual([undefined, 'zone', undefined]);
    expect(cells.map((cell) => cell.querySelector('span')?.textContent)).toEqual(['the room', 'the hall', 'the hall']);
    fireEvent.click(within(table).getByRole('button', { name: '1-3' }));
    expect(opened).toHaveBeenCalledWith('S01_SH03');
  });

  it('a shot only the server knows is in no table: there is nothing of it to open here', async () => {
    const extra = plan();
    extra.scenes[0].shots.push(planShot('S01_SH04'));
    server.plan = extra;
    show({ graphs: graphs() });
    await ready('S01_SH01');
    expect(within(within(screen.getByTestId('stage-continuity')).getByRole('table')).getAllByRole('columnheader')).toHaveLength(4);
  });

  it('draws the plan\'s walls, with the page\'s own words for that very room, read only', async () => {
    server.plan = blockingPlan([WALLS_PLAN()]);
    server.rooms = { projectId: 'p1', roots: [], rooms: [{ backgroundId: 'bg1', root: 'projects/p1', envId: 'e', roomId: 'room', state: 'approved' }] };
    server.review = { roomId: 'room', room: { approval: { state: 'approved' } }, currentVersion: { version: 3, zones: WALLS.zones.map((z) => ({ zoneId: z.id, label: z.label, displayLabels: { ko: `KO ${z.label}` }, wall: z.wall, anchors: z.anchors })), objects: [] } };
    show({ graphs: { S01_DOOR: WALLS_ENTRY() } });
    await ready('S01_SH01');
    expect(map('S01_SH01').getAttribute('data-plan')).toBe('room');
    expect(screen.getByTestId('stage-map-note').textContent).toBe(say('rc3_stage_map_note_room', { version: '3' }));
    expect(map('S01_SH01').querySelector('[data-object="obj_bed"]')).toBeTruthy();
    expect(map('S01_SH01').querySelector('[data-door="obj_door"]')?.getAttribute('data-state')).toBe('closed');
    expect(map('S01_SH01').querySelector('[data-zone="ext_z_door"]')).toBeTruthy();
    expect(map('S01_SH01').querySelector('[data-facing="C_ANA"]')).toBeNull(); // "up" is not a place
    await waitFor(() => expect(map('S01_SH01').getAttribute('aria-label')).toContain('KO Bed'));
    for (const [, init] of fetchMock.mock.calls) expect((init as RequestInit | undefined)?.method ?? 'GET').toBe('GET');
  });

  it('another version of the room lends no words and no walls', async () => {
    server.plan = blockingPlan([WALLS_PLAN()]);
    server.rooms = { projectId: 'p1', roots: [], rooms: [{ backgroundId: 'bg1', root: 'projects/p1', envId: 'e', roomId: 'room', state: 'approved' }] };
    server.review = { roomId: 'room', room: { approval: { state: 'approved' } }, currentVersion: { version: 4, zones: [{ zoneId: 'z_bed', label: 'OTHER', wall: 'E', anchors: [] }], objects: [] } };
    show({ graphs: { S01_DOOR: WALLS_ENTRY() } });
    await ready('S01_SH01');
    await act(async () => {});
    expect(document.body.textContent).not.toContain('OTHER');
    expect(map('S01_SH01').getAttribute('aria-label')).toContain('Ana: Bed');
  });

  it('shows no id and no code anywhere, in any shot', async () => {
    await showRooms('S01_SH01');
    const clean = () => {
      const board = screen.getByTestId('stage-board');
      const words = [board.textContent ?? '', ...[...board.querySelectorAll('[aria-label], [title]')].flatMap((el) => [el.getAttribute('aria-label') ?? '', el.getAttribute('title') ?? ''])].join(' ');
      expect(words).not.toMatch(/[A-Za-z0-9]_[A-Za-z0-9]/);
      expect(words).not.toMatch(/\{[a-z]+\}|undefined|\bnull\b/);
    };
    const every = ['S01_SH01', 'S01_SH02', 'S01_SH03', 'S01_SH04', 'S01_SH05', 'S01_SH06', 'S02_SH01', 'S02_SH02', 'S03_SH01', 'S03_SH02'];
    for (const shotId of every) {
      go(shotId);
      clean();
      toEnd(shotId);
      clean();
    }
    cleanup();
    // The same for a story whose page has no name for anybody or anything.
    const rooms = ROOMS();
    for (const planned of rooms.plan.scenes) planned.names = {};
    for (const entry of Object.values(rooms.sceneGraphs)) for (const c of entry.graph!.scene.entry.characters) c.name = c.entity_id;
    rooms.plan.findings.push({ code: 'ITEM_NOT_STAGED', group: 'position', sceneId: 'S01_LIVING', shotId: 'S01_SH01', entity: 'PROP_LAMP_2' }, { code: 'ACTOR_NOT_STAGED', group: 'position', sceneId: 'S01_LIVING', shotId: null, entity: 'HERO_A' });
    server.plan = rooms.plan;
    show({ graphs: rooms.sceneGraphs, scenes: rooms.script.scenes, labels: {}, shotId: 'S01_SH01' });
    await ready('S01_SH01');
    for (const shotId of every) {
      go(shotId);
      clean();
      toEnd(shotId);
      clean();
    }
  });
});
