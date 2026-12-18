import { describe, expect, it } from 'vitest';
import { fitWithin } from './shrinkImage';

describe('fitWithin', () => {
  it('shrinks a landscape image to 1280 on the long side', () => {
    expect(fitWithin(2560, 1440)).toEqual({ width: 1280, height: 720 });
  });
  it('shrinks a portrait image to 1280 on the long side', () => {
    expect(fitWithin(1080, 1920)).toEqual({ width: 720, height: 1280 });
  });
  it('leaves a small image alone', () => {
    expect(fitWithin(640, 480)).toEqual({ width: 640, height: 480 });
  });
});
