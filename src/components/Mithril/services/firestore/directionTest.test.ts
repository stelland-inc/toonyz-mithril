import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/firestore', () => ({ db: {} }));

const wheres: Array<[string, string, unknown]> = [];
let emit: (snap: { docs: Array<{ id: string; data: () => Record<string, unknown> }> }) => void = () => {};
let fail: (e: Error) => void = () => {};

vi.mock('firebase/firestore', () => ({
  collection: (_db: unknown, name: string) => ({ name }),
  where: (f: string, op: string, v: unknown) => {
    wheres.push([f, op, v]);
    return { f, op, v };
  },
  query: (c: unknown, ...rest: unknown[]) => ({ c, rest }),
  onSnapshot: (_q: unknown, cb: typeof emit, onErr: (e: Error) => void) => {
    emit = cb;
    fail = onErr;
    return () => {};
  },
}));

import { subscribeToDirectionTestJobs } from './directionTest';

beforeEach(() => {
  wheres.length = 0;
});

describe('subscribeToDirectionTestJobs', () => {
  it('filters by project and user for a PD', () => {
    subscribeToDirectionTestJobs('u1', () => {});
    expect(wheres).toEqual([
      ['project_id', '==', 'direction-test'],
      ['user_id', '==', 'u1'],
    ]);
  });

  it('drops the user filter for an admin', () => {
    subscribeToDirectionTestJobs(null, () => {});
    expect(wheres).toEqual([['project_id', '==', 'direction-test']]);
  });

  it('delivers newest first', () => {
    const cb = vi.fn();
    subscribeToDirectionTestJobs('u1', cb);
    emit({
      docs: [
        { id: 'old', data: () => ({ created_at: '1970-01-01T00:00:01Z' }) },
        { id: 'new', data: () => ({ created_at: '1970-01-01T00:00:03Z' }) },
        { id: 'mid', data: () => ({ created_at: '1970-01-01T00:00:02Z' }) },
      ],
    });
    expect(cb.mock.calls[0][0].map((j: { id: string }) => j.id)).toEqual(['new', 'mid', 'old']);
  });

  it('reports a listener error to the caller', () => {
    const onError = vi.fn();
    const log = vi.spyOn(console, 'error').mockImplementation(() => {});
    subscribeToDirectionTestJobs('u1', () => {}, onError);
    const err = new Error('permission-denied');
    fail(err);
    expect(onError).toHaveBeenCalledWith(err);
    log.mockRestore();
  });
});
