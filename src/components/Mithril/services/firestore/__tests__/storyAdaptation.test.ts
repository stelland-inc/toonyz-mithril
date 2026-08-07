import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockGetDoc = vi.fn();
const mockSetDoc = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn(() => ({})),
  deleteDoc: vi.fn(),
  doc: vi.fn((...path: unknown[]) => ({ path: path.slice(1).join('/') })),
  getDoc: (...args: unknown[]) => mockGetDoc(...args),
  getDocs: vi.fn(),
  setDoc: (...args: unknown[]) => mockSetDoc(...args),
  writeBatch: vi.fn(),
  Timestamp: { now: () => ({ seconds: 1, nanoseconds: 0 }) },
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));

let uidCounter = 0;
vi.mock('nanoid', () => ({ nanoid: () => `uid-${++uidCounter}` }));

import { saveStoryAdaptation } from '../storyAdaptation';
import type { AdaptedScene, StoryAdaptationDocument } from '../types';

function scene(overrides: Partial<AdaptedScene> = {}): AdaptedScene {
  return {
    sceneTitle: 'S',
    narrativeBeat: 'b',
    hookType: 'escalation',
    clips: [],
    charactersFeatured: [],
    ...overrides,
  };
}

type SaveInput = Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>;

function saveInput(overrides: Partial<SaveInput> = {}): SaveInput {
  return {
    adaptedScenes: [scene()],
    genre: 'romance',
    adaptationNotes: '',
    estimatedTotalDuration: '90s',
    characterSummary: [],
    ...overrides,
  };
}

/** The part doc is written first, the project doc second. */
function writtenPartDoc() {
  return mockSetDoc.mock.calls[0][1] as Record<string, unknown>;
}

function existingDoc(data: Partial<StoryAdaptationDocument> | null) {
  mockGetDoc.mockResolvedValue({
    exists: () => data !== null,
    data: () => data,
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  uidCounter = 0;
});

describe('saveStoryAdaptation — sceneUid backfill', () => {
  it('assigns a sceneUid to every scene missing one', async () => {
    existingDoc(null);
    await saveStoryAdaptation('p1', saveInput({ adaptedScenes: [scene(), scene()] }));

    const written = writtenPartDoc().adaptedScenes as AdaptedScene[];
    expect(written.map((s) => s.sceneUid)).toEqual(['uid-1', 'uid-2']);
  });

  it('preserves an existing sceneUid', async () => {
    existingDoc(null);
    await saveStoryAdaptation(
      'p1',
      saveInput({ adaptedScenes: [scene({ sceneUid: 'keep-me' }), scene()] })
    );

    const written = writtenPartDoc().adaptedScenes as AdaptedScene[];
    expect(written.map((s) => s.sceneUid)).toEqual(['keep-me', 'uid-1']);
  });
});

describe('saveStoryAdaptation — frozen AI original', () => {
  it('seeds the original when a new job result arrives', async () => {
    existingDoc(null);
    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-a' }));

    const written = writtenPartDoc();
    expect(written.originalJobId).toBe('job-a');
    expect(written.originalScenes).toEqual(written.adaptedScenes);
    expect(written.originalCapturedAt).toBeDefined();
  });

  it('seeds originalScenes carrying the same sceneUids as adaptedScenes', async () => {
    existingDoc(null);
    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-a' }));

    const written = writtenPartDoc();
    const originals = written.originalScenes as AdaptedScene[];
    const edited = written.adaptedScenes as AdaptedScene[];
    expect(originals[0].sceneUid).toBe(edited[0].sceneUid);
    expect(originals[0].sceneUid).toBeDefined();
  });

  it('carries the original forward on a director edit within the same job', async () => {
    const frozen = [scene({ sceneUid: 'u1', sceneTitle: 'AI title' })];
    existingDoc({
      jobId: 'job-a',
      originalJobId: 'job-a',
      originalScenes: frozen,
      originalCapturedAt: { seconds: 99, nanoseconds: 0 } as never,
    });

    await saveStoryAdaptation(
      'p1',
      saveInput({
        jobId: 'job-a',
        adaptedScenes: [scene({ sceneUid: 'u1', sceneTitle: 'director title' })],
      })
    );

    const written = writtenPartDoc();
    expect(written.originalScenes).toEqual(frozen);
    expect(written.originalCapturedAt).toEqual({ seconds: 99, nanoseconds: 0 });
    expect((written.adaptedScenes as AdaptedScene[])[0].sceneTitle).toBe('director title');
  });

  it('re-seeds when a rerun produces a different job id', async () => {
    existingDoc({
      jobId: 'job-a',
      originalJobId: 'job-a',
      originalScenes: [scene({ sceneUid: 'u1', sceneTitle: 'old AI' })],
    });

    await saveStoryAdaptation(
      'p1',
      saveInput({ jobId: 'job-b', adaptedScenes: [scene({ sceneTitle: 'new AI' })] })
    );

    const written = writtenPartDoc();
    expect(written.originalJobId).toBe('job-b');
    expect((written.originalScenes as AdaptedScene[])[0].sceneTitle).toBe('new AI');
  });

  it('re-seeds when the backend promoted a regen without seeding an original', async () => {
    // `promote_story_adaptation_result` writes a fresh jobId with merge=true, so the doc
    // has jobId === originalJobId's successor while originalJobId lags behind.
    existingDoc({
      jobId: 'job-b',
      originalJobId: 'job-a',
      originalScenes: [scene({ sceneUid: 'u1', sceneTitle: 'stale AI' })],
    });

    await saveStoryAdaptation(
      'p1',
      saveInput({ jobId: 'job-b', adaptedScenes: [scene({ sceneTitle: 'promoted AI' })] })
    );

    const written = writtenPartDoc();
    expect(written.originalJobId).toBe('job-b');
    expect((written.originalScenes as AdaptedScene[])[0].sceneTitle).toBe('promoted AI');
  });

  it('clears the original on a JSON import (no jobId)', async () => {
    existingDoc({
      jobId: 'job-a',
      originalJobId: 'job-a',
      originalScenes: [scene({ sceneUid: 'u1' })],
      originalCapturedAt: { seconds: 99, nanoseconds: 0 } as never,
    });

    await saveStoryAdaptation('p1', saveInput());

    const written = writtenPartDoc();
    expect(written).not.toHaveProperty('originalScenes');
    expect(written).not.toHaveProperty('originalJobId');
    expect(written).not.toHaveProperty('originalCapturedAt');
  });

  it('preserves createdAt from the existing document', async () => {
    existingDoc({ createdAt: { seconds: 5, nanoseconds: 0 } as never });
    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-a' }));
    expect(writtenPartDoc().createdAt).toEqual({ seconds: 5, nanoseconds: 0 });
  });
});
