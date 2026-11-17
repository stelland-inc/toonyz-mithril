import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  fetchProjectRooms,
  fetchRoomReview,
  fetchRoomViews,
  isReviewUnavailable,
  newRequestId,
  postRoomDecision,
  postViewCheck,
  postViewDecision,
  postViewDraw,
  postViewRead,
  Rc3BibleError,
} from './rc3Bible';

const fetchMock = vi.fn();
const reply = (status: number, body: unknown) => ({ ok: status < 400, status, json: async () => body });

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe('rc3Bible client (RC4 E2-3)', () => {
  it('reads project rooms and a room review through the proxy', async () => {
    fetchMock.mockResolvedValue(reply(200, { projectId: 'p1', roots: [], rooms: [] }));
    await fetchProjectRooms('p1');
    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-bible/project-rooms?projectId=p1');
    fetchMock.mockResolvedValue(reply(200, {}));
    await fetchRoomReview('series/S1', 'env_1', 'room_1');
    expect(fetchMock.mock.calls[1][0]).toBe('/api/rc3-bible/room?root=series%2FS1&envId=env_1&roomId=room_1');
  });

  it('posts a decision as JSON with its requestId and expected decision version', async () => {
    fetchMock.mockResolvedValue(reply(200, { decision: { n: 2 }, decisionVersion: 2, replayed: false }));
    const body = {
      root: 'series/S1', envId: 'e', roomId: 'r', action: 'approve' as const, expectedDecisionVersion: 1,
      requestId: 'rq_abcdefgh', reason: 'checked',
    };
    await postRoomDecision(body);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-bible/decisions');
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual(body);
  });

  it('turns a refusal into a typed error that keeps the code and the current decision version', async () => {
    fetchMock.mockResolvedValue(reply(409, { error: 'stale', code: 'decision_conflict', currentDecisionVersion: 3 }));
    const err = await postRoomDecision({} as never).catch((e) => e);
    expect(err).toBeInstanceOf(Rc3BibleError);
    expect([err.status, err.code, err.currentDecisionVersion, err.network]).toEqual([409, 'decision_conflict', 3, false]);
  });

  it('marks a call with no answer as a network failure', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
    const err = await fetchProjectRooms('p1').catch((e) => e);
    expect([err.status, err.network]).toEqual([0, true]);
  });

  it('treats only 404 not_found as "the review is not available here"', () => {
    expect(isReviewUnavailable(new Rc3BibleError('x', 404, 'not_found', null))).toBe(true);
    expect(isReviewUnavailable(new Rc3BibleError('Not Found', 404, null, null))).toBe(false);
    expect(isReviewUnavailable(new Rc3BibleError('x', 403, 'not_owner', null))).toBe(false);
    expect(isReviewUnavailable(new Rc3BibleError('x', 500, null, null))).toBe(false);
    expect(isReviewUnavailable(new Error('x'))).toBe(false);
  });

  it('makes request ids the server accepts, a new one each time', () => {
    const ids = new Set(Array.from({ length: 20 }, () => newRequestId()));
    expect(ids.size).toBe(20);
    for (const id of ids) expect(id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
  });
});

describe('rc3Bible client: RC4 E2-6 views', () => {
  const where = { root: 'series/S1', envId: 'env_1', roomId: 'room_1' };

  it('reads the room views through the proxy', async () => {
    fetchMock.mockResolvedValue(reply(200, { coverage: {} }));
    await fetchRoomViews('series/S1', 'env_1', 'room_1');
    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-bible/views?root=series%2FS1&envId=env_1&roomId=room_1');
  });

  it('posts draw, check and view decisions as JSON to their own paths', async () => {
    fetchMock.mockResolvedValue(reply(200, { state: 'done' }));
    const draw = { ...where, wall: 'E' as const, requestId: 'rq_abcdefgh', confirmCostUsd: 0.156 };
    const check = { ...where, viewId: 'view_1', requestId: 'rq_abcdefgi', confirmCostUsd: 0.003 };
    const decision = { ...where, action: 'reject_view' as const, viewId: 'view_1', requestId: 'rq_abcdefgj', reason: 'wrong door' };
    await postViewDraw(draw);
    await postViewCheck(check);
    await postViewDecision(decision);
    expect(fetchMock.mock.calls.map(([url, init]) => [url, init.method, JSON.parse(init.body)])).toEqual([
      ['/api/rc3-bible/views/draw', 'POST', draw],
      ['/api/rc3-bible/views/check', 'POST', check],
      ['/api/rc3-bible/views/decision', 'POST', decision],
    ]);
  });

  it('posts an RC4 E2-4b read as JSON to its own path', async () => {
    fetchMock.mockResolvedValue(reply(200, { state: 'done', readId: 'rq_abcdefgk', cached: false }));
    const read = { ...where, viewId: 'view_1', requestId: 'rq_abcdefgk', confirmCostUsd: 0.0043 };
    const out = await postViewRead(read);
    expect([fetchMock.mock.calls[0][0], fetchMock.mock.calls[0][1].method, JSON.parse(fetchMock.mock.calls[0][1].body)]).toEqual([
      '/api/rc3-bible/views/read',
      'POST',
      read,
    ]);
    expect(out.cached).toBe(false);
  });

  it("keeps a paid action's new estimate and what a failure already cost", async () => {
    fetchMock.mockResolvedValue(reply(409, { error: 'confirm again', code: 'cost_changed', estimateUsd: 0.2 }));
    const changed = await postViewDraw({ ...where, wall: 'E', requestId: 'rq_abcdefgh', confirmCostUsd: 0.1 }).catch((e) => e);
    expect(changed).toBeInstanceOf(Rc3BibleError);
    expect([changed.status, changed.code, changed.estimateUsd, changed.costUsd]).toEqual([409, 'cost_changed', 0.2, null]);
    fetchMock.mockResolvedValue(reply(502, { error: 'blocked', code: 'provider_error', costUsd: 0.13 }));
    const failed = await postViewDraw({ ...where, wall: 'E', requestId: 'rq_abcdefgi', confirmCostUsd: 0.156 }).catch((e) => e);
    expect([failed.status, failed.code, failed.costUsd]).toEqual([502, 'provider_error', 0.13]);
  });
});
