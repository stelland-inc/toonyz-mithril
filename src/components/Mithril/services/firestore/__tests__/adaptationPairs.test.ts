import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockGetDoc = vi.fn();
const mockSetDoc = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn(() => ({})),
  doc: vi.fn((_db: unknown, ...path: string[]) => ({ path: path.join('/') })),
  getDoc: (...args: unknown[]) => mockGetDoc(...args),
  getDocs: vi.fn(),
  query: vi.fn(),
  setDoc: (...args: unknown[]) => mockSetDoc(...args),
  where: vi.fn(),
  Timestamp: { now: () => ({ seconds: 1, nanoseconds: 0 }) },
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));

import { buildPairId, captureAdaptationPair, detectSceneSourceLanguage } from '../adaptationPairs';
import type { AdaptationPairDocument, AdaptedScene } from '../types';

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

const aiDraft = scene({ sceneUid: 'u1', sceneTitle: 'AI title' });

function captureInput(overrides: Record<string, unknown> = {}) {
  return {
    projectId: 'p1',
    partIndex: 0,
    sceneUid: 'u1',
    op: 'patch' as const,
    edited: scene({ sceneUid: 'u1', sceneTitle: 'director title' }),
    originalScenes: [aiDraft],
    genre: 'romance',
    targetDurationSeconds: 90,
    originalJobId: 'job-1',
    directorId: 'd1',
    directorName: 'Director One',
    ...overrides,
  };
}

function existingPair(data: Partial<AdaptationPairDocument> | null) {
  mockGetDoc.mockResolvedValue({
    exists: () => data !== null,
    data: () => data,
  });
}

function writtenPair() {
  return mockSetDoc.mock.calls[0][1] as AdaptationPairDocument;
}

beforeEach(() => {
  vi.clearAllMocks();
  existingPair(null);
});

describe('captureAdaptationPair', () => {
  it('writes one pair with the AI draft as original and the edit as edited', async () => {
    await captureAdaptationPair(captureInput());

    expect(mockSetDoc).toHaveBeenCalledTimes(1);
    const pair = writtenPair();
    expect(pair.pairId).toBe('p1_0_u1');
    expect(pair.op).toBe('patch');
    expect(pair.original.sceneTitle).toBe('AI title');
    expect(pair.edited?.sceneTitle).toBe('director title');
    expect(pair.reasonCode).toBeNull();
    expect(pair.reasonNote).toBe('');
    expect(pair.directorId).toBe('d1');
    expect(pair.directorName).toBe('Director One');
    expect(pair.genre).toBe('romance');
    expect(pair.targetDurationSeconds).toBe(90);
    expect(pair.originalJobId).toBe('job-1');
  });

  it('addresses the same document id on repeated edits to one scene', async () => {
    await captureAdaptationPair(captureInput());
    const firstRef = mockSetDoc.mock.calls[0][0] as { path: string };

    vi.clearAllMocks();
    existingPair(null);
    await captureAdaptationPair(
      captureInput({ edited: scene({ sceneUid: 'u1', sceneTitle: 'second edit' }) })
    );

    expect((mockSetDoc.mock.calls[0][0] as { path: string }).path).toBe(firstRef.path);
    expect(firstRef.path).toBe(`adaptationPairs/${buildPairId('p1', 0, 'u1')}`);
  });

  it('keeps original, createdAt and an existing reason when re-capturing', async () => {
    existingPair({
      pairId: 'p1_0_u1',
      original: aiDraft,
      reasonCode: 'CUT-01',
      reasonNote: 'corridor beat adds nothing',
      createdAt: { seconds: 0, nanoseconds: 0 } as never,
    });

    await captureAdaptationPair(
      captureInput({ edited: scene({ sceneUid: 'u1', sceneTitle: 'third edit' }) })
    );

    const pair = writtenPair();
    expect(pair.original.sceneTitle).toBe('AI title');
    expect(pair.edited?.sceneTitle).toBe('third edit');
    expect(pair.reasonCode).toBe('CUT-01');
    expect(pair.reasonNote).toBe('corridor beat adds nothing');
    expect(pair.createdAt).toEqual({ seconds: 0, nanoseconds: 0 });
  });

  it('derives original from originalScenes, never from the previous edit', async () => {
    existingPair({
      pairId: 'p1_0_u1',
      // A pair written before, whose `original` was somehow a director version.
      original: scene({ sceneUid: 'u1', sceneTitle: 'previous edit' }),
    });

    await captureAdaptationPair(captureInput());

    expect(writtenPair().original.sceneTitle).toBe('AI title');
  });

  it('records where a reordered scene moved', async () => {
    await captureAdaptationPair(captureInput({ op: 'reorder', fromIndex: 3, toIndex: 0 }));

    const pair = writtenPair();
    expect(pair.op).toBe('reorder');
    expect(pair.fromIndex).toBe(3);
    expect(pair.toIndex).toBe(0);
  });

  it('leaves the positions null on a non-reorder op', async () => {
    await captureAdaptationPair(captureInput());

    const pair = writtenPair();
    expect(pair.fromIndex).toBeNull();
    expect(pair.toIndex).toBeNull();
  });

  it('does not let a later patch erase a recorded move', async () => {
    existingPair({ pairId: 'p1_0_u1', op: 'reorder', fromIndex: 3, toIndex: 0 });

    await captureAdaptationPair(captureInput({ op: 'patch' }));

    const pair = writtenPair();
    expect(pair.op).toBe('patch');
    expect(pair.fromIndex).toBe(3);
    expect(pair.toIndex).toBe(0);
  });

  it('records a delete as op delete with a null edited', async () => {
    await captureAdaptationPair(captureInput({ op: 'delete', edited: null }));

    const pair = writtenPair();
    expect(pair.op).toBe('delete');
    expect(pair.edited).toBeNull();
    expect(pair.original.sceneTitle).toBe('AI title');
  });

  it('skips silently on a legacy document with no originalScenes', async () => {
    const pair = await captureAdaptationPair(captureInput({ originalScenes: undefined }));

    expect(pair).toBeNull();
    expect(mockSetDoc).not.toHaveBeenCalled();
  });

  it('skips silently when the sceneUid has no match in the frozen original', async () => {
    const pair = await captureAdaptationPair(captureInput({ sceneUid: 'unknown' }));

    expect(pair).toBeNull();
    expect(mockSetDoc).not.toHaveBeenCalled();
  });

  it('skips silently when the scene has no sceneUid at all', async () => {
    const pair = await captureAdaptationPair(captureInput({ sceneUid: '' }));

    expect(pair).toBeNull();
    expect(mockSetDoc).not.toHaveBeenCalled();
  });

  it('swallows a Firestore failure so the edit is never rolled back', async () => {
    mockSetDoc.mockRejectedValueOnce(new Error('permission-denied'));
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});

    await expect(captureAdaptationPair(captureInput())).resolves.toBeNull();

    consoleError.mockRestore();
  });

  it('stamps sourceLanguage from the AI draft (#886)', async () => {
    await captureAdaptationPair(
      captureInput({
        originalScenes: [
          scene({
            sceneUid: 'u1',
            clips: [{ action: '태욱은 걸어간다.', dialogue: '', clipIndex: 0 } as never],
          }),
        ],
      })
    );

    expect(writtenPair().sourceLanguage).toBe('ko');
  });
});

describe('detectSceneSourceLanguage', () => {
  it('reads ko off the first clip carrying Hangul', () => {
    const s = scene({
      clips: [{ action: 'He walked. 그는 걸어갔다.', dialogue: '', clipIndex: 0 } as never],
    });
    expect(detectSceneSourceLanguage(s)).toBe('ko');
  });

  it('reads en off an all-Latin clip', () => {
    const s = scene({
      clips: [{ action: 'He walked into the room.', dialogue: 'Hello.', clipIndex: 0 } as never],
    });
    expect(detectSceneSourceLanguage(s)).toBe('en');
  });

  it('falls back to en when no clip has any text', () => {
    const s = scene({ clips: [{ action: '', dialogue: '', clipIndex: 0 } as never] });
    expect(detectSceneSourceLanguage(s)).toBe('en');
  });
});
