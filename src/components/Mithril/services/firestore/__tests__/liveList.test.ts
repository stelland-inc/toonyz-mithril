import { beforeEach, describe, expect, it, vi } from 'vitest';

const mockOnSnapshot = vi.fn();
vi.mock('firebase/firestore', () => ({ onSnapshot: (...args: unknown[]) => mockOnSnapshot(...args) }));

import { listenToList } from '../liveList';

type Next = (snapshot: unknown) => void;
const snapshot = (ids: string[], fromCache: boolean, changed = ids.length) => ({
  docs: ids.map((id) => ({ id })),
  metadata: { fromCache },
  docChanges: () => Array.from({ length: changed }),
});

describe('listenToList', () => {
  const stop = vi.fn();
  let next: Next;
  let fail: (error: Error) => void;
  const heard: Array<[string[], boolean]> = [];

  beforeEach(() => {
    heard.length = 0;
    mockOnSnapshot.mockReset().mockImplementation((_ref: unknown, _options: unknown, n: Next, e: typeof fail) => {
      next = n;
      fail = e;
      return stop;
    });
  });
  const listen = (onError?: (error: Error) => void) =>
    listenToList({} as never, (s, answered) => heard.push([s.docs.map((d) => d.id), answered]), onError);

  it('asks for the metadata events, without which an empty list is never confirmed, and returns the unsubscribe', () => {
    expect(listen()).toBe(stop);
    expect(mockOnSnapshot.mock.calls[0][1]).toEqual({ includeMetadataChanges: true });
  });

  it('an empty list from the cache (no answer within 10 s) is not an answer; the server\'s empty list is', () => {
    listen();
    next(snapshot([], true));
    next(snapshot([], false));
    expect(heard).toEqual([
      [[], false],
      [[], true],
    ]);
  });

  it('documents at hand are passed on at once, and as answered when the server has spoken', () => {
    listen();
    next(snapshot(['a'], true));
    next(snapshot(['a', 'b'], false, 1));
    expect(heard).toEqual([
      [['a'], false],
      [['a', 'b'], true],
    ]);
  });

  it('stays answered when the connection drops, and passes on no event that changes no document', () => {
    listen();
    next(snapshot(['a'], false));
    next(snapshot(['a'], true, 0));
    next(snapshot(['a'], false, 0));
    expect(heard).toEqual([[['a'], true]]);
    next(snapshot(['a', 'b'], true, 1));
    expect(heard[1]).toEqual([['a', 'b'], true]);
  });

  it('reports a list that cannot be read', () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => {});
    const onError = vi.fn();
    listen(onError);
    const error = new Error('permission-denied');
    fail(error);
    expect(onError).toHaveBeenCalledWith(error);
    expect(log).toHaveBeenCalled();
    listen();
    expect(() => fail(error)).not.toThrow();
    log.mockRestore();
  });
});
