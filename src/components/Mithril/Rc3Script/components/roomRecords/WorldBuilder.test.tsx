// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { RoomPack, RoomPage, RoomRecordSummary } from '@/lib/rc4/roomRecords';
import { WorldBuilder } from './WorldBuilder';
import { footprint, walls } from './planGeometry';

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
      reference: { kind: 'crop', viewId: 'master' }, back: 'headboard' }));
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
    await waitFor(() => expect(screen.getByTestId('wb-door-staging').querySelectorAll('option').length).toBe(2));
    fireEvent.change(screen.getByTestId('wb-door-hinge'), { target: { value: 'b' } });
    fireEvent.change(screen.getByTestId('wb-door-into'), { target: { value: 'there' } });
    fireEvent.change(screen.getByTestId('wb-door-staging'), { target: { value: 'door_front' } });
    fireEvent.click(screen.getByTestId('wb-door-save'));
    expect(onSet).toHaveBeenCalledWith('openings', expect.objectContaining({ openingId: 'door_a', hinge: [4, 2], swingInto: 'room_hall',
      leadsTo: 'room_hall', stagingIds: ['door_front'], span: [[4, 1], [4, 2]] }));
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

  it('names each wall by the side it faces', () => {
    expect(walls([[0, 0], [4, 0], [4, 3], [0, 3]]).map((w) => w.facing)).toEqual(['S', 'E', 'N', 'W']);
    expect(walls([[0, 0], [0, 3], [4, 3], [4, 0]]).map((w) => w.facing)).toEqual(['W', 'N', 'E', 'S']);
  });
});
