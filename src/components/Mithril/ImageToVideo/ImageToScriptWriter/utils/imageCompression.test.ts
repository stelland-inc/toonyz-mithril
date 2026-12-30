import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fitCrops } from './imageCompression';

beforeEach(() => {
  vi.stubGlobal('Image', class {
    width = 2000;
    height = 2000;
    onload = () => {};
    set src(_: string) { queueMicrotask(() => this.onload()); }
  });
  // A picture of 1000 characters per pixel of width.
  vi.stubGlobal('document', {
    createElement: () => ({
      width: 0,
      getContext: () => ({ drawImage: () => {} }),
      toDataURL(this: { width: number }) { return `data:image/jpeg;base64,${'x'.repeat(this.width * 1000)}`; },
    }),
  });
});
afterEach(() => vi.unstubAllGlobals());

describe('fitCrops', () => {
  it('leaves crops that fit as they are', async () => {
    const crops = ['a', 'b'];
    expect(await fitCrops(crops, 3_000_000)).toBe(crops);
  });

  it('shrinks only as far as the limit needs, counting the page picture', async () => {
    const crops = Array.from({ length: 4 }, () => 'x'.repeat(2_000_000));
    expect((await fitCrops(crops)).map((c) => c.length)).toEqual(Array(4).fill(1_000_000));
    expect((await fitCrops(crops, 1_000_000)).map((c) => c.length)).toEqual(Array(4).fill(700_000));
  });
});
