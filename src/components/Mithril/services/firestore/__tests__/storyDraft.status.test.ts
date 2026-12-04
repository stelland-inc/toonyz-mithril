import { describe, expect, it, vi } from 'vitest';

/** Step 3 M1 H-1: the story status names the conversion the applied story's text came from (`batchJobId`). */

type Snapshot = { exists: () => boolean; data: () => Record<string, unknown> };
let deliver: ((snap: Snapshot) => void) | null = null;

vi.mock('firebase/firestore', () => ({
  doc: (...path: unknown[]) => path,
  getDoc: vi.fn(),
  setDoc: vi.fn(),
  deleteDoc: vi.fn(),
  onSnapshot: (_ref: unknown, next: (snap: Snapshot) => void) => {
    deliver = next;
    return () => {};
  },
  Timestamp: class {},
}));
vi.mock('@/lib/firestore', () => ({ db: {} }));

import { subscribeStorySetupStatus, type StorySetupStatus } from '../storyDraft';

function statusOf(data: Record<string, unknown>): StorySetupStatus | null {
  let status: StorySetupStatus | null = null;
  subscribeStorySetupStatus('p1', (next) => {
    status = next;
  });
  deliver?.({ exists: () => true, data: () => data });
  return status;
}

describe('subscribeStorySetupStatus: batchJobId (H-1)', () => {
  it('is the idConverter document batchJobId', () => {
    expect(statusOf({ currentStep: 'completed', sourceRevision: 'rev-1', batchJobId: 'conv-7' })).toMatchObject({
      sourceRevision: 'rev-1',
      batchJobId: 'conv-7',
    });
  });

  it.each([
    ['missing', {}],
    ['empty', { batchJobId: '' }],
    ['not text', { batchJobId: 42 }],
  ])('is undefined when %s, so the page sends none', (_name, extra) => {
    expect(statusOf({ currentStep: 'completed', ...extra })?.batchJobId).toBeUndefined();
  });
});
