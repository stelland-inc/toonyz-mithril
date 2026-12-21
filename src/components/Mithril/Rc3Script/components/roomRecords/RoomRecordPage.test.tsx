// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { RoomPage } from '@/lib/rc4/roomRecords';
import { RoomPlan } from './RoomPlan';
import { RoomRecordPage } from './RoomRecordPage';
import fixture from './roomPage.fixture.json';

/**
 * S3-302: the room page on the real backend's readings of the recorded test room (`roomPage.fixture.json`: imported,
 * answered, approvable, approved, and the list). CD-29: every reading carries `available` (approve and discard are
 * not offered yet, false/false); a reading with them true checks the request the page will send once they are.
 */

const t = (key: TranslationKey) => translate(key, 'ko');
const ROOM_KEY = fixture.list.records[0].roomKey;
const OFF = { approve: false, discard: false };
const ON = { approve: true, discard: true };
const reading = (name: 'imported' | 'answered' | 'approvable' | 'approved', available = OFF): RoomPage =>
  ({ ...(structuredClone(fixture[name]) as unknown as RoomPage), available });

type Reply = { status: number; body: unknown } | Error;
const ok = (body: unknown): Reply => ({ status: 200, body });
const fail = (status: number, code: string, message = 'refused'): Reply => ({ status, body: { error: message, code } });
const routes: { list: Reply[]; record: Reply[]; post: Reply[] } = { list: [], record: [], post: [] };
const fetchMock = vi.fn();

function answer(queue: Reply[], fallback: Reply) {
  const next = queue.length > 1 ? queue.shift()! : (queue[0] ?? fallback);
  if (next instanceof Error) return Promise.reject(next);
  return Promise.resolve({ ok: next.status < 400, status: next.status, json: async () => next.body });
}

beforeEach(() => {
  routes.list = [ok(fixture.list)];
  routes.record = [ok(reading('imported'))];
  routes.post = [];
  fetchMock.mockReset();
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    if (init?.method === 'POST') return answer(routes.post, fail(500, 'none', 'no reply set'));
    if (url.startsWith('/api/rc4-room-records/record?')) return answer(routes.record, ok(reading('imported')));
    if (url.startsWith('/api/rc4-room-records?')) return answer(routes.list, ok(fixture.list));
    throw new Error(`unexpected ${url}`);
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const calls = (prefix: string) => fetchMock.mock.calls.filter(([url]) => String(url).startsWith(prefix));
const posts = () =>
  fetchMock.mock.calls
    .filter(([, init]) => init?.method === 'POST')
    .map(([url, init]) => ({ url: String(url), body: JSON.parse(String(init.body)) }));
const recordReads = () => calls('/api/rc4-room-records/record?');

async function openPage() {
  render(
    <LanguageProvider>
      <RoomRecordPage projectId="p1" />
    </LanguageProvider>
  );
  fireEvent.click(await screen.findByTestId('room-record-toggle'));
  await waitFor(() => expect(screen.getByTestId('room-wall-N')).toBeTruthy());
}

const approveButton = () => screen.getByTestId('room-approve') as HTMLButtonElement;
const discardButton = () => screen.getByTestId('room-discard') as HTMLButtonElement;
const typeReason = (text: string) => fireEvent.change(screen.getByLabelText(t('rc4_room_reason')), { target: { value: text } });

describe('RoomRecordPage (S3-302)', () => {
  it('reads the list, then the first record, with only the project and the room key', async () => {
    await openPage();
    expect(calls('/api/rc4-room-records?')[0][0]).toBe('/api/rc4-room-records?project_id=p1');
    expect(recordReads()[0][0]).toBe(`/api/rc4-room-records/record?project_id=p1&room_key=${ROOM_KEY}`);
  });

  it('shows the four walls in plain words with every value and its origin, and the plan', async () => {
    await openPage();
    for (const [wall, key] of [['N', 'rc4_room_wall_n'], ['E', 'rc4_room_wall_e'], ['S', 'rc4_room_wall_s'], ['W', 'rc4_room_wall_w']] as const) {
      expect(within(screen.getByTestId(`room-wall-${wall}`)).getByRole('heading').textContent).toBe(t(key));
    }
    const north = screen.getByTestId('room-wall-N');
    const window = within(north).getByTestId('room-object-obj_window');
    expect(window.textContent).toContain('window');
    expect(window.textContent).toContain('white sliding window');
    expect(window.textContent).toContain(t('rc4_room_origin_suggested'));
    expect(window.textContent).toContain(t('rc4_room_undecided'));
    expect(window.textContent).toContain(interpolate(t('rc4_room_order_value'), { n: 1 }));
    expect(window.textContent).toContain(t('rc4_room_wall_n')); // the wall value in words
    expect(window.textContent).toContain(t('rc4_room_not_stated')); // the place on the wall, not stated
    expect(within(screen.getByTestId('room-wall-S')).getByText(t('rc4_room_wall_nothing'))).toBeTruthy();
    expect(screen.getByTestId('room-object-obj_air_conditioner').textContent).toContain(t('rc4_room_in_question'));

    render(
      <LanguageProvider>
        <RoomPlan page={reading('imported') as RoomPage} />
      </LanguageProvider>
    );
    const plan = screen.getByRole('img');
    const label = interpolate(t('rc4_room_plan_label'), { name: ROOM_KEY });
    expect(plan.getAttribute('aria-label')).toBe(label);
    expect(plan.querySelector(':scope > title')?.textContent).toBe(label);
    for (const wall of ['N', 'E', 'S', 'W']) expect(plan.querySelector(`g[data-wall="${wall}"]`)).toBeTruthy();
    // The window is a double line, the door an arc, the others small labelled boxes; all suggested, so dashed.
    expect(plan.querySelectorAll('g[data-object="obj_window"] line')).toHaveLength(2);
    expect(plan.querySelector('g[data-object="obj_door"] path')).toBeTruthy();
    expect(plan.querySelector('g[data-object="obj_bed"] rect')?.getAttribute('stroke-dasharray')).toBe('3 2');
    expect(plan.querySelector('g[data-object="obj_bed"] text')?.textContent).toBe('bed');

    // No code reaches the owner.
    const text = screen.getByTestId('room-record-body').textContent ?? '';
    for (const code of ['OBJECT_NOT_DECIDED', 'OPEN_QUESTION', 'obj_', 'q_count', 'air_conditioner', 'suggested', 'unknown']) {
      expect(text).not.toContain(code);
    }
  });

  it('draws decided things solid', async () => {
    render(
      <LanguageProvider>
        <RoomPlan page={reading('approvable') as RoomPage} />
      </LanguageProvider>
    );
    const bed = screen.getByRole('img').querySelector('g[data-object="obj_bed"] rect');
    expect(bed?.getAttribute('stroke-dasharray')).toBeNull();
    cleanup();
    routes.record = [ok(reading('approvable'))];
    await openPage();
    expect(screen.getByTestId('room-object-obj_bed').textContent).toContain(t('rc4_room_origin_design'));
  });

  it('asks the count question with both air conditioners, none ticked, and keeps the ticked one', async () => {
    await openPage();
    const question = screen.getByTestId('room-question-q_count_air_conditioner');
    const boxes = within(question).getAllByRole('checkbox') as HTMLInputElement[];
    expect(boxes).toHaveLength(2);
    expect(boxes.every((box) => !box.checked)).toBe(true);
    expect(question.textContent).toContain(interpolate(t('rc4_room_question_unit'), { name: 'air conditioner', wall: t('rc4_room_wall_w') }));
    expect(question.textContent).toContain(interpolate(t('rc4_room_question_unit'), { name: 'air conditioner', wall: t('rc4_room_wall_e') }));
    const keep = within(question).getByText(t('rc4_room_question_keep')) as HTMLButtonElement;
    expect(keep.disabled).toBe(true);

    routes.post = [ok({ ok: true })];
    routes.record = [ok(reading('answered'))];
    fireEvent.click(screen.getByTestId('room-question-unit-obj_air_conditioner'));
    fireEvent.click(keep);
    await waitFor(() => expect(screen.queryByTestId('room-question-q_count_air_conditioner')).toBeNull());
    const [sent] = posts();
    expect(sent.url).toBe('/api/rc4-room-records/answer-count');
    expect(sent.body).toEqual({
      projectId: 'p1',
      roomKey: ROOM_KEY,
      requestId: expect.stringMatching(/^rq_[A-Za-z0-9_-]{8,61}$/),
      decisions: 1,
      questionId: 'q_count_air_conditioner',
      keep: ['obj_air_conditioner'],
    });
    expect(recordReads().length).toBeGreaterThanOrEqual(2);
    expect(screen.getByTestId('room-record-notice').textContent).toBe(t('rc4_room_saved'));
  });

  it('accepts one wall with only the wall and the decisions read; a wall with nothing to accept is disabled', async () => {
    await openPage();
    expect((screen.getByTestId('room-wall-accept-S') as HTMLButtonElement).disabled).toBe(true);
    routes.post = [ok({ ok: true })];
    fireEvent.click(screen.getByTestId('room-wall-accept-N'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toEqual({
      url: '/api/rc4-room-records/accept-wall',
      body: { projectId: 'p1', roomKey: ROOM_KEY, requestId: expect.any(String), decisions: 1, wall: 'N' },
    });
    await waitFor(() => expect(recordReads()).toHaveLength(2));
  });

  it('while approving is not available (CD-29): the bar is disabled, says so in plain words, and still lists what blocks', async () => {
    await openPage();
    expect(screen.getByTestId('room-decision-unavailable').textContent).toBe(t('rc4_room_not_available'));
    expect((screen.getByTestId('room-decision-reason') as HTMLTextAreaElement).disabled).toBe(true);
    expect(approveButton().disabled).toBe(true);
    expect(discardButton().disabled).toBe(true);
    const blocking = screen.getByTestId('room-blocking').textContent ?? '';
    expect(blocking).toContain(interpolate(t('rc4_room_block_object'), { name: 'window' }));
    expect(blocking).toContain(interpolate(t('rc4_room_block_question'), { name: 'air conditioner' }));
    expect(blocking).not.toContain('OBJECT_NOT_DECIDED');
  });

  it('Approve stays disabled for a version that is not approvable, even when approving is available', async () => {
    routes.record = [ok(reading('imported', ON))];
    await openPage();
    expect(screen.queryByTestId('room-decision-unavailable')).toBeNull();
    typeReason('looks right');
    expect(approveButton().disabled).toBe(true);
    expect(discardButton().disabled).toBe(false);
  });

  it('approves an approvable version with its version, the decisions read and the reason', async () => {
    routes.record = [ok(reading('approvable', ON))];
    await openPage();
    expect(approveButton().disabled).toBe(true); // no reason yet
    typeReason('  every wall checked  ');
    expect(approveButton().disabled).toBe(false);
    routes.post = [ok({ ok: true })];
    routes.record = [ok(reading('approved', ON))];
    fireEvent.click(approveButton());
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toEqual({
      url: '/api/rc4-room-records/approve',
      body: { projectId: 'p1', roomKey: ROOM_KEY, requestId: expect.any(String), decisions: 5, version: 1, reason: 'every wall checked' },
    });
    await waitFor(() =>
      expect(screen.getByTestId('room-record-status').textContent).toContain(interpolate(t('rc4_room_status_approved'), { n: 1 }))
    );
  });

  it('discards the pending version with the reason', async () => {
    routes.record = [ok(reading('imported', ON))];
    await openPage();
    typeReason('wrong room');
    routes.post = [ok({ ok: true })];
    fireEvent.click(discardButton());
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toEqual({
      url: '/api/rc4-room-records/discard',
      body: { projectId: 'p1', roomKey: ROOM_KEY, requestId: expect.any(String), decisions: 1, version: 1, reason: 'wrong room' },
    });
  });

  it.each([
    ['not_available_yet', 409, 'rc4_room_not_available'],
    ['SESSION_REF', 422, 'rc4_room_err_session_ref'],
    ['NOT_APPROVER', 403, 'rc4_room_err_not_approver'],
    ['NOT_APPROVABLE', 422, 'rc4_room_err_not_approvable'],
  ] as const)('words a %s refusal plainly', async (code, status, key) => {
    routes.record = [ok(reading('approvable', ON))];
    await openPage();
    typeReason('ok');
    routes.post = [fail(status, code, 'raw server text')];
    fireEvent.click(approveButton());
    const notice = await screen.findByRole('alert');
    expect(notice.textContent).toBe(t(key));
    expect(document.body.textContent).not.toContain('raw server text');
    expect(document.body.textContent).not.toContain(code);
  });

  it('reads the room again after a STALE refusal and says it changed', async () => {
    await openPage();
    expect(recordReads()).toHaveLength(1);
    routes.post = [fail(409, 'STALE')];
    routes.record = [ok(reading('answered'))];
    fireEvent.click(screen.getByTestId('room-wall-accept-N'));
    await waitFor(() => expect(screen.queryByTestId('room-question-q_count_air_conditioner')).toBeNull());
    expect(recordReads()).toHaveLength(2);
    expect(screen.getByRole('alert').textContent).toBe(t('rc4_room_err_stale'));
  });

  it('renders nothing and reads no record when room records are off (404 room_records_off)', async () => {
    routes.list = [fail(404, 'room_records_off')];
    const { container } = render(
      <LanguageProvider>
        <RoomRecordPage projectId="p1" />
      </LanguageProvider>
    );
    await waitFor(() => expect(calls('/api/rc4-room-records?')).toHaveLength(1));
    await new Promise((r) => setTimeout(r, 0));
    expect(container.textContent).toBe('');
    expect(recordReads()).toHaveLength(0);
  });

  it('renders nothing for a project the room records are not for (403)', async () => {
    routes.list = [fail(403, 'forbidden')];
    const { container } = render(
      <LanguageProvider>
        <RoomRecordPage projectId="p1" />
      </LanguageProvider>
    );
    await waitFor(() => expect(calls('/api/rc4-room-records?')).toHaveLength(1));
    await new Promise((r) => setTimeout(r, 0));
    expect(container.textContent).toBe('');
  });

  it('shows, never hides, another failure of the list, with a retry', async () => {
    routes.list = [fail(500, 'boom'), ok(fixture.list)];
    render(
      <LanguageProvider>
        <RoomRecordPage projectId="p1" />
      </LanguageProvider>
    );
    const alert = await screen.findByTestId('room-record-list-error');
    expect(alert.textContent).toContain(t('rc4_room_error_list'));
    fireEvent.click(within(alert).getByText(t('rc4_room_retry')));
    await waitFor(() => expect(screen.getByTestId('room-record-page')).toBeTruthy());
  });

  it('offers an existing room as suggestions when the project has no record, then opens the new record', async () => {
    routes.list = [ok({ records: [], rooms: fixture.list.rooms }), ok(fixture.list)];
    render(
      <LanguageProvider>
        <RoomRecordPage projectId="p1" />
      </LanguageProvider>
    );
    fireEvent.click(await screen.findByTestId('room-record-toggle'));
    expect(screen.getByTestId('room-record-import').textContent).toContain(t('rc4_room_empty'));
    routes.post = [ok({ roomKey: ROOM_KEY, questions: [], leftOut: [] })];
    fireEvent.click(screen.getByTestId('room-import-env_x-room_x'));
    await waitFor(() => expect(screen.getByTestId('room-wall-N')).toBeTruthy());
    expect(posts()[0]).toEqual({
      url: '/api/rc4-room-records/import',
      body: { projectId: 'p1', envId: 'env_x', roomId: 'room_x', requestId: expect.any(String) },
    });
    expect(recordReads()[0][0]).toBe(`/api/rc4-room-records/record?project_id=p1&room_key=${ROOM_KEY}`);
  });
});

describe('PlacePackPanel (Slice 2): the place pack of a room record', () => {
  const AT = '2026-12-10T10:00:00+07:00';
  const PACK = {
    frameId: 'frm_x',
    room: { polygon: [[0, 0], [4, 0], [4, 3], [0, 3]], height: 2.5, origin: 'design', at: AT },
    openings: [{ openingId: 'door_a', kind: 'door', label: 'front door', leadsTo: 'room_hall', swingInto: 'here', height: 2.1, origin: 'suggested', at: AT }],
    objects: [{ objectId: 'obj_bed', box: [0, 0, 1, 2], z: [0, 0.5], origin: 'design', at: AT }],
    zones: [{ zoneId: 'zone_bed', label: 'the bed', point: [1, 1], leadsTo: null, origin: 'design', at: AT }],
    bindings: [{ assetId: 'BG:L_X', origin: 'design', at: AT }],
    views: [
      { viewId: 'master', imageRef: 'https://cdn/m.png', role: 'master', faces: null, pose: null, peopleCheck: 'pass', origin: 'suggested', at: AT },
      { viewId: 'v_east', imageRef: 'https://cdn/e.png', role: 'view', faces: null, pose: null, peopleCheck: 'fail', origin: 'design', at: AT },
    ],
    items: [{ objectId: 'obj_bed', itemId: 'I_X_BED', origin: 'design', at: AT }],
    suggested: 2,
  };
  const withPack = (pack: unknown = PACK) => ({ ...reading('imported'), pack }) as RoomPage;

  it('shows the layout, the doorway, the pictures with their origin, and the counts, with no raw ID on the surface', async () => {
    routes.record = [ok(withPack())];
    await openPage();
    const panel = screen.getByTestId('place-pack');
    expect(within(panel).getByText(interpolate(t('rc4_pack_left'), { n: '2' }))).toBeTruthy();
    expect(within(panel).getByTestId('place-pack-layout').textContent).toContain(
      interpolate(t('rc4_pack_size'), { w: '4.0', d: '3.0', h: '2.5' }));
    expect(within(panel).getByTestId('place-pack-doorways').textContent).toContain(
      interpolate(t('rc4_pack_door_to'), { place: t('rc4_pack_place_unknown') }));
    expect(within(panel).getByTestId('place-pack-doorways').textContent).toContain('front door');
    expect(within(panel).getAllByTestId('place-pack-view')).toHaveLength(2);
    expect(within(panel).getByText(t('rc4_pack_people_fail'))).toBeTruthy();
    const surface = Array.from(panel.childNodes).filter((n) => (n as Element).tagName !== 'DETAILS').map((n) => n.textContent).join(' ');
    for (const raw of ['room_hall', 'obj_bed', 'I_X_BED', 'BG:L_X', 'zone_bed', 'frm_x']) expect(surface).not.toContain(raw);
  });

  it('accepts one suggested picture with its kind and entry, and accepts all with neither', async () => {
    routes.record = [ok(withPack())];
    await openPage();
    routes.post = [ok({ ok: true })];
    const master = within(screen.getByTestId('place-pack')).getAllByTestId('place-pack-view')[0];
    fireEvent.click(within(master).getByText(t('rc4_pack_accept_picture')));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toEqual({
      url: '/api/rc4-room-records/pack',
      body: { projectId: 'p1', roomKey: ROOM_KEY, requestId: expect.any(String), decisions: 1, action: 'accept', kind: 'views', entryId: 'master' },
    });
    await waitFor(() => expect(recordReads()).toHaveLength(2));
    fireEvent.click(screen.getByText(t('rc4_pack_accept_all')));
    await waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[1].body).toEqual({ projectId: 'p1', roomKey: ROOM_KEY, requestId: expect.any(String), decisions: 1, action: 'accept_all', kind: '', entryId: '' });
  });

  it('a designed entry offers no accept, and a pack with nothing suggested offers no accept-all', async () => {
    routes.record = [ok(withPack({ ...PACK, suggested: 0, openings: [], views: [{ ...PACK.views[1] }] }))];
    await openPage();
    const panel = screen.getByTestId('place-pack');
    expect(within(panel).getByText(t('rc4_pack_done'))).toBeTruthy();
    expect(within(panel).queryByText(t('rc4_pack_accept'))).toBeNull();
    expect(within(panel).queryByText(t('rc4_pack_accept_all'))).toBeNull();
  });

  it('never offers to accept pictures in bulk: with only a picture left, each picture is accepted alone (review M1)', async () => {
    routes.record = [ok(withPack({ ...PACK, suggested: 1, openings: [] }))];
    await openPage();
    const panel = screen.getByTestId('place-pack');
    expect(within(panel).queryByText(t('rc4_pack_accept_all'))).toBeNull();
    expect(within(panel).getByText(t('rc4_pack_accept_picture'))).toBeTruthy();
  });

  it('shows every entry on its own: the furniture by name and size, the spots, the links (review H5)', async () => {
    routes.record = [ok(withPack())];
    await openPage();
    const panel = screen.getByTestId('place-pack');
    expect(within(panel).getByTestId('place-pack-furniture').textContent).toContain(
      interpolate(t('rc4_pack_box'), { w: '1.0', d: '2.0', h: '0.5' }));
    expect(within(panel).getByTestId('place-pack-spots').textContent).toContain('the bed');
    expect(within(panel).getByTestId('place-pack-links').textContent).toContain(t('rc4_pack_binding_row'));
  });

  it("swaps which way a door opens as the owner's own design", async () => {
    routes.record = [ok(withPack())];
    await openPage();
    routes.post = [ok({ ok: true })];
    fireEvent.click(within(screen.getByTestId('place-pack-doorways')).getByText(t('rc4_pack_swing_flip')));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0].url).toBe('/api/rc4-room-records/pack-set');
    expect(posts()[0].body).toMatchObject({ kind: 'openings', value: { openingId: 'door_a', swingInto: 'room_hall' } });
    expect(posts()[0].body.value).not.toHaveProperty('origin');
  });

  it('is not shown for a record without a pack', async () => {
    await openPage();
    expect(screen.queryByTestId('place-pack')).toBeNull();
  });

  it('names what still blocks the place pack in plain words, never its code', async () => {
    const blocking = [{ code: 'PACK_NO_MASTER' }, { code: 'PACK_NOT_DECIDED', kind: 'views', id: 'master' },
      { code: 'PACK_NO_PICTURE' }, { code: 'PACK_VIEW_PEOPLE', id: 'v_east' }];
    routes.record = [ok({ ...withPack(), blocking, approvable: false })];
    await openPage();
    const text = screen.getByTestId('room-blocking').textContent ?? '';
    for (const key of ['rc4_pack_block_master', 'rc4_pack_block_suggested', 'rc4_pack_block_picture', 'rc4_pack_block_people'] as const) {
      expect(text).toContain(t(key));
    }
    expect(text).not.toContain('PACK_');
  });

  it('brings a measured layout in, making a new connected place first (review H5)', async () => {
    routes.record = [ok({ ...withPack(), available: ON })];
    const sources = { sources: [{ placeKey: 'BG:L_X', rooms: [{ worldRoomId: 'studio', label: 'studio' }, { worldRoomId: 'corridor', label: 'corridor' }] }] };
    const realFetch = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((url: string, init?: RequestInit) =>
      String(url).startsWith('/api/rc4-room-records/pack-sources?')
        ? Promise.resolve({ ok: true, status: 200, json: async () => sources })
        : realFetch(url, init));
    await openPage();
    fireEvent.click(screen.getByText(t('rc4_pack_import_open')));
    const select = await screen.findByTestId('pack-import-room');
    fireEvent.change(select, { target: { value: 'BG:L_X|studio' } });
    fireEvent.change(screen.getByTestId('pack-import-link-corridor'), { target: { value: '__create__' } });
    routes.post = [ok({ roomKey: 'room_space_new' }), ok({ ok: true })];
    fireEvent.click(screen.getByTestId('pack-import-submit'));
    await waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[0]).toEqual({ url: '/api/rc4-room-records/new-space', body: { projectId: 'p1', name: 'corridor', requestId: expect.any(String) } });
    expect(posts()[1].url).toBe('/api/rc4-room-records/pack-import');
    expect(posts()[1].body).toMatchObject({ placeKey: 'BG:L_X', worldRoomId: 'studio', linked: { corridor: 'room_space_new' } });
  });

  it('offers no import where the place pack cannot be decided', async () => {
    routes.record = [ok(withPack())];
    await openPage();
    expect(screen.queryByTestId('pack-import')).toBeNull();
  });

  it('asks for no room layout where there is none: no plan, no start, no import (owner, 18 Dec 2026)', async () => {
    routes.record = [ok({ ...reading('imported'), available: ON })];
    await openPage();
    for (const id of ['pack-edit-start', 'pack-import', 'world-builder', 'place-pack']) expect(screen.queryByTestId(id)).toBeNull();
    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.queryByText(t('rc4_room_old_layout'))).toBeNull();
  });

  it('keeps a layout made earlier, folded', async () => {
    routes.record = [ok({ ...withPack(), available: ON })];
    await openPage();
    expect(screen.getByRole('button', { name: new RegExp(t('rc4_room_old_layout').slice(0, 8)) }).getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByTestId('world-builder')).toBeTruthy();
  });

  it('sets the size and adds a picture with its camera as the owner design (re-review R-1)', async () => {
    routes.record = [ok({ ...withPack(), available: ON })];
    await openPage();
    routes.post = [ok({ ok: true }), ok({ ok: true })];
    for (const [k, val] of [['sw', '4'], ['sd', '3'], ['sh', '2.4']]) fireEvent.change(screen.getByTestId(`pack-edit-${k}`), { target: { value: val } });
    fireEvent.click(screen.getByTestId('pack-edit-size-save'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({ url: '/api/rc4-room-records/pack-set',
      body: { kind: 'room', value: { polygon: [[0, 0], [4, 0], [4, 3], [0, 3]], height: 2.4 } } });
    await waitFor(() => expect(recordReads()).toHaveLength(2));
    fireEvent.change(screen.getByTestId('pack-edit-pref'), { target: { value: 'https://cdn.example/mithril/p1/b/south.webp' } });
    for (const [k, val] of [['px', '2'], ['py', '2.7'], ['pz', '1.4'], ['pyaw', '180'], ['phfov', '70']]) {
      fireEvent.change(screen.getByTestId(`pack-edit-${k}`), { target: { value: val } });
    }
    fireEvent.click(screen.getByTestId('pack-edit-picture-save'));
    await waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[1].body).toMatchObject({ kind: 'views', value: { imageRef: 'https://cdn.example/mithril/p1/b/south.webp',
      role: 'view', pose: { x: 2, y: 2.7, z: 1.4, yaw: 180, hfov: 70 }, peopleCheck: null } });
    expect(posts()[1].body.value.pose).not.toHaveProperty('back');
  });

  it('keeps how far behind its camera a picture was drawn from', async () => {
    routes.record = [ok({ ...withPack(), available: ON })];
    await openPage();
    routes.post = [ok({ ok: true })];
    fireEvent.change(screen.getByTestId('pack-edit-pref'), { target: { value: 'https://cdn.example/mithril/p1/b/south.webp' } });
    for (const [k, val] of [['px', '4.1'], ['py', '1.35'], ['pz', '1.4'], ['pyaw', '180'], ['phfov', '75'], ['pback', '2.05']]) {
      fireEvent.change(screen.getByTestId(`pack-edit-${k}`), { target: { value: val } });
    }
    fireEvent.click(screen.getByTestId('pack-edit-picture-save'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0].body.value.pose).toEqual({ x: 4.1, y: 1.35, z: 1.4, yaw: 180, hfov: 75, back: 2.05 });
  });

  it('sends nothing for an incomplete form', async () => {
    routes.record = [ok({ ...withPack(), available: ON })];
    await openPage();
    fireEvent.change(screen.getByTestId('pack-edit-sw'), { target: { value: '4' } });
    fireEvent.click(screen.getByTestId('pack-edit-size-save'));
    fireEvent.click(screen.getByTestId('pack-edit-picture-save'));
    expect(posts()).toHaveLength(0);
  });

  it('makes a hand-built place a story background chosen by name (re-review N-2)', async () => {
    routes.record = [ok({ ...withPack(), available: ON })];
    const realFetch = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((url: string, init?: RequestInit) =>
      String(url).startsWith('/api/rc4-room-records/pack-sources?')
        ? Promise.resolve({ ok: true, status: 200, json: async () => ({ sources: [], backgrounds: [{ assetId: 'BG:L_X', name: 'the studio' }] }) })
        : realFetch(url, init));
    await openPage();
    fireEvent.click(screen.getByTestId('pack-edit-bg-load'));
    const select = await screen.findByTestId('pack-edit-bg');
    expect(select.textContent).toContain('the studio');
    expect(select.textContent).not.toContain('BG:L_X');
    fireEvent.change(select, { target: { value: 'BG:L_X' } });
    routes.post = [ok({ ok: true })];
    fireEvent.click(screen.getByTestId('pack-edit-bg-save'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({ url: '/api/rc4-room-records/pack-set', body: { kind: 'bindings', value: { assetId: 'BG:L_X' } } });
  });
});
