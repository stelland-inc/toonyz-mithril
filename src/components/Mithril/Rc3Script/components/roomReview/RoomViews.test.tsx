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
const routes: { views: Reply[]; draw: Reply[]; check: Reply[]; decision: Reply[] } = { views: [], draw: [], check: [], decision: [] };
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
  fetchMock.mockReset();
  fetchMock.mockImplementation((url: string) => {
    if (url.startsWith('/api/rc3-bible/views?')) return answer(routes.views, ok(makeViews()));
    if (url === '/api/rc3-bible/views/draw') return answer(routes.draw, fail(500, {}));
    if (url === '/api/rc3-bible/views/check') return answer(routes.check, fail(500, {}));
    if (url === '/api/rc3-bible/views/decision') return answer(routes.decision, fail(500, {}));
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
