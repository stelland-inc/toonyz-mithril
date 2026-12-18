// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { loadRc3Config, RC3_CONFIG_RETRY_DELAYS_MS, resetRc3ConfigForTests, useRc3Config, useRc3ProjectConfig } from './useRc3Config';

// S3-007 R-M1 (owner decision of 2026-11-24): a failed config read is tried again a bounded number of times.
const CONFIG = { qualityProfile: 'rc3.v4', reviewOverride: false, workflowContract: false, exportContract: false, providerReadiness: false };
const ok = () => ({ ok: true, status: 200, json: async () => CONFIG });
const down = () => ({ ok: false, status: 503, json: async () => ({}) });
const fetchMock = vi.fn();
const configReads = () => fetchMock.mock.calls.filter(([url]) => url === '/api/rc3-config').length;
const flush = () => act(async () => {});
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

beforeEach(() => {
  vi.useFakeTimers();
  resetRc3ConfigForTests();
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  resetRc3ConfigForTests();
});

describe('useRc3Config: reading the server switches again after a failure', () => {
  it('reads once and keeps a config it got', async () => {
    fetchMock.mockResolvedValue(ok());
    const first = renderHook(() => useRc3Config());
    await flush();
    expect(first.result.current).toEqual(CONFIG);
    const second = renderHook(() => useRc3Config());
    await flush();
    expect(second.result.current).toEqual(CONFIG);
    await wait(60_000);
    expect(configReads()).toBe(1);
  });

  it('tries a failed read again after the first wait, and then shows the config', async () => {
    fetchMock.mockResolvedValueOnce(down()).mockResolvedValue(ok());
    const hook = renderHook(() => useRc3Config());
    await flush();
    expect(hook.result.current).toBeNull();
    expect(configReads()).toBe(1);
    await wait(RC3_CONFIG_RETRY_DELAYS_MS[0] - 1);
    expect(configReads()).toBe(1);
    await wait(1);
    expect(configReads()).toBe(2);
    expect(hook.result.current).toEqual(CONFIG);
    await wait(60_000);
    expect(configReads()).toBe(2);
  });

  it('a network failure counts as a failure too', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValue(ok());
    const hook = renderHook(() => useRc3Config());
    await flush();
    expect(hook.result.current).toBeNull();
    await wait(RC3_CONFIG_RETRY_DELAYS_MS[0]);
    expect(hook.result.current).toEqual(CONFIG);
  });

  it('tries a failed read again at most twice, after 2 s and 8 s (owner decision R-M1)', () => {
    expect(RC3_CONFIG_RETRY_DELAYS_MS).toEqual([2_000, 8_000]);
  });

  it('stops after the bounded retries: no loop, the page keeps null', async () => {
    fetchMock.mockResolvedValue(down());
    const hooks = [renderHook(() => useRc3Config()), renderHook(() => useRc3Config()), renderHook(() => useRc3Config())];
    await flush();
    await wait(10 * 60_000);
    expect(configReads()).toBe(1 + RC3_CONFIG_RETRY_DELAYS_MS.length);
    for (const hook of hooks) expect(hook.result.current).toBeNull();
    // A reader mounted later gets the kept failure, without asking again.
    const late = renderHook(() => useRc3Config());
    await flush();
    await wait(60_000);
    expect(late.result.current).toBeNull();
    expect(configReads()).toBe(1 + RC3_CONFIG_RETRY_DELAYS_MS.length);
  });

  it('several readers share each read', async () => {
    fetchMock.mockResolvedValueOnce(down()).mockResolvedValue(ok());
    const hooks = [renderHook(() => useRc3Config()), renderHook(() => useRc3Config())];
    await flush();
    expect(configReads()).toBe(1);
    await wait(RC3_CONFIG_RETRY_DELAYS_MS[0]);
    expect(configReads()).toBe(2);
    for (const hook of hooks) expect(hook.result.current).toEqual(CONFIG);
  });

  it('an unmounted reader schedules nothing more', async () => {
    fetchMock.mockResolvedValue(down());
    const hook = renderHook(() => useRc3Config());
    await flush();
    hook.unmount();
    await wait(10 * 60_000);
    expect(configReads()).toBe(1);
  });

  it('loadRc3Config keeps a failure until its wait is over, then asks again', async () => {
    fetchMock.mockResolvedValueOnce(down()).mockResolvedValue(ok());
    expect(await loadRc3Config()).toBeNull();
    expect(await loadRc3Config()).toBeNull();
    expect(configReads()).toBe(1);
    vi.advanceTimersByTime(RC3_CONFIG_RETRY_DELAYS_MS[0]);
    expect(await loadRc3Config()).toEqual(CONFIG);
    expect(await loadRc3Config()).toEqual(CONFIG);
    expect(configReads()).toBe(2);
  });

  it('a reader that mounts during the wait does not ask early (review finding B2)', async () => {
    fetchMock.mockResolvedValueOnce(down()).mockResolvedValue(ok());
    renderHook(() => useRc3Config());
    await flush();
    await wait(300);
    const late = renderHook(() => useRc3Config());
    await flush();
    await wait(300);
    renderHook(() => useRc3Config());
    await flush();
    expect(configReads()).toBe(1);
    await wait(RC3_CONFIG_RETRY_DELAYS_MS[0]);
    expect(configReads()).toBe(2);
    expect(late.result.current).toEqual(CONFIG);
  });

  it('leaves no timer once the retries are spent', async () => {
    fetchMock.mockResolvedValue(down());
    renderHook(() => useRc3Config());
    renderHook(() => useRc3Config());
    await flush();
    await wait(10 * 60_000);
    expect(configReads()).toBe(1 + RC3_CONFIG_RETRY_DELAYS_MS.length);
    expect(vi.getTimerCount()).toBe(0);
  });

  it('a reader unmounted while a read is in flight sets nothing and leaves no timer', async () => {
    let answer!: (value: unknown) => void;
    fetchMock.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
    const hook = renderHook(() => useRc3Config());
    hook.unmount();
    answer(down());
    await flush();
    await wait(10 * 60_000);
    expect(configReads()).toBe(1);
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe('useRc3ProjectConfig: the room page is opened project by project', () => {
  const answers = (listed: string[]) =>
    fetchMock.mockImplementation(async (url: string) => {
      const id = new URL(url, 'http://x').searchParams.get('projectId');
      return { ok: true, status: 200, json: async () => ({ ...CONFIG, roomRecords: id === null || listed.includes(id) }) };
    });

  it('keeps the place tools where the room page is not opened', async () => {
    answers(['p1']);
    const hook = renderHook(({ id }) => useRc3ProjectConfig(id), { initialProps: { id: 'p2' } });
    await flush();
    await flush();
    expect(hook.result.current?.roomRecords).toBe(false);
    hook.rerender({ id: 'p1' });
    await flush();
    expect(hook.result.current?.roomRecords).toBe(true);
    expect(hook.result.current?.qualityProfile).toBe('rc3.v4');
  });

  it('asks nothing more where the room page is off for everyone', async () => {
    fetchMock.mockResolvedValue(ok());
    const hook = renderHook(() => useRc3ProjectConfig('p1'));
    await flush();
    expect(hook.result.current).toEqual(CONFIG);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
