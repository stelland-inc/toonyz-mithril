import { describe, it, expect } from 'vitest';
import { mergeStage7Images } from './stage7ImageSync';

const clip = (o: Record<string, unknown> = {}) =>
  ({ rowIndex: 0, sceneIndex: 0, clipIndex: 0, imageUrl: null, imageUrlA: null, imageUrlB: null, ...o }) as never;
const ig = (o: Record<string, unknown>) =>
  ({ id: 'x', sceneIndex: 0, clipIndex: 0, frameLabel: '1', imageRef: 'u', ...o }) as never;

describe('mergeStage7Images', () => {
  it('fills slot A from a digit-only label', () => {
    const { frames, updates } = mergeStage7Images([clip()], [ig({ frameLabel: '3', imageRef: 'a.png' })], 0);
    expect(frames[0].imageUrlA).toBe('a.png');
    expect(updates).toHaveLength(1);
  });
  it('regular generator: A/B labels are directing variants; edited image wins', () => {
    const { frames } = mergeStage7Images(
      [clip()],
      [ig({ frameLabel: '3A', imageRef: 'a.png', editedImageRef: 'a2.png' }), ig({ frameLabel: '3B', imageRef: 'b.png' })],
      0,
      { generator: 'regular' },
    );
    expect(frames[0].imageUrlA).toBe('a2.png');
    expect(frames[0].imageUrlB).toBe('b.png');
  });
  it('webnovel generator: 3A is the start image, 3B is skipped (never variant B)', () => {
    const { frames } = mergeStage7Images(
      [clip()],
      [ig({ frameLabel: '3A', imageRef: 'a.png' }), ig({ frameLabel: '3B', imageRef: 'b.png' })],
      0,
      { generator: 'webnovel' },
    );
    expect(frames[0].imageUrlA).toBe('a.png');
    expect(frames[0].imageUrlB).toBeNull();
    expect(frames[0]).not.toHaveProperty('endImageUrl');
  });
  it('ignores other parts and treats missing partIndex as part 0', () => {
    expect(mergeStage7Images([clip()], [ig({ partIndex: 1 })], 0).updates).toHaveLength(0);
    expect(mergeStage7Images([clip()], [ig({})], 0).updates).toHaveLength(1);
  });
  it('skips unchanged clips', () => {
    const { updates } = mergeStage7Images([clip({ imageUrlA: 'u' })], [ig({})], 0);
    expect(updates).toHaveLength(0);
  });
});
