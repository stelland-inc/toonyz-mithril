import { describe, expect, it } from 'vitest';
import type { Rc3FinishedVideo } from '../services/firestore/types';
import { rc3StepOverview, type Rc3StepFacts } from './stepStatus';

const facts = (approved: boolean, finishedVideo: Rc3FinishedVideo | null): Rc3StepFacts => ({
  setupBlock: null,
  script: { usableApproved: true, approvedOutdated: false, running: false, waitingApproval: false, failed: false },
  sheets: { missing: 0 },
  direction: { approvedCurrent: approved, outdated: null, running: false, waitingApproval: false, failed: false },
  storyboard: null,
  video: null,
  finalCut: null,
  finishedVideo,
});
const video = (guessedCuts: number[]) => ({ guessedCuts }) as Rc3FinishedVideo;
const STEPS = ['storyboard', 'video', 'finalCut'] as const;

describe('steps filled from a finished video (#1186 D17)', () => {
  it.each([
    ['no video', null, 'not_started'],
    ['a guessed cut', video([1]), 'needs_attention'],
    ['no guessed cut', video([]), 'complete'],
  ] as const)('all three wait only for the direction: %s', (_name, value, state) => {
    const overview = rc3StepOverview(facts(true, value));
    for (const step of STEPS) {
      expect(overview.prerequisite[step]).toEqual({ kind: 'met' });
      expect(overview.status[step]?.state).toBe(state);
    }
  });

  it('waits for the direction', () => {
    const overview = rc3StepOverview(facts(false, null));
    for (const step of STEPS) {
      expect(overview.prerequisite[step]).toEqual({ kind: 'missing', reason: 'rc3_prereq_direction' });
    }
  });
});
