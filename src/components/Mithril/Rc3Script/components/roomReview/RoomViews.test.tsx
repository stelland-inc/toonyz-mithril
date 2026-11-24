// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { invalidateProjectRooms } from '../../hooks/useProjectRooms';
import { RoomReviewPanel } from '../RoomReviewPanel';
import { RoomViews } from './RoomViews';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const TARGET = { root: 'series/S1', envId: 'env_1', roomId: 'room_1' };
const DRAW_USD = 0.15584;
const CHECK_USD = 0.003436;

function makeViews(patch: Record<string, unknown> = {}) {
  return {
    ...TARGET,
    canDecide: true,
    frozen: false,
    layoutVersion: 3,
    coverage: {
      N: { state: 'drafted', viewIds: ['v_master'] },
      E: { state: 'drafted', viewIds: ['v_east'] },
      S: { state: 'uncovered', viewIds: [] },
      W: { state: 'uncovered', viewIds: [] },
    },
    views: [
      { viewId: 'v_master', kind: 'sheet_master', faces: 'N', imageRef: 'https://cdn/m.png', approval: { state: 'draft' }, latestCheck: null },
      {
        viewId: 'v_east', kind: 'coverage', faces: 'E', imageRef: 'https://cdn/e.png', approval: { state: 'draft' },
        latestCheck: { checkId: 'c1', layoutVersion: 3, findings: [], people: 0 },
      },
    ],
    proposals: [
      { wall: 'S', pose: { standsAt: 'N', yaw: 180, hfov: 60, confidence: 'convention' }, expectedObjects: [], finish: null, needsNote: true },
      {
        wall: 'W', pose: { standsAt: 'E', yaw: 270, hfov: 60, confidence: 'convention' },
        expectedObjects: [{ objectId: 'obj_bed', name: 'bed' }], finish: null, needsNote: false,
      },
    ],
    masterViewId: 'v_master',
    models: { image: 'gemini-3-pro-image', vision: 'gemini-3.5-flash-lite', drawUsd: DRAW_USD, checkUsd: CHECK_USD },
    ...patch,
  };
}

type Reply = { status: number; body: unknown } | Error;
const routes: { views: Reply[]; draw: Reply[]; check: Reply[]; decision: Reply[]; read: Reply[] } = {
  views: [], draw: [], check: [], decision: [], read: [],
};
const fetchMock = vi.fn();
const ok = (body: unknown): Reply => ({ status: 200, body });
const fail = (status: number, body: unknown): Reply => ({ status, body });

function answer(queue: Reply[], fallback: Reply) {
  const next = queue.length > 1 ? queue.shift()! : (queue[0] ?? fallback);
  if (next instanceof Error) return Promise.reject(next);
  return Promise.resolve({ ok: next.status < 400, status: next.status, json: async () => next.body });
}

const posted = (path: string) =>
  fetchMock.mock.calls.filter(([url]) => url === path).map(([, init]) => JSON.parse(init.body));

beforeEach(() => {
  routes.views = [ok(makeViews())];
  routes.draw = [ok({ state: 'done', viewId: 'v_new', wall: 'W' })];
  routes.check = [ok({ state: 'done', findings: [] })];
  routes.decision = [ok({ approval: { state: 'approved' } })];
  routes.read = [ok({ state: 'done', readId: 'r1', cached: false, elements: 2 })];
  fetchMock.mockReset();
  fetchMock.mockImplementation((url: string) => {
    if (url.startsWith('/api/rc3-bible/views?')) return answer(routes.views, ok(makeViews()));
    if (url === '/api/rc3-bible/views/draw') return answer(routes.draw, fail(500, {}));
    if (url === '/api/rc3-bible/views/check') return answer(routes.check, fail(500, {}));
    if (url === '/api/rc3-bible/views/decision') return answer(routes.decision, fail(500, {}));
    if (url === '/api/rc3-bible/views/read') return answer(routes.read, fail(500, {}));
    throw new Error(`unexpected ${url}`);
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const renderViews = (onChanged?: () => void) =>
  render(
    <LanguageProvider>
      <RoomViews target={TARGET} onChanged={onChanged} />
    </LanguageProvider>
  );

describe('RC4 E2-6 room views', () => {
  it('shows coverage per wall, each wall’s views and a proposal per uncovered wall', async () => {
    renderViews();
    await screen.findByTestId('room-views');
    expect(screen.getByTestId('room-views-coverage-S').textContent).toBe(t('rc3_bible_views_coverage_uncovered'));
    expect(screen.getByTestId('room-views-coverage-E').textContent).toBe(t('rc3_bible_views_coverage_drafted'));
    expect(within(screen.getByTestId('room-views-wall-E')).getByTestId('room-view-v_east')).toBeTruthy();
    expect(screen.getByTestId('room-views-proposal-W').textContent).toContain(
      interpolate(t('rc3_bible_views_expected'), { objects: 'bed' })
    );
    expect(screen.queryByTestId('room-views-proposal-N')).toBeNull();
    expect(screen.getByTestId('room-views-models').textContent).toContain('gemini-3-pro-image');
  });

  it('asks for a note before drawing a wall the layout says nothing about', async () => {
    renderViews();
    const draw = (await screen.findByTestId('room-views-draw-S')) as HTMLButtonElement;
    expect(draw.disabled).toBe(true);
    expect(screen.getByTestId('room-views-blocker-S').textContent).toBe(t('rc3_bible_views_note_required'));
    fireEvent.change(screen.getByTestId('room-views-note-S'), { target: { value: 'a plain white wall' } });
    expect((screen.getByTestId('room-views-draw-S') as HTMLButtonElement).disabled).toBe(false);
  });

  it('draws only after the owner confirms the estimate, and sends that estimate', async () => {
    const changed = vi.fn();
    renderViews(changed);
    fireEvent.click(await screen.findByTestId('room-views-draw-W'));
    expect(screen.getByTestId('room-views-confirm-text').textContent).toContain('$0.156');
    expect(screen.getByTestId('room-views-confirm-text').textContent).toContain('gemini-3-pro-image');
    expect(posted('/api/rc3-bible/views/draw')).toEqual([]); // nothing until confirmed
    fireEvent.click(screen.getByTestId('room-views-confirm'));
    await screen.findByTestId('room-views-success');
    const [body] = posted('/api/rc3-bible/views/draw');
    expect(body).toMatchObject({ ...TARGET, wall: 'W', confirmCostUsd: DRAW_USD });
    expect(body.requestId).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(body.note).toBeUndefined();
    expect(changed).toHaveBeenCalledTimes(1);
  });

  it('checks a draft view only after confirming its estimate', async () => {
    renderViews();
    fireEvent.click(await screen.findByTestId('room-view-check-button-v_master'));
    expect(screen.getByTestId('room-views-confirm-text').textContent).toContain('gemini-3.5-flash-lite');
    fireEvent.click(screen.getByTestId('room-views-confirm'));
    await screen.findByTestId('room-views-success');
    expect(posted('/api/rc3-bible/views/check')).toEqual([
      expect.objectContaining({ ...TARGET, viewId: 'v_master', confirmCostUsd: CHECK_USD }),
    ]);
  });

  it('approves a view checked against the current layout, with a reason', async () => {
    renderViews();
    const approve = (await screen.findByTestId('room-view-approve-v_east')) as HTMLButtonElement;
    expect(approve.disabled).toBe(true); // no reason yet
    expect(screen.queryByTestId('room-view-approve-v_master')).not.toBeNull();
    expect((screen.getByTestId('room-view-approve-v_master') as HTMLButtonElement).disabled).toBe(true); // unchecked
    fireEvent.change(screen.getByTestId('room-view-reason-v_east'), { target: { value: 'matches the layout' } });
    fireEvent.click(screen.getByTestId('room-view-approve-v_east'));
    await screen.findByTestId('room-views-success');
    expect(posted('/api/rc3-bible/views/decision')).toEqual([
      expect.objectContaining({ action: 'approve_view', viewId: 'v_east', reason: 'matches the layout' }),
    ]);
    expect(posted('/api/rc3-bible/views/decision')[0].overrideReason).toBeUndefined();
  });

  it('needs an override reason to approve a view whose check found something, and shows the findings', async () => {
    const found = makeViews();
    (found.views[1] as Record<string, unknown>).latestCheck = {
      checkId: 'c2', layoutVersion: 3, people: 1,
      findings: [{ code: 'ENV_VIEW_EXTRA', element: 'wardrobe', kind: 'furniture' }],
    };
    routes.views = [ok(found)];
    renderViews();
    const card = await screen.findByTestId('room-view-check-v_east');
    expect(card.textContent).toContain(interpolate(t('rc3_bible_views_finding_extra'), { element: 'wardrobe', kind: 'furniture' }));
    expect(card.textContent).toContain(interpolate(t('rc3_bible_views_people'), { n: 1 }));
    fireEvent.change(screen.getByTestId('room-view-reason-v_east'), { target: { value: 'ok' } });
    expect((screen.getByTestId('room-view-approve-v_east') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByTestId('room-view-override-v_east'), { target: { value: 'the wardrobe is fine' } });
    fireEvent.click(screen.getByTestId('room-view-approve-v_east'));
    await screen.findByTestId('room-views-success');
    expect(posted('/api/rc3-bible/views/decision')[0]).toMatchObject({ overrideReason: 'the wardrobe is fine' });
  });

  it('never offers approval on a stale check or a frozen room, but still offers reject there', async () => {
    const stale = makeViews({ layoutVersion: 4 });
    routes.views = [ok(stale)];
    renderViews();
    await screen.findByTestId('room-view-check-v_east');
    expect(screen.getByTestId('room-view-check-v_east').textContent).toContain(
      interpolate(t('rc3_bible_views_check_stale'), { checked: 3, current: 4 })
    );
    fireEvent.change(screen.getByTestId('room-view-reason-v_east'), { target: { value: 'ok' } });
    expect((screen.getByTestId('room-view-approve-v_east') as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    routes.views = [ok(makeViews({ frozen: true }))];
    renderViews();
    await screen.findByTestId('room-views-frozen');
    expect(screen.queryByTestId('room-view-approve-v_east')).toBeNull();
    fireEvent.change(screen.getByTestId('room-view-reason-v_east'), { target: { value: 'wrong door' } });
    fireEvent.click(screen.getByTestId('room-view-reject-v_east'));
    await screen.findByTestId('room-views-success');
    expect(posted('/api/rc3-bible/views/decision')[0]).toMatchObject({ action: 'reject_view', viewId: 'v_east' });
  });

  it('is read-only for a reader who cannot decide, and absent where views are off', async () => {
    routes.views = [ok(makeViews({ canDecide: false }))];
    renderViews();
    await screen.findByTestId('room-views');
    expect(screen.queryByTestId('room-views-draw-W')).toBeNull();
    expect(screen.queryByTestId('room-view-check-button-v_east')).toBeNull();
    cleanup();
    routes.views = [fail(404, { error: 'not enabled', code: 'not_found' })];
    renderViews();
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByTestId('room-views')).toBeNull();
    expect(screen.queryByTestId('room-views-error')).toBeNull();
  });

  it('retries a drawing that got no answer with the same request id, and shows a changed estimate', async () => {
    routes.draw = [new TypeError('Failed to fetch'), ok({ state: 'done', viewId: 'v_new', wall: 'W' })];
    renderViews();
    fireEvent.click(await screen.findByTestId('room-views-draw-W'));
    fireEvent.click(screen.getByTestId('room-views-confirm'));
    await screen.findByTestId('room-views-retryable');
    expect((screen.getByTestId('room-views-draw-W') as HTMLButtonElement).disabled).toBe(true); // nothing new meanwhile
    fireEvent.click(within(screen.getByTestId('room-views-retryable')).getByRole('button'));
    await screen.findByTestId('room-views-success');
    const [first, second] = posted('/api/rc3-bible/views/draw');
    expect(second).toEqual(first);
    cleanup();
    routes.draw = [fail(409, { error: 'confirm again', code: 'cost_changed', estimateUsd: 0.2 })];
    renderViews();
    fireEvent.click(await screen.findByTestId('room-views-draw-W'));
    fireEvent.click(screen.getByTestId('room-views-confirm'));
    const refused = await screen.findByTestId('room-views-refused');
    expect(refused.textContent).toContain(interpolate(t('rc3_bible_views_cost_changed'), { cost: '$0.200' }));
  });
});

describe('RC4 E2-6 in the room review panel', () => {
  it('shows the views section only when the review says views are enabled', async () => {
    invalidateProjectRooms();
    const rooms = { projectId: 'p1', roots: ['series/S1'], rooms: [{ backgroundId: 'bg1', ...TARGET, state: 'draft', roomApproval: 'draft' }] };
    const review = (viewsEnabled: boolean) => ({
      ...TARGET, ownerId: 'u1', canDecide: true, decisionVersion: 1, frozen: false, allowedActions: [],
      room: { roomId: 'room_1', currentVersion: 3, approval: { state: 'draft' }, masterSelection: { state: 'selected', group: 'A' } },
      currentVersion: { version: 3 }, pendingVersion: null, views: [], decisions: [], evidence: {},
      checks: { current: [], pending: null }, reviewChecklist: null, approvedBeforeChecklist: false, impact: {}, viewsEnabled,
    });
    let enabled = false;
    fetchMock.mockImplementation((url: string) => {
      if (url.startsWith('/api/rc3-bible/project-rooms')) return answer([ok(rooms)], ok(rooms));
      if (url.startsWith('/api/rc3-bible/room?')) return answer([ok(review(enabled))], ok(review(enabled)));
      if (url.startsWith('/api/rc3-bible/views?')) return answer([ok(makeViews())], ok(makeViews()));
      throw new Error(`unexpected ${url}`);
    });
    const { unmount } = render(<LanguageProvider><RoomReviewPanel projectId="p1" backgroundId="bg1" /></LanguageProvider>);
    fireEvent.click(await screen.findByTestId('room-review-toggle-bg1'));
    await screen.findByTestId('room-review-body-bg1');
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).startsWith('/api/rc3-bible/room?'))).toBe(true));
    expect(screen.queryByTestId('room-views')).toBeNull();
    expect(fetchMock.mock.calls.some(([u]) => String(u).startsWith('/api/rc3-bible/views'))).toBe(false);
    unmount();
    invalidateProjectRooms();
    enabled = true;
    render(<LanguageProvider><RoomReviewPanel projectId="p1" backgroundId="bg1" /></LanguageProvider>);
    fireEvent.click(await screen.findByTestId('room-review-toggle-bg1'));
    expect(await screen.findByTestId('room-views')).toBeTruthy();
  });
});

// --- RC4 E2-4b: reading an approved view ------------------------------------------------------------------------------

const READ_USD = 0.004326;
const APPROVED_EAST = {
  viewId: 'v_east', kind: 'coverage', faces: 'E', imageRef: 'https://cdn/e.png', approval: { state: 'approved' },
  latestCheck: { checkId: 'c1', layoutVersion: 3, findings: [], people: 0 },
};
const EAST_READ = {
  readId: 'r1', viewId: 'v_east', faces: 'E', at: '2026-11-18T00:00:00Z', model: 'gemini-3.5-flash-lite',
  suggestions: [
    { index: 0, element: 'desk', identity: '', side: 'far', against: 'E', kind: 'confirmed', objectId: 'obj_desk' },
    { index: 1, element: 'office chair', identity: 'black', side: 'far', against: 'E', kind: 'new', order: 2, category: 'furniture', description: 'black' },
    { index: 2, element: 'door', identity: '', side: 'left', against: 'N', kind: 'conflict', objectId: 'obj_door', from: 'W', anchored: true },
  ],
};
const readViews = (patch: Record<string, unknown> = {}) =>
  makeViews({
    views: [makeViews().views[0], APPROVED_EAST],
    models: { image: 'gemini-3-pro-image', vision: 'gemini-3.5-flash-lite', drawUsd: DRAW_USD, checkUsd: CHECK_USD, readUsd: READ_USD },
    ...patch,
  });

describe('RC4 E2-4b reading a view', () => {
  it('offers a read only on an approved view that faces a wall, after confirming its estimate', async () => {
    routes.views = [ok(readViews())];
    renderViews();
    fireEvent.click(await screen.findByTestId('room-view-read-button-v_east'));
    expect(screen.queryByTestId('room-view-read-button-v_master')).toBeNull(); // a draft is not read
    expect(screen.getByTestId('room-views-confirm-text').textContent).toBe(
      interpolate(t('rc3_bible_views_confirm_read'), { cost: '$0.004', model: 'gemini-3.5-flash-lite' })
    );
    expect(posted('/api/rc3-bible/views/read')).toEqual([]);
    fireEvent.click(screen.getByTestId('room-views-confirm'));
    await screen.findByTestId('room-views-success');
    const [body] = posted('/api/rc3-bible/views/read');
    expect(body).toMatchObject({ ...TARGET, viewId: 'v_east', confirmCostUsd: READ_USD });
    expect(body.requestId).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(screen.getByTestId('room-views-success').textContent).toContain(t('rc3_bible_views_done_read'));
  });

  it('says when a read was answered from an earlier read of the same image', async () => {
    routes.views = [ok(readViews())];
    routes.read = [ok({ state: 'done', readId: 'r0', cached: true, costUsd: 0 })];
    renderViews();
    fireEvent.click(await screen.findByTestId('room-view-read-button-v_east'));
    fireEvent.click(screen.getByTestId('room-views-confirm'));
    expect((await screen.findByTestId('room-views-success')).textContent).toContain(t('rc3_bible_views_done_read_cached'));
  });

  it('shows what a read suggests and hands it to the editor only when the layout can be edited', async () => {
    routes.views = [ok(readViews({ reads: { v_east: EAST_READ } }))];
    const use = vi.fn();
    const { unmount } = render(
      <LanguageProvider>
        <RoomViews target={TARGET} onUseRead={use} canUseRead />
      </LanguageProvider>
    );
    const block = await screen.findByTestId('room-view-read-v_east');
    const wall = (w: 'N' | 'E' | 'S' | 'W') => t(`rc3_bible_views_wall_${w}`);
    expect(screen.getByTestId('room-view-suggestion-v_east-1').textContent).toBe(
      interpolate(t('rc3_bible_read_new'), { element: 'office chair', wall: wall('E') })
    );
    expect(screen.getByTestId('room-view-suggestion-v_east-2').textContent).toBe(
      interpolate(t('rc3_bible_read_conflict_anchored'), { element: 'door', from: wall('W'), wall: wall('N') })
    );
    fireEvent.click(within(block).getByTestId('room-view-read-use-v_east'));
    expect(use).toHaveBeenCalledWith(EAST_READ);
    expect(within(block).getByTestId('room-view-read-use-v_east').textContent).toBe(interpolate(t('rc3_bible_read_use'), { n: 1 }));
    unmount();
    render(
      <LanguageProvider>
        <RoomViews target={TARGET} onUseRead={use} canUseRead={false} />
      </LanguageProvider>
    );
    expect((await screen.findByTestId('room-view-read-unavailable-v_east')).textContent).toBe(t('rc3_bible_read_use_unavailable'));
    expect(screen.queryByTestId('room-view-read-use-v_east')).toBeNull();
  });
});

describe('RC4 E2-4b QA-F1: the views follow the room', () => {
  it('reads the views again when the refresh key changes, and only then', async () => {
    const views = () => fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc3-bible/views?')).length;
    const view = (key: string) => (
      <LanguageProvider>
        <RoomViews target={TARGET} refreshKey={key} />
      </LanguageProvider>
    );
    const { rerender } = render(view('4|3'));
    await screen.findByTestId('room-views');
    expect(views()).toBe(1);
    rerender(view('4|3'));
    await new Promise((r) => setTimeout(r, 50));
    expect(views()).toBe(1);
    rerender(view('5|4'));
    await waitFor(() => expect(views()).toBe(2));
  });
});

describe('RC4 E2-4b in the room review panel', () => {
  it('re-reads the views after a layout decision, so a read no longer offers what the layout now has', async () => {
    invalidateProjectRooms();
    const rooms = { projectId: 'p1', roots: ['series/S1'], rooms: [{ backgroundId: 'bg1', ...TARGET, state: 'draft', roomApproval: 'draft' }] };
    const desk = { objectId: 'obj_desk', name: 'desk', category: 'furniture', permanence: 'movable', against: 'E', order: 1, continuityEssential: true };
    const chair = { objectId: 'obj_office_chair', name: 'office chair', category: 'furniture', permanence: 'movable', against: 'E', order: 2, continuityEssential: true, confidence: 'read' };
    let decided = false;
    const review = () => ({
      ...TARGET, ownerId: 'u1', canDecide: true, decisionVersion: decided ? 5 : 4, frozen: false, allowedActions: ['edit_draft_objects'],
      room: { roomId: 'room_1', currentVersion: decided ? 4 : 3, approval: { state: 'draft' }, masterSelection: { state: 'selected', group: 'A' } },
      currentVersion: { version: decided ? 4 : 3, objects: decided ? [desk, chair] : [desk] }, pendingVersion: null, views: [], decisions: [],
      evidence: {}, checks: { current: [], pending: null }, reviewChecklist: null, approvedBeforeChecklist: false, impact: {}, viewsEnabled: true,
    });
    const read = () => ({
      ...EAST_READ,
      suggestions: decided
        ? [{ index: 1, element: 'office chair', identity: 'black', side: 'far', against: 'E', kind: 'confirmed', objectId: 'obj_office_chair' }]
        : [EAST_READ.suggestions[1]],
    });
    fetchMock.mockImplementation((url: string) => {
      if (url.startsWith('/api/rc3-bible/project-rooms')) return answer([], ok(rooms));
      if (url.startsWith('/api/rc3-bible/room?')) return answer([], ok(review()));
      if (url.startsWith('/api/rc3-bible/views?')) return answer([], ok(readViews({ layoutVersion: decided ? 4 : 3, reads: { v_east: read() } })));
      if (url === '/api/rc3-bible/decisions') {
        decided = true;
        return answer([], ok({ decision: { n: 5 }, decisionVersion: 5 }));
      }
      throw new Error(`unexpected ${url}`);
    });
    render(<LanguageProvider><RoomReviewPanel projectId="p1" backgroundId="bg1" /></LanguageProvider>);
    fireEvent.click(await screen.findByTestId('room-review-toggle-bg1'));
    fireEvent.click(await screen.findByTestId('room-view-read-use-v_east'));
    const form = await screen.findByTestId('room-review-form-edit_draft_objects');
    fireEvent.change(within(form).getByLabelText(t('rc3_bible_reason')), { target: { value: 'from the east read' } });
    fireEvent.click(within(form).getByTestId('room-review-submit'));
    // no reload: the decision moves the room's key, and the views (with the read's suggestions) are read again
    await waitFor(() => expect(screen.queryByTestId('room-view-read-use-v_east')).toBeNull());
    expect(screen.getByTestId('room-view-suggestion-v_east-1').getAttribute('data-kind')).toBe('confirmed');
    expect(fetchMock.mock.calls.filter(([u]) => String(u).startsWith('/api/rc3-bible/views?')).length).toBeGreaterThanOrEqual(2);
  });

  it('opens the layout edit with the read taken in, and saves it with its hints', async () => {
    invalidateProjectRooms();
    const rooms = { projectId: 'p1', roots: ['series/S1'], rooms: [{ backgroundId: 'bg1', ...TARGET, state: 'draft', roomApproval: 'draft' }] };
    const version = {
      version: 3,
      objects: [
        { objectId: 'obj_desk', name: 'desk', category: 'furniture', permanence: 'movable', against: 'E', order: 1, continuityEssential: true },
        { objectId: 'obj_door', name: 'door', category: 'structural', permanence: 'fixed', against: 'W', order: 1, continuityEssential: true },
      ],
      zones: [{ zoneId: 'z_door', anchors: ['obj_door'] }],
    };
    const review = {
      ...TARGET, ownerId: 'u1', canDecide: true, decisionVersion: 4, frozen: false, allowedActions: ['edit_draft_objects'],
      room: { roomId: 'room_1', currentVersion: 3, approval: { state: 'draft' }, masterSelection: { state: 'selected', group: 'A' } },
      currentVersion: version, pendingVersion: null, views: [], decisions: [], evidence: {},
      checks: { current: [], pending: null }, reviewChecklist: null, approvedBeforeChecklist: false, impact: {}, viewsEnabled: true,
    };
    fetchMock.mockImplementation((url: string, init?: { body?: string }) => {
      if (url.startsWith('/api/rc3-bible/project-rooms')) return answer([ok(rooms)], ok(rooms));
      if (url.startsWith('/api/rc3-bible/room?')) return answer([ok(review)], ok(review));
      if (url.startsWith('/api/rc3-bible/views?')) return answer([], ok(readViews({ reads: { v_east: EAST_READ } })));
      if (url === '/api/rc3-bible/decisions') return answer([], ok({ decision: { n: 5 }, decisionVersion: 5, body: init?.body }));
      throw new Error(`unexpected ${url}`);
    });
    render(<LanguageProvider><RoomReviewPanel projectId="p1" backgroundId="bg1" /></LanguageProvider>);
    fireEvent.click(await screen.findByTestId('room-review-toggle-bg1'));
    fireEvent.click(await screen.findByTestId('room-view-read-use-v_east'));
    const form = await screen.findByTestId('room-review-form-edit_draft_objects');
    expect(within(form).getByTestId('layout-edit-read-applied').textContent).toBe(t('rc3_bible_read_applied'));
    expect(within(within(form).getByTestId('editor-slot-E')).getByText(/office chair/)).toBeTruthy();
    fireEvent.change(within(form).getByLabelText(t('rc3_bible_reason')), { target: { value: 'from the east read' } });
    fireEvent.click(within(form).getByTestId('room-review-submit'));
    await waitFor(() => expect(posted('/api/rc3-bible/decisions')).toHaveLength(1));
    const [sent] = posted('/api/rc3-bible/decisions');
    expect(sent.action).toBe('edit_draft_objects');
    expect(sent.objects.find((o: { name?: string }) => o.name === 'office chair')).toMatchObject({
      against: 'E', category: 'furniture', fromRead: { viewId: 'v_east', readId: 'r1', index: 1 },
    });
    expect(sent.objects.find((o: { objectId?: string }) => o.objectId === 'obj_door')).toMatchObject({ against: 'W' });
    expect(sent.objects.find((o: { objectId?: string }) => o.objectId === 'obj_door')).not.toHaveProperty('fromRead');
  });
});
