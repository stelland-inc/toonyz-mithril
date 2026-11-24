// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { invalidateProjectRooms } from '../hooks/useProjectRooms';
import { RoomReviewPanel } from './RoomReviewPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const CHECKS = ['CONN_MISALIGNED', 'ROOM_OVERLAP', 'ENV_VIEW_CONFLICT', 'ENV_OBJECT_UNSEEN'].map((code) => ({
  code,
  status: 'not_computable',
  reason: `${code} cannot run yet`,
  items: [],
}));

const ROOMS = {
  projectId: 'p1',
  roots: ['series/S1', 'projects/p1'],
  rooms: [{ backgroundId: 'bg1', root: 'series/S1', envId: 'env_1', roomId: 'room_1', state: 'draft', roomApproval: 'draft', roomName: { en: 'Host bedroom' } }],
};

function makeReview(patch: Record<string, unknown> = {}) {
  return {
    root: 'series/S1', envId: 'env_1', roomId: 'room_1', ownerId: 'u1', canDecide: true, decisionVersion: 2, frozen: false,
    allowedActions: ['select_master', 'approve', 'revert'],
    room: {
      roomId: 'room_1', name: { en: 'Host bedroom' }, currentVersion: 2, pendingVersion: null, decisionVersion: 2,
      approval: { state: 'draft' },
      masterSelection: { state: 'selected', group: 'A', candidates: ['A', 'B'], recommendation: { group: 'A', status: 'accepted' } },
      reviewChecklist: null,
    },
    currentVersion: { version: 2, kind: 'master_selection', basedOn: 1 },
    pendingVersion: null,
    views: [{ viewId: 'v1', evidenceGroup: 'A', imageRef: 'https://cdn/a.png' }, { viewId: 'v2', evidenceGroup: 'B', imageRef: null }],
    decisions: [
      { n: 1, kind: 'recommend', by: 'script:x', at: '2026-11-15', reason: 'recommend A' },
      { n: 2, kind: 'select_master', by: 'owner:u1', at: '2026-11-15', reason: 'pick A' },
    ],
    evidence: { A: {}, B: {} },
    checks: { current: CHECKS, pending: null },
    reviewChecklist: null,
    approvedBeforeChecklist: false,
    impact: { projects: ['p1'], scenes: 4, shots: 30, staleFrames: null, staleClips: null, resolvesThroughRoom: false },
    ...patch,
  };
}

type Reply = { status: number; body: unknown } | Error;
const routes: { rooms: Reply[]; room: Reply[]; decide: Reply[] } = { rooms: [], room: [], decide: [] };
const fetchMock = vi.fn();
const ok = (body: unknown): Reply => ({ status: 200, body });
const fail = (status: number, body: unknown): Reply => ({ status, body });

function answer(queue: Reply[], fallback: Reply) {
  const next = queue.length > 1 ? queue.shift()! : (queue[0] ?? fallback);
  if (next instanceof Error) return Promise.reject(next);
  return Promise.resolve({ ok: next.status < 400, status: next.status, json: async () => next.body });
}

beforeEach(() => {
  invalidateProjectRooms();
  routes.rooms = [ok(ROOMS)];
  routes.room = [ok(makeReview())];
  routes.decide = [];
  fetchMock.mockReset();
  fetchMock.mockImplementation((url: string) => {
    if (url.startsWith('/api/rc3-bible/project-rooms')) return answer(routes.rooms, ok(ROOMS));
    if (url.startsWith('/api/rc3-bible/room')) return answer(routes.room, ok(makeReview()));
    if (url === '/api/rc3-bible/decisions') return answer(routes.decide, fail(500, { error: 'no reply set' }));
    throw new Error(`unexpected ${url}`);
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const calls = (prefix: string) => fetchMock.mock.calls.filter(([url]) => String(url).startsWith(prefix));
const posted = () => calls('/api/rc3-bible/decisions').map(([, init]) => JSON.parse(init.body));

function renderPanel(backgroundId = 'bg1') {
  return render(
    <LanguageProvider>
      <RoomReviewPanel projectId="p1" backgroundId={backgroundId} />
    </LanguageProvider>
  );
}

async function openPanel(backgroundId = 'bg1') {
  renderPanel(backgroundId);
  await waitFor(() => expect(screen.getByTestId(`room-review-chips`)).toBeTruthy());
  fireEvent.click(screen.getByTestId(`room-review-toggle-${backgroundId}`));
  await waitFor(() => expect(screen.getByTestId('room-review-status')).toBeTruthy());
}

function fillChecklist(issue?: { item: string; note: string }) {
  for (const item of ['structure', 'connectivity', 'objects', 'spatialConsistency', 'views']) {
    const label = t(`rc3_bible_item_${item}` as Parameters<typeof translate>[0]);
    const choice = issue?.item === item ? t('rc3_bible_issue') : t('rc3_bible_ok');
    fireEvent.click(screen.getByLabelText(`${label}: ${choice}`));
  }
  if (issue) {
    const label = t(`rc3_bible_item_${issue.item}` as Parameters<typeof translate>[0]);
    fireEvent.change(screen.getByLabelText(`${label}: ${t('rc3_bible_issue_note')}`), { target: { value: issue.note } });
  }
}

const submitButton = () => screen.getByTestId('room-review-submit') as HTMLButtonElement;
const reason = (text: string) => fireEvent.change(screen.getByLabelText(t('rc3_bible_reason')), { target: { value: text } });

describe('RoomReviewPanel (RC4 E2-3)', () => {
  // --- when it shows -------------------------------------------------------------------------------------------------

  it('renders nothing when the review is off here (404 not_found)', async () => {
    routes.rooms = [fail(404, { error: 'The Background Bible review is not enabled here', code: 'not_found' })];
    renderPanel();
    await waitFor(() => expect(calls('/api/rc3-bible/project-rooms')).toHaveLength(1));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId('room-review-bg1')).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(document.body.textContent).toBe('');
    expect(calls('/api/rc3-bible/room')).toHaveLength(0);
  });

  it('renders nothing for a background bound to no room', async () => {
    renderPanel('bg_unbound');
    await waitFor(() => expect(calls('/api/rc3-bible/project-rooms')).toHaveLength(1));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId('room-review-bg_unbound')).toBeNull();
    expect(document.body.textContent).toBe('');
    expect(calls('/api/rc3-bible/room')).toHaveLength(0);
  });

  it.each([
    ['a server error', fail(500, { error: 'boom' })],
    ['a 404 without the not_found code', fail(404, { error: 'Not Found' })],
    ['a refusal', fail(403, { error: 'no', code: 'not_owner' })],
    ['no answer', new TypeError('Failed to fetch')],
  ])('shows, never hides, %s on the project rooms', async (_label, reply) => {
    routes.rooms = [reply as Reply, ok(ROOMS)];
    renderPanel();
    const alert = await screen.findByTestId('room-review-rooms-error-bg1');
    expect(alert.textContent).toContain(t('rc3_bible_error_rooms'));
    fireEvent.click(screen.getByText(t('rc3_bible_retry')));
    await waitFor(() => expect(screen.getByTestId('room-review-bg1')).toBeTruthy());
  });

  it('reads the project rooms once for every row of the Sheets view', async () => {
    routes.rooms = [ok({ ...ROOMS, rooms: [...ROOMS.rooms, { ...ROOMS.rooms[0], backgroundId: 'bg2', roomId: 'room_2' }] })];
    render(
      <LanguageProvider>
        <RoomReviewPanel projectId="p1" backgroundId="bg1" />
        <RoomReviewPanel projectId="p1" backgroundId="bg2" />
      </LanguageProvider>
    );
    await waitFor(() => expect(screen.getByTestId('room-review-bg2')).toBeTruthy());
    expect(calls('/api/rc3-bible/project-rooms')).toHaveLength(1);
  });

  // --- what it shows -------------------------------------------------------------------------------------------------

  it('shows the state collapsed, then the versions, checks, checklist and log when opened', async () => {
    await openPanel();
    const chips = screen.getByTestId('room-review-chips').textContent ?? '';
    expect(chips).toContain(t('rc3_bible_state_draft'));
    expect(chips).toContain(interpolate(t('rc3_bible_active_version'), { n: 2 }));
    expect(chips).toContain(interpolate(t('rc3_bible_master'), { group: 'A' }));
    expect(screen.getByTestId('room-review-toggle-bg1').getAttribute('aria-expanded')).toBe('true');
    const checks = screen.getByTestId('room-review-checks-current');
    expect(checks.textContent).toContain(t('rc3_bible_check_not_computable'));
    expect(checks.textContent).toContain('ENV_OBJECT_UNSEEN cannot run yet');
    expect(checks.textContent).not.toContain(t('rc3_bible_check_clear'));
    expect(screen.getByTestId('room-review-checklist').textContent).toContain(t('rc3_bible_checklist_none'));
    expect(screen.getByTestId('room-review-log').textContent).toContain('2. select_master');
    expect(screen.queryByTestId('room-review-pending-chip')).toBeNull();
    expect(screen.queryByTestId('room-review-checks-pending')).toBeNull();
  });

  it('shows the pending version, its checks and impact, and approves that version', async () => {
    routes.room = [
      ok(makeReview({
        allowedActions: ['approve_change', 'revert'],
        room: { ...makeReview().room, approval: { state: 'approved', version: 2 }, pendingVersion: 3 },
        pendingVersion: { version: 3, kind: 'correction', basedOn: 2, impact: { projects: ['p1'], scenes: 4, shots: 30, staleFrames: null } },
        checks: { current: CHECKS, pending: CHECKS },
      })),
    ];
    await openPanel();
    expect(screen.getByTestId('room-review-pending-chip').textContent).toBe(interpolate(t('rc3_bible_pending_version'), { n: 3 }));
    expect(screen.getByTestId('room-review-checks-pending')).toBeTruthy();
    expect(screen.getByTestId('room-review-impact').textContent).toContain(t('rc3_bible_impact_unmeasured'));
    fireEvent.click(screen.getByText(t('rc3_bible_action_approve_change')));
    fillChecklist();
    reason('the desk wall is right');
    routes.decide = [ok({ decision: { n: 3, kind: 'approve_change' }, decisionVersion: 3, unchanged: false, replayed: false })];
    fireEvent.click(submitButton());
    await waitFor(() => expect(posted()).toHaveLength(1));
    expect(posted()[0]).toMatchObject({ action: 'approve_change', version: 3, expectedDecisionVersion: 2 });
  });

  it('marks a room approved before the checklist existed', async () => {
    routes.room = [ok(makeReview({ approvedBeforeChecklist: true, room: { ...makeReview().room, approval: { state: 'approved', version: 2 } } }))];
    await openPanel();
    expect(screen.getByTestId('room-review-before-checklist')).toBeTruthy();
  });

  it('shows an empty state when the room is gone, and a retryable error when it cannot load', async () => {
    routes.room = [fail(404, { error: 'no such room', code: 'not_found' })];
    renderPanel();
    await waitFor(() => expect(screen.getByTestId('room-review-toggle-bg1')).toBeTruthy());
    fireEvent.click(screen.getByTestId('room-review-toggle-bg1'));
    expect(await screen.findByTestId('room-review-empty')).toBeTruthy();
    cleanup();
    invalidateProjectRooms();
    routes.room = [fail(500, { error: 'boom' }), ok(makeReview())];
    renderPanel();
    await waitFor(() => expect(screen.getByTestId('room-review-toggle-bg1')).toBeTruthy());
    fireEvent.click(screen.getByTestId('room-review-toggle-bg1'));
    expect(await screen.findByTestId('room-review-error')).toBeTruthy();
    fireEvent.click(screen.getByText(t('rc3_bible_retry')));
    await waitFor(() => expect(screen.getByTestId('room-review-status')).toBeTruthy());
  });

  // --- who may decide ------------------------------------------------------------------------------------------------

  it('offers the owner exactly the actions the server allows, and never propose_change', async () => {
    routes.room = [ok(makeReview({ allowedActions: ['select_master', 'approve', 'revert', 'propose_change'] }))];
    await openPanel();
    const actions = screen.getByTestId('room-review-actions').textContent ?? '';
    expect(actions).toContain(t('rc3_bible_action_select_master'));
    expect(actions).toContain(t('rc3_bible_action_approve'));
    expect(actions).toContain(t('rc3_bible_action_revert'));
    expect(actions).not.toContain(t('rc3_bible_action_approve_change'));
    expect(actions).not.toContain(t('rc3_bible_action_reject_recommendation'));
    expect(screen.getAllByRole('button').some((b) => /propose/i.test(b.textContent ?? ''))).toBe(false);
  });

  it('is read-only for a non-owner', async () => {
    routes.room = [ok(makeReview({ canDecide: false, allowedActions: [] }))];
    await openPanel();
    expect(screen.getByTestId('room-review-read-only').textContent).toBe(t('rc3_bible_read_only'));
    expect(screen.queryByTestId('room-review-actions')).toBeNull();
  });

  it('switches to read-only when the server refuses the owner (403)', async () => {
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_select_master')));
    fireEvent.click(screen.getByRole('radio', { name: interpolate(t('rc3_bible_group'), { group: 'B' }) }));
    reason('B fits');
    routes.decide = [fail(403, { error: 'no', code: 'not_owner' })];
    fireEvent.click(submitButton());
    expect((await screen.findByTestId('room-review-forbidden')).textContent).toContain(t('rc3_bible_read_only'));
  });

  // --- the freeze (E2-D1) --------------------------------------------------------------------------------------------

  it('shows a frozen room and offers none of the four frozen actions', async () => {
    routes.room = [
      ok(makeReview({
        frozen: true,
        allowedActions: ['select_master', 'approve', 'approve_change', 'revert', 'reject_recommendation'],
        room: { ...makeReview().room, masterSelection: { ...makeReview().room.masterSelection, recommendation: { group: 'A', status: 'provisional' } } },
      })),
    ];
    await openPanel();
    expect(screen.getByTestId('room-review-frozen-banner').textContent).toBe(t('rc3_bible_frozen_banner'));
    expect(screen.getByTestId('room-review-frozen-chip')).toBeTruthy();
    const actions = screen.getByTestId('room-review-actions').textContent ?? '';
    expect(actions).toBe(t('rc3_bible_action_reject_recommendation'));
    expect(posted()).toHaveLength(0);
  });

  it('shows the freeze when the server refuses a decision as frozen, and reloads the review', async () => {
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_select_master')));
    fireEvent.click(screen.getByRole('radio', { name: interpolate(t('rc3_bible_group'), { group: 'B' }) }));
    reason('B fits');
    routes.decide = [fail(409, { error: 'frozen', code: 'ROOM_FROZEN' })];
    routes.room = [ok(makeReview({ frozen: true }))];
    fireEvent.click(submitButton());
    expect((await screen.findByTestId('room-review-frozen')).textContent).toContain(t('rc3_bible_frozen_refused'));
    await waitFor(() => expect(screen.getByTestId('room-review-frozen-banner')).toBeTruthy());
  });

  // --- the checklist (E2-1 Q2) and the confirmation (Q9) ----------------------------------------------------------

  it('approves only with a complete checklist, after a confirmation, with a fresh request id', async () => {
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_approve')));
    reason('layout checked');
    expect(submitButton().disabled).toBe(true);
    expect(screen.getByTestId('checklist-missing')).toBeTruthy();
    fillChecklist({ item: 'views', note: '' });
    expect(submitButton().disabled).toBe(true); // an issue without a note
    expect(screen.getByText(t('rc3_bible_checklist_note_required'))).toBeTruthy();
    fireEvent.change(screen.getByLabelText(`${t('rc3_bible_item_views')}: ${t('rc3_bible_issue_note')}`), {
      target: { value: 'S wall has no view' },
    });
    expect(submitButton().disabled).toBe(false);
    fireEvent.click(submitButton());
    expect(posted()).toHaveLength(0); // the confirmation comes first
    routes.decide = [ok({ decision: { n: 3, kind: 'approve' }, decisionVersion: 3, unchanged: false, replayed: false })];
    routes.room = [ok(makeReview({ decisionVersion: 3, room: { ...makeReview().room, approval: { state: 'approved', version: 2 } } }))];
    fireEvent.click(await screen.findByTestId('room-review-confirm'));
    await waitFor(() => expect(posted()).toHaveLength(1));
    const body = posted()[0];
    expect(body).toMatchObject({
      root: 'series/S1', envId: 'env_1', roomId: 'room_1', action: 'approve', expectedDecisionVersion: 2, reason: 'layout checked',
      checklist: { structure: 'ok', connectivity: 'ok', objects: 'ok', spatialConsistency: 'ok', views: { status: 'issue', note: 'S wall has no view' } },
    });
    expect(body.requestId).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(body).not.toHaveProperty('overrideReason'); // no check is open
    expect((await screen.findByTestId('room-review-success')).textContent).toBe(interpolate(t('rc3_bible_success'), { n: 3 }));
    await waitFor(() => expect(calls('/api/rc3-bible/room')).toHaveLength(2)); // the review reloads
    await waitFor(() => expect(calls('/api/rc3-bible/project-rooms')).toHaveLength(2)); // and the rows' rooms
  });

  it('shows the server refusing a checklist, and keeps the form', async () => {
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_approve')));
    fillChecklist();
    reason('checked');
    routes.decide = [fail(422, { error: 'CHECKLIST_VERSION: for version 1', code: 'CHECKLIST_VERSION' })];
    fireEvent.click(submitButton());
    fireEvent.click(await screen.findByTestId('room-review-confirm'));
    const banner = await screen.findByTestId('room-review-invalid');
    expect(banner.textContent).toContain(t('rc3_bible_err_checklist_version'));
    expect((screen.getByLabelText(t('rc3_bible_reason')) as HTMLTextAreaElement).value).toBe('checked');
  });

  it('asks to confirm a revert to a chosen decision', async () => {
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_revert')));
    fireEvent.change(screen.getByLabelText(t('rc3_bible_revert_to')), { target: { value: '1' } });
    reason('back to the recommendation');
    fireEvent.click(submitButton());
    expect(await screen.findByText(interpolate(t('rc3_bible_confirm_revert'), { n: '1' }))).toBeTruthy();
    routes.decide = [ok({ decision: { n: 3, kind: 'revert' }, decisionVersion: 3, unchanged: false, replayed: false })];
    fireEvent.click(screen.getByTestId('room-review-confirm'));
    await waitFor(() => expect(posted()).toHaveLength(1));
    expect(posted()[0]).toMatchObject({ action: 'revert', to: 1, expectedDecisionVersion: 2 });
  });

  // --- conflict and idempotency (E2-2 Q5, Q6; safeguard 7) ----------------------------------------------------------

  it('on a 409 conflict: one POST only, the form kept, blocked until reload, then a new request id and version', async () => {
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_select_master')));
    fireEvent.click(screen.getByRole('radio', { name: interpolate(t('rc3_bible_group'), { group: 'B' }) }));
    reason('B matches the script');
    routes.decide = [fail(409, { error: 'stale', code: 'decision_conflict', currentDecisionVersion: 4 })];
    fireEvent.click(submitButton());
    const banner = await screen.findByTestId('room-review-conflict');
    expect(banner.getAttribute('role')).toBe('alert');
    expect(banner.textContent).toContain(interpolate(t('rc3_bible_conflict'), { n: 4 }));
    await new Promise((r) => setTimeout(r, 0));
    expect(posted()).toHaveLength(1); // never re-sent on its own
    expect((screen.getByLabelText(t('rc3_bible_reason')) as HTMLTextAreaElement).value).toBe('B matches the script');
    expect(submitButton().disabled).toBe(true);
    const first = posted()[0];

    routes.room = [ok(makeReview({ decisionVersion: 4 }))];
    fireEvent.click(screen.getByTestId('room-review-reload'));
    await waitFor(() => expect(screen.queryByTestId('room-review-conflict')).toBeNull());
    expect(submitButton().disabled).toBe(false);
    routes.decide = [ok({ decision: { n: 5, kind: 'select_master' }, decisionVersion: 5, unchanged: false, replayed: false })];
    fireEvent.click(submitButton());
    await waitFor(() => expect(posted()).toHaveLength(2));
    const second = posted()[1];
    expect(second.expectedDecisionVersion).toBe(4);
    expect(second.requestId).not.toBe(first.requestId);
    expect(second).toMatchObject({ action: 'select_master', group: 'B', reason: 'B matches the script' });
  });

  it.each([
    ['no answer', new TypeError('Failed to fetch')],
    ['503 busy', fail(503, { error: 'busy', code: 'bible_busy' })],
  ])('after %s, Try again sends the same request id and body, and a replay counts as success', async (_label, first) => {
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_select_master')));
    fireEvent.click(screen.getByRole('radio', { name: interpolate(t('rc3_bible_group'), { group: 'B' }) }));
    reason('B fits');
    routes.decide = [first as Reply, ok({ decision: { n: 3, kind: 'select_master' }, decisionVersion: 3, unchanged: false, replayed: true })];
    fireEvent.click(submitButton());
    expect(await screen.findByTestId('room-review-retryable')).toBeTruthy();
    expect(submitButton().disabled).toBe(true); // no new decision while this one has no answer
    fireEvent.click(screen.getByTestId('room-review-try-again'));
    expect((await screen.findByTestId('room-review-success')).textContent).toBe(interpolate(t('rc3_bible_success'), { n: 3 }));
    expect(posted()).toHaveLength(2);
    expect(posted()[1]).toEqual(posted()[0]);
  });

  // --- responsive ----------------------------------------------------------------------------------------------------

  it('stacks the master choice on small screens and widens it on larger ones', async () => {
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_select_master')));
    const grid = screen.getByTestId('master-group-A').parentElement as HTMLElement;
    expect(grid.className).toContain('grid-cols-1');
    expect(grid.className).toContain('sm:grid-cols-2');
    expect(grid.className).toContain('md:grid-cols-4');
    expect(screen.getByTestId('master-group-B').textContent).toContain(t('rc3_bible_no_views'));
  });
});

// --- RC4 E2-4: the wall-order editor in the panel ------------------------------------------------------------------

const OBJECTS = [
  { objectId: 'obj_window', name: 'window', category: 'structural', permanence: 'fixed', against: 'N', order: 1, continuityEssential: true },
  { objectId: 'obj_desk', name: 'desk', category: 'furniture', permanence: 'movable', against: 'N', order: 2, continuityEssential: true },
  { objectId: 'obj_door', name: 'door', category: 'structural', permanence: 'fixed', against: 'N', order: 3, continuityEssential: true },
];
const ZONES = [{ zoneId: 'z_door', anchors: ['obj_door'], wall: 'N', boundary: true }];

function layoutReview(patch: Record<string, unknown> = {}, version = 2, objects = OBJECTS) {
  return makeReview({
    currentVersion: { version, kind: 'correction', basedOn: version - 1, objects, zones: ZONES },
    ...patch,
  });
}

const approvedRoom = { ...makeReview().room, approval: { state: 'approved', version: 2 } };
const moveUp = (name: string) => fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_move_up'), { name })));

describe('RoomReviewPanel object editing (RC4 E2-4)', () => {
  it('shows the objects by wall, anchors included, and an empty layout as such', async () => {
    routes.room = [ok(layoutReview())];
    await openPanel();
    const north = screen.getByTestId('layout-slot-N').textContent ?? '';
    expect(north).toContain('1.window');
    expect(north).toContain(t('rc3_bible_layout_anchored'));
    cleanup();
    invalidateProjectRooms();
    routes.room = [ok(layoutReview({}, 2, []))];
    await openPanel();
    expect(screen.getByTestId('room-review-layout-empty')).toBeTruthy();
  });

  it('shows what a pending version would change', async () => {
    routes.room = [
      ok(layoutReview({
        room: { ...approvedRoom, pendingVersion: 3 },
        pendingVersion: {
          version: 3, kind: 'correction', basedOn: 2, objects: [OBJECTS[1], OBJECTS[0], OBJECTS[2]].map((o, i) => ({ ...o, order: i + 1 })),
          zones: ZONES, changes: [{ objectId: 'obj_desk', change: 'reordered', from: 2, to: 1 }],
        },
        allowedActions: ['approve_change', 'withdraw_change'],
      })),
    ];
    await openPanel();
    const pending = screen.getByTestId('room-review-layout-pending-changes').textContent ?? '';
    expect(pending).toContain('desk');
    expect(pending).toContain(t('rc3_bible_layout_change_reordered'));
  });

  it('proposes an approved room edit as a pending version (no new current version)', async () => {
    routes.room = [ok(layoutReview({ room: approvedRoom, allowedActions: ['propose_objects', 'revert'] }))];
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_propose_objects')));
    expect(screen.getByTestId('layout-edit-outcome').textContent).toBe(interpolate(t('rc3_bible_layout_outcome_pending'), { n: 2 }));
    expect(submitButton().disabled).toBe(true); // nothing edited yet
    moveUp('desk');
    reason('the desk is left of the window');
    routes.decide = [ok({ decision: { n: 3, kind: 'propose_change' }, decisionVersion: 3, unchanged: false, replayed: false })];
    fireEvent.click(submitButton());
    await waitFor(() => expect(posted()).toHaveLength(1));
    expect(posted()[0]).toMatchObject({
      action: 'propose_objects', kind: 'correction', expectedDecisionVersion: 2,
      objects: [
        { objectId: 'obj_window', against: 'N', order: 2, permanence: 'fixed', continuityEssential: true },
        { objectId: 'obj_desk', against: 'N', order: 1, permanence: 'movable', continuityEssential: true, moved: true },
        { objectId: 'obj_door', against: 'N', order: 3, permanence: 'fixed', continuityEssential: true },
      ],
    });
    // Q8: only the desk the owner moved carries the hint; the window it swapped with was only renumbered.
    expect(posted()[0].objects[0]).not.toHaveProperty('moved');
    expect(await screen.findByTestId('room-review-success')).toBeTruthy();
  });

  it('edits a draft room directly, with the kind chosen', async () => {
    routes.room = [ok(layoutReview({ allowedActions: ['approve', 'edit_draft_objects', 'revert'] }))];
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_edit_draft_objects')));
    expect(screen.getByTestId('layout-edit-outcome').textContent).toBe(t('rc3_bible_layout_outcome_draft'));
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_essential_of'), { name: 'desk' })));
    fireEvent.change(screen.getByLabelText(t('rc3_bible_layout_kind')), { target: { value: 'renovation' } });
    reason('the desk is decor');
    routes.decide = [ok({ decision: { n: 3, kind: 'edit_layout' }, decisionVersion: 3, unchanged: false, replayed: false })];
    fireEvent.click(submitButton());
    await waitFor(() => expect(posted()).toHaveLength(1));
    expect(posted()[0]).toMatchObject({ action: 'edit_draft_objects', kind: 'renovation' });
    expect(posted()[0].objects[1]).toMatchObject({ objectId: 'obj_desk', continuityEssential: false });
  });

  it('on a frozen room offers proposing and withdrawing, never the draft edit', async () => {
    routes.room = [
      ok(layoutReview({ frozen: true, room: approvedRoom, allowedActions: ['propose_objects', 'edit_draft_objects', 'withdraw_change'] })),
    ];
    await openPanel();
    const actions = screen.getByTestId('room-review-actions').textContent ?? '';
    expect(actions).toContain(t('rc3_bible_action_propose_objects'));
    expect(actions).toContain(t('rc3_bible_action_withdraw_change'));
    expect(actions).not.toContain(t('rc3_bible_action_edit_draft_objects'));
  });

  it('withdraws a pending change after a confirmation', async () => {
    routes.room = [ok(layoutReview({ room: { ...approvedRoom, pendingVersion: 3 }, pendingVersion: { version: 3, objects: OBJECTS }, allowedActions: ['withdraw_change'] }))];
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_withdraw_change')));
    expect(screen.getByTestId('withdraw-target').textContent).toBe(interpolate(t('rc3_bible_layout_withdraw_target'), { n: 3 }));
    reason('not this one');
    fireEvent.click(submitButton());
    expect(posted()).toHaveLength(0);
    expect(await screen.findByText(interpolate(t('rc3_bible_confirm_withdraw'), { n: 3 }))).toBeTruthy();
    routes.decide = [ok({ decision: { n: 4, kind: 'withdraw_change' }, decisionVersion: 4, unchanged: false, replayed: false })];
    fireEvent.click(screen.getByTestId('room-review-confirm'));
    await waitFor(() => expect(posted()).toHaveLength(1));
    expect(posted()[0]).toMatchObject({ action: 'withdraw_change', expectedDecisionVersion: 2, reason: 'not this one' });
  });

  it('keeps unsaved edits through a conflict, rebases on reload, and needs an explicit save with a new request id', async () => {
    routes.room = [ok(layoutReview({ room: approvedRoom, allowedActions: ['propose_objects'] }))];
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_propose_objects')));
    moveUp('desk');
    reason('desk first');
    routes.decide = [fail(409, { error: 'stale', code: 'decision_conflict', currentDecisionVersion: 5 })];
    fireEvent.click(submitButton());
    expect(await screen.findByTestId('room-review-conflict')).toBeTruthy();
    expect(screen.getByTestId('layout-preview').textContent).toContain(t('rc3_bible_layout_change_reordered')); // kept
    expect(submitButton().disabled).toBe(true);
    const first = posted()[0];

    routes.room = [ok(layoutReview({ decisionVersion: 5, room: approvedRoom, allowedActions: ['propose_objects'] }, 4))];
    fireEvent.click(screen.getByTestId('room-review-reload'));
    expect(await screen.findByTestId('layout-rebased')).toBeTruthy();
    expect(screen.getByTestId('layout-rebased').textContent).toBe(interpolate(t('rc3_bible_layout_rebased'), { n: 2, latest: 4 }));
    expect(screen.getByTestId('layout-no-overwrites')).toBeTruthy(); // E2-4.1: v4 changed no object, so no confirmation
    expect(posted()).toHaveLength(1); // nothing re-sent on its own
    routes.decide = [ok({ decision: { n: 6, kind: 'propose_change' }, decisionVersion: 6, unchanged: false, replayed: false })];
    fireEvent.click(submitButton());
    await waitFor(() => expect(posted()).toHaveLength(2));
    expect(posted()[1].expectedDecisionVersion).toBe(5);
    expect(posted()[1].requestId).not.toBe(first.requestId);
    expect(posted()[1].objects).toEqual(first.objects);
  });

  it('retries an edit with no answer using the same request id and body', async () => {
    routes.room = [ok(layoutReview({ room: approvedRoom, allowedActions: ['propose_objects'] }))];
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_propose_objects')));
    moveUp('desk');
    reason('desk first');
    routes.decide = [new TypeError('Failed to fetch'), ok({ decision: { n: 3, kind: 'propose_change' }, decisionVersion: 3, unchanged: false, replayed: true })];
    fireEvent.click(submitButton());
    fireEvent.click(await screen.findByTestId('room-review-try-again'));
    expect(await screen.findByTestId('room-review-success')).toBeTruthy();
    expect(posted()).toHaveLength(2);
    expect(posted()[1]).toEqual(posted()[0]);
  });

  it('shows the server refusing an edit', async () => {
    routes.room = [ok(layoutReview({ room: approvedRoom, allowedActions: ['propose_objects'] }))];
    await openPanel();
    fireEvent.click(screen.getByText(t('rc3_bible_action_propose_objects')));
    moveUp('desk');
    reason('x');
    routes.decide = [fail(422, { error: 'OBJECT_ANCHORS_ZONE: obj_door', code: 'OBJECT_ANCHORS_ZONE' })];
    fireEvent.click(submitButton());
    expect((await screen.findByTestId('room-review-invalid')).textContent).toContain(t('rc3_bible_err_object_anchor'));
  });
});

// --- RC4 E2-4.1 (F2, option A+): reviewing a conflict before saving the whole layout again --------------------------

const withChange = (objectId: string, patch: Record<string, unknown>, objects = OBJECTS) =>
  objects.map((o) => (o.objectId === objectId ? { ...o, ...patch } : o));
const proposing = (patch: Record<string, unknown> = {}, version = 2, objects = OBJECTS) =>
  layoutReview({ room: approvedRoom, allowedActions: ['propose_objects'], ...patch }, version, objects);
const conflict = (current: number) => fail(409, { error: 'stale', code: 'decision_conflict', currentDecisionVersion: current });
const dialog = () => screen.getByRole('alertdialog');

async function editThenConflict() {
  routes.room = [ok(proposing())];
  await openPanel();
  fireEvent.click(screen.getByText(t('rc3_bible_action_propose_objects')));
  fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_essential_of'), { name: 'desk' })));
  reason('the desk is not essential');
  routes.decide = [conflict(5)];
  fireEvent.click(submitButton());
  expect(await screen.findByTestId('room-review-conflict')).toBeTruthy();
}

describe('RoomReviewPanel conflict review (RC4 E2-4.1)', () => {
  it('lists what the save would undo, confirms before sending the whole layout, and a cancel sends nothing', async () => {
    await editThenConflict();
    const first = posted()[0];
    // The other tab made the window movable (v4).
    routes.room = [ok(proposing({ decisionVersion: 5 }, 4, withChange('obj_window', { permanence: 'movable' })))];
    fireEvent.click(screen.getByTestId('room-review-reload'));
    const list = await screen.findByTestId('layout-overwrites-list');
    expect(list.textContent).toContain(`window${t('rc3_bible_layout_change_permanence')}`);
    expect(list.textContent).not.toContain('desk');

    fireEvent.click(submitButton());
    expect(posted()).toHaveLength(1); // a confirmation first, nothing sent
    expect(within(dialog()).getByText(interpolate(t('rc3_bible_confirm_overwrite'), { n: 4, from: 2, count: 1 }))).toBeTruthy();
    fireEvent.click(within(dialog()).getByText(t('rc3_bible_cancel')));
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    expect(posted()).toHaveLength(1);

    routes.decide = [ok({ decision: { n: 6, kind: 'propose_change' }, decisionVersion: 6, unchanged: false, replayed: false })];
    fireEvent.click(submitButton());
    fireEvent.click(within(dialog()).getByTestId('room-review-confirm'));
    await waitFor(() => expect(posted()).toHaveLength(2));
    expect(posted()[1].expectedDecisionVersion).toBe(5);
    expect(posted()[1].requestId).not.toBe(first.requestId);
    expect(posted()[1].objects).toEqual(first.objects); // the whole local layout, unchanged by the review
    expect(await screen.findByTestId('room-review-success')).toBeTruthy();
  });

  it('blocks the save while an edited object was removed by the other change, and starts again only on request', async () => {
    await editThenConflict();
    const removed = OBJECTS.filter((o) => o.objectId !== 'obj_window').map((o, i) => ({ ...o, order: i + 1 }));
    routes.room = [ok(proposing({ decisionVersion: 5 }, 4, removed))];
    fireEvent.click(screen.getByTestId('room-review-reload'));
    expect((await screen.findByTestId('layout-stale')).textContent).toContain('window');
    expect(screen.getByTestId('editor-stale-obj_window')).toBeTruthy();
    expect(submitButton().disabled).toBe(true);

    fireEvent.click(screen.getByTestId('layout-restart'));
    expect(screen.queryByTestId('layout-rebase-review')).toBeNull();
    expect(screen.getByTestId('layout-preview').textContent).toBe(t('rc3_bible_layout_no_changes'));
    expect(screen.getByTestId('room-review-form-propose_objects')).toBeTruthy(); // the form stays open
    expect((screen.getByLabelText(t('rc3_bible_reason')) as HTMLTextAreaElement).value).toBe('the desk is not essential');
    expect(submitButton().disabled).toBe(true); // nothing edited on v4 yet
    expect(posted()).toHaveLength(1);
  });

  it('on a repeated conflict compares with the latest version loaded, not the first one', async () => {
    await editThenConflict();
    const firstId = posted()[0].requestId;
    const v4 = withChange('obj_door', { permanence: 'movable' });
    routes.room = [ok(proposing({ decisionVersion: 5 }, 4, v4))];
    fireEvent.click(screen.getByTestId('room-review-reload'));
    expect((await screen.findByTestId('layout-overwrites-list')).textContent).toContain('door');

    routes.decide = [conflict(7)];
    fireEvent.click(submitButton());
    fireEvent.click(within(dialog()).getByTestId('room-review-confirm'));
    await waitFor(() => expect(posted()).toHaveLength(2));
    expect(await screen.findByTestId('room-review-conflict')).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull()); // an answer closes the dialog

    routes.room = [ok(proposing({ decisionVersion: 7 }, 6, withChange('obj_window', { permanence: 'movable' }, v4)))];
    fireEvent.click(screen.getByTestId('room-review-reload'));
    await waitFor(() =>
      expect(screen.getByTestId('layout-rebased').textContent).toBe(interpolate(t('rc3_bible_layout_rebased'), { n: 4, latest: 6 }))
    );
    const list = screen.getByTestId('layout-overwrites-list').textContent ?? '';
    expect(list).toContain('window');
    expect(list).not.toContain('door'); // seen and confirmed on v4
    expect(posted()).toHaveLength(2); // nothing re-sent on its own

    routes.decide = [ok({ decision: { n: 8, kind: 'propose_change' }, decisionVersion: 8, unchanged: false, replayed: false })];
    fireEvent.click(submitButton());
    expect(within(dialog()).getByText(interpolate(t('rc3_bible_confirm_overwrite'), { n: 6, from: 4, count: 1 }))).toBeTruthy();
    fireEvent.click(within(dialog()).getByTestId('room-review-confirm'));
    await waitFor(() => expect(posted()).toHaveLength(3));
    expect(posted()[2].expectedDecisionVersion).toBe(7);
    expect(new Set([firstId, posted()[1].requestId, posted()[2].requestId]).size).toBe(3);
  });
});

// --- RC4 E2-4.2 (F4): the approval-check reasons in the reader's language ------------------------------------------

const KEYED_CHECKS = (unseen: number) =>
  [
    { code: 'CONN_MISALIGNED', reasonKey: 'conn_none', params: {} },
    { code: 'ROOM_OVERLAP', reasonKey: 'overlap_unknown', params: {} },
    { code: 'ENV_VIEW_CONFLICT', reasonKey: 'view_unchecked', params: {} },
    { code: 'ENV_OBJECT_UNSEEN', reasonKey: 'object_unseen', params: { n: unseen } },
  ].map((c) => ({ ...c, status: 'not_computable', reason: `${c.code} as the backend says it`, items: [] }));

describe('RoomReviewPanel check reasons (RC4 E2-4.2)', () => {
  afterEach(() => localStorage.removeItem('language_override'));

  it('says the current and the pending reasons in Korean, each with its own count, and sends nothing', async () => {
    routes.room = [ok(makeReview({ checks: { current: KEYED_CHECKS(3), pending: KEYED_CHECKS(0) } }))];
    await openPanel();
    const current = screen.getByTestId('room-review-checks-current').textContent ?? '';
    const pending = screen.getByTestId('room-review-checks-pending').textContent ?? '';
    for (const text of [current, pending]) {
      expect(text).toContain(t('rc3_bible_check_reason_conn_none'));
      expect(text).toContain(t('rc3_bible_check_reason_overlap_unknown'));
      expect(text).toContain(t('rc3_bible_check_reason_view_unchecked'));
      expect(text).not.toContain('as the backend says it');
      expect(text).not.toMatch(/rc3_bible_|\{[a-z]+\}/);
    }
    expect(current).toContain(interpolate(t('rc3_bible_check_reason_object_unseen'), { n: 3 }));
    expect(pending).toContain(interpolate(t('rc3_bible_check_reason_object_unseen'), { n: 0 }));
    expect(posted()).toHaveLength(0);
  });

  it('shows the backend sentence as sent in English, and for a reason it does not know', async () => {
    localStorage.setItem('language_override', 'en');
    const checks = KEYED_CHECKS(3).map((c) => (c.code === 'ROOM_OVERLAP' ? { ...c, reasonKey: 'wall_uncovered' } : c));
    routes.room = [ok(makeReview({ checks: { current: checks, pending: null } }))];
    await openPanel();
    await waitFor(() => expect(screen.getByTestId('room-review-checks-current').textContent).toContain('CONN_MISALIGNED as the backend says it'));
    const current = screen.getByTestId('room-review-checks-current').textContent ?? '';
    for (const code of ['CONN_MISALIGNED', 'ROOM_OVERLAP', 'ENV_VIEW_CONFLICT', 'ENV_OBJECT_UNSEEN']) {
      expect(current).toContain(`${code} as the backend says it`);
    }
  });

  it('shows no reason for a clear check', async () => {
    const checks = KEYED_CHECKS(3).map((c) => (c.code === 'ENV_VIEW_CONFLICT' ? { ...c, status: 'clear' } : c));
    routes.room = [ok(makeReview({ checks: { current: checks, pending: null } }))];
    await openPanel();
    const current = screen.getByTestId('room-review-checks-current').textContent ?? '';
    expect(current).toContain(t('rc3_bible_check_clear'));
    expect(current).not.toContain(t('rc3_bible_check_reason_view_unchecked'));
    expect(current).toContain(t('rc3_bible_check_reason_conn_none'));
  });
});
