import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockGetDocs = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn(),
  collectionGroup: vi.fn((_db: unknown, name: string) => ({ group: name })),
  deleteDoc: vi.fn(),
  doc: vi.fn(),
  getDoc: vi.fn(),
  getDocs: (...args: unknown[]) => mockGetDocs(...args),
  setDoc: vi.fn(),
  Timestamp: { now: vi.fn(), fromDate: vi.fn() },
  writeBatch: vi.fn(),
}));
vi.mock('nanoid', () => ({ nanoid: () => 'id' }));
vi.mock('@/lib/firestore', () => ({ db: {} }));
vi.mock('../storySplitter', () => ({ getStorySplitsDocument: vi.fn() }));

import { listAdaptationDocSummaries, listAdaptationSceneCounts } from '../storyAdaptation';

// ref.parent.parent.parent.id === 'storyAdaptation' is what marks a real adaptation part.
function adaptationPart(id: string, data: Record<string, unknown>) {
  return {
    id,
    data: () => data,
    ref: { parent: { parent: { parent: { id: 'storyAdaptation' } } } },
  };
}

const original = adaptationPart('part_0', {
  projectId: 'a',
  partIndex: 0,
  jobId: 'j',
  originalScenes: [{}, {}],
  adaptedScenes: [{}, {}],
});
const copy = adaptationPart('part_0', {
  projectId: 'b',
  copiedFromProjectId: 'a',
  partIndex: 0,
  jobId: 'j',
  originalScenes: [{}, {}],
  adaptedScenes: [{}, {}],
});
const legacyCopy = {
  id: 'data',
  data: () => ({ projectId: 'c', copiedFromProjectId: 'a', originalScenes: [{}] }),
};

beforeEach(() => {
  vi.clearAllMocks();
  mockGetDocs.mockImplementation(async (ref: { group: string }) => ({
    docs: ref.group === 'parts' ? [original, copy] : [legacyCopy],
  }));
});

describe('listAdaptationSceneCounts copies (#978)', () => {
  it('skips copied parts by default', async () => {
    const { cases } = await listAdaptationSceneCounts();

    expect(cases.map((c) => c.projectId)).toEqual(['a']);
  });

  it('counts copies with includeCopies', async () => {
    const { cases } = await listAdaptationSceneCounts({ includeCopies: true });

    expect(cases.map((c) => c.projectId)).toEqual(['a', 'b', 'c']);
  });

  it('does not count a skipped copy as excluded', async () => {
    const { excludedCases } = await listAdaptationSceneCounts();

    expect(excludedCases).toBe(0);
  });
});

describe('listAdaptationDocSummaries copies (#978)', () => {
  it('skips copied parts by default', async () => {
    const summaries = await listAdaptationDocSummaries();

    expect(summaries.map((s) => s.projectId)).toEqual(['a']);
  });

  it('includes copies with includeCopies', async () => {
    const summaries = await listAdaptationDocSummaries({ includeCopies: true });

    expect(summaries.map((s) => s.projectId)).toEqual(['a', 'b', 'c']);
  });
});
