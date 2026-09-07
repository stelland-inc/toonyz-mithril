import { describe, expect, it, vi } from 'vitest';

const { setDocMock } = vi.hoisted(() => ({ setDocMock: vi.fn() }));

vi.mock('firebase/firestore', () => ({
  arrayUnion: vi.fn((value: unknown) => ({ __arrayUnion: value })),
  collection: vi.fn(() => ({})),
  doc: vi.fn(() => ({})),
  getDoc: vi.fn(),
  getDocs: vi.fn(),
  runTransaction: vi.fn(),
  setDoc: setDocMock,
  Timestamp: { now: vi.fn(() => ({})) },
  writeBatch: vi.fn(),
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));

import { extractCanonicalIdToken, linkMasterCharacterCanonicalId } from '../characterMasters';

describe('linkMasterCharacterCanonicalId', () => {
  it('writes the canonical ID token', async () => {
    await linkMasterCharacterCanonicalId('this-life', 'C001', 'C_ELISA_PRESENT');

    expect(setDocMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({ canonicalIds: { __arrayUnion: 'C_ELISA_PRESENT' } }),
      { merge: true }
    );
  });

  it('rejects a UUID instead of writing it', async () => {
    setDocMock.mockClear();
    await expect(
      linkMasterCharacterCanonicalId('this-life', 'C001', '3fa85f64-5717-4562-b3fc-2c963f66afa6')
    ).rejects.toThrow(/UUID/);

    expect(setDocMock).not.toHaveBeenCalled();
  });

  it('no-ops on an empty/whitespace token', async () => {
    setDocMock.mockClear();
    await linkMasterCharacterCanonicalId('this-life', 'C001', '   ');

    expect(setDocMock).not.toHaveBeenCalled();
  });
});

describe('extractCanonicalIdToken', () => {
  it('returns a bare token unchanged', () => {
    expect(extractCanonicalIdToken('C_ELISA')).toBe('C_ELISA');
  });

  it('extracts the token portion of "TOKEN: blurb"', () => {
    expect(
      extractCanonicalIdToken('C_ELISA_VILLAINESS/REGRESSOR: A once-powerful old man...')
    ).toBe('C_ELISA_VILLAINESS/REGRESSOR');
  });

  it('returns "" for a plain display name with no derivable token', () => {
    expect(extractCanonicalIdToken('Elisa the Villainess')).toBe('');
  });

  it('returns "" for an empty name', () => {
    expect(extractCanonicalIdToken('')).toBe('');
  });
});
