import { describe, it, expect } from 'vitest';
import {
  planImageGenPartRepair,
  findUnattributedFrames,
  promptSimilarity,
  type RepairClip,
  type RepairFrame,
  type RepairPart,
} from './imageGenRepairMatch';

const P0_PROMPT = 'A tall woman stands alone on a rainy rooftop at night, neon signs glowing behind her';
const P1_PROMPT = 'Two children run through a sunlit wheat field toward an old wooden farmhouse';
const P2_PROMPT = 'A detective studies a cracked mirror in a dim apartment, a single lamp flickering';

const clip = (o: Partial<RepairClip> & { prompts: string[] }): RepairClip => ({
  sceneIndex: 0,
  clipIndex: 0,
  backgroundIds: [],
  suffixes: [],
  ...o,
});
const frame = (o: Partial<RepairFrame> & { id: string }): RepairFrame => ({
  sceneIndex: 0,
  clipIndex: 0,
  frameLabel: '1A',
  prompt: '',
  ...o,
});

const parts = (): RepairPart[] => [
  { partIndex: 0, clips: [clip({ prompts: [P0_PROMPT], clipUid: 'u0' })] },
  { partIndex: 1, clips: [clip({ prompts: [P1_PROMPT], clipUid: 'u1', sceneUid: 's1' })] },
  { partIndex: 2, clips: [clip({ prompts: [P2_PROMPT], clipUid: 'u2' })] },
];

describe('promptSimilarity', () => {
  it('ignores case and whitespace, and a style prefix counts as containment', () => {
    expect(promptSimilarity('  Hello   World ', 'hello world')).toBe(1);
    expect(promptSimilarity(`Watercolor style, soft light. ${P1_PROMPT}`, P1_PROMPT)).toBe(1);
  });
  it('is low for unrelated prompts', () => {
    expect(promptSimilarity(P0_PROMPT, P1_PROMPT)).toBeLessThan(0.2);
  });
});

describe('planImageGenPartRepair', () => {
  it('clipUid exact match wins, even when the prompt was edited', () => {
    const actions = planImageGenPartRepair(
      [frame({ id: 'f', partIndex: 0, clipUid: 'u2', prompt: 'something completely rewritten' })],
      parts(),
    );
    expect(actions).toEqual([
      { frameId: 'f', newPartIndex: 2, reason: 'clipUid', clipUid: 'u2', sceneUid: undefined },
    ]);
  });

  it('leaves a clipUid frame alone when it is already in the right part or the uid is unknown', () => {
    const fs = [
      frame({ id: 'ok', partIndex: 1, clipUid: 'u1' }),
      frame({ id: 'unknown', partIndex: 0, clipUid: 'zzz', prompt: P1_PROMPT }),
    ];
    expect(planImageGenPartRepair(fs, parts())).toEqual([]);
  });

  it('reassigns a legacy part-0 frame whose prompt clearly matches one other part', () => {
    const actions = planImageGenPartRepair([frame({ id: 'f', prompt: P1_PROMPT })], parts());
    expect(actions).toHaveLength(1);
    expect(actions[0]).toMatchObject({ frameId: 'f', newPartIndex: 1, reason: 'prompt', clipUid: 'u1', sceneUid: 's1' });
  });

  it('handles legacy docs without partIndex as part 0', () => {
    const f = frame({ id: 'f', prompt: P2_PROMPT });
    delete (f as { partIndex?: number }).partIndex;
    expect(planImageGenPartRepair([f], parts())[0]).toMatchObject({ newPartIndex: 2 });
  });

  it('keeps frames that match part 0 untouched', () => {
    expect(planImageGenPartRepair([frame({ id: 'f', prompt: P0_PROMPT })], parts())).toEqual([]);
  });

  it('keeps frames already stored in a non-zero part untouched (no clipUid)', () => {
    expect(planImageGenPartRepair([frame({ id: 'f', partIndex: 1, prompt: P2_PROMPT })], parts())).toEqual([]);
  });

  it('is ambiguous (unchanged) when two parts match equally', () => {
    const ambiguous: RepairPart[] = [
      { partIndex: 0, clips: [clip({ prompts: [P0_PROMPT] })] },
      { partIndex: 1, clips: [clip({ prompts: [P1_PROMPT] })] },
      { partIndex: 2, clips: [clip({ prompts: [P1_PROMPT] })] },
    ];
    expect(planImageGenPartRepair([frame({ id: 'f', prompt: P1_PROMPT })], ambiguous)).toEqual([]);
  });

  it('does not move a frame that matches nothing', () => {
    expect(planImageGenPartRepair([frame({ id: 'f', prompt: 'zebra quantum bicycle' })], parts())).toEqual([]);
  });

  it('fuzzy match survives a light prompt edit', () => {
    const edited = `${P1_PROMPT}, golden hour`;
    // Not containment-1 only: also check a reworded variant
    const reworded = 'Two children running through a sunlit wheat field toward an old wooden farmhouse';
    expect(planImageGenPartRepair([frame({ id: 'a', prompt: edited }), frame({ id: 'b', prompt: reworded, frameLabel: '1A' })], parts())
      .map((a) => a.frameId).sort()).toEqual(['a', 'b']);
  });

  it('vetoes a prompt match when the label cannot belong to the clip', () => {
    const p = parts();
    p[1].clips[0].suffixes = ['A'];
    expect(planImageGenPartRepair([frame({ id: 'f', frameLabel: '1C', prompt: P1_PROMPT })], p)).toEqual([]);
  });

  it('vetoes a prompt match when backgroundIds disagree', () => {
    const p = parts();
    p[1].clips[0].backgroundIds = ['bg_farm'];
    expect(planImageGenPartRepair([frame({ id: 'f', backgroundId: 'bg_city', prompt: P1_PROMPT })], p)).toEqual([]);
  });

  it('collision: a clipUid-verified part-0 frame forces the legacy twin to move (edited prompt)', () => {
    const fs = [
      frame({ id: 'own0', clipUid: 'u0', prompt: P0_PROMPT }),
      // heavily edited: only a few words of overlap with part 1's clip, below the 0.6 prompt floor
      frame({ id: 'legacy', prompt: 'two children wheat field farmhouse at dusk, cinematic' }),
    ];
    const actions = planImageGenPartRepair(fs, parts());
    expect(actions).toHaveLength(1);
    expect(actions[0]).toMatchObject({ frameId: 'legacy', newPartIndex: 1, reason: 'collision' });
  });

  it('collision: two legacy claimants, the one fitting part 0 stays and the other moves', () => {
    const fs = [
      frame({ id: 'own0', prompt: 'tall woman rainy rooftop night neon glowing' }),
      frame({ id: 'moved', prompt: 'children field farmhouse wheat' }),
    ];
    const actions = planImageGenPartRepair(fs, parts());
    expect(actions.map((a) => [a.frameId, a.newPartIndex, a.reason])).toEqual([['moved', 1, 'collision']]);
  });

  it('collision never fires on a weak signal alone (similarity below the floor)', () => {
    const fs = [
      frame({ id: 'own0', clipUid: 'u0' }),
      frame({ id: 'legacy', prompt: 'zebra quantum bicycle' }),
    ];
    expect(planImageGenPartRepair(fs, parts())).toEqual([]);
  });

  it('single-part projects are never repaired', () => {
    expect(planImageGenPartRepair([frame({ id: 'f', prompt: P0_PROMPT })], [parts()[0]])).toEqual([]);
  });
});

describe('findUnattributedFrames', () => {
  it('offers a part-0 frame that part 0 does not claim, for a selected part that has the clip', () => {
    const ids = findUnattributedFrames([frame({ id: 'f', prompt: 'rewritten from scratch' })], [
      { partIndex: 0, clips: [] },
      parts()[1],
    ], 1);
    expect(ids).toEqual(['f']);
  });

  it('does not offer frames claimed by part 0 own clip', () => {
    expect(findUnattributedFrames([frame({ id: 'f', prompt: P0_PROMPT })], parts(), 1)).toEqual([]);
  });

  it('offers only the unclaimed twin when two frames share a key', () => {
    const ids = findUnattributedFrames(
      [frame({ id: 'own0', prompt: P0_PROMPT }), frame({ id: 'other', prompt: 'rewritten from scratch' })],
      parts(),
      1,
    );
    expect(ids).toEqual(['other']);
  });

  it('does nothing for part 0, frames with a known clipUid, or clips missing in the selected part', () => {
    expect(findUnattributedFrames([frame({ id: 'f', prompt: 'x' })], parts(), 0)).toEqual([]);
    expect(findUnattributedFrames([frame({ id: 'f', clipUid: 'u0', prompt: 'x' })], parts(), 1)).toEqual([]);
    expect(findUnattributedFrames([frame({ id: 'f', sceneIndex: 9, prompt: 'x' })], parts(), 1)).toEqual([]);
  });
});
