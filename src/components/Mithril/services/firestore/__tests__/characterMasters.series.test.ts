import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockGetDocs = vi.fn();
const mockSetDoc = vi.fn();
const mockWhere = vi.fn((...args: unknown[]) => ({ where: args }));

vi.mock('firebase/firestore', () => ({
  collection: vi.fn((_db: unknown, path: string) => ({ path })),
  doc: vi.fn((ref: { path?: string }) => ({ id: 'auto-id-1', path: ref?.path })),
  getDoc: vi.fn(),
  getDocs: (...args: unknown[]) => mockGetDocs(...args),
  setDoc: (...args: unknown[]) => mockSetDoc(...args),
  query: vi.fn((...args: unknown[]) => ({ query: args })),
  where: (...args: unknown[]) => mockWhere(...args),
  runTransaction: vi.fn(),
  arrayUnion: vi.fn(),
  writeBatch: vi.fn(),
  Timestamp: class {
    static now() {
      return { seconds: 1, nanoseconds: 0 };
    }
  },
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));

import { createSeries, listSeriesFor, normalizeSeriesName } from '../characterMasters';

function seriesDoc(id: string, data: Record<string, unknown>) {
  return { id, data: () => data };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('normalizeSeriesName (#986)', () => {
  it('trims, lowercases and collapses whitespace', () => {
    expect(normalizeSeriesName('  Solo   Leveling ')).toBe('solo leveling');
  });

  it('treats decomposed and composed Hangul as one name', () => {
    const composed = '한글';
    const decomposed = composed.normalize('NFD');
    expect(decomposed).not.toBe(composed);
    expect(normalizeSeriesName(decomposed)).toBe(normalizeSeriesName(composed));
  });
});

describe('createSeries (#986)', () => {
  it('writes a generated ID with projectType and ownerId, not a name slug', async () => {
    mockGetDocs.mockResolvedValue({ docs: [] });

    const result = await createSeries({
      name: ' My Series ',
      projectType: 'text-to-video',
      ownerId: 'user-1',
    });

    expect(result.created).toBe(true);
    expect(mockSetDoc).toHaveBeenCalledTimes(1);
    const [ref, data] = mockSetDoc.mock.calls[0];
    expect(ref.id).toBe('auto-id-1');
    expect(data).toMatchObject({
      id: 'auto-id-1',
      name: 'My Series',
      projectType: 'text-to-video',
      ownerId: 'user-1',
    });
    expect(data).not.toHaveProperty('ipCode');
  });

  it('queries only the same owner and project type for duplicates', async () => {
    mockGetDocs.mockResolvedValue({ docs: [] });

    await createSeries({ name: 'A', projectType: 'text-to-video-nsfw', ownerId: 'user-2' });

    expect(mockWhere).toHaveBeenCalledWith('ownerId', '==', 'user-2');
    expect(mockWhere).toHaveBeenCalledWith('projectType', '==', 'text-to-video-nsfw');
  });

  it('refuses a normalized-name duplicate and returns the existing doc', async () => {
    mockGetDocs.mockResolvedValue({
      docs: [seriesDoc('existing-1', { name: 'my  SERIES', projectType: 'text-to-video', ownerId: 'user-1' })],
    });

    const result = await createSeries({
      name: 'My Series',
      projectType: 'text-to-video',
      ownerId: 'user-1',
    });

    expect(result).toMatchObject({ created: false, existing: { id: 'existing-1' } });
    expect(mockSetDoc).not.toHaveBeenCalled();
  });

  it('rejects an empty name', async () => {
    await expect(
      createSeries({ name: '   ', projectType: 'text-to-video', ownerId: 'user-1' })
    ).rejects.toThrow('Series name is required');
    expect(mockSetDoc).not.toHaveBeenCalled();
  });
});

describe('listSeriesFor (#986)', () => {
  const docs = [
    seriesDoc('mine', { name: 'B mine', projectType: 'text-to-video', ownerId: 'user-1' }),
    seriesDoc('theirs', { name: 'A theirs', projectType: 'text-to-video', ownerId: 'user-2' }),
    seriesDoc('nsfw', { name: 'C nsfw', projectType: 'text-to-video-nsfw', ownerId: 'user-1' }),
    seriesDoc('legacy', { name: 'D legacy' }),
  ];

  beforeEach(() => {
    mockGetDocs.mockResolvedValue({ docs });
  });

  it('returns only own series of the exact type', async () => {
    const list = await listSeriesFor({
      projectType: 'text-to-video',
      user: { id: 'user-1', role: 'user' },
    });
    expect(list.map((s) => s.id)).toEqual(['mine']);
  });

  it('lets an admin see every owner, still exact type', async () => {
    const list = await listSeriesFor({
      projectType: 'text-to-video',
      user: { id: 'admin-1', role: 'admin' },
    });
    expect(list.map((s) => s.id)).toEqual(['theirs', 'mine']);
  });

  it('never lists legacy docs with no projectType', async () => {
    const list = await listSeriesFor({
      projectType: 'text-to-video',
      user: { id: 'admin-1', role: 'admin' },
    });
    expect(list.map((s) => s.id)).not.toContain('legacy');
  });
});
