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

/** #764: the split the adaptation is stamped against. Its own `getDoc` would otherwise
 *  read back the mocked adaptation document. */
const mockGetStorySplitsDocument = vi.fn();
vi.mock('../storySplitter', () => ({
  getStorySplitsDocument: (...args: unknown[]) => mockGetStorySplitsDocument(...args),
}));

let uidCounter = 0;
vi.mock('nanoid', () => ({ nanoid: () => `uid-${++uidCounter}` }));

import { newImportJobId, saveStoryAdaptation } from '../storyAdaptation';
import type { AdaptedClip, AdaptedScene, StoryAdaptationDocument } from '../types';

function clip(overrides: Partial<AdaptedClip> = {}): AdaptedClip {
  return {
    clipIndex: 0,
    action: 'a',
    emotionalBeat: 'b',
    charactersFeatured: [],
    characterEmotions: {},
    shotType: 'medium_shot',
    cameraMovement: 'static',
    transitionOut: 'cut',
    colorPalette: [],
    lightingMood: 'neutral',
    atmosphere: 'calm',
    ...overrides,
  } as AdaptedClip;
}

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
  mockGetStorySplitsDocument.mockResolvedValue(null);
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

describe('saveStoryAdaptation — clipUid backfill (#806)', () => {
  it('assigns a clipUid to every clip in every scene', async () => {
    existingDoc(null);
    await saveStoryAdaptation(
      'p1',
      saveInput({
        adaptedScenes: [
          scene({ sceneUid: 's1', clips: [clip(), clip()] }),
          scene({ sceneUid: 's2', clips: [clip()] }),
        ],
      })
    );

    const written = writtenPartDoc().adaptedScenes as AdaptedScene[];
    expect(written.map((s) => s.clips.map((c) => c.clipUid))).toEqual([
      ['uid-1', 'uid-2'],
      ['uid-3'],
    ]);
  });

  it('preserves an existing clipUid', async () => {
    existingDoc(null);
    await saveStoryAdaptation(
      'p1',
      saveInput({
        adaptedScenes: [scene({ sceneUid: 's1', clips: [clip({ clipUid: 'keep-me' }), clip()] })],
      })
    );

    const written = writtenPartDoc().adaptedScenes as AdaptedScene[];
    expect(written[0].clips.map((c) => c.clipUid)).toEqual(['keep-me', 'uid-1']);
  });

  /** The decisive case: an implementation that mints on every write passes every other
   *  test in this block and fails only this one. */
  it('leaves surviving clips untouched across a delete and a reorder', async () => {
    existingDoc(null);
    const saved = [
      clip({ clipIndex: 0, clipUid: 'c-a' }),
      clip({ clipIndex: 1, clipUid: 'c-b' }),
      clip({ clipIndex: 2, clipUid: 'c-c' }),
    ];

    // Director deletes the middle clip and swaps the remaining two.
    await saveStoryAdaptation(
      'p1',
      saveInput({
        adaptedScenes: [
          scene({ sceneUid: 's1', clips: [{ ...saved[2], clipIndex: 0 }, { ...saved[0], clipIndex: 1 }] }),
        ],
      })
    );

    const written = writtenPartDoc().adaptedScenes as AdaptedScene[];
    expect(written[0].clips.map((c) => c.clipUid)).toEqual(['c-c', 'c-a']);
  });

  it('seeds originalScenes carrying the same clipUids as adaptedScenes', async () => {
    existingDoc(null);
    await saveStoryAdaptation(
      'p1',
      saveInput({ jobId: 'job-a', adaptedScenes: [scene({ clips: [clip()] })] })
    );

    const written = writtenPartDoc();
    const originals = written.originalScenes as AdaptedScene[];
    const edited = written.adaptedScenes as AdaptedScene[];
    expect(originals[0].clips[0].clipUid).toBe(edited[0].clips[0].clipUid);
    expect(originals[0].clips[0].clipUid).toBeDefined();
  });

  it('leaves a scene with no clips array untouched', async () => {
    existingDoc(null);
    await saveStoryAdaptation(
      'p1',
      saveInput({ adaptedScenes: [{ ...scene(), clips: undefined } as unknown as AdaptedScene] })
    );

    const written = writtenPartDoc().adaptedScenes as AdaptedScene[];
    expect(written[0].sceneUid).toBe('uid-1');
    expect(written[0].clips).toBeUndefined();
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

describe('saveStoryAdaptation — backend-derived carry-forward', () => {
  const shotPlan = [{ sceneId: 'S01', shots: [] }];
  const evs = { episodeId: 'e1', scenes: [] };

  /** A doc as the backend last wrote it: two scenes with uids, plus every derived field. */
  function generatedDoc() {
    return {
      jobId: 'job-a',
      originalJobId: 'job-a',
      adaptedScenes: [scene({ sceneUid: 'u1' }), scene({ sceneUid: 'u2' })],
      targetDurationSeconds: 90,
      techLevel: 'modern' as const,
      visualTheme: 'neon_dark' as const,
      episodeGoal: 'goal',
      emotionCurve: 'curve',
      shotPlan,
      episodeVideoScript: evs as never,
      totalClipCount: 7,
      totalDurationSeconds: 104,
      budgetOvershoot: 14,
    };
  }

  /** What the three edit handlers actually send — no derived fields at all. */
  function editInput(adaptedScenes: AdaptedScene[]) {
    return saveInput({ jobId: 'job-a', adaptedScenes });
  }

  it('keeps targetDurationSeconds across a director edit', async () => {
    existingDoc(generatedDoc());
    await saveStoryAdaptation(
      'p1',
      editInput([scene({ sceneUid: 'u1', sceneTitle: 'edited' }), scene({ sceneUid: 'u2' })])
    );

    expect(writtenPartDoc().targetDurationSeconds).toBe(90);
  });

  it('keeps settings and episode-level fields even when scenes were deleted', async () => {
    existingDoc(generatedDoc());
    await saveStoryAdaptation('p1', editInput([scene({ sceneUid: 'u1' })]));

    const written = writtenPartDoc();
    expect(written.targetDurationSeconds).toBe(90);
    expect(written.techLevel).toBe('modern');
    expect(written.visualTheme).toBe('neon_dark');
    expect(written.episodeGoal).toBe('goal');
    expect(written.emotionCurve).toBe('curve');
  });

  it('keeps position-keyed fields when the scene sequence is untouched', async () => {
    existingDoc(generatedDoc());
    await saveStoryAdaptation(
      'p1',
      editInput([scene({ sceneUid: 'u1', sceneTitle: 'edited' }), scene({ sceneUid: 'u2' })])
    );

    const written = writtenPartDoc();
    expect(written.shotPlan).toEqual(shotPlan);
    expect(written.episodeVideoScript).toEqual(evs);
    expect(written.totalClipCount).toBe(7);
    expect(written.totalDurationSeconds).toBe(104);
    expect(written.budgetOvershoot).toBe(14);
  });

  it('drops position-keyed fields on a delete — they would mis-join by index', async () => {
    existingDoc(generatedDoc());
    await saveStoryAdaptation('p1', editInput([scene({ sceneUid: 'u2' })]));

    const written = writtenPartDoc();
    expect(written).not.toHaveProperty('shotPlan');
    expect(written).not.toHaveProperty('episodeVideoScript');
    expect(written).not.toHaveProperty('totalClipCount');
    expect(written).not.toHaveProperty('totalDurationSeconds');
    expect(written).not.toHaveProperty('budgetOvershoot');
  });

  it('drops position-keyed fields on a reorder', async () => {
    existingDoc(generatedDoc());
    await saveStoryAdaptation(
      'p1',
      editInput([scene({ sceneUid: 'u2' }), scene({ sceneUid: 'u1' })])
    );

    const written = writtenPartDoc();
    expect(written).not.toHaveProperty('shotPlan');
    expect(written).not.toHaveProperty('episodeVideoScript');
  });

  it('lets a caller-supplied value win over the carried one', async () => {
    existingDoc(generatedDoc());
    await saveStoryAdaptation('p1', {
      ...editInput([scene({ sceneUid: 'u1' }), scene({ sceneUid: 'u2' })]),
      targetDurationSeconds: 180,
      totalClipCount: 12,
    });

    const written = writtenPartDoc();
    expect(written.targetDurationSeconds).toBe(180);
    expect(written.totalClipCount).toBe(12);
  });

  it('carries nothing on a first write', async () => {
    existingDoc(null);
    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-a' }));

    expect(writtenPartDoc()).not.toHaveProperty('targetDurationSeconds');
  });

  it('treats a legacy doc with no sceneUids as a changed sequence', async () => {
    existingDoc({ ...generatedDoc(), adaptedScenes: [scene(), scene()] });
    await saveStoryAdaptation('p1', editInput([scene(), scene()]));

    const written = writtenPartDoc();
    expect(written.targetDurationSeconds).toBe(90);
    expect(written).not.toHaveProperty('shotPlan');
  });

  describe('clip granularity (#810)', () => {
    /** Two scenes, the first holding three identified clips — the shape a clip edit in the
     *  scene-detail panel operates on. */
    function docWithClips() {
      return {
        ...generatedDoc(),
        adaptedScenes: [
          scene({
            sceneUid: 'u1',
            clips: [
              clip({ clipIndex: 0, clipUid: 'c-a' }),
              clip({ clipIndex: 1, clipUid: 'c-b' }),
              clip({ clipIndex: 2, clipUid: 'c-c' }),
            ],
          }),
          scene({ sceneUid: 'u2' }),
        ],
      };
    }

    /** Every scene uid intact — only the clip array inside scene 0 differs. */
    function editClips(clips: AdaptedClip[]) {
      return editInput([scene({ sceneUid: 'u1', clips }), scene({ sceneUid: 'u2' })]);
    }

    it('drops the five when a clip is deleted inside an otherwise untouched scene', async () => {
      existingDoc(docWithClips());
      await saveStoryAdaptation(
        'p1',
        editClips([clip({ clipUid: 'c-a' }), clip({ clipUid: 'c-c' })])
      );

      const written = writtenPartDoc();
      expect(written).not.toHaveProperty('shotPlan');
      expect(written).not.toHaveProperty('episodeVideoScript');
      expect(written).not.toHaveProperty('totalClipCount');
      expect(written).not.toHaveProperty('totalDurationSeconds');
      expect(written).not.toHaveProperty('budgetOvershoot');
    });

    it('drops the five when a clip is added', async () => {
      existingDoc(docWithClips());
      await saveStoryAdaptation(
        'p1',
        editClips([
          clip({ clipUid: 'c-a' }),
          clip({ clipUid: 'c-b' }),
          clip({ clipUid: 'c-c' }),
          clip(),
        ])
      );

      expect(writtenPartDoc()).not.toHaveProperty('shotPlan');
    });

    it('drops the five when clips are reordered', async () => {
      existingDoc(docWithClips());
      await saveStoryAdaptation(
        'p1',
        editClips([
          clip({ clipUid: 'c-c' }),
          clip({ clipUid: 'c-b' }),
          clip({ clipUid: 'c-a' }),
        ])
      );

      expect(writtenPartDoc()).not.toHaveProperty('shotPlan');
    });

    it('keeps them when only a clip’s content changed', async () => {
      existingDoc(docWithClips());
      await saveStoryAdaptation(
        'p1',
        editClips([
          clip({ clipUid: 'c-a', action: 'rewritten' }),
          clip({ clipUid: 'c-b' }),
          clip({ clipUid: 'c-c' }),
        ])
      );

      const written = writtenPartDoc();
      expect(written.shotPlan).toEqual(shotPlan);
      expect(written.totalClipCount).toBe(7);
    });

    it('keeps settings even when a clip sequence changed', async () => {
      existingDoc(docWithClips());
      await saveStoryAdaptation('p1', editClips([clip({ clipUid: 'c-a' })]));

      expect(writtenPartDoc().targetDurationSeconds).toBe(90);
    });

    it('carries on a content edit of a legacy doc whose clips have no clipUid', async () => {
      existingDoc({
        ...generatedDoc(),
        adaptedScenes: [
          scene({ sceneUid: 'u1', clips: [clip({ clipIndex: 0 }), clip({ clipIndex: 1 })] }),
          scene({ sceneUid: 'u2' }),
        ],
      });
      await saveStoryAdaptation(
        'p1',
        editClips([clip({ clipIndex: 0, action: 'edited' }), clip({ clipIndex: 1 })])
      );

      const written = writtenPartDoc();
      expect(written.shotPlan).toEqual(shotPlan);
      expect(written.totalClipCount).toBe(7);
    });

    it('still drops on a legacy doc when the clip count changes', async () => {
      existingDoc({
        ...generatedDoc(),
        adaptedScenes: [
          scene({ sceneUid: 'u1', clips: [clip({ clipIndex: 0 }), clip({ clipIndex: 1 })] }),
          scene({ sceneUid: 'u2' }),
        ],
      });
      await saveStoryAdaptation('p1', editClips([clip({ clipIndex: 0 })]));

      expect(writtenPartDoc()).not.toHaveProperty('shotPlan');
    });
  });
});

describe('saveStoryAdaptation — source split provenance (#764)', () => {
  const splitDoc = { jobId: 'split-1', generatedAt: { seconds: 10, nanoseconds: 0 } };

  it('stamps the current split when a new job result seeds the original', async () => {
    existingDoc(null);
    mockGetStorySplitsDocument.mockResolvedValue(splitDoc);

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-a' }));

    const written = writtenPartDoc();
    expect(written.sourceSplitJobId).toBe('split-1');
    expect(written.sourceSplitGeneratedAt).toEqual(splitDoc.generatedAt);
  });

  it('carries the stamp across a director edit rather than restamping', async () => {
    // The whole point: a re-split between generation and edit must not rewrite the claim,
    // or the document asserts it came from a split it has never seen.
    existingDoc({
      jobId: 'job-a',
      originalJobId: 'job-a',
      originalScenes: [scene({ sceneUid: 'u1' })],
      sourceSplitJobId: 'split-1',
      sourceSplitGeneratedAt: { seconds: 10, nanoseconds: 0 } as never,
    });
    mockGetStorySplitsDocument.mockResolvedValue({
      jobId: 'split-2',
      generatedAt: { seconds: 20, nanoseconds: 0 },
    });

    await saveStoryAdaptation(
      'p1',
      saveInput({ jobId: 'job-a', adaptedScenes: [scene({ sceneUid: 'u1', sceneTitle: 'edited' })] })
    );

    const written = writtenPartDoc();
    expect(written.sourceSplitJobId).toBe('split-1');
    expect(written.sourceSplitGeneratedAt).toEqual({ seconds: 10, nanoseconds: 0 });
  });

  it('restamps when a new generation job re-seeds the original', async () => {
    existingDoc({
      jobId: 'job-a',
      originalJobId: 'job-a',
      originalScenes: [scene({ sceneUid: 'u1' })],
      sourceSplitJobId: 'split-1',
      sourceSplitGeneratedAt: { seconds: 10, nanoseconds: 0 } as never,
    });
    mockGetStorySplitsDocument.mockResolvedValue({
      jobId: 'split-2',
      generatedAt: { seconds: 20, nanoseconds: 0 },
    });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-b' }));

    const written = writtenPartDoc();
    expect(written.sourceSplitJobId).toBe('split-2');
    expect(written.sourceSplitGeneratedAt).toEqual({ seconds: 20, nanoseconds: 0 });
  });

  it('claims no split on a JSON import', async () => {
    existingDoc({
      jobId: 'job-a',
      originalJobId: 'job-a',
      sourceSplitJobId: 'split-1',
    });
    mockGetStorySplitsDocument.mockResolvedValue(splitDoc);

    await saveStoryAdaptation('p1', saveInput());

    const written = writtenPartDoc();
    expect(written).not.toHaveProperty('sourceSplitJobId');
    expect(written).not.toHaveProperty('sourceSplitGeneratedAt');
  });

  it('lets a caller-supplied stamp win over the live split', async () => {
    existingDoc(null);
    mockGetStorySplitsDocument.mockResolvedValue(splitDoc);

    await saveStoryAdaptation(
      'p1',
      saveInput({ jobId: 'job-a', sourceSplitJobId: 'split-explicit' })
    );

    expect(writtenPartDoc().sourceSplitJobId).toBe('split-explicit');
  });

  it('records nothing when the split document cannot be read', async () => {
    // Absent reads as "unknown provenance" downstream; a wrong stamp would read as fact.
    existingDoc(null);
    mockGetStorySplitsDocument.mockRejectedValue(new Error('offline'));

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-a' }));

    expect(writtenPartDoc()).not.toHaveProperty('sourceSplitJobId');
  });
});

describe('saveStoryAdaptation — director sign-off (#733)', () => {
  const reviewed = {
    reviewedAt: { seconds: 99, nanoseconds: 0 } as unknown as StoryAdaptationDocument['reviewedAt'],
    reviewedBy: { id: 'd-kim', name: 'Kim' },
    reviewedJobId: 'job-1',
  };

  it('carries the sign-off across a director edit of the same draft', async () => {
    existingDoc({ originalJobId: 'job-1', jobId: 'job-1', ...reviewed });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-1' }));

    // A setDoc *without* merge drops whatever the caller omitted, and no edit handler
    // passes these three — without the carry-forward the first edit un-reviews the case.
    expect(writtenPartDoc()).toMatchObject(reviewed);
  });

  it('clears the sign-off when a new draft is generated', async () => {
    existingDoc({ originalJobId: 'job-1', jobId: 'job-1', ...reviewed });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-2' }));

    const written = writtenPartDoc();
    expect(written.reviewedAt).toBeUndefined();
    expect(written.reviewedBy).toBeUndefined();
    expect(written.reviewedJobId).toBeUndefined();
  });

  it('clears the sign-off on a JSON import, which has no draft to have reviewed', async () => {
    existingDoc({ originalJobId: 'job-1', jobId: 'job-1', ...reviewed });

    await saveStoryAdaptation('p1', saveInput({ jobId: undefined }));

    expect(writtenPartDoc().reviewedJobId).toBeUndefined();
  });

  it('writes nothing when the document was never reviewed', async () => {
    existingDoc({ originalJobId: 'job-1', jobId: 'job-1' });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-1' }));

    expect(writtenPartDoc().reviewedJobId).toBeUndefined();
  });
});

describe('saveStoryAdaptation — source coverage report (#911)', () => {
  const coverage = {
    status: 'partial' as const,
    coveredRatio: 0.8,
    gaps: [{ startRatio: 0.8, endRatio: 1, startChar: 800, endChar: 1000, preview: 'Episode 9' }],
    unlocatedSceneCount: 0,
    locatedSceneCount: 5,
  };

  it('keeps the report across a director edit of the same draft', async () => {
    existingDoc({ jobId: 'job-1', coverage });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-1' }));

    expect(writtenPartDoc().coverage).toEqual(coverage);
  });

  it('drops the previous draft report when a new job brings none', async () => {
    existingDoc({ jobId: 'job-1', coverage });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-2' }));

    expect(writtenPartDoc().coverage).toBeUndefined();
  });

  it('drops the report on a JSON import', async () => {
    existingDoc({ jobId: 'job-1', coverage });

    await saveStoryAdaptation('p1', saveInput({ jobId: undefined }));

    expect(writtenPartDoc().coverage).toBeUndefined();
  });

  it('keeps the report on the comparison with-context save, which passes it with the same job', async () => {
    existingDoc({ jobId: 'job-1', coverage });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-1', coverage }));

    expect(writtenPartDoc().coverage).toEqual(coverage);
  });

  it('lets a caller-supplied report win over the stored one', async () => {
    existingDoc({ jobId: 'job-1', coverage });
    const fresh = { ...coverage, status: 'full' as const, gaps: [] };

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-1', coverage: fresh }));

    expect(writtenPartDoc().coverage).toEqual(fresh);
  });

  it('keeps an explicit null (check failed) rather than resurrecting the old report', async () => {
    existingDoc({ jobId: 'job-1', coverage });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-1', coverage: null }));

    expect(writtenPartDoc().coverage).toBeNull();
  });
});

describe('saveStoryAdaptation — JSON import job id (#902)', () => {
  const importId = 'import-abc';
  const reviewedImport = {
    reviewedAt: { seconds: 99, nanoseconds: 0 } as unknown as StoryAdaptationDocument['reviewedAt'],
    reviewedBy: { id: 'd-kim', name: 'Kim' },
    reviewedJobId: importId,
  };

  it('mints a prefixed id that differs on every import', () => {
    const a = newImportJobId();
    const b = newImportJobId();

    expect(a.startsWith('import-')).toBe(true);
    expect(a).not.toBe(b);
  });

  it('writes the import id so the plan can be approved', async () => {
    existingDoc(null);

    await saveStoryAdaptation('p1', saveInput({ jobId: importId }));

    expect(writtenPartDoc().jobId).toBe(importId);
  });

  it('claims no AI draft, split or LLM for an import id', async () => {
    // An import id is approvable, not generated — seeding an original here would feed
    // hand-written scenes into the #733 first-pass stats as an AI draft.
    // Replaces an AI-generated part: none of its draft provenance may carry onto the import.
    existingDoc({
      originalJobId: 'job-a',
      jobId: 'job-a',
      originalScenes: [scene()],
      sourceSplitJobId: 'split-1',
      llmProvider: 'openai',
      llmModel: 'm',
    });
    mockGetStorySplitsDocument.mockResolvedValue({ jobId: 'split-1', generatedAt: 1 });

    await saveStoryAdaptation('p1', saveInput({ jobId: importId }));

    const written = writtenPartDoc();
    expect(written.originalScenes).toBeUndefined();
    expect(written.originalJobId).toBeUndefined();
    expect(written.sourceSplitJobId).toBeUndefined();
    expect(written.llmProvider).toBeUndefined();
    expect(written.llmModel).toBeUndefined();
  });

  it('keeps approval across an edit of the same import', async () => {
    existingDoc({ jobId: importId, ...reviewedImport });

    await saveStoryAdaptation('p1', saveInput({ jobId: importId }));

    expect(writtenPartDoc()).toMatchObject(reviewedImport);
  });

  it('clears approval when a different file is imported', async () => {
    existingDoc({ jobId: importId, ...reviewedImport });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'import-def' }));

    expect(writtenPartDoc().reviewedJobId).toBeUndefined();
  });
});

describe('saveStoryAdaptation — LLM provenance (#865)', () => {
  const llm = { llmProvider: 'openai' as const, llmModel: 'gpt-5.6-terra' };

  it('stamps the provider and model a new generation reports', async () => {
    existingDoc(null);

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-a', ...llm }));

    expect(writtenPartDoc()).toMatchObject(llm);
  });

  it('carries the stamp across a director edit of the same draft', async () => {
    existingDoc({ originalJobId: 'job-a', jobId: 'job-a', ...llm });

    // The edit handlers hand-list the fields they pass and none of them passes these two,
    // so without the carry-forward a `setDoc` without merge un-labels the result on the
    // first edit — the same trap that dropped `targetDurationSeconds` (#736).
    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-a' }));

    expect(writtenPartDoc()).toMatchObject(llm);
  });

  it('re-stamps rather than carrying when a different job generates the part', async () => {
    existingDoc({ originalJobId: 'job-a', jobId: 'job-a', ...llm });

    await saveStoryAdaptation(
      'p1',
      saveInput({ jobId: 'job-b', llmProvider: 'gemini', llmModel: 'gemini-2.5-pro' })
    );

    const written = writtenPartDoc();
    expect(written.llmProvider).toBe('gemini');
    expect(written.llmModel).toBe('gemini-2.5-pro');
  });

  it('drops a stale stamp when a new job reports no provider', async () => {
    existingDoc({ originalJobId: 'job-a', jobId: 'job-a', ...llm });

    // The field is deliberately absent from `CARRY_ALWAYS`: a regen whose result carries
    // no provenance must leave the document unlabelled, never inherit the previous
    // draft's model. A wrong label is worse than none — the whole point of the field is
    // to make an OpenAI part distinguishable from a Gemini one.
    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-b' }));

    const written = writtenPartDoc();
    expect(written.llmProvider).toBeUndefined();
    expect(written.llmModel).toBeUndefined();
  });

  it('claims nothing on a JSON import, which has no LLM behind it', async () => {
    existingDoc({ originalJobId: 'job-a', jobId: 'job-a', ...llm });

    await saveStoryAdaptation('p1', saveInput({ jobId: undefined }));

    const written = writtenPartDoc();
    expect(written.llmProvider).toBeUndefined();
    expect(written.llmModel).toBeUndefined();
  });

  it('writes nothing for a document generated before the field existed', async () => {
    existingDoc(null);

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-a' }));

    // Firestore rejects a literal `undefined`, so an absent provenance must be an absent
    // key rather than an explicit one.
    const written = writtenPartDoc();
    expect('llmProvider' in written).toBe(false);
    expect('llmModel' in written).toBe(false);
  });
});

describe('saveStoryAdaptation — hook check (#943/#950)', () => {
  const hookCheck = { hookMoved: true, hookClipCount: 1, hookRatio: 0.9, hookPayoff: true, hookCallback: false };

  it('keeps the check across a director edit of the same draft', async () => {
    existingDoc({ jobId: 'job-1', hookCheck });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-1' }));

    expect(writtenPartDoc().hookCheck).toEqual(hookCheck);
  });

  it('writes the check a finished job brings', async () => {
    existingDoc({ jobId: 'job-1' });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-2', hookCheck }));

    expect(writtenPartDoc().hookCheck).toEqual(hookCheck);
  });

  it('drops the previous draft check when a new job brings none', async () => {
    existingDoc({ jobId: 'job-1', hookCheck });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-2' }));

    expect(writtenPartDoc().hookCheck).toBeUndefined();
  });

  it('drops the check on a JSON import', async () => {
    existingDoc({ jobId: 'job-1', hookCheck });

    await saveStoryAdaptation('p1', saveInput({ jobId: undefined }));

    expect(writtenPartDoc().hookCheck).toBeUndefined();
  });
});

describe('saveStoryAdaptation — place context (#970)', () => {
  const placeContext = {
    carriedPlaceId: 'L_SUWAN_YARD',
    carriedFromPart: 0,
    partPlaceIds: ['L_TAESEOB_HOUSE'],
    placeNames: { L_SUWAN_YARD: '수완의 집 마당', L_TAESEOB_HOUSE: '태섭의 집' },
  };

  it('keeps the context across a director edit of the same draft', async () => {
    existingDoc({ jobId: 'job-1', placeContext });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-1' }));

    expect(writtenPartDoc().placeContext).toEqual(placeContext);
  });

  it('writes the context a finished job brings', async () => {
    existingDoc({ jobId: 'job-1' });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-2', placeContext }));

    expect(writtenPartDoc().placeContext).toEqual(placeContext);
  });

  it('keeps a null context the backend reported', async () => {
    existingDoc({ jobId: 'job-1', placeContext });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-2', placeContext: null }));

    expect(writtenPartDoc().placeContext).toBeNull();
  });

  it('drops the previous draft context when a new job brings none', async () => {
    existingDoc({ jobId: 'job-1', placeContext });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-2' }));

    expect(writtenPartDoc().placeContext).toBeUndefined();
  });

  it('drops the context on a JSON import', async () => {
    existingDoc({ jobId: 'job-1', placeContext });

    await saveStoryAdaptation('p1', saveInput({ jobId: undefined }));

    expect(writtenPartDoc().placeContext).toBeUndefined();
  });

  it('writes nothing for a document generated before the field existed', async () => {
    existingDoc(null);

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-a' }));

    expect('placeContext' in writtenPartDoc()).toBe(false);
  });
});

describe('saveStoryAdaptation — action lint report (#927)', () => {
  const actionLint = {
    flaggedCount: 1,
    clipCount: 12,
    samples: [{ sceneIndex: 3, clipIndex: 0, match: 'opening hook', action: 'draws the dagger from the opening hook' }],
  };

  it('keeps the report across a director edit of the same draft', async () => {
    existingDoc({ jobId: 'job-1', actionLint });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-1' }));

    expect(writtenPartDoc().actionLint).toEqual(actionLint);
  });

  it('drops the previous draft report when a new job brings none', async () => {
    existingDoc({ jobId: 'job-1', actionLint });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-2' }));

    expect(writtenPartDoc().actionLint).toBeUndefined();
  });

  it('drops the report on a JSON import', async () => {
    existingDoc({ jobId: 'job-1', actionLint });

    await saveStoryAdaptation('p1', saveInput({ jobId: undefined }));

    expect(writtenPartDoc().actionLint).toBeUndefined();
  });

  it('keeps an explicit null (lint failed) rather than resurrecting the old report', async () => {
    existingDoc({ jobId: 'job-1', actionLint });

    await saveStoryAdaptation('p1', saveInput({ jobId: 'job-1', actionLint: null }));

    expect(writtenPartDoc().actionLint).toBeNull();
  });
});
