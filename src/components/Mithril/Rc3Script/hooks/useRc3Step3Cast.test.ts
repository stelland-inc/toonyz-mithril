// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';

import { FakeStep3Store, ageState, person } from '../utils/step3RecordsFake.testkit';
import type { Step3RecordList } from '../utils/step3RecordsApi';
import { castRefreshKey, useRc3Step3Cast } from './useRc3Step3Cast';
import { useRc3Step3Records } from './useRc3Step3Records';

/** S3-207 fix pass (S207-R-L2, S207-R-L3): the cast read follows the run and the latest request only. */

type Pending = { runId: string; resolve: (scenes: unknown[]) => void };

function heldFetch() {
  const pending: Pending[] = [];
  const fetchMock = vi.fn(
    (input: RequestInfo | URL) =>
      new Promise<Response>((resolve) => {
        const url = new URL(String(input), 'http://page.test');
        pending.push({
          runId: url.searchParams.get('runId') ?? '',
          resolve: (scenes) => resolve(new Response(JSON.stringify({ scenes }), { status: 200 })),
        });
      })
  );
  vi.stubGlobal('fetch', fetchMock);
  return { pending, fetchMock };
}

const sceneOf = (sceneId: string) => ({ sceneId, number: 1, cast: [] });

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('useRc3Step3Cast', () => {
  it("a new run never shows the old run's scenes, while its own are read", async () => {
    const { pending } = heldFetch();
    const { result, rerender } = renderHook(({ runId }) => useRc3Step3Cast('proj1', runId, true, 'k'), {
      initialProps: { runId: 'runA' },
    });
    await waitFor(() => expect(pending).toHaveLength(1));
    await act(async () => pending[0].resolve([sceneOf('A1')]));
    await waitFor(() => expect(result.current.scenes).toEqual([sceneOf('A1')]));
    rerender({ runId: 'runB' });
    await waitFor(() => expect(pending).toHaveLength(2));
    expect(pending[1].runId).toBe('runB');
    expect(result.current.scenes).toBeNull();
    await act(async () => pending[1].resolve([sceneOf('B1')]));
    await waitFor(() => expect(result.current.scenes).toEqual([sceneOf('B1')]));
  });

  it('only the latest request of one run is taken: an older answer that arrives last is ignored', async () => {
    const { pending } = heldFetch();
    const { result, rerender } = renderHook(({ refresh }) => useRc3Step3Cast('proj1', 'runA', true, refresh), {
      initialProps: { refresh: 'one' },
    });
    await waitFor(() => expect(pending).toHaveLength(1));
    rerender({ refresh: 'two' });
    await waitFor(() => expect(pending).toHaveLength(2));
    await act(async () => pending[1].resolve([sceneOf('NEW')]));
    await waitFor(() => expect(result.current.scenes).toEqual([sceneOf('NEW')]));
    await act(async () => pending[0].resolve([sceneOf('OLD')]));
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)));
    expect(result.current.scenes).toEqual([sceneOf('NEW')]);
    expect(result.current.loading).toBe(false);
  });

  it('an older answer arriving first neither shows its scenes nor ends the loading of the latest read', async () => {
    const { pending } = heldFetch();
    const { result, rerender } = renderHook(({ refresh }) => useRc3Step3Cast('proj1', 'runA', true, refresh), {
      initialProps: { refresh: 'one' },
    });
    await waitFor(() => expect(pending).toHaveLength(1));
    rerender({ refresh: 'two' });
    await waitFor(() => expect(pending).toHaveLength(2));
    await act(async () => pending[0].resolve([sceneOf('OLD')]));
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)));
    expect(result.current.scenes).toBeNull();
    expect(result.current.loading).toBe(true);
    await act(async () => pending[1].resolve([sceneOf('NEW')]));
    await waitFor(() => expect(result.current.scenes).toEqual([sceneOf('NEW')]));
    expect(result.current.loading).toBe(false);
  });

  it('switched off while a read is on its way: its answer is dropped', async () => {
    const { pending } = heldFetch();
    const { result, rerender } = renderHook(({ on }) => useRc3Step3Cast('proj1', 'runA', on, 'k'), {
      initialProps: { on: true },
    });
    await waitFor(() => expect(pending).toHaveLength(1));
    rerender({ on: false });
    await act(async () => pending[0].resolve([sceneOf('A1')]));
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)));
    expect(result.current.scenes).toBeNull();
    expect(result.current.loading).toBe(false);
  });

  it('switched off or with no run, nothing is read', async () => {
    const { fetchMock } = heldFetch();
    renderHook(() => useRc3Step3Cast('proj1', null, true, 'k'));
    renderHook(() => useRc3Step3Cast('proj1', 'runA', false, 'k'));
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)));
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('castRefreshKey', () => {
  const list = (records: Step3RecordList['records']): Step3RecordList => ({
    records, more: false, questions: [], available: { read: true, change: true, approve: true, answer: true, start: false },
  });
  const page = (key: string, states: string[]) => ({
    recordKey: key, readable: true, changeable: true, content: person(key, { ko: key }, states.map((s) => ageState(s, 'teenager'))),
    approvedVersion: null, pendingVersion: 1, decisions: 1, waiting: [], approvedParts: [],
  });

  it('changes with the records, their versions and the decisions taken on the page, and with nothing else', () => {
    const base = castRefreshKey(list([page('a', ['s1'])]), 0);
    expect(castRefreshKey(null, 0)).toBe('');
    expect(castRefreshKey(list([page('a', ['s1'])]), 0)).toBe(base);
    expect(castRefreshKey(list([{ ...page('a', ['s1']), decisions: 7 }]), 0)).toBe(base); // a typed value: no links changed
    expect(castRefreshKey(list([page('a', ['s1', 's2'])]), 0)).not.toBe(base);
    expect(castRefreshKey(list([page('a', ['s1']), page('b', [])]), 0)).not.toBe(base);
    expect(castRefreshKey(list([page('a', ['s1'])]), 1)).not.toBe(base);
  });
});

describe('useRc3Step3Records: decided', () => {
  it('counts the approvals and answers that were taken, not the changes or the refusals', async () => {
    const store = new FakeStep3Store('u1');
    store.add(person('chr_a', { ko: '가' }, [ageState('st_now', 'teenager')]));
    store.questions = [
      { name: '가', type: 'CHARACTER', role: null, from: 'glossary', ids: [{ id: 'C_A2', ageCategory: 'teenager', why: 'x', candidates: [{ recordKey: 'chr_a', stateKey: 'st_now', why: 'x' }] }] },
    ];
    vi.stubGlobal('fetch', vi.fn(store.fetch));
    const { result } = renderHook(() => useRc3Step3Records('proj1', true));
    await waitFor(() => expect(result.current.list).not.toBeNull());
    expect(result.current.decided).toBe(0);
    const record = () => result.current.list!.records[0];
    await act(async () => void (await result.current.change(record(), [{ op: 'design', where: 'states.st_now.build', text: { ko: '큰 키' } }], 'r')));
    expect(result.current.decided).toBe(0);
    await act(async () => void (await result.current.approve(record(), ['record', 'state_st_now'])));
    expect(result.current.decided).toBe(1);
    await act(async () => void (await result.current.answer('C_A2', { answer: 'same', recordKey: 'chr_a', states: { C_A2: 'st_now' } })));
    expect(result.current.decided).toBe(2);
    store.phase5 = false; // refused: nothing was decided
    await act(async () => void (await result.current.approve(record(), ['state_st_now'])));
    expect(result.current.decided).toBe(2);
  });
});
