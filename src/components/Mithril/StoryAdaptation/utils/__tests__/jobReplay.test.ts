import { describe, expect, it, vi, beforeEach } from 'vitest';

/** One in-memory part document, shared by `getStoryAdaptationPart` (the guard's read) and
 *  by `saveStoryAdaptation`'s own read-before-write, exactly as they share one Firestore
 *  document in production. */
let stored: StoryAdaptationDocument | null = null;

/** `saveStoryAdaptation` writes twice: the part document, then an `updatedAt` touch on the
 *  project. Only the first is this suite's subject, so the touch is recorded and ignored. */
const mockSetDoc = vi.fn((ref: { path?: string }, data: Record<string, unknown>) => {
  if (ref?.path?.includes('storyAdaptation')) {
    stored = data as unknown as StoryAdaptationDocument;
    partWrites += 1;
  }
  return Promise.resolve();
});

let partWrites = 0;

vi.mock('firebase/firestore', () => ({
  collection: vi.fn(() => ({})),
  deleteDoc: vi.fn(),
  doc: vi.fn((...path: unknown[]) => ({ path: path.slice(1).join('/') })),
  getDoc: vi.fn(() =>
    Promise.resolve({ exists: () => stored !== null, data: () => stored })
  ),
  getDocs: vi.fn(),
  setDoc: (ref: { path?: string }, data: Record<string, unknown>) => mockSetDoc(ref, data),
  writeBatch: vi.fn(),
  Timestamp: { now: () => ({ seconds: 1, nanoseconds: 0 }) },
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));

vi.mock('../../../services/firestore/storySplitter', () => ({
  getStorySplitsDocument: vi.fn(() => Promise.resolve(null)),
}));

let uidCounter = 0;
vi.mock('nanoid', () => ({ nanoid: () => `uid-${++uidCounter}` }));

import { isJobAlreadyPersisted, resolveCompletedJob, shouldApplyCompletedJob } from '../jobReplay';
import { saveStoryAdaptation } from '../../../services/firestore/storyAdaptation';
import type { AdaptedScene, StoryAdaptationDocument } from '../../../services/firestore/types';

function scene(sceneUid: string, sceneTitle = sceneUid): AdaptedScene {
  return {
    sceneTitle,
    sceneUid,
    narrativeBeat: 'b',
    hookType: 'escalation',
    clips: [],
    charactersFeatured: [],
  };
}

const SHOT_PLAN: StoryAdaptationDocument['shotPlan'] = [
  { sceneId: 'S01', shots: [{ shotId: 'S01-01', size: 'MS', durationSec: 5, content: 'a', transitionOut: 'cut' }] },
];

/** The AI's three scenes, as they sit on the completed job document forever. */
const JOB_SCENES = [scene('s1'), scene('s2'), scene('s3')];
const JOB_ID = 'job-a';

type Update = { jobId?: string; partIndex?: number; result: { adaptedScenes: AdaptedScene[] } };

const completion = (overrides: Partial<Update> = {}): Update => ({
  jobId: JOB_ID,
  partIndex: 0,
  result: { adaptedScenes: JOB_SCENES },
  ...overrides,
});

/** The two lines `StoryAdaptation.handleJobUpdate` runs on a completed job: consult the
 *  guard, then write. Kept here so the tests exercise the guard and the writer together —
 *  the bug lived in their interaction, not in either one alone. */
async function applyCompletion(update: Update): Promise<boolean> {
  if (!(await shouldApplyCompletedJob('p1', update, 0))) return false;
  await saveStoryAdaptation('p1', {
    partIndex: update.partIndex ?? 0,
    adaptedScenes: update.result.adaptedScenes,
    genre: 'Fantasy',
    adaptationNotes: '',
    estimatedTotalDuration: '90s',
    characterSummary: [],
    jobId: update.jobId,
  } as Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>);
  return true;
}

beforeEach(() => {
  stored = null;
  uidCounter = 0;
  partWrites = 0;
  mockSetDoc.mockClear();
});

describe('isJobAlreadyPersisted', () => {
  it('matches only when both ids are present and equal', () => {
    expect(isJobAlreadyPersisted('job-a', { jobId: 'job-a' })).toBe(true);
    expect(isJobAlreadyPersisted('job-a', { jobId: 'job-b' })).toBe(false);
    // Two documents that both lack an id are not the same generation — treating them as a
    // match would skip a result that has never been applied.
    expect(isJobAlreadyPersisted(undefined, { jobId: undefined })).toBe(false);
    expect(isJobAlreadyPersisted('job-a', null)).toBe(false);
  });
});

describe('shouldApplyCompletedJob', () => {
  it('does not re-save a completed job whose id the part doc already records', async () => {
    await applyCompletion(completion());
    expect(partWrites).toBe(1);

    // Remount: the hook's processed-id set is in-memory, so the same completion is queued
    // and drained again.
    const applied = await applyCompletion(completion());

    expect(applied).toBe(false);
    expect(partWrites).toBe(1);
  });

  it('applies a result the part document has not recorded', async () => {
    await applyCompletion(completion());
    const applied = await applyCompletion(completion({ jobId: 'job-b' }));

    expect(applied).toBe(true);
    expect(partWrites).toBe(2);
    expect(stored!.jobId).toBe('job-b');
  });

  it('a deleted scene stays deleted across a remount that replays the completion', async () => {
    await applyCompletion(completion());

    // Director deletes the middle scene — same job id, since the edit does not regenerate.
    const kept = stored!.adaptedScenes!.filter(
      (s) => s.sceneUid !== 's2'
    );
    await saveStoryAdaptation('p1', {
      partIndex: 0,
      adaptedScenes: kept,
      genre: 'Fantasy',
      adaptationNotes: '',
      estimatedTotalDuration: '90s',
      characterSummary: [],
      jobId: JOB_ID,
    } as Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>);

    await applyCompletion(completion());

    const after = stored!.adaptedScenes!;
    expect(after.map((s) => s.sceneUid)).toEqual(['s1', 's3']);
  });

  it('keeps shotPlan across that remount', async () => {
    // The backend writes the part document with its position-keyed fields; the frontend's
    // first save carries them forward because the scene sequence is untouched.
    stored = {
      projectId: 'p1',
      partIndex: 0,
      adaptedScenes: JOB_SCENES,
      shotPlan: SHOT_PLAN,
      jobId: JOB_ID,
    } as StoryAdaptationDocument;

    await applyCompletion(completion());

    // Unguarded, the replay's scene sequence would differ from an edited document and
    // `carryForward` would drop shotPlan for good — the backend does not rewrite it until
    // the next adaptation job.
    expect(stored!.shotPlan).toEqual(SHOT_PLAN);
    expect(partWrites).toBe(0);
  });

  // The backend handler writes the part document (stamping the same jobId) *before* it
  // flips the job to `completed`, so the very first live completion is already persisted.
  // The caller has to be able to tell that apart from "nothing to do" — it still owes the
  // UI a result and an exit from the generating state.
  it('hands back the persisted document when the write is skipped', async () => {
    stored = {
      projectId: 'p1',
      partIndex: 0,
      adaptedScenes: JOB_SCENES,
      shotPlan: SHOT_PLAN,
      jobId: JOB_ID,
    } as StoryAdaptationDocument;

    const resolution = await resolveCompletedJob('p1', completion(), 0);

    expect(resolution.apply).toBe(false);
    expect(resolution.partIndex).toBe(0);
    expect(resolution.persisted).toEqual(stored);
    expect(partWrites).toBe(0);
  });

  it('resolves the part index from the update, falling back to the argument', async () => {
    expect((await resolveCompletedJob('p1', completion({ partIndex: 3 }), 0)).partIndex).toBe(3);
    expect((await resolveCompletedJob('p1', completion({ partIndex: undefined }), 2)).partIndex).toBe(2);
  });

  it('fails closed when the part cannot be read', async () => {
    const firestore = await import('firebase/firestore');
    vi.mocked(firestore.getDoc).mockRejectedValueOnce(new Error('offline'));

    const resolution = await resolveCompletedJob('p1', completion(), 0);
    expect(resolution.apply).toBe(false);
    // No document to adopt either — the caller must fall back to clearing the spinner.
    expect(resolution.persisted).toBeNull();
  });

  it('returns nothing to apply or adopt without a project id', async () => {
    expect(await shouldApplyCompletedJob(null, completion(), 0)).toBe(false);
  });
});
