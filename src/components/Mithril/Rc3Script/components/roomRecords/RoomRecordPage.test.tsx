// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { RoomPage } from '@/lib/rc4/roomRecords';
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
    routes.record = [ok(reading('approvable'))];
    await openPage();
    const bed = screen.getByRole('img').querySelector('g[data-object="obj_bed"] rect');
    expect(bed?.getAttribute('stroke-dasharray')).toBeNull();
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

  it('shows, never hides, another failure of the list, with a retry', async () => {
    routes.list = [fail(403, 'not_opted_in'), ok(fixture.list)];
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
