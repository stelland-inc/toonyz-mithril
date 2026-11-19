import { describe, expect, it } from 'vitest';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';
import { shotSpeakers } from './DialogueFitPanel';

const run = {
  script: {
    scenes: [
      {
        beats: [
          { beat_id: 'B1', kind: 'dialogue', actor_refs: ['I_NOTE'] },
          { beat_id: 'B2', kind: 'dialogue', actor_refs: ['C_MINA'] },
        ],
      },
    ],
  },
} as unknown as Rc3Run;
const direction = {
  direction: { shots: [{ shot_id: 'SH1', primary_beat_ids: ['B1', 'B2'] }] },
} as unknown as Rc3Direction;

describe('shotSpeakers (#1039)', () => {
  it('skips an item speaker', () => {
    expect(shotSpeakers(run, direction, 'SH1')).toEqual(['C_MINA']);
  });
});
