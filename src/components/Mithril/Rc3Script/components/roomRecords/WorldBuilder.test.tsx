// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { RoomPack, RoomPage, RoomRecordSummary } from '@/lib/rc4/roomRecords';
import { WorldBuilder } from './WorldBuilder';
import { blockWords } from './roomWords';
import { PackEditor } from './PackEditor';
import { footprint, nearestWall, renumberedWalls, touchesWall, walls } from './planGeometry';

/**
 * World builder (Slice 2 completion): the five views of a place pack and the writes they make. Invented data (an
 * L-shaped flat); no request leaves the test except the staging read, which is mocked.
 */

const t = (key: TranslationKey) => translate(key, 'en');
const AT = '2026-12-10T10:00:00+07:00';
const PACK: RoomPack = {
  frameId: 'frm_flat',
  room: { polygon: [[0, 0], [4, 0], [4, 3], [2.5, 3], [2.5, 5], [0, 5]], height: 2.5, floor: 'oak boards', ceiling: null, origin: 'design', at: AT },
  openings: [{ openingId: 'door_a', objectId: null, kind: 'door', label: 'front door', span: [[4, 1], [4, 2]], hinge: [4, 1],
    leadsTo: 'room_hall', swingInto: 'here', height: 2.05, stagingIds: [], origin: 'design', at: AT }],
  objects: [
    { objectId: 'obj_bed', box: [0.2, 2.9, 1.2, 4.9], z: [0, 0.5], designId: 'd_bed', rotation: 180, anchor: 'floor', wall: null, origin: 'design', at: AT },
    { objectId: 'obj_ac', box: [1, 4.8, 1.8, 5], z: [2, 2.3], designId: 'd_ac', rotation: null, anchor: 'wall', wall: 4, origin: 'suggested', at: AT },
    { objectId: 'obj_desk', box: [3, 0.2, 3.8, 0.8], z: [0, 0.75], designId: null, rotation: null, anchor: 'floor', wall: null, origin: 'design', at: AT },
  ],
  zones: [{ zoneId: 'zone_bed', label: 'the bed', point: [0.7, 3.9], lying: null, leadsTo: null, origin: 'design', at: AT }],
  bindings: [{ assetId: 'BG:L1', origin: 'design', at: AT }],
  views: [
    { viewId: 'master', imageRef: 'https://cdn/m.png', role: 'master', faces: null, pose: { x: 1.2, y: 0.3, z: 1.4, yaw: 0, hfov: 75 },
      peopleCheck: null, lookOnly: false, size: [1280, 720], crops: { obj_bed: [0, 300, 400, 720] }, origin: 'design', at: AT },
    { viewId: 'v_south', imageRef: 'https://cdn/s.png', role: 'view', faces: null, pose: { x: 1.2, y: 4.5, z: 1.4, yaw: 180, hfov: 70 },
      peopleCheck: null, lookOnly: false, size: [1280, 720], crops: {}, origin: 'design', at: AT },
  ],
  items: [],
  designs: [
    { designId: 'd_bed', name: 'single bed', category: 'furniture', size: { w: 1, d: 2, h: 0.5 }, material: 'wood', colour: 'pale',
      look: null, front: 'foot', back: 'headboard', reference: { kind: 'crop', viewId: 'master' }, origin: 'design', at: AT },
    { designId: 'd_ac', name: 'air conditioner', category: 'fixture', size: { w: 0.8, d: 0.2, h: 0.3 }, material: null, colour: 'white',
      look: null, front: null, back: null, reference: null, origin: 'suggested', at: AT },
  ],
  suggested: 2,
  staleViews: ['v_south'],
};
const PAGE = {
  state: 'ready', roomKey: 'room_flat', approved: null, pending: 1, decisions: 4, name: { value: { en: 'the flat' }, stated: null, origin: 'design' },
  walls: [], unplaced: [
    { objectId: 'obj_bed', name: { value: { en: 'single bed' }, stated: null, origin: 'design' } },
    { objectId: 'obj_ac', name: { value: { en: 'air conditioner' }, stated: null, origin: 'design' } },
    { objectId: 'obj_desk', name: { value: { en: 'desk' }, stated: null, origin: 'design' } },
  ], constraints: [], questions: [], blocking: [], approvable: false,
} as unknown as RoomPage;
const RECORDS = [{ roomKey: 'room_hall', state: 'ready', name: { value: { en: 'the hall' }, stated: null, origin: 'design' }, approved: 1, pending: null }] as unknown as RoomRecordSummary[];
const STAGING = { direction: true, places: ['BG:L1'], zones: [{ zoneId: 'zone_desk', label: 'at the desk', shots: ['S1'] }],
  doors: [{ stagingId: 'door_front', label: 'the front door', shots: ['S1', 'S2'] }] };

const onSet = vi.fn();
const onDecide = vi.fn();
const onConfirmView = vi.fn();

beforeEach(() => {
  onSet.mockReset();
  onDecide.mockReset();
  onConfirmView.mockReset();
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (String(url).startsWith('/api/rc4-room-records/pack-staging?')) return { ok: true, status: 200, json: async () => STAGING };
    throw new Error(`unexpected ${url}`);
  }));
  try { window.localStorage.setItem('mithril-language', 'en'); } catch { /* the default language is fine */ }
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function show(editable = true) {
  return render(
    <LanguageProvider>
      <WorldBuilder projectId="p1" runId="run1" page={PAGE} pack={PACK} records={RECORDS} editable={editable}
        onSet={onSet} onDecide={onDecide} onConfirmView={onConfirmView} review={<div data-testid="review" />} />
    </LanguageProvider>
  );
}
const tr = (key: TranslationKey) => [translate(key, 'en'), translate(key, 'ko')];
const has = (text: string, key: TranslationKey, vars?: Record<string, string>) =>
  tr(key).some((s) => text.includes(vars ? interpolate(s, vars) : s));

describe('WorldBuilder', () => {
  it('the overview states the room in numbers and lists what is missing, in conflict or stale', async () => {
    show();
    const summary = screen.getByTestId('wb-summary').textContent ?? '';
    expect(summary).toContain('2.5');  // ceiling
    expect(summary).toContain('oak boards');
    const gaps = screen.getAllByTestId('wb-gaps')[0];
    const levels = Array.from(gaps.querySelectorAll('li')).map((li) => li.getAttribute('data-level'));
    expect(levels).toContain('missing');  // the desk has no design; two objects have no orientation
    expect(levels).toContain('stale');
    expect(levels).toContain('suggested');
    expect(has(gaps.textContent ?? '', 'rc4_wb_gap_design', { name: 'desk' })).toBe(true);
    expect(has(gaps.textContent ?? '', 'rc4_wb_gap_reference', { name: 'air conditioner' })).toBe(true);
    expect(screen.getByTestId('review')).toBeTruthy();
  });

  it('the objects view shows each design with its size in centimetres and edits it in metres', async () => {
    show();
    fireEvent.click(screen.getByTestId('wb-tab-objects'));
    const bed = screen.getByTestId('wb-design-d_bed');
    expect(bed.textContent).toContain('100');
    expect(bed.textContent).toContain('200');
    expect(screen.getByTestId('wb-crop-d_bed')).toBeTruthy();  // its crop from the main picture
    expect(screen.getByTestId('wb-undesigned').textContent).toContain('desk');
    fireEvent.click(screen.getByTestId('wb-edit-d_bed'));
    const form = screen.getByTestId('wb-design-form');
    fireEvent.change(within(form).getByTestId('wb-design-w'), { target: { value: '120' } });
    fireEvent.click(within(form).getByTestId('wb-design-save'));
    expect(onSet).toHaveBeenCalledWith('designs', expect.objectContaining({ designId: 'd_bed', size: { w: 1.2, d: 2, h: 0.5 },
      reference: { kind: 'crop', viewId: 'master', objectId: 'obj_bed' }, back: 'headboard' }));
  });

  it('a new design and the placement that uses it are written in one change (review H2)', () => {
    show();
    fireEvent.click(screen.getByTestId('wb-tab-objects'));
    fireEvent.click(within(screen.getByTestId('wb-undesigned')).getByRole('button'));
    const form = screen.getByTestId('wb-design-form');
    fireEvent.change(within(form).getByTestId('wb-design-name'), { target: { value: 'desk' } });
    fireEvent.click(within(form).getByTestId('wb-design-save'));
    expect(onSet).toHaveBeenCalledTimes(1);
    expect(onSet).toHaveBeenCalledWith('designs', expect.objectContaining({ designId: 'd_obj_desk', name: 'desk', size: { w: 0.8, d: 0.6, h: 0.75 } }),
      [{ kind: 'objects', value: expect.objectContaining({ objectId: 'obj_desk', designId: 'd_obj_desk', box: [3, 0.2, 3.8, 0.8] }) }]);
    expect(onSet.mock.calls[0][2][0].value).not.toHaveProperty('origin');
  });

  it('a placement takes an existing design from the inspector, at that design\'s size (review H2)', () => {
    show();
    fireEvent.click(screen.getByTestId('wb-tab-placement'));
    fireEvent.click(within(screen.getByTestId('wb-placements')).getByText('desk'));
    const pick = screen.getByTestId('wb-obj-design');
    expect(Array.from(pick.querySelectorAll('option')).map((o) => o.getAttribute('value'))).toEqual(['', 'd_bed', 'd_ac']);
    fireEvent.change(pick, { target: { value: 'd_bed' } });
    fireEvent.click(screen.getByTestId('wb-obj-save'));
    expect(onSet).toHaveBeenCalledWith('objects', expect.objectContaining({ objectId: 'obj_desk', designId: 'd_bed', box: [2.9, -0.5, 3.9, 1.5], z: [0, 0.5] }));
  });

  it('a facing that is not a number, or a wall object with no wall, is said and nothing is written', () => {
    show();
    fireEvent.click(screen.getByTestId('wb-tab-placement'));
    fireEvent.click(within(screen.getByTestId('wb-placements')).getByText('single bed'));
    fireEvent.change(screen.getByTestId('wb-obj-rot'), { target: { value: 'south' } });
    fireEvent.click(screen.getByTestId('wb-obj-save'));
    expect(onSet).not.toHaveBeenCalled();
    expect(has(screen.getByTestId('wb-obj-error').textContent ?? '', 'rc4_wb_number_needed')).toBe(true);
    fireEvent.change(screen.getByTestId('wb-obj-rot'), { target: { value: '180' } });
    fireEvent.change(screen.getByTestId('wb-obj-anchor'), { target: { value: 'wall' } });
    fireEvent.change(screen.getByTestId('wb-obj-wall'), { target: { value: '' } });
    fireEvent.click(screen.getByTestId('wb-obj-save'));
    expect(onSet).not.toHaveBeenCalled();
    expect(has(screen.getByTestId('wb-obj-error').textContent ?? '', 'rc4_wb_wall_needed')).toBe(true);
  });

  it('an older mounted object with no anchor reads as hung on its nearest wall, so its save is accepted (review M10)', () => {
    const older = { ...PACK, objects: [{ ...PACK.objects[1], anchor: null, wall: null }] } as RoomPack;
    render(
      <LanguageProvider>
        <WorldBuilder projectId="p1" runId={null} page={PAGE} pack={older} records={RECORDS} editable
          onSet={onSet} onDecide={onDecide} onConfirmView={onConfirmView} review={null} />
      </LanguageProvider>
    );
    fireEvent.click(screen.getByTestId('wb-tab-placement'));
    fireEvent.click(within(screen.getByTestId('wb-placements')).getByText('air conditioner'));
    fireEvent.click(screen.getByTestId('wb-obj-save'));
    expect(onSet).toHaveBeenCalledWith('objects', expect.objectContaining({ objectId: 'obj_ac', anchor: 'wall', wall: 4 }));
  });

  it('a placement is turned, moved and mounted on a wall from the inspector', async () => {
    show();
    fireEvent.click(screen.getByTestId('wb-tab-placement'));
    fireEvent.click(within(screen.getByTestId('wb-placements')).getByText('air conditioner'));
    fireEvent.change(screen.getByTestId('wb-obj-rot'), { target: { value: '180' } });
    fireEvent.change(screen.getByTestId('wb-obj-x'), { target: { value: '1.5' } });
    fireEvent.change(screen.getByTestId('wb-obj-z0'), { target: { value: '2.1' } });
    fireEvent.click(screen.getByTestId('wb-obj-save'));
    expect(onSet).toHaveBeenCalledWith('objects', expect.objectContaining({ objectId: 'obj_ac', rotation: 180, anchor: 'wall', wall: 4,
      box: [1.1, 4.8, 1.9, 5], z: [2.1, 2.4] }));
    const value = onSet.mock.calls[0][1];
    expect(value).not.toHaveProperty('origin');
  });

  it('a doorway gets its hinge end, swing and the Direction door it is', async () => {
    show();
    fireEvent.click(screen.getByTestId('wb-tab-layout'));
    fireEvent.pointerDown(screen.getByTestId('plan-opening-door_a'));
    await waitFor(() => expect(screen.getByTestId('wb-door-staging-door_front')).toBeTruthy());
    fireEvent.change(screen.getByTestId('wb-door-hinge'), { target: { value: 'b' } });
    fireEvent.change(screen.getByTestId('wb-door-into'), { target: { value: 'there' } });
    fireEvent.click(screen.getByTestId('wb-door-staging-door_front'));
    fireEvent.click(screen.getByTestId('wb-door-save'));
    expect(onSet).toHaveBeenCalledWith('openings', expect.objectContaining({ openingId: 'door_a', hinge: [4, 2], swingInto: 'room_hall',
      leadsTo: 'room_hall', stagingIds: ['door_front'], span: [[4, 1], [4, 2]] }));
  });

  it('a doorway keeps every Direction door it is, those not listed here too (review M10)', async () => {
    const linked = { ...PACK, openings: [{ ...PACK.openings[0], stagingIds: ['door_old', 'door_front'] }] } as RoomPack;
    render(
      <LanguageProvider>
        <WorldBuilder projectId="p1" runId="run1" page={PAGE} pack={linked} records={RECORDS} editable
          onSet={onSet} onDecide={onDecide} onConfirmView={onConfirmView} review={null} />
      </LanguageProvider>
    );
    fireEvent.click(screen.getByTestId('wb-tab-layout'));
    fireEvent.pointerDown(screen.getByTestId('plan-opening-door_a'));
    await waitFor(() => expect((screen.getByTestId('wb-door-staging-door_front') as HTMLInputElement).checked).toBe(true));
    expect(has(screen.getByTestId('wb-door-staging').textContent ?? '', 'rc4_wb_staging_kept', { n: '1' })).toBe(true);
    fireEvent.click(screen.getByTestId('wb-door-save'));
    expect(onSet).toHaveBeenCalledWith('openings', expect.objectContaining({ stagingIds: ['door_old', 'door_front'] }));
  });

  it('the plan draws each turned footprint with its front, the doorway leaf, the cameras and the story spots', () => {
    show();
    fireEvent.click(screen.getByTestId('wb-tab-layout'));
    expect(screen.getByTestId('plan-front-obj_bed')).toBeTruthy();
    expect(screen.queryByTestId('plan-front-obj_desk')).toBeNull();  // no orientation: no front drawn
    expect(screen.getByTestId('plan-view-v_south')).toBeTruthy();
    expect(screen.getByTestId('plan-zone-zone_bed')).toBeTruthy();
    expect(screen.getAllByText(/wall 1 · 4.00 m · S|벽 1 · 4.00 m · S/).length).toBe(1);
  });

  it('a Direction spot is placed on the plan', async () => {
    show();
    fireEvent.click(screen.getByTestId('wb-tab-layout'));
    fireEvent.click(screen.getByTestId('plan-mode-spot'));
    await waitFor(() => expect(screen.getByTestId('plan-spot-zone').querySelectorAll('option').length).toBe(2));
    fireEvent.change(screen.getByTestId('plan-spot-zone'), { target: { value: 'zone_desk' } });
    fireEvent.pointerDown(screen.getByTestId('plan-svg'));
    expect(onSet).toHaveBeenCalledWith('zones', expect.objectContaining({ zoneId: 'zone_desk', label: 'at the desk', leadsTo: null }));
  });

  it('a spot named by a long Direction description is cut to 80 characters, and one with no words is unnamed (review M10)', async () => {
    const long = 'x'.repeat(120);
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ ...STAGING,
      zones: [{ zoneId: 'zone_desk', label: long, shots: ['S1'] }, { zoneId: 'zone_raw', label: 'zone_raw', shots: [] }] }) })));
    show();
    fireEvent.click(screen.getByTestId('wb-tab-layout'));
    fireEvent.click(screen.getByTestId('plan-mode-spot'));
    await waitFor(() => expect(screen.getByTestId('plan-spot-zone').querySelectorAll('option').length).toBe(3));
    fireEvent.change(screen.getByTestId('plan-spot-zone'), { target: { value: 'zone_desk' } });
    fireEvent.pointerDown(screen.getByTestId('plan-svg'));
    const label = onSet.mock.calls[0][1].label as string;
    expect(label.length).toBe(80);
    expect(label.endsWith('…')).toBe(true);
    fireEvent.click(screen.getByTestId('plan-mode-spot'));
    fireEvent.change(screen.getByTestId('plan-spot-zone'), { target: { value: 'zone_raw' } });
    fireEvent.pointerDown(screen.getByTestId('plan-svg'));
    expect(onSet.mock.calls[1][1].label).toBeNull();
  });

  it('an older raised object away from every wall reads as hanging from the ceiling (re-review N6)', () => {
    const lamp = { ...PACK.objects[0], objectId: 'obj_desk', box: [1.5, 1.5, 1.9, 1.9], z: [2.0, 2.3], designId: null, rotation: null, anchor: null, wall: null };
    const older = { ...PACK, objects: [lamp] } as RoomPack;
    render(
      <LanguageProvider>
        <WorldBuilder projectId="p1" runId={null} page={PAGE} pack={older} records={RECORDS} editable
          onSet={onSet} onDecide={onDecide} onConfirmView={onConfirmView} review={null} />
      </LanguageProvider>
    );
    fireEvent.click(screen.getByTestId('wb-tab-placement'));
    fireEvent.click(within(screen.getByTestId('wb-placements')).getByText('desk'));
    fireEvent.click(screen.getByTestId('wb-obj-save'));
    expect(onSet).toHaveBeenCalledWith('objects', expect.objectContaining({ objectId: 'obj_desk', anchor: 'ceiling', wall: null, z: [2, 2.3] }));
  });

  it('a long spot name is cut by characters, never inside one (re-review N7)', async () => {
    const long = '😀'.repeat(100);
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ ...STAGING,
      zones: [{ zoneId: 'zone_desk', label: long, shots: ['S1'] }] }) })));
    show();
    fireEvent.click(screen.getByTestId('wb-tab-layout'));
    fireEvent.click(screen.getByTestId('plan-mode-spot'));
    await waitFor(() => expect(screen.getByTestId('plan-spot-zone').querySelectorAll('option').length).toBe(2));
    fireEvent.change(screen.getByTestId('plan-spot-zone'), { target: { value: 'zone_desk' } });
    fireEvent.pointerDown(screen.getByTestId('plan-svg'));
    const label = onSet.mock.calls[0][1].label as string;
    expect(Array.from(label).length).toBe(80);
    expect(Array.from(label).slice(0, 79).every((c) => c === '😀')).toBe(true);
  });

  it('a stale picture is named in words in the overview, never by its ID', () => {
    show();
    const gaps = screen.getAllByTestId('wb-gaps')[0].textContent ?? '';
    expect(gaps).not.toContain('v_south');
    expect(gaps).toMatch(/south/);
  });

  it('a stale picture is shown as not used and the owner confirms it', () => {
    show();
    fireEvent.click(screen.getByTestId('wb-tab-views'));
    expect(has(screen.getByTestId('wb-view-status-v_south').textContent ?? '', 'rc4_wb_view_stale')).toBe(true);
    fireEvent.click(tr('rc4_wb_confirm_view').map((s) => screen.queryByText(s)).find(Boolean) as HTMLElement);
    expect(onConfirmView).toHaveBeenCalledWith('v_south');
  });

  it('offers no edits where the place cannot be decided', () => {
    show(false);
    fireEvent.click(screen.getByTestId('wb-tab-layout'));
    expect(screen.queryByTestId('plan-mode-select')).toBeNull();
    fireEvent.click(screen.getByTestId('wb-tab-objects'));
    expect(screen.queryByTestId('wb-edit-d_bed')).toBeNull();
  });
});

describe('planGeometry', () => {
  it('turns a footprint about its centre like the backend', () => {
    const q = footprint([0, 0, 1, 2], 90);
    expect(q.map((p) => p.map((v) => Math.round(v * 1000) / 1000))).toEqual([[-0.5, 1.5], [-0.5, 0.5], [1.5, 0.5], [1.5, 1.5]]);
  });

  it('moves each wall-mounted object to the new number of its wall when a corner is added or removed (review M5)', () => {
    const poly = [[0, 0], [4, 0], [4, 3], [2.5, 3], [2.5, 5], [0, 5]];
    expect(nearestWall(poly, [1.4, 4.9])).toBe(4);
    const ac = { objectId: 'obj_ac', box: [1, 4.8, 1.8, 5], anchor: 'wall', wall: 4 };
    const bed = { objectId: 'obj_bed', box: [0.2, 2.9, 1.2, 4.9], anchor: 'floor', wall: null };
    const added = [[0, 0], [2, -0.5], ...poly.slice(1)];  // a corner on wall 1: every later wall's number grows by one
    expect(renumberedWalls([ac, bed], added)).toEqual([{ ...ac, wall: 5 }]);
    const removed = poly.filter((_, i) => i !== 1);  // corner 2 removed: wall 5 is now wall 4... and so on
    expect(renumberedWalls([ac, bed], removed)).toEqual([{ ...ac, wall: 3 }]);
    expect(renumberedWalls([ac, bed], poly)).toEqual([]);  // nothing moved: nothing written
  });

  it('a mounted object touches its wall only by a footprint corner within 15 cm, like the server (re-review L-b)', () => {
    const poly = [[0, 0], [4, 0], [4, 3], [0, 3]];
    expect(touchesWall(poly, footprint([1, 2.85, 1.8, 3], null), 2)).toBe(true);  // against the north wall
    expect(touchesWall(poly, footprint([0, 2.3, 2, 2.4], null), 2)).toBe(false);  // a 2 m shelf 0.6 m off the wall
    expect(touchesWall(poly, footprint([1, 2.7, 1.8, 2.86], null), 2)).toBe(true);  // 14 cm off at its back edge
    expect(touchesWall(poly, footprint([1, 2.6, 1.8, 2.8], null), 2)).toBe(false);  // 20 cm off
  });

  it('names each wall by the side it faces', () => {
    expect(walls([[0, 0], [4, 0], [4, 3], [0, 3]]).map((w) => w.facing)).toEqual(['S', 'E', 'N', 'W']);
    expect(walls([[0, 0], [0, 3], [4, 3], [4, 0]]).map((w) => w.facing)).toEqual(['W', 'N', 'E', 'S']);
  });
});

describe('PackEditor', () => {
  it('rewriting a placement by hand keeps its design, facing, anchor and wall (review H2)', () => {
    const page = { ...PAGE, pack: PACK } as unknown as RoomPage;
    render(
      <LanguageProvider>
        <PackEditor projectId="p1" page={page} records={RECORDS} busy={false} onStart={() => undefined} onSet={onSet} />
      </LanguageProvider>
    );
    fireEvent.change(screen.getByTestId('pack-edit-fobj'), { target: { value: 'obj_ac' } });
    for (const [k, v] of [['fx1', '1'], ['fy1', '4.8'], ['fx2', '1.8'], ['fy2', '5'], ['fh', '0.3']]) {
      fireEvent.change(screen.getByTestId(`pack-edit-${k}`), { target: { value: v } });
    }
    fireEvent.click(screen.getByTestId('pack-edit-furniture-save'));
    expect(onSet).toHaveBeenCalledWith('objects', { objectId: 'obj_ac', box: [1, 4.8, 1.8, 5], z: [2, 2.3], designId: 'd_ac', rotation: null,
      anchor: 'wall', wall: 4 });
  });
});

describe('blockWords', () => {
  it('names the world builder approval checks in words, with the object they are about (never a code)', () => {
    const tt = (key: TranslationKey) => translate(key, 'en');
    const words = (code: string, id?: string) => blockWords(PAGE, { code, id }, tt, 'en');
    expect(words('PACK_WALL', 'obj_ac')).toBe(interpolate(tt('rc4_wb_block_wall'), { name: 'air conditioner' }));
    expect(words('PACK_SIZE_CONFLICT', 'obj_bed')).toBe(interpolate(tt('rc4_wb_block_size'), { name: 'single bed' }));
    expect(words('PACK_NO_DESIGN', 'obj_desk')).toBe(interpolate(tt('rc4_wb_block_design'), { name: 'desk' }));
    expect(words('PACK_MASTER_STALE')).toBe(tt('rc4_wb_block_master_stale'));
    expect(words('PACK_PICTURES_STALE')).toBe(tt('rc4_wb_block_pictures_stale'));
    for (const code of ['PACK_LAYOUT', 'PACK_SELF_DOORWAY']) expect(words(code)).toBe(tt('rc4_wb_block_layout'));
    for (const code of ['PACK_WALL', 'PACK_MASTER_STALE', 'PACK_LAYOUT']) expect(words(code, 'obj_ac')).not.toMatch(/PACK_|obj_/);
  });
});
