import { describe, expect, it } from 'vitest';
import { resolveFrameBackgroundRef } from './backgroundResolution';

const bg = (over = {}) => ({
  name: 'Background 1',
  locationNumber: '1',
  angles: [{ angle: 'Front View', imageRef: 'https://cdn/front.png' }],
  ...over,
});

describe('resolveFrameBackgroundRef', () => {
  it('prefers a local upload with the same id', () => {
    expect(resolveFrameBackgroundRef('1-1', 0, [{ id: '1-1', name: 'Mine', imageUrl: 'https://cdn/mine.png' }], [bg()]))
      .toEqual({ url: 'https://cdn/mine.png', name: 'Mine' });
  });

  it('resolves the slot to the requested angle', () => {
    expect(resolveFrameBackgroundRef('1-1', 0, [], [bg()])).toEqual({ url: 'https://cdn/front.png', name: 'Background 1' });
  });

  it('falls back to the location master when the angle was never generated', () => {
    const master = bg({ angles: [], masterImageRef: 'https://cdn/master.png' });
    expect(resolveFrameBackgroundRef('1-1', 0, [], [master])?.url).toBe('https://cdn/master.png');
  });

  it('prefers the sheet from the frame\'s own part', () => {
    const other = bg({ name: 'Other part', partIndex: 1, angles: [{ angle: 'Front View', imageRef: 'https://cdn/p1.png' }] });
    expect(resolveFrameBackgroundRef('1-1', 1, [], [bg(), other])?.name).toBe('Other part');
  });

  it('accepts a raw angle name typed by hand', () => {
    expect(resolveFrameBackgroundRef('Front View', 0, [], [bg()])?.url).toBe('https://cdn/front.png');
  });

  it('returns null with no background id, no match, or a local entry without an image', () => {
    expect(resolveFrameBackgroundRef('', 0, [], [bg()])).toBeNull();
    expect(resolveFrameBackgroundRef('9-1', 0, [], [bg()])).toBeNull();
    expect(resolveFrameBackgroundRef('1-1', 0, [{ id: '1-1', name: 'x', imageUrl: null }], [])).toBeNull();
  });
});
