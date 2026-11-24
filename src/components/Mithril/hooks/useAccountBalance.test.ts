// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  CreditTransaction,
  ProjectSpend,
  UserCredits,
} from '@/components/Mithril/services/firestore/types';

type Listener<T> = { cb: (v: T) => void; err?: (e: Error) => void; off: ReturnType<typeof vi.fn> };
const creditListeners: Listener<UserCredits | null>[] = [];
const spendListeners: Listener<ProjectSpend | null>[] = [];
const chargeListeners: (Listener<CreditTransaction[]> & { projectId: string })[] = [];
let auth = { user: { id: 'u1' } as { id: string } | null, isAdmin: false };

vi.mock('@/components/Mithril/auth/MithrilAuthContext', () => ({
  useMithrilAuth: () => auth,
}));
vi.mock('@/components/Mithril/services/firestore/credits', () => ({
  subscribeToUserCredits: (_uid: string, cb: (v: UserCredits | null) => void) => {
    const off = vi.fn();
    creditListeners.push({ cb, off });
    return off;
  },
  subscribeToProjectSpend: (_uid: string, _pid: string, cb: (v: ProjectSpend | null) => void) => {
    const off = vi.fn();
    spendListeners.push({ cb, off });
    return off;
  },
  subscribeToProjectCharges: (
    _uid: string,
    projectId: string,
    cb: (v: CreditTransaction[]) => void,
    err?: (e: Error) => void,
  ) => {
    const off = vi.fn();
    chargeListeners.push({ cb, err, off, projectId });
    return off;
  },
}));

import { useAccountBalance } from './useAccountBalance';

beforeEach(() => {
  creditListeners.length = 0;
  spendListeners.length = 0;
  chargeListeners.length = 0;
  auth = { user: { id: 'u1' }, isAdmin: false };
});
afterEach(cleanup);

const tx = (over: Partial<CreditTransaction>): CreditTransaction => ({
  id: 'r',
  user_id: 'u1',
  project_id: 'p1',
  job_id: 'j1',
  job_type: 'rc3_frame',
  provider_id: 'gemini',
  cost_usd: 0.039,
  created_at: '2026-11-23T10:00:00Z',
  balance_after_usd: 4.961,
  ...over,
});

describe('useAccountBalance', () => {
  it('handles a missing user_credits doc as no grant', () => {
    const { result } = renderHook(() => useAccountBalance('p1'));
    expect(result.current.loaded).toBe(false);
    act(() => creditListeners[0].cb(null));
    expect(result.current.loaded).toBe(true);
    expect(result.current.remainingUsd).toBeNull();
    expect(result.current.grantedUsd).toBeNull();
    expect(result.current.projectSpentUsd).toBe(0);
  });

  it('computes remaining and project spend live', () => {
    const { result } = renderHook(() => useAccountBalance('p1'));
    act(() => {
      creditListeners[0].cb({ user_id: 'u1', total_used_usd: 3, baseline_used_usd: 1, granted_usd: 5 });
      spendListeners[0].cb({ project_id: 'p1', used_usd: 0.8 });
      chargeListeners[0].cb([tx({})]);
    });
    expect(result.current.remainingUsd).toBe(3);
    expect(result.current.grantedUsd).toBe(5);
    expect(result.current.projectSpentUsd).toBe(0.8);
    expect(result.current.charges).toHaveLength(1);
  });

  it('resets project state and re-subscribes when the project changes', () => {
    const { result, rerender } = renderHook(({ id }) => useAccountBalance(id), {
      initialProps: { id: 'p1' as string | null },
    });
    act(() => {
      spendListeners[0].cb({ project_id: 'p1', used_usd: 2 });
      chargeListeners[0].cb([tx({})]);
    });
    rerender({ id: 'p2' });
    expect(spendListeners[0].off).toHaveBeenCalled();
    expect(chargeListeners[0].off).toHaveBeenCalled();
    expect(result.current.projectSpentUsd).toBe(0);
    expect(result.current.charges).toEqual([]);
    expect(chargeListeners[1].projectId).toBe('p2');
  });

  it('keeps the chip data when the charges query fails', () => {
    const { result } = renderHook(() => useAccountBalance('p1'));
    act(() => {
      creditListeners[0].cb({ user_id: 'u1', total_used_usd: 0, granted_usd: 5 });
      chargeListeners[0].err?.(new Error('index'));
    });
    expect(result.current.chargesError).toBe(true);
    expect(result.current.remainingUsd).toBe(5);
  });

  it('does not subscribe without a user and reports admin', () => {
    auth = { user: null, isAdmin: false };
    renderHook(() => useAccountBalance('p1'));
    expect(creditListeners).toHaveLength(0);
    auth = { user: { id: 'a1' }, isAdmin: true };
    const { result } = renderHook(() => useAccountBalance('p1'));
    expect(result.current.isAdmin).toBe(true);
  });
});
