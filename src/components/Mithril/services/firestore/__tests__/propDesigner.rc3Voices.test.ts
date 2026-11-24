import { beforeEach, describe, expect, it, vi } from 'vitest';

const mockSetDoc = vi.fn();
const mockOnSnapshot = vi.fn();
const DELETE = { __delete: true };

vi.mock('firebase/firestore', () => ({
  collection: vi.fn((_db: unknown, ...path: string[]) => ({ path: path.join('/') })),
  doc: vi.fn((_db: unknown, ...path: string[]) => ({ path: path.join('/') })),
  getDoc: vi.fn(),
  getDocs: vi.fn(),
  setDoc: (...args: unknown[]) => mockSetDoc(...args),
  deleteDoc: vi.fn(),
  deleteField: () => DELETE,
  onSnapshot: (...args: unknown[]) => mockOnSnapshot(...args),
  writeBatch: vi.fn(),
  Timestamp: { now: () => ({ seconds: 1, nanoseconds: 0 }) },
}));
vi.mock('@/lib/firestore', () => ({ db: {} }));
vi.mock('../../s3', () => ({ deletePropImages: vi.fn() }));

import { saveRc3Voice, subscribeRc3Voices } from '../propDesigner';

describe('RC3 voice picks (#1033)', () => {
  beforeEach(() => {
    mockSetDoc.mockReset();
    mockOnSnapshot.mockReset();
  });

  it('a pick writes only that variant key, merged into the settings doc', async () => {
    await saveRc3Voice('p1', 'C_A_PRESENT', 'voice-1');
    expect(mockSetDoc).toHaveBeenCalledWith(
      { path: 'projects/p1/propDesigner/settings' },
      { rc3Voices: { C_A_PRESENT: 'voice-1' } },
      { merge: true }
    );
  });

  it('going back to automatic deletes that key and nothing else', async () => {
    await saveRc3Voice('p1', 'C_A_PRESENT', null);
    expect(mockSetDoc.mock.calls[0][1]).toEqual({ rc3Voices: { C_A_PRESENT: DELETE } });
    expect(mockSetDoc.mock.calls[0][2]).toEqual({ merge: true });
  });

  it('subscribes to the settings doc and hands over a clean map', () => {
    const unsubscribe = vi.fn();
    mockOnSnapshot.mockImplementation((ref: unknown, next: (s: unknown) => void) => {
      expect(ref).toEqual({ path: 'projects/p1/propDesigner/settings' });
      next({ exists: () => true, data: () => ({ rc3Voices: { C_A: 'v1', C_B: '', C_C: 5 } }) });
      next({ exists: () => true, data: () => ({}) });
      next({ exists: () => false, data: () => undefined });
      return unsubscribe;
    });
    const callback = vi.fn();

    expect(subscribeRc3Voices('p1', callback)).toBe(unsubscribe);
    expect(callback.mock.calls.map((c) => c[0])).toEqual([{ C_A: 'v1' }, {}, {}]);
  });
});
