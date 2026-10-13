import { describe, expect, it } from 'vitest';
import { enqueueAfterSave, findFrameForPrompt, frameHasImage, hasImageVariants, imagePromptVariant } from '../frameSync';

const f = (over: Record<string, unknown>) => ({ id: 'x', sceneIndex: 0, clipIndex: 0, partIndex: 0, frameLabel: '1A', ...over });

describe('findFrameForPrompt', () => {
  const frames = [
    f({ id: 'a', frameLabel: '1A' }),
    f({ id: 'b', frameLabel: '1B' }),
    f({ id: 'c', frameLabel: '1B', partIndex: 1 }),
    f({ id: 'd', frameLabel: '2B', sceneIndex: 0, clipIndex: 1 }),
    f({ id: 'e', frameLabel: '1B', partIndex: undefined, sceneIndex: 3 }),
  ];
  it('matches on part, position and suffix', () => {
    expect(findFrameForPrompt(frames, 0, { scene: 0, clip: 0 }, 'B')?.frame.id).toBe('b');
    expect(findFrameForPrompt(frames, 1, { scene: 0, clip: 0 }, 'B')?.frame.id).toBe('c');
    expect(findFrameForPrompt(frames, 0, { scene: 0, clip: 1 }, 'B')?.frame.id).toBe('d');
  });
  it('treats missing partIndex as 0', () => {
    expect(findFrameForPrompt(frames, 0, { scene: 3, clip: 0 }, 'B')?.frame.id).toBe('e');
  });
  it('ignores other parts, suffixes and positions', () => {
    expect(findFrameForPrompt(frames, 2, { scene: 0, clip: 0 }, 'B')).toBeNull();
    expect(findFrameForPrompt(frames, 0, { scene: 0, clip: 0 }, 'C')).toBeNull();
    expect(findFrameForPrompt(frames, 0, { scene: 5, clip: 0 }, 'A')).toBeNull();
  });
  it('flags hasImage for each image ref', () => {
    for (const key of ['imageRef', 'editedImageRef', 'inpaintImageRef']) {
      expect(frameHasImage(f({ [key]: 'https://s3/x.png' }))).toBe(true);
    }
    expect(frameHasImage(f({ imageRef: '', editedImageRef: null }))).toBe(false);
    expect(findFrameForPrompt([f({ imageRef: 'u' })], 0, { scene: 0, clip: 0 }, 'A')?.hasImage).toBe(true);
  });
});

describe('enqueueAfterSave', () => {
  const deferred = () => {
    let resolve!: (v: boolean) => void;
    const promise = new Promise<boolean>((r) => { resolve = r; });
    return { promise, resolve };
  };

  it('runs tasks in call order even when a later save settles first', async () => {
    const order: string[] = [];
    const first = deferred();
    const second = deferred();
    let queue: Promise<void> = Promise.resolve();
    queue = enqueueAfterSave(queue, first.promise, async () => { order.push('clear'); });
    queue = enqueueAfterSave(queue, second.promise, async () => { order.push('set-ko'); });
    second.resolve(true);
    first.resolve(true);
    await queue;
    expect(order).toEqual(['clear', 'set-ko']);
  });

  it('skips the task when the save failed, and keeps going', async () => {
    const order: string[] = [];
    let queue: Promise<void> = Promise.resolve();
    queue = enqueueAfterSave(queue, Promise.resolve(false), async () => { order.push('skipped'); });
    queue = enqueueAfterSave(queue, Promise.resolve(true), async () => { order.push('ran'); });
    await queue;
    expect(order).toEqual(['ran']);
  });

  it('does not stall after a task throws', async () => {
    const order: string[] = [];
    let queue: Promise<void> = Promise.resolve();
    queue = enqueueAfterSave(queue, Promise.resolve(true), async () => { throw new Error('boom'); });
    queue = enqueueAfterSave(queue, Promise.resolve(true), async () => { order.push('after'); });
    await expect(queue).resolves.toBeUndefined();
    expect(order).toEqual(['after']);
  });
});

describe('hasImageVariants', () => {
  it('is true when any of A–D has text', () => {
    expect(hasImageVariants({ imagePromptC: 'a cut' })).toBe(true);
  });
  it('is false when A–D are missing, empty or whitespace', () => {
    expect(hasImageVariants({})).toBe(false);
    expect(hasImageVariants({ imagePromptA: '', imagePromptB: '  ', imagePromptC: null })).toBe(false);
  });
});

describe('imagePromptVariant', () => {
  it('parses only imagePromptA-D', () => {
    expect(imagePromptVariant('imagePromptC')).toBe('C');
    expect(imagePromptVariant('imagePrompt')).toBeNull();
    expect(imagePromptVariant('videoPromptA')).toBeNull();
  });
});
