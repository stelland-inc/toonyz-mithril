// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { Rc3IdentityList } from '@/lib/rc3/rc3Identity';

const api = vi.hoisted(() => ({
  fetchRc3Identity: vi.fn(),
  saveRc3IdentityRecord: vi.fn(),
  cutRc3Crops: vi.fn(),
  decideRc3Crops: vi.fn(),
}));
vi.mock('@/lib/rc3/rc3Identity', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3Identity')>()),
  ...api,
}));

import { useRc3Identity } from './useRc3Identity';

const list = (records: Rc3IdentityList['records'] = {}): Rc3IdentityList => ({ rows: [], records, findings: [] });
const link = (inheritsFrom: string) => ({ inheritsFrom, ageNote: '', constraints: [] });
const refused = (message: string, code: string) => Object.assign(new Error(message), { code });

describe('useRc3Identity: saving a record (Step 3 M0, S3-005, fix pass 5)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.saveRc3IdentityRecord.mockResolvedValue({ record: {} });
    api.fetchRc3Identity.mockResolvedValue(list());
  });

  async function mounted() {
    const hook = renderHook(() => useRc3Identity('proj1', true));
    await waitFor(() => expect(hook.result.current.list).not.toBeNull());
    return hook;
  }

  it('sends the save as it is, with the version the form started from; no read first; re-reads after it is stored', async () => {
    const hook = await mounted();
    const reads = api.fetchRc3Identity.mock.calls.length;
    let ok: boolean | undefined;
    await act(async () => {
      ok = await hook.result.current.saveRecord('C_P', link('C_T'), 3);
    });
    expect(ok).toBe(true);
    expect(api.saveRc3IdentityRecord).toHaveBeenCalledWith('proj1', 'C_P', link('C_T'), 3);
    // One read: after the save, to show what was stored. None before it (the server checks in its transaction).
    expect(api.fetchRc3Identity.mock.calls.length).toBe(reads + 1);
    expect(api.fetchRc3Identity.mock.invocationCallOrder.at(-1)).toBeGreaterThan(
      api.saveRc3IdentityRecord.mock.invocationCallOrder[0]
    );
    expect(hook.result.current.error).toBeNull();
  });

  it("names the server's refusals (a loop, a base with no sheet, a form older than the record) and reads again", async () => {
    const hook = await mounted();
    for (const [error, refusal] of [
      [refused('INHERITS_FROM_LOOP', 'invalid_record'), 'loop'],
      [refused('INHERITS_FROM_UNKNOWN', 'invalid_record'), 'unknown_base'],
      [refused('RECORD_CHANGED', 'record_changed'), 'changed'],
    ] as const) {
      api.saveRc3IdentityRecord.mockRejectedValueOnce(error);
      const reads = api.fetchRc3Identity.mock.calls.length;
      let ok: boolean | undefined;
      await act(async () => {
        ok = await hook.result.current.saveRecord('C_P', link('C_T'), 1);
      });
      expect(ok).toBe(false);
      expect(hook.result.current.error).toEqual({ entityId: 'C_P', message: error.message, refusal });
      expect(api.fetchRc3Identity.mock.calls.length).toBe(reads + 1);
    }
  });

  it('any other failure is reported as before, with no refusal and no extra read', async () => {
    const hook = await mounted();
    api.saveRc3IdentityRecord.mockRejectedValueOnce(new Error('Request failed'));
    const reads = api.fetchRc3Identity.mock.calls.length;
    let ok: boolean | undefined;
    await act(async () => {
      ok = await hook.result.current.saveRecord('C_P', link('C_T'));
    });
    expect(ok).toBe(false);
    expect(hook.result.current.error).toEqual({ entityId: 'C_P', message: 'Request failed' });
    expect(api.fetchRc3Identity.mock.calls.length).toBe(reads);
  });
});

describe('useRc3Identity: reading the list (fix pass 6)', () => {
  function deferred<T>() {
    let resolve!: (value: T) => void;
    let reject!: (reason: unknown) => void;
    const promise = new Promise<T>((res, rej) => {
      resolve = res;
      reject = rej;
    });
    return { promise, resolve, reject };
  }
  const withRecord = list({ C_P: { ...link('C_T'), version: 3 } });

  beforeEach(() => {
    vi.clearAllMocks();
    api.fetchRc3Identity.mockReset();
  });

  it('first load: no list while loading, then the list and "ready"', async () => {
    const first = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(first.promise);
    const hook = renderHook(() => useRc3Identity('proj1', true, 'k1'));
    expect(hook.result.current.list).toBeNull();
    expect(hook.result.current.listState).toBe('loading');
    await act(async () => first.resolve(withRecord));
    expect(hook.result.current.list).toEqual(withRecord);
    expect(hook.result.current.listState).toBe('ready');
  });

  it('a background re-read keeps the last list (never empty, never null) until the new one arrives', async () => {
    api.fetchRc3Identity.mockResolvedValueOnce(withRecord);
    const hook = renderHook(({ key }) => useRc3Identity('proj1', true, key), { initialProps: { key: 'k1' } });
    await waitFor(() => expect(hook.result.current.listState).toBe('ready'));
    const shown = hook.result.current.list;
    const again = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(again.promise);
    hook.rerender({ key: 'k2' });
    expect(hook.result.current.list).toBe(shown);
    expect(hook.result.current.listState).toBe('reloading');
    const newer = list({ C_P: { ...link('C_C'), version: 4 } });
    await act(async () => again.resolve(newer));
    expect(hook.result.current.list).toEqual(newer);
    expect(hook.result.current.listState).toBe('ready');
  });

  it('a failed re-read keeps the last list read and says it is from an earlier read', async () => {
    api.fetchRc3Identity.mockResolvedValueOnce(withRecord);
    const hook = renderHook(({ key }) => useRc3Identity('proj1', true, key), { initialProps: { key: 'k1' } });
    await waitFor(() => expect(hook.result.current.listState).toBe('ready'));
    api.fetchRc3Identity.mockRejectedValueOnce(new Error('offline'));
    hook.rerender({ key: 'k2' });
    await waitFor(() => expect(hook.result.current.listState).toBe('stale'));
    expect(hook.result.current.list).toEqual(withRecord);
  });

  it('a list read with nothing saved is a loaded list, apart from a list not read yet', async () => {
    api.fetchRc3Identity.mockResolvedValueOnce(list({}));
    const hook = renderHook(() => useRc3Identity('proj1', true, 'k1'));
    await waitFor(() => expect(hook.result.current.listState).toBe('ready'));
    expect(hook.result.current.list).toEqual(list({}));
  });

  it('a failed first read: no list, state "failed"', async () => {
    api.fetchRc3Identity.mockRejectedValueOnce(new Error('offline'));
    const hook = renderHook(() => useRc3Identity('proj1', true, 'k1'));
    await waitFor(() => expect(hook.result.current.listState).toBe('failed'));
    expect(hook.result.current.list).toBeNull();
  });

  it('another project: the earlier project\'s list is never shown for it', async () => {
    api.fetchRc3Identity.mockResolvedValueOnce(withRecord);
    const hook = renderHook(({ project }) => useRc3Identity(project, true, 'k1'), { initialProps: { project: 'proj1' } });
    await waitFor(() => expect(hook.result.current.listState).toBe('ready'));
    const other = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(other.promise);
    hook.rerender({ project: 'proj2' });
    expect(hook.result.current.list).toBeNull();
    expect(hook.result.current.listState).toBe('loading');
    await act(async () => other.resolve(list({})));
    expect(hook.result.current.list).toEqual(list({}));
  });

  it('an older answer that arrives after a newer one is ignored', async () => {
    api.fetchRc3Identity.mockResolvedValueOnce(withRecord);
    const hook = renderHook(({ key }) => useRc3Identity('proj1', true, key), { initialProps: { key: 'k1' } });
    await waitFor(() => expect(hook.result.current.listState).toBe('ready'));
    const older = deferred<Rc3IdentityList>();
    const newer = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise);
    hook.rerender({ key: 'k2' });
    hook.rerender({ key: 'k3' });
    const latest = list({ C_P: { ...link('C_C'), version: 5 } });
    await act(async () => newer.resolve(latest));
    await act(async () => older.resolve(list({ C_P: { ...link('C_T'), version: 4 } })));
    expect(hook.result.current.list).toEqual(latest);
    expect(hook.result.current.listState).toBe('ready');
  });
});

describe('useRc3Identity: a stored save, and actions across lifetimes (fix pass 7)', () => {
  function deferred<T>() {
    let resolve!: (value: T) => void;
    const promise = new Promise<T>((res) => {
      resolve = res;
    });
    return { promise, resolve };
  }
  const v3 = list({ C_P: { ...link('C_T'), version: 3 } });

  beforeEach(() => {
    vi.clearAllMocks();
    api.fetchRc3Identity.mockReset();
    api.saveRc3IdentityRecord.mockReset();
  });

  it('shows the stored record at once, before the read after the save answers; lastSaved names it until a read succeeds', async () => {
    api.fetchRc3Identity.mockResolvedValueOnce(v3);
    const hook = renderHook(() => useRc3Identity('proj1', true, 'k1'));
    await waitFor(() => expect(hook.result.current.listState).toBe('ready'));
    expect(hook.result.current.listProject).toBe('proj1');
    const readAfter = deferred<Rc3IdentityList>();
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: { ...link('C_C'), version: 4 } });
    api.fetchRc3Identity.mockReturnValueOnce(readAfter.promise);
    let saving!: Promise<boolean>;
    act(() => {
      saving = hook.result.current.saveRecord('C_P', link('C_C'), 3);
    });
    await waitFor(() => expect(hook.result.current.list?.records.C_P?.version).toBe(4));
    expect(hook.result.current.listState).toBe('reloading');
    expect(hook.result.current.lastSaved).toEqual({ entityId: 'C_P', version: 4 });
    await act(async () => readAfter.resolve(list({ C_P: { ...link('C_C'), version: 4 } })));
    expect(await saving).toBe(true);
    expect(hook.result.current.listState).toBe('ready');
    expect(hook.result.current.lastSaved).toBeNull();
  });

  it('reload() reads the current project again; nothing while identity assets are off', async () => {
    api.fetchRc3Identity.mockResolvedValueOnce(v3);
    const hook = renderHook(({ on }) => useRc3Identity('proj1', on, 'k1'), { initialProps: { on: true } });
    await waitFor(() => expect(hook.result.current.listState).toBe('ready'));
    api.fetchRc3Identity.mockResolvedValueOnce(v3);
    await act(async () => hook.result.current.reload());
    expect(api.fetchRc3Identity.mock.calls.map((c) => c[0])).toEqual(['proj1', 'proj1']);
    hook.rerender({ on: false });
    await act(async () => hook.result.current.reload());
    expect(api.fetchRc3Identity).toHaveBeenCalledTimes(2);
    expect(hook.result.current.list).toBeNull();
  });

  it('a save that completes after the project changed reports that it was stored, and touches nothing shown', async () => {
    api.fetchRc3Identity.mockResolvedValueOnce(v3);
    const hook = renderHook(({ project }) => useRc3Identity(project, true, 'k1'), { initialProps: { project: 'proj1' } });
    await waitFor(() => expect(hook.result.current.listState).toBe('ready'));
    const stored = deferred<{ record: ReturnType<typeof link> & { version: number } }>();
    api.saveRc3IdentityRecord.mockReturnValueOnce(stored.promise);
    let saving!: Promise<boolean>;
    act(() => {
      saving = hook.result.current.saveRecord('C_P', link('C_C'), 3);
    });
    expect(hook.result.current.busy).toEqual(['C_P']);
    const other = list({ C_P: { ...link('C_T'), version: 7 } });
    api.fetchRc3Identity.mockResolvedValueOnce(other);
    hook.rerender({ project: 'proj2' });
    await waitFor(() => expect(hook.result.current.listProject).toBe('proj2'));
    expect(hook.result.current.busy).toEqual([]);
    await act(async () => stored.resolve({ record: { ...link('C_C'), version: 4 } }));
    expect(await saving).toBe(true);
    expect(hook.result.current.list).toEqual(other);
    expect(hook.result.current.lastSaved).toBeNull();
    expect(api.fetchRc3Identity.mock.calls.map((c) => c[0])).toEqual(['proj1', 'proj2']);
  });
});

