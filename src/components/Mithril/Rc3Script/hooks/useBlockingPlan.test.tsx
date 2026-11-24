// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { resetRc3ConfigForTests } from '@/lib/rc3/useRc3Config';
import type { Rc3Direction } from '../../services/firestore/types';
import { blockingPlan, planScene, sceneEntry } from '../utils/stageFixture';
import { planStamp, useBlockingPlan } from './useBlockingPlan';

const fetchMock = vi.fn();
let blocking: unknown = true;
let answers: Array<() => Promise<unknown>> = [];
const reads = () => fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc3-blocking'));
const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body });

const direction = (extra: Partial<Rc3Direction> = {}) =>
  ({ id: 'd1', status: 'ready', directionDigest: 'dd', sceneGraphDigest: 'dd', sceneGraphs: { S01_DOOR: sceneEntry({ extra: { stateValidation: { status: 'review', reviewItems: [{ id: 'q1', open: true }] } } }) }, ...extra }) as unknown as Rc3Direction;
const answered = () =>
  direction({ sceneGraphs: { S01_DOOR: sceneEntry({ extra: { stateValidation: { status: 'accepted', reviewItems: [{ id: 'q1', open: false, answer: { answerId: 'a1', answer: 'accept_staged' } }] } } }) } as never });
const use = (first: Rc3Direction) => renderHook(({ doc }) => useBlockingPlan(doc, 'r1', 'p1'), { initialProps: { doc: first } });

beforeEach(() => {
  resetRc3ConfigForTests();
  blocking = true;
  answers = [];
  fetchMock.mockReset().mockImplementation(async (url: string) => {
    if (String(url).startsWith('/api/rc3-config')) return ok({ blocking });
    const next = answers.shift();
    return next ? next() : ok(blockingPlan([planScene('S01_DOOR')]));
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

describe('useBlockingPlan', () => {
  it('reads the server\'s plan for this direction', async () => {
    const { result } = use(direction());
    await waitFor(() => expect(result.current.status).toBe('ready'));
    expect(result.current.plan?.scenes[0].sceneId).toBe('S01_DOOR');
    const url = new URL(String(reads()[0][0]), 'http://x');
    expect(Object.fromEntries(url.searchParams)).toEqual({ projectId: 'p1', runId: 'r1', directionId: 'd1' });
    expect((reads()[0][1] as RequestInit | undefined)?.method ?? 'GET').toBe('GET');
  });

  it.each([[false], [undefined], ['yes']])('reads nothing where the server does not offer it (%s)', async (value) => {
    blocking = value;
    const { result } = use(direction());
    await act(async () => {});
    expect(result.current).toMatchObject({ status: 'off', plan: null });
    expect(reads()).toHaveLength(0);
  });

  it('is loading until the server\'s switches are read, and off when they never are', async () => {
    let answer: (value: unknown) => void = () => {};
    const usual = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string) => (String(url).startsWith('/api/rc3-config') ? new Promise((resolve) => (answer = resolve)) : usual(url)));
    const { result } = use(direction());
    expect(result.current.status).toBe('loading');
    await act(async () => answer(ok({ blocking: true })));
    await waitFor(() => expect(result.current.status).toBe('ready'));
    cleanup();
    vi.useFakeTimers();
    try {
      resetRc3ConfigForTests();
      fetchMock.mockImplementation(async () => ({ ok: false, status: 503, json: async () => ({}) }));
      const second = use(direction());
      await act(async () => {});
      expect(second.result.current.status).toBe('loading'); // it is tried again
      await act(async () => vi.advanceTimersByTimeAsync(60_000));
      expect(second.result.current).toMatchObject({ status: 'off', plan: null });
    } finally {
      vi.useRealTimers();
    }
  });

  it('reads nothing for a direction that was never staged', async () => {
    const { result } = use(direction({ sceneGraphs: {} }));
    await act(async () => {});
    expect(result.current.status).toBe('off');
    expect(reads()).toHaveLength(0);
  });

  it('a failed read is an error that can be tried again, and never a plan', async () => {
    answers = [async () => ({ ok: false, status: 500, json: async () => ({ error: 'x' }) }), async () => ok({ scenes: 'nonsense' })];
    const { result } = use(direction());
    await waitFor(() => expect(result.current.status).toBe('error'));
    expect(result.current.plan).toBeNull();
    act(() => result.current.retry());
    expect(result.current.status).toBe('loading');
    await waitFor(() => expect(result.current.status).toBe('error'));
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.status).toBe('ready'));
  });

  it('an answer to a state review drops the older plan at once and reads a new one', async () => {
    const { result, rerender } = use(direction());
    await waitFor(() => expect(result.current.status).toBe('ready'));
    let release: (value: unknown) => void = () => {};
    answers = [() => new Promise((resolve) => (release = resolve))];
    rerender({ doc: answered() });
    expect(result.current).toMatchObject({ status: 'loading', plan: null });
    await act(async () => release(ok(blockingPlan([planScene('S02_NEW')]))));
    await waitFor(() => expect(result.current.plan?.scenes[0].sceneId).toBe('S02_NEW'));
    expect(reads()).toHaveLength(2);
  });

  it('an answer to an older read is dropped when it comes late', async () => {
    let late: (value: unknown) => void = () => {};
    answers = [() => new Promise((resolve) => (late = resolve)), async () => ok(blockingPlan([planScene('S_NEW')]))];
    const { result, rerender } = use(direction());
    await waitFor(() => expect(reads()).toHaveLength(1));
    rerender({ doc: answered() });
    await waitFor(() => expect(result.current.plan?.scenes[0].sceneId).toBe('S_NEW'));
    await act(async () => late(ok(blockingPlan([planScene('S_OLD')]))));
    expect(result.current.plan?.scenes[0].sceneId).toBe('S_NEW');
  });

  it('is not read again for a change the plan does not depend on', async () => {
    const { result, rerender } = use(direction());
    await waitFor(() => expect(result.current.status).toBe('ready'));
    rerender({ doc: { ...direction(), updatedAt: 'later' } as unknown as Rc3Direction });
    await act(async () => {});
    expect(reads()).toHaveLength(1);
    expect(result.current.status).toBe('ready');
  });
});

describe('planStamp', () => {
  it('changes with a new staging, a repair, a scene\'s error and every answer', () => {
    const base = planStamp(direction());
    const scene = (extra: Record<string, unknown>) => direction({ sceneGraphs: { S01_DOOR: sceneEntry({ extra }) } as never });
    expect(planStamp(direction())).toBe(base);
    for (const other of [direction({ directionDigest: 'x' }), direction({ sceneGraphDigest: 'x' }), direction({ status: 'running' as never }), answered()])
      expect(planStamp(other)).not.toBe(base);
    // One thing at a time, in one scene.
    const item = (extra: Record<string, unknown> = {}) => ({ stateValidation: { status: 'review', reviewItems: [{ id: 'q1', open: false, answer: { answerId: 'a1', answer: 'accept_staged' }, ...extra }] } });
    const same = planStamp(scene(item()));
    expect(planStamp(scene(item()))).toBe(same);
    for (const changed of [
      { ...item(), error: 'x' },
      { ...item(), repaired: true },
      { stateValidation: { ...item().stateValidation, status: 'accepted' } },
      item({ open: true }),
      item({ id: 'q2' }),
      item({ answer: { answerId: 'a2', answer: 'accept_staged' } }),
      item({ answer: { answerId: 'a1', answer: 'keep_inherited' } }),
      item({ answer: null }),
    ])
      expect(planStamp(scene(changed))).not.toBe(same);
  });
});
