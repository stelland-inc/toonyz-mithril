// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';

import { answerStep3Question, listStep3Records } from '../utils/step3RecordsApi';
import { useRc3Step3Records } from './useRc3Step3Records';

/** CD-103: the records of the character page are listed, and answered, against the page's run. */

const LIST = { records: [], more: false, questions: [], available: { read: true, change: true, approve: true, answer: true, start: false } };

function backend() {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : null;
    return new Response(JSON.stringify(url.includes('/answer') ? { outcome: 'written', body } : LIST), { status: 200 });
  });
  vi.stubGlobal('fetch', fetch);
  return fetch;
}

const urls = (fetch: ReturnType<typeof backend>) => fetch.mock.calls.map(([url]) => String(url));
const bodies = (fetch: ReturnType<typeof backend>) =>
  fetch.mock.calls.filter(([, init]) => init?.body).map(([, init]) => JSON.parse(String(init?.body)));

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('CD-103: the API carries the run', () => {
  it.fails('the list names the run', async () => {
    const fetch = backend();
    await (listStep3Records as (projectId: string, runId?: string | null) => Promise<unknown>)('p1', 'run_1');
    expect(urls(fetch)).toEqual(['/api/rc3-step3-records?projectId=p1&runId=run_1']);
  });

  it('the list without a run is as before', async () => {
    const fetch = backend();
    await listStep3Records('p1');
    expect(urls(fetch)).toEqual(['/api/rc3-step3-records?projectId=p1']);
  });

  it.fails('an answer names the run', async () => {
    const fetch = backend();
    const answer = answerStep3Question as (...args: unknown[]) => Promise<unknown>;
    await answer('p1', ['C_X'], { answer: 'new', ids: ['C_X'] }, 'page_request_1', 'run_1');
    expect(bodies(fetch)).toEqual([
      { projectId: 'p1', requestId: 'page_request_1', questionIds: ['C_X'], reply: { answer: 'new', ids: ['C_X'] }, runId: 'run_1' },
    ]);
  });
});

describe('CD-103: the hook lists and answers against the page\'s run', () => {
  it.fails('with a run: the list and the answer name it, and a new run is listed again', async () => {
    const fetch = backend();
    const hook = useRc3Step3Records as (projectId: string | null, enabled: boolean, runId?: string | null) => ReturnType<typeof useRc3Step3Records>;
    const { result, rerender } = renderHook(({ run }) => hook('p1', true, run), { initialProps: { run: 'run_1' as string | null } });
    await waitFor(() => expect(result.current.list).not.toBeNull());
    await act(async () => {
      await result.current.answer('C_X', { answer: 'new', ids: ['C_X'] }, ['C_X']);
    });
    expect(urls(fetch).filter((u) => !u.includes('/answer'))[0]).toBe('/api/rc3-step3-records?projectId=p1&runId=run_1');
    expect(bodies(fetch)[0]).toMatchObject({ projectId: 'p1', questionIds: ['C_X'], runId: 'run_1' });
    rerender({ run: 'run_2' });
    await waitFor(() => expect(urls(fetch)).toContain('/api/rc3-step3-records?projectId=p1&runId=run_2'));
  });

  it('without a run: as before', async () => {
    const fetch = backend();
    const { result } = renderHook(() => useRc3Step3Records('p1', true));
    await waitFor(() => expect(result.current.list).not.toBeNull());
    await act(async () => {
      await result.current.answer('C_X', { answer: 'new', ids: ['C_X'] }, ['C_X']);
    });
    expect(urls(fetch)[0]).toBe('/api/rc3-step3-records?projectId=p1');
    expect(bodies(fetch)[0]).not.toHaveProperty('runId');
  });
});
