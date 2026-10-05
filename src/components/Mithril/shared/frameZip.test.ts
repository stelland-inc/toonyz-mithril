import { describe, it, expect } from 'vitest';
import { currentFrameImage, frameZipName } from './frameZip';

const frame = (over: Partial<Parameters<typeof frameZipName>[0]> = {}) => ({
  partIndex: 0,
  sceneIndex: 1,
  clipIndex: 2,
  frameLabel: '3A',
  imageUrl: 'https://cdn.example/a.png',
  ...over,
});

describe('frameZipName', () => {
  it('sorts in story order and says where the frame belongs', () => {
    expect(frameZipName(frame())).toBe('P1_S02_C03_3A.png');
    expect(frameZipName(frame({ partIndex: 1, sceneIndex: 0, clipIndex: 9, frameLabel: '12' }), 'jpg')).toBe('P2_S01_C10_12.jpg');
  });
  it('strips characters a file name cannot hold', () => {
    expect(frameZipName(frame({ frameLabel: '1/B:*' }))).toBe('P1_S02_C03_1B.png');
  });
});

describe('currentFrameImage', () => {
  it('prefers an edit, then a remix, then the original', () => {
    expect(currentFrameImage(frame({ editedImageUrl: 'e', remixImageUrl: 'r' })).url).toBe('e');
    expect(currentFrameImage(frame({ remixImageUrl: 'r' })).url).toBe('r');
    expect(currentFrameImage(frame()).url).toBe('https://cdn.example/a.png');
  });
  it('falls back to the unsaved base64 only when there is no url', () => {
    expect(currentFrameImage(frame({ imageUrl: null, imageBase64: 'abc' }))).toEqual({ url: null, base64: 'abc' });
    expect(currentFrameImage(frame({ imageBase64: 'abc' })).base64).toBeNull();
  });
  it('reports nothing for an empty frame', () => {
    expect(currentFrameImage(frame({ imageUrl: null }))).toEqual({ url: null, base64: null });
  });
});
