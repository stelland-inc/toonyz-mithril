import { describe, expect, it } from 'vitest';
import { findFrameForPrompt, frameHasImage, imagePromptVariant } from '../frameSync';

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

describe('imagePromptVariant', () => {
  it('parses only imagePromptA-D', () => {
    expect(imagePromptVariant('imagePromptC')).toBe('C');
    expect(imagePromptVariant('imagePrompt')).toBeNull();
    expect(imagePromptVariant('videoPromptA')).toBeNull();
  });
});
