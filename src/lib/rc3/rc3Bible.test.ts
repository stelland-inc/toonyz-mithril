import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  fetchProjectRooms,
  fetchRoomReview,
  isReviewUnavailable,
  newRequestId,
  postRoomDecision,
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
