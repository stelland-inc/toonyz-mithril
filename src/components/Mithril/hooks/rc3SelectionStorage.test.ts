import { describe, expect, it } from 'vitest';

import { readRc3Picks, rc3PicksKey, writeRc3Picks, type PickStorage } from './rc3SelectionStorage';

function memoryStorage(initial: Record<string, string> = {}): PickStorage & { data: Record<string, string> } {
  const data = { ...initial };
  return {
    data,
    getItem: (key) => (key in data ? data[key] : null),
    setItem: (key, value) => {
      data[key] = value;
    },
    removeItem: (key) => {
      delete data[key];
    },
  };
}

const picks = { partIndex: 1, runId: 'r1', directionId: 'd1', storyboardId: 's1', planId: 'pl1' };

describe('rc3SelectionStorage', () => {
  it('keeps the picks per project and reads them back', () => {
    const storage = memoryStorage();
    writeRc3Picks('p1', picks, storage);
    writeRc3Picks('p2', { ...picks, runId: 'r2' }, storage);
    expect(readRc3Picks('p1', storage)).toEqual(picks);
    expect(readRc3Picks('p2', storage)?.runId).toBe('r2');
    expect(readRc3Picks('p3', storage)).toBeNull();
  });

  it('removes the entry when nothing is picked', () => {
    const storage = memoryStorage();
    writeRc3Picks('p1', picks, storage);
    writeRc3Picks('p1', { partIndex: null, runId: null, directionId: null, storyboardId: null, planId: null }, storage);
    expect(storage.data[rc3PicksKey('p1')]).toBeUndefined();
    expect(readRc3Picks('p1', storage)).toBeNull();
  });

  it('reads nothing for no project or no storage', () => {
    expect(readRc3Picks(null, memoryStorage())).toBeNull();
    expect(readRc3Picks('p1', null)).toBeNull();
    expect(() => writeRc3Picks('p1', picks, null)).not.toThrow();
  });

  it('ignores what it cannot read: bad JSON, another version, a list', () => {
    expect(readRc3Picks('p1', memoryStorage({ [rc3PicksKey('p1')]: '{not json' }))).toBeNull();
    expect(readRc3Picks('p1', memoryStorage({ [rc3PicksKey('p1')]: JSON.stringify({ v: 99, runId: 'r1' }) }))).toBeNull();
    expect(readRc3Picks('p1', memoryStorage({ [rc3PicksKey('p1')]: '[1,2]' }))).toBeNull();
  });

  it('drops fields of the wrong shape and keeps the rest', () => {
    const storage = memoryStorage({
      [rc3PicksKey('p1')]: JSON.stringify({ v: 1, partIndex: -2, runId: 7, directionId: '', storyboardId: 's1', planId: null }),
    });
    expect(readRc3Picks('p1', storage)).toEqual({
      partIndex: null,
      runId: null,
      directionId: null,
      storyboardId: 's1',
      planId: null,
    });
  });

  it('never throws when the storage does', () => {
    const broken: PickStorage = {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('full');
      },
      removeItem: () => {
        throw new Error('blocked');
      },
    };
    expect(readRc3Picks('p1', broken)).toBeNull();
    expect(() => writeRc3Picks('p1', picks, broken)).not.toThrow();
  });
});
